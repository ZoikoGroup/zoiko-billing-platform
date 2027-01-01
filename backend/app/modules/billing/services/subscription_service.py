from app.core.time_utils import utc_now_naive
import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ConflictException,
    NotFoundException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    BillingPeriod,
    CONTRACT_BLOCKED_STATUSES,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    InvoiceStatusHistory,
    PricingModel,
    PriceSource,
    Product,
    Subscription,
    SubscriptionEvent,
    SubscriptionPlan,
    BillingSubscriptionStatus,
)
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.utils.currency_guard import assert_currency_supported
from app.modules.billing.utils.currency_utils import money_json, round_money, convert_amount
from app.modules.billing.repositories.subscription import (
    SubscriptionEventRepository,
    SubscriptionPlanRepository,
    SubscriptionRepository,
)
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.base import safe_commit_and_refresh, filter_allowed
from app.modules.billing.services.calculation_service import CalculationService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.services.email_service import send_subscription_renewed_email, send_past_due_notice_email

logger = logging.getLogger("zoiko_billing")


class _SkipEmail(Exception):
    """Internal: the Notifications switch for this email is off."""

SUB_ALLOWED_FIELDS = {
    "customer_id", "plan_id", "contract_id", "subscription_number",
    "currency", "quantity", "unit_price", "setup_fee",
    "discount_percentage", "discount_amount", "tax_percentage",
    "start_date", "current_term_start", "current_term_end",
    "trial_end_date", "next_billing_at", "status",
    "cancellation_reason", "notes",
    "product_id", "pricing_plan_id", "price_source",
    "base_price", "resolved_price",
}
PLAN_ALLOWED_FIELDS = {
    "plan_name", "plan_code", "description", "category",
    "billing_period", "billing_cycles", "unit_price",
    "setup_fee", "trial_days", "is_public",
    "sort_order", "is_active",
}


def plan_for_term_is_aligned(service, sub, organization_id: int) -> bool:
    return service._calendar_aligned(organization_id) and (sub.next_billing_at or date.today()).day != 1


CONTRACT_LINES_FLAG = "billing.contract_subscription_lines"
_LIVE_SUBSCRIPTION_STATUSES = (BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.PAUSED,
                               BillingSubscriptionStatus.PAST_DUE)


def contract_lines_enabled(organization_id: int) -> bool:
    """UK Part C, C4: the tenant's billing.contract_subscription_lines rollout flag (default off)."""
    from app.core import rollout

    return rollout.is_on(CONTRACT_LINES_FLAG, organization_id, False)


def contract_without_items_warning(db: Session, organization_id: int) -> Optional[str]:
    """C4: the warning for a contract with no line items when the seller prints UK VAT documents (a GB seller with a
    VAT number, the Part A rule): its subscription can only bill one line at the contract value, with no VAT rate."""
    from types import SimpleNamespace

    from app.modules.billing.services import uk_vat_document
    from app.modules.tax.legal_entity_service import LegalEntityService

    try:
        entity = LegalEntityService(db).ensure_default_entity(organization_id)
        config = BillingConfigurationService(db).get_configuration(organization_id)
        seller = uk_vat_document.seller(db, organization_id, SimpleNamespace(seller_entity_id=entity.id), config)
    except Exception:                                          # a warning must never stop billing
        logger.warning("C4: could not check the seller for organization %s", organization_id, exc_info=True)
        return None
    if not seller.tax_layout:
        return None
    if seller.is_au:
        return ("This contract has no line items, so its subscription bills one line at the contract value with no GST "
                "rate. You are an Australian GST seller: add the contract's line items so the right GST is charged.")
    return ("This contract has no line items, so its subscription bills one line at the contract value with no VAT "
            "rate. You are a UK VAT seller: add the contract's line items so the right VAT is charged.")


class SubscriptionService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = SubscriptionRepository(db)
        self.plan_repo = SubscriptionPlanRepository(db)
        self.event_repo = SubscriptionEventRepository(db)
        self.customer_service = CustomerService(db)
        self.audit = BillingAuditService(db)
        self.config_service = BillingConfigurationService(db)
        self.exchange_rate_service = ExchangeRateService(db)

    def _validate_status_transition(self, current: BillingSubscriptionStatus, target: BillingSubscriptionStatus) -> None:
        valid_transitions = {
            BillingSubscriptionStatus.ACTIVE: [BillingSubscriptionStatus.PAUSED, BillingSubscriptionStatus.CANCELLED, BillingSubscriptionStatus.PAST_DUE],
            BillingSubscriptionStatus.PAUSED: [BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.CANCELLED],
            BillingSubscriptionStatus.PAST_DUE: [BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.CANCELLED],
            BillingSubscriptionStatus.CANCELLED: [],
            BillingSubscriptionStatus.EXPIRED: [],
        }
        allowed = valid_transitions.get(current, [])
        if target not in allowed:
            raise BadRequestException(
                f"Cannot transition from {current.value} to {target.value}"
            )

    def _compute_next_billing_date(self, start: date, period: BillingPeriod, organization_id: Optional[int] = None) -> date:
        end = self._anniversary_end(start, period)
        if organization_id is not None and end != start and self._calendar_aligned(organization_id):
            # Subscription Settings -> Billing Cycle Alignment "calendar month": terms end on the 1st of a
            # month, so a term started mid-month is a short first term and every later one starts on the 1st.
            end = date(end.year, end.month, 1)
        return end

    def _calendar_aligned(self, organization_id: int) -> bool:
        from app.modules.billing.services import org_settings

        return org_settings.billing_cycle_alignment(self.config_service.get_configuration(organization_id)) == "calendar_month"

    def _anniversary_end(self, start: date, period: BillingPeriod) -> date:
        if period == BillingPeriod.ONE_TIME:
            return start
        if period == BillingPeriod.MONTHLY:
            return self._add_months(start, 1)
        if period == BillingPeriod.QUARTERLY:
            return self._add_months(start, 3)
        if period == BillingPeriod.SEMI_ANNUAL:
            return self._add_months(start, 6)
        if period == BillingPeriod.ANNUAL:
            return self._add_months(start, 12)
        return start + timedelta(days=30)

    @staticmethod
    def _add_months(start: date, months: int) -> date:
        import calendar
        target_month = start.month + months
        target_year = start.year + (target_month - 1) // 12
        target_month = ((target_month - 1) % 12) + 1
        max_day = calendar.monthrange(target_year, target_month)[1]
        return date(target_year, target_month, min(start.day, max_day))

    def _resolve_currency(self, data: dict, customer_id: int, contract_id: Optional[int], organization_id: int) -> str:
        """Resolve subscription currency using priority:
        Explicit currency → Contract currency → Customer currency → Org default

        The terminal fallback is the ORGANIZATION's own stored currency
        (which is itself country-derived at creation — ZB-SA-CMD-003 v3.0),
        never a hardcoded "USD". An org with no resolvable currency at all is
        an explicit error, not a silent substitution.
        """
        currency = data.get("currency")
        if currency:
            return currency.upper()
        if contract_id:
            try:
                from app.modules.billing.repositories.sales import ContractRepository
                contract_repo = ContractRepository(self.db)
                contract = contract_repo.get_by_id(contract_id, organization_id)
                if contract and hasattr(contract, 'currency') and contract.currency:
                    return contract.currency.upper()
            except Exception:
                logger.debug("Contract currency lookup failed for contract_id=%s, falling through to customer", contract_id)
        customer = self.customer_service.get_customer(customer_id, organization_id)
        if customer and hasattr(customer, 'currency') and customer.currency:
            return customer.currency.upper()
        from app.modules.organizations.models import Organization

        org = self.db.query(Organization).filter(Organization.id == organization_id).first()
        if org is None or not org.currency:
            raise BadRequestException(
                f"Cannot determine a billing currency for organization {organization_id}: "
                "no explicit/contract/customer currency and the organization has no "
                "country-derived default currency."
            )
        return org.currency

    @staticmethod
    def _subscription_request_hash(
        customer_id: int,
        plan_id: int,
        subscription_number: str,
        data: dict,
    ) -> str:
        """Return a stable fingerprint for an idempotent create request."""
        payload = {
            "customer_id": customer_id,
            "plan_id": plan_id,
            "subscription_number": subscription_number,
            **data,
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _subscription_settings(self, organization_id: int) -> Dict[str, Any]:
        config = self.config_service.get_configuration(organization_id)
        return dict(getattr(config, "subscription_extra_settings", None) or {})

    def _apply_subscription_settings(
        self, organization_id: int, customer_id: int, plan, subscription_number: Optional[str],
        data: Dict[str, Any],
    ) -> str:
        """Subscription Settings for a new subscription: server-assigned
        number (prefix + format) when none is given, the trial (plan trial
        days, else the default trial days, only when trials are enabled),
        the default terms into notes, and the payment-method requirement."""
        from app.modules.billing.services.document_sequence import next_formatted_code

        settings = self._subscription_settings(organization_id)
        number = (subscription_number or "").strip()
        if not number:
            if settings.get("auto_generate_subscription_number") is False:
                raise BadRequestException(
                    "Enter a subscription number (automatic numbering is off in Subscription Settings)."
                )
            number = next_formatted_code(
                self.db, organization_id, "subscription",
                settings.get("default_subscription_prefix") or "SUB-",
                settings.get("subscription_number_format") or "{PREFIX}{NUMBER}",
                lambda code: self.repo.exists(organization_id, subscription_number=code),
            )

        if settings.get("enable_trials", True) is False:
            data["trial_end_date"] = None
        elif not data.get("trial_end_date"):
            try:
                days = int(getattr(plan, "trial_days", 0) or settings.get("default_trial_days") or 0)
            except (TypeError, ValueError):
                days = 0
            if days > 0:
                start = data.get("start_date") or date.today()
                data["trial_end_date"] = start + timedelta(days=days)

        terms = (settings.get("default_terms_and_conditions") or "").strip()
        if terms and not (data.get("notes") or "").strip():
            data["notes"] = terms

        from app.modules.billing.services.settings_service import settings_reviewed

        # Enforced only once the page was saved after this rule took effect.
        if settings_reviewed(settings) and settings.get("require_payment_method") is True:
            from app.modules.billing.models import PaymentMethod

            has_method = self.db.query(PaymentMethod.id).filter(
                PaymentMethod.organization_id == organization_id,
                PaymentMethod.customer_id == customer_id,
                PaymentMethod.is_active == True,  # noqa: E712
            ).first()
            if has_method is None:
                raise BadRequestException(
                    "This customer has no payment method on file, and Subscription Settings require one. "
                    "Add a payment method first, or turn off \"Require Payment Method\"."
                )
        return number

    def create_subscription(
        self, organization_id: int, created_by: int, customer_id: int,
        plan_id: int, subscription_number: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        **data: Any,
    ) -> Subscription:
        data = filter_allowed(data, SUB_ALLOWED_FIELDS)
        idempotency_key = (idempotency_key or "").strip() or None
        if idempotency_key and len(idempotency_key) > 255:
            raise BadRequestException("Idempotency-Key must be 255 characters or fewer")

        request_hash = self._subscription_request_hash(
            customer_id,
            plan_id,
            subscription_number,
            data,
        ) if idempotency_key else None

        if idempotency_key:
            existing = (
                self.db.query(Subscription)
                .filter(
                    Subscription.organization_id == organization_id,
                    Subscription.idempotency_key == idempotency_key,
                )
                .first()
            )
            if existing is not None:
                if (
                    existing.idempotency_request_hash
                    and existing.idempotency_request_hash != request_hash
                ):
                    raise BadRequestException(
                        "Idempotency-Key was already used with a different subscription request"
                    )
                return existing

        # Check after idempotency replay so retries of an already-created
        # subscription still return the original row at the five-item trial
        # cap.
        from app.modules.commercial.entitlement_enforcement import assert_trial_resource_limit

        assert_trial_resource_limit(
            self.db, organization_id=organization_id, entity="subscription", model=Subscription,
        )

        self.customer_service.get_customer(customer_id, organization_id)
        plan = self.plan_repo.get_by_id(plan_id, organization_id)
        if not plan.is_active:
            raise BadRequestException("Subscription plan is not active")
        self._refuse_duplicate(
            organization_id, customer_id, plan, product_id=data.get("product_id"),
            contract_id=data.get("contract_id"), start_date=data.get("start_date"),
        )
        subscription_number = self._apply_subscription_settings(
            organization_id, customer_id, plan, subscription_number, data,
        )
        if self.repo.exists(organization_id, subscription_number=subscription_number):
            raise AlreadyExistsException("Subscription", "subscription_number")
        contract_id = data.get("contract_id")
        if contract_id and self.repo.exists(organization_id, contract_id=contract_id):
            raise AlreadyExistsException("Subscription", "contract_id")
        data.setdefault("unit_price", plan.unit_price or 0)
        data["currency"] = self._resolve_currency(data, customer_id, contract_id, organization_id)
        assert_currency_supported(data["currency"], "subscriptions")
        if not data.get("start_date"):
            data["start_date"] = date.today()
        if not data.get("current_term_start"):
            data["current_term_start"] = data["start_date"]
        if not data.get("current_term_end"):
            period = getattr(plan, "billing_period", BillingPeriod.MONTHLY)
            data["current_term_end"] = self._compute_next_billing_date(data["current_term_start"], period, organization_id)
        if not data.get("next_billing_at"):
            # The recurring billing job only picks up subscriptions whose
            # next_billing_at is due, so a subscription created without one
            # was never invoiced. First bill: when the trial ends, else on
            # the start date (billing is in advance).
            data["next_billing_at"] = data.get("trial_end_date") or data["start_date"]

        product_id = data.get("product_id")
        if product_id is not None:
            price_source = data.get("price_source")
            if price_source == PriceSource.NEGOTIATED.value:
                product = (
                    self.db.query(Product)
                    .filter(
                        Product.id == product_id,
                        Product.organization_id == organization_id,
                    )
                    .first()
                )
                if product:
                    data["base_price"] = Decimal(str(product.default_price or 0))
                data["resolved_price"] = Decimal(str(data.get("unit_price", 0)))
                data["pricing_plan_id"] = None
            else:
                # The one pricing engine: plan, customer / default price list
                # or catalog, then currency pricing, rules and subscription
                # discounts, in the subscription's currency.
                from app.modules.billing.services.pricing_engine import PricingEngine

                PricingEngine(self.db).apply_to_line_data(
                    organization_id, data, data.get("currency"), customer_id, for_subscription=True,
                )
                data.pop("pricing_details", None)
                data.pop("resolved_price_type", None)

        try:
            sub = self.repo.create(
                organization_id,
                customer_id=customer_id,
                plan_id=plan_id,
                subscription_number=subscription_number,
                idempotency_key=idempotency_key,
                idempotency_request_hash=request_hash,
                **data,
            )
        except AlreadyExistsException:
            # The unique (organization_id, idempotency_key) constraint closes
            # the pre-check race between concurrent requests. Re-read only
            # when a key was supplied; ordinary duplicate numbers retain their
            # existing error semantics.
            if not idempotency_key:
                raise
            existing = (
                self.db.query(Subscription)
                .filter(
                    Subscription.organization_id == organization_id,
                    Subscription.idempotency_key == idempotency_key,
                )
                .first()
            )
            if existing is None:
                raise
            if (
                existing.idempotency_request_hash
                and existing.idempotency_request_hash != request_hash
            ):
                raise BadRequestException(
                    "Idempotency-Key was already used with a different subscription request"
                )
            return existing
        self._log_event(organization_id, sub.id, "created", None, {"subscription_number": subscription_number, "plan_id": plan_id, "currency": data["currency"]}, created_by=created_by)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Subscription", sub.id)
        return sub

    def _refuse_duplicate(
        self, organization_id: int, customer_id: int, plan, product_id: Optional[int] = None,
        contract_id: Optional[int] = None, start_date: Optional[date] = None, ignore_id: Optional[int] = None,
    ) -> None:
        """One running subscription per customer and plan (BUG-58).

        Not duplicates: subscriptions for two different products, ones that
        belong to two different contracts (separate agreements), and one that
        starts only after the existing one has cancelled at its term end."""
        # Two requests at once for the same customer wait for each other here.
        self.customer_service.repo.get_by_id_for_update(customer_id, organization_id)
        query = self.db.query(Subscription).filter(
            Subscription.organization_id == organization_id,
            Subscription.customer_id == customer_id,
            Subscription.plan_id == plan.id,
            Subscription.status.in_([
                BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.PAUSED, BillingSubscriptionStatus.PAST_DUE,
            ]),
        )
        if ignore_id:
            query = query.filter(Subscription.id != ignore_id)
        for other in query.order_by(Subscription.id).all():
            if product_id and other.product_id and product_id != other.product_id:
                continue
            if contract_id and other.contract_id and contract_id != other.contract_id:
                continue
            if other.cancel_at_period_end and start_date and other.current_term_end and start_date >= other.current_term_end:
                continue
            name = self.customer_service.get_customer(customer_id, organization_id)
            name = name.display_name or name.company_name or "This customer"
            status = other.status.value.replace("_", " ")
            raise ConflictException(
                f"{name} already has a subscription to the {plan.plan_name} plan ({other.subscription_number}, {status}). "
                "Change its quantity, choose another plan, or cancel it first.",
                error_code="DUPLICATE_SUBSCRIPTION",
                extra={"subscription_id": other.id, "subscription_number": other.subscription_number},
            )

    def update_subscription(self, sub_id: int, organization_id: int, updated_by: int, **data: Any) -> Subscription:
        data = filter_allowed(data, SUB_ALLOWED_FIELDS)
        sub = self.repo.get_by_id(sub_id, organization_id)
        old_values = {"status": sub.status.value, "quantity": sub.quantity, "unit_price": str(sub.unit_price)}
        updated = self.repo.update(sub_id, organization_id, **data)
        self._log_event(organization_id, sub_id, "updated", old_values, data, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        return updated

    def get_subscription(self, sub_id: int, organization_id: int) -> Subscription:
        return self.repo.get_by_id(sub_id, organization_id)

    def get_by_number(self, organization_id: int, number: str) -> Optional[Subscription]:
        return self.repo.get_by_number(organization_id, number)

    def list_subscriptions(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        plan_id: Optional[int] = None, status: Optional[str] = None,
        sort_by: str = "created_at", sort_order: str = "desc",
        contract_id: Optional[int] = None,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
        expiring_within_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, customer_id=customer_id,
            plan_id=plan_id, status=status, contract_id=contract_id,
            date_from=date_from, date_to=date_to,
            expiring_within_days=expiring_within_days,
        )

    def list_active(self, organization_id: int) -> List[Subscription]:
        return self.repo.list_active(organization_id)

    def list_due_for_billing(self, organization_id: int, billing_date: str) -> List[Subscription]:
        return self.repo.list_due_for_billing(organization_id, billing_date)

    def get_subscription_summary(
        self, organization_id: int,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        plan_id: Optional[int] = None, status: Optional[str] = None,
        contract_id: Optional[int] = None,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        query = self.db.query(Subscription).filter(Subscription.organization_id == organization_id, Subscription.is_active == True)
        query = query.options(selectinload(Subscription.plan))
        if customer_id:
            query = query.filter(Subscription.customer_id == customer_id)
        if plan_id:
            query = query.filter(Subscription.plan_id == plan_id)
        if contract_id:
            query = query.filter(Subscription.contract_id == contract_id)
        if status:
            query = query.filter(Subscription.status == status)
        if search_term:
            term = f"%{search_term}%"
            query = query.filter(Subscription.subscription_number.ilike(term))
        if date_from:
            query = query.filter(Subscription.created_at >= date_from)
        if date_to:
            # Whole last day (created_at is a timestamp; "<= '2026-12-31'" dropped that day).
            query = query.filter(Subscription.created_at < date.fromisoformat(str(date_to)[:10]) + timedelta(days=1))

        subs = query.all()
        today = date.today()
        cutoff_30d = today + timedelta(days=30)
        # Same base-currency conversion as every other KPI (services/metrics.py).
        from app.modules.billing.services.metrics import build_currency_rates
        rates = build_currency_rates(self.db, organization_id)
        from app.modules.billing.services.settings_service import BillingConfigurationService
        base_cur = BillingConfigurationService(self.db).get_default_currency(organization_id)   # R2-15: figures are in base

        total = len(subs)
        active_count = 0
        paused_count = 0
        cancelled_count = 0
        expired_count = 0
        past_due_count = 0
        expiring_count = 0
        mrr = Decimal("0")
        next_billing_amount = Decimal("0")

        for s in subs:
            st = (s.status.value if hasattr(s.status, "value") else str(s.status or "")).lower()
            qty = Decimal(str(s.quantity or 1))
            unit_price = Decimal(str(s.unit_price or 0))
            sub_total = unit_price * qty * Decimal(str(rates.get((s.currency or "").upper(), 1.0)))

            if st == "active":
                active_count += 1
                if s.current_term_end and today <= s.current_term_end <= cutoff_30d:
                    expiring_count += 1
                if s.next_billing_at:
                    next_billing_amount += sub_total
                plan = s.plan
                period = (plan.billing_period.value if plan and hasattr(plan.billing_period, "value") else str(getattr(plan, "billing_period", ""))).lower() if plan else "monthly"
                if period == "one_time":
                    pass          # a one-off charge is not recurring revenue
                elif period == "monthly":
                    mrr += sub_total
                elif period == "quarterly":
                    mrr += sub_total / Decimal("3")
                elif period == "semi_annual":
                    mrr += sub_total / Decimal("6")
                elif period == "annual":
                    mrr += sub_total / Decimal("12")
                else:
                    mrr += sub_total
            elif st == "paused":
                paused_count += 1
            elif st == "cancelled":
                cancelled_count += 1
            elif st == "expired":
                expired_count += 1
            elif st == "past_due":
                past_due_count += 1

        arr = mrr * Decimal("12")

        # Churn / retention over the SAME (full, filtered) set as the counts
        # above; None when there are no subscriptions so screens show "—"
        # instead of a fake 0.0%.
        churned = cancelled_count + expired_count
        churn_rate = round(churned / total * 100, 1) if total else None
        retention_rate = round((total - churned) / total * 100, 1) if total else None

        def _month(value):
            return value.strftime("%Y-%m") if value else None

        months: Dict[str, Dict[str, Any]] = {}
        for s in subs:
            m = _month(s.created_at)
            if m:
                months.setdefault(m, {"month": m, "added": 0, "churned": 0})["added"] += 1
            st = (s.status.value if hasattr(s.status, "value") else str(s.status or "")).lower()
            if st in ("cancelled", "expired"):
                m = _month(s.cancelled_at or s.current_term_end)
                if m:
                    months.setdefault(m, {"month": m, "added": 0, "churned": 0})["churned"] += 1
        monthly = [months[k] for k in sorted(months)[-12:]]
        return {
            "total": total,
            "churned_count": churned,
            "churn_rate": churn_rate,
            "retention_rate": retention_rate,
            "monthly": monthly,
            "active_count": active_count,
            "paused_count": paused_count,
            "cancelled_count": cancelled_count,
            "expired_count": expired_count,
            "past_due_count": past_due_count,
            "expiring_count": expiring_count,
            "mrr": money_json(mrr, base_cur),
            "arr": money_json(arr, base_cur),
            "next_billing_amount": money_json(next_billing_amount, base_cur),
        }

    def get_invoice_schedule_summary(self, organization_id: int) -> Dict[str, Any]:
        subs = self.db.query(Subscription).filter(Subscription.organization_id == organization_id, Subscription.is_active == True).all()
        today = date.today()
        end_of_week = today + timedelta(days=7)
        end_of_month = today + timedelta(days=30)

        # Subscriptions linked to a CANCELLED/TERMINATED contract will never
        # actually bill again (see CONTRACT_BLOCKED_STATUSES) — excluding
        # them from the due/overdue/renewal counters keeps this summary in
        # agreement with what the scheduler will actually select, instead of
        # showing "due for billing" for something the scheduler will skip.
        # `total` still counts every active subscription regardless.
        from app.modules.billing.models import Contract
        contract_ids = {s.contract_id for s in subs if s.contract_id}
        blocked_contract_ids = set()
        if contract_ids:
            blocked_contract_ids = {
                row.id for row in self.db.query(Contract.id).filter(
                    Contract.id.in_(contract_ids),
                    Contract.status.in_(CONTRACT_BLOCKED_STATUSES),
                ).all()
            }

        total = len(subs)
        dueToday = 0
        dueThisWeek = 0
        dueThisMonth = 0
        renewalReminders = 0
        overdue = 0

        for s in subs:
            if s.contract_id and s.contract_id in blocked_contract_ids:
                continue

            st = (s.status.value if hasattr(s.status, "value") else str(s.status or "")).lower()
            next_b = s.next_billing_at
            term_end = s.current_term_end

            if next_b:
                if next_b == today:
                    dueToday += 1
                if today <= next_b <= end_of_week:
                    dueThisWeek += 1
                if today <= next_b <= end_of_month:
                    dueThisMonth += 1
                if next_b < today and st == "active":
                    overdue += 1

            if term_end and today <= term_end <= end_of_month:
                renewalReminders += 1

        return {
            "total": total,
            "dueToday": dueToday,
            "dueThisWeek": dueThisWeek,
            "dueThisMonth": dueThisMonth,
            "renewalReminders": renewalReminders,
            "overdue": overdue,
        }

    # ── Status Mutations ───────────────────────────────────────────────────

    def activate_subscription(self, sub_id: int, organization_id: int, updated_by: int) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        self._validate_status_transition(sub.status, BillingSubscriptionStatus.ACTIVE)
        sub = self.repo.resume(sub_id, organization_id)
        self._log_event(organization_id, sub_id, "activated", {"status": sub.status.value if hasattr(sub, "status") else None}, {"status": "active"}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        return sub

    def resume_subscription(self, sub_id: int, organization_id: int, updated_by: int) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        self._validate_status_transition(sub.status, BillingSubscriptionStatus.ACTIVE)
        sub = self.repo.resume(sub_id, organization_id)
        self._log_event(organization_id, sub_id, "resumed", {"status": sub.status.value if hasattr(sub, "status") else None}, {"status": "active"}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        return sub

    def pause_subscription(self, sub_id: int, organization_id: int, updated_by: int) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        self._validate_status_transition(sub.status, BillingSubscriptionStatus.PAUSED)
        sub = self.repo.pause(sub_id, organization_id)
        self._log_event(organization_id, sub_id, "paused", {"status": "active"}, {"status": "paused"}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        return sub

    def cancel_subscription(self, sub_id: int, organization_id: int, reason: Optional[str] = None, updated_by: int = None,
                            at_period_end: Optional[bool] = None) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        self._validate_status_transition(sub.status, BillingSubscriptionStatus.CANCELLED)
        if at_period_end is None:
            policy = self._subscription_settings(organization_id).get("default_cancellation_policy")
            at_period_end = policy == "end_of_period"
        if at_period_end and sub.status == BillingSubscriptionStatus.ACTIVE and sub.current_term_end \
                and sub.current_term_end > date.today():
            # Subscription Settings "End of Current Period": the customer keeps
            # the term already paid for; the billing job cancels it when the
            # term ends instead of invoicing the next one.
            sub.cancel_at_period_end = True
            sub.cancellation_reason = reason
            safe_commit_and_refresh(self.db, sub)
            self._log_event(organization_id, sub_id, "cancel_scheduled", None,
                            {"cancel_at": sub.current_term_end.isoformat(), "reason": reason}, created_by=updated_by)
            self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
            return sub
        sub = self.repo.cancel(sub_id, organization_id, reason)
        self._log_event(organization_id, sub_id, "cancelled", {"status": sub.status.value if hasattr(sub, "status") else None}, {"status": "cancelled", "reason": reason}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CANCEL, "Subscription", sub_id)
        self._prorate_cancellation(sub, organization_id, updated_by)

        from app.modules.notifications import in_app

        in_app.notify_and_commit(
            self.db, organization_id, in_app.SUBSCRIPTION_CANCELLED,
            f"Subscription {sub.subscription_number or sub.id} cancelled", reason or None,
            link=f"/billing/subscriptions/{sub_id}", entity_type="subscription", entity_id=sub_id,
        )
        try:
            from app.services.email_service import send_tenant_subscription_cancelled_email
            recipient_email = None
            # Notifications switch "Subscription Cancelled" also controls the email.
            if not in_app.notification_enabled(self.db, organization_id, in_app.SUBSCRIPTION_CANCELLED):
                raise _SkipEmail()
            if sub.customer and getattr(sub.customer, "email", None):
                recipient_email = sub.customer.email
            else:
                from app.modules.auth.models import User
                admin = self.db.query(User).filter(User.organization_id == organization_id, User.is_active == True).first()
                if admin:
                    recipient_email = admin.email
            if recipient_email:
                send_tenant_subscription_cancelled_email(
                    email=recipient_email,
                    recipient_first_name="Customer",
                    subscription_number=sub.subscription_number or str(sub.id),
                    cancellation_reason=reason or "",
                    initiated_by="Admin" if updated_by else "Self-Service",
                    organization_id=organization_id,
                    db=self.db,
                )
        except _SkipEmail:
            pass
        except Exception as mail_exc:
            logger.warning("Failed to send subscription cancelled email: %s", mail_exc)

        return sub

    # ── Plan Changes ──────────────────────────────────────────────────────

    def change_plan(
        self, sub_id: int, organization_id: int, new_plan_id: int,
        updated_by: int, **data: Any,
    ) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        if sub.status != BillingSubscriptionStatus.ACTIVE:
            raise BadRequestException("Only active subscriptions can change plans")
        new_plan = self.plan_repo.get_by_id(new_plan_id, organization_id)
        if not new_plan.is_active:
            raise BadRequestException("Target plan is not active")
        self._refuse_duplicate(
            organization_id, sub.customer_id, new_plan, product_id=sub.product_id,
            contract_id=sub.contract_id, ignore_id=sub.id,
        )
        old_plan_id = sub.plan_id
        old_unit_price = sub.unit_price
        sub.plan_id = new_plan_id
        sub.unit_price = data.get("unit_price", new_plan.unit_price or sub.unit_price)
        if new_plan.trial_days and not sub.trial_end_date:
            sub.trial_end_date = date.today() + timedelta(days=new_plan.trial_days)
        safe_commit_and_refresh(self.db, sub)
        self._log_event(organization_id, sub_id, "plan_changed", {"plan_id": old_plan_id}, {"plan_id": new_plan_id}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        self._prorate_plan_change(sub, old_unit_price, organization_id, updated_by)
        return sub

    def _prorate_cancellation(self, sub: Subscription, organization_id: int, actor_id: Optional[int]) -> None:
        """Prorate on Cancel / Auto-refund on Cancel. A failure here never undoes the cancellation."""
        from app.modules.billing.services.subscription_proration import SubscriptionProration

        try:
            outcome = SubscriptionProration(self.db, self.config_service, self.audit).on_cancel(sub, organization_id, actor_id)
            if outcome:
                self._log_event(organization_id, sub.id, "cancellation_proration", None, outcome, created_by=actor_id)
        except Exception:  # noqa: BLE001
            self.db.rollback()
            logger.exception("Cancellation proration failed for subscription %s", sub.id)

    def _prorate_plan_change(self, sub: Subscription, old_unit_price, organization_id: int, actor_id: Optional[int]) -> None:
        from app.modules.billing.services.subscription_proration import SubscriptionProration

        try:
            outcome = SubscriptionProration(self.db, self.config_service, self.audit).on_plan_change(
                sub, old_unit_price, organization_id, actor_id)
            if outcome:
                self._log_event(organization_id, sub.id, "plan_change_proration", None, outcome, created_by=actor_id)
        except Exception:  # noqa: BLE001
            self.db.rollback()
            logger.exception("Plan-change proration failed for subscription %s", sub.id)

    # ── Billing Cycle ────────────────────────────────────────────────────

    def compute_next_billing(self, sub: Subscription) -> Optional[date]:
        plan = sub.plan
        if not plan or plan.billing_period == BillingPeriod.ONE_TIME:
            return None
        return self._compute_next_billing_date(sub.current_term_end or date.today(), plan.billing_period, sub.organization_id)

    def renew_subscription(self, sub_id: int, organization_id: int, updated_by: int) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        if sub.status not in (BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.EXPIRED):
            raise BadRequestException("Subscription cannot be renewed")
        plan = sub.plan
        if sub.status == BillingSubscriptionStatus.EXPIRED:
            self._refuse_duplicate(
                organization_id, sub.customer_id, plan, product_id=sub.product_id,
                contract_id=sub.contract_id, ignore_id=sub.id,
            )
        previous_next_billing = sub.next_billing_at
        sub.current_term_start = sub.current_term_end or date.today()
        sub.current_term_end = self._compute_next_billing_date(sub.current_term_start, plan.billing_period, organization_id)
        # Renewal opens a term without invoicing it, so that term is due when
        # it starts (generate_invoice bills in advance). compute_next_billing()
        # returned the END of the new term plus a period, so the renewed term
        # and the one after it were never billed. An earlier, still-unbilled
        # next_billing_at is kept so no period is skipped.
        if self.compute_next_billing(sub) is None:
            sub.next_billing_at = None
        elif previous_next_billing and previous_next_billing < sub.current_term_start:
            sub.next_billing_at = previous_next_billing
        else:
            sub.next_billing_at = sub.current_term_start
        sub.status = BillingSubscriptionStatus.ACTIVE
        safe_commit_and_refresh(self.db, sub)
        self._log_event(organization_id, sub_id, "renewed", None, {"current_term_start": str(sub.current_term_start), "current_term_end": str(sub.current_term_end)}, created_by=updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        email_sent_to = None
        email_delivered = False
        from app.modules.notifications import in_app

        in_app.notify_and_commit(
            self.db, organization_id, in_app.SUBSCRIPTION_RENEWED,
            f"Subscription {sub.subscription_number or sub.id} renewed",
            f"New term {sub.current_term_start} to {sub.current_term_end}.",
            link=f"/billing/subscriptions/{sub_id}", entity_type="subscription", entity_id=sub_id,
        )
        # Notifications switch "Subscription Renewed" also controls the email.
        renewal_email_on = in_app.notification_enabled(self.db, organization_id, in_app.SUBSCRIPTION_RENEWED)
        try:
            customer = self.customer_service.get_customer(sub.customer_id, organization_id)
            if renewal_email_on and customer and customer.email:
                email_sent_to = customer.email
                email_delivered = send_subscription_renewed_email(
                    email=customer.email,
                    customer_name=customer.display_name or customer.company_name,
                    subscription_number=sub.subscription_number,
                    plan_name=plan.plan_name if plan else "",
                    term_start=str(sub.current_term_start),
                    term_end=str(sub.current_term_end),
                    amount=str(sub.unit_price),
                    currency=sub.currency or "USD",
                    organization_id=organization_id,
                    db=self.db,
                )
        except Exception as e:
            logger.warning("Failed to send subscription renewed email for sub %d: %s", sub_id, e)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Subscription", sub_id,
            new_values={"email_sent_to": email_sent_to, "email_delivered": email_delivered},
        )
        return sub

    def _end_term_if_not_renewing(self, sub: Subscription, organization_id: int) -> Optional[dict]:
        """At a term boundary, a subscription scheduled to cancel at period
        end is cancelled, and -- with auto-renewal off in Subscription
        Settings -- one that has already been billed expires, instead of
        invoicing another term."""
        if sub.cancel_at_period_end:
            sub.status = BillingSubscriptionStatus.CANCELLED
            sub.is_active = False
            sub.cancelled_at = utc_now_naive()
            sub.next_billing_at = None
            self.db.commit()
            self._log_event(organization_id, sub.id, "cancelled", None,
                            {"status": "cancelled", "reason": sub.cancellation_reason, "at_period_end": True})
            return {"skipped": True, "reason": "Cancelled at the end of the term", "subscription_id": sub.id}
        if sub.last_billed_at and self._subscription_settings(organization_id).get("enable_auto_renewal", True) is False:
            sub.status = BillingSubscriptionStatus.EXPIRED
            sub.is_active = False
            sub.next_billing_at = None
            self.db.commit()
            self._log_event(organization_id, sub.id, "expired", None,
                            {"status": "expired", "reason": "auto-renewal is off"})
            return {"skipped": True, "reason": "Term ended and auto-renewal is off", "subscription_id": sub.id}
        return None

    def renewal_info(self, sub: Subscription) -> tuple:
        """(renews?, source) -- the same rules _end_term_if_not_renewing and
        compute_next_billing apply at the end of a term. source is one of
        organization, cancels_at_period_end, one_time_plan, status."""
        if sub.status in (BillingSubscriptionStatus.CANCELLED, BillingSubscriptionStatus.EXPIRED):
            return False, "status"
        if sub.cancel_at_period_end:
            return False, "cancels_at_period_end"
        if sub.plan and sub.plan.billing_period == BillingPeriod.ONE_TIME:
            return False, "one_time_plan"
        on = self._subscription_settings(sub.organization_id).get("enable_auto_renewal", True) is not False
        return on, "organization"

    def _manual_block_reason(self, sub: Subscription, today: Optional[date] = None) -> Optional[str]:
        """Why an admin cannot generate an invoice now; None when they can.

        A subscription that was never billed (for example, still in its
        trial) can be invoiced early, once, for its first billing period.
        After that each period is invoiced when it starts, so repeated clicks
        never bill future periods."""
        today = today or date.today()
        if sub.status != BillingSubscriptionStatus.ACTIVE:
            return f"Only an active subscription can be invoiced. This one is {sub.status.value.replace('_', ' ')}."
        if sub.contract and sub.contract.status in CONTRACT_BLOCKED_STATUSES:
            return f"The linked contract is {sub.contract.status.value}, so this subscription cannot be invoiced."
        if sub.cancel_at_period_end:
            return "This subscription is set to cancel at the end of its term, so no further invoice is created."
        if not sub.last_billed_at:
            return None
        if sub.plan and sub.plan.billing_period == BillingPeriod.ONE_TIME:
            return "This one-time subscription has already been invoiced."
        if self._subscription_settings(sub.organization_id).get("enable_auto_renewal", True) is False:
            return "Auto-renewal is off in Subscription Settings, so this subscription ends after the term already invoiced."
        if sub.next_billing_at and sub.next_billing_at > today:
            return (f"The current billing period is already invoiced. The next invoice can be generated on "
                    f"{sub.next_billing_at.strftime('%d %b %Y').lstrip('0')}.")
        return None

    def _latest_invoice(self, sub: Subscription) -> Optional[Dict[str, Any]]:
        inv = (
            self.db.query(Invoice)
            .filter(Invoice.organization_id == sub.organization_id, Invoice.subscription_id == sub.id,
                    Invoice.deleted_at.is_(None))
            .order_by(Invoice.id.desc())
            .first()
        )
        return {"id": inv.id, "invoice_number": inv.invoice_number} if inv else None

    def manual_invoice_preview(self, sub: Subscription) -> Dict[str, Any]:
        reason = self._manual_block_reason(sub)
        today = date.today()
        return {
            **self.billing_preview(sub, today, max_backdated_periods=None),
            "can_generate": reason is None,
            "reason": reason,
            "early": bool(reason is None and sub.next_billing_at and sub.next_billing_at > today),
            "in_trial": bool(sub.trial_end_date and sub.trial_end_date > today),
            "latest_invoice": self._latest_invoice(sub) if reason else None,
        }

    def _term_fraction(self, sub: Subscription, organization_id: int) -> Optional[tuple]:
        """(short days, full days, note) when the period about to be billed is a short first term (calendar-month
        alignment: start date to the 1st), else None."""
        if sub.last_billed_at is None and plan_for_term_is_aligned(self, sub, organization_id):
            _b = sub.next_billing_at or date.today()
            _p = sub.plan.billing_period if sub.plan else BillingPeriod.MONTHLY
            _short = (self._compute_next_billing_date(_b, _p, organization_id) - _b).days
            _full = (self._anniversary_end(_b, _p) - _b).days
            if 0 < _short < _full:
                return _short, _full, f" (pro rata {_short}/{_full} days to align billing to the 1st)"
        return None

    @staticmethod
    def _scaled(price: Any, fraction: Optional[tuple]) -> Decimal:
        price = Decimal(str(price or 0))
        if not fraction:
            return price
        return (price * Decimal(fraction[0]) / Decimal(fraction[1])).quantize(Decimal("0.0001"))

    def _term_price(self, sub: Subscription, organization_id: int) -> tuple:
        """(unit price, note) for the period about to be billed. With
        calendar-month alignment the first term is a short one (start date to
        the 1st) and is billed for the days it covers, not a full period."""
        fraction = self._term_fraction(sub, organization_id)
        return self._scaled(sub.unit_price, fraction), (fraction[2] if fraction else "")

    # ── UK Part C, C4: a contract's own lines ──────────────────────────────

    def _contract_billing(self, sub: Subscription, organization_id: int) -> Optional[tuple]:
        """(contract, items) when the tenant's billing.contract_subscription_lines flag is on and the subscription
        came from a contract; None otherwise (today's single line at the subscription price). Both reads are scoped
        by organization_id."""
        if not sub.contract_id or not contract_lines_enabled(organization_id):
            return None
        from app.modules.billing.models import Contract, ContractItem

        contract = (self.db.query(Contract)
                    .filter(Contract.id == sub.contract_id, Contract.organization_id == organization_id).first())
        if contract is None:
            return None
        items = (self.db.query(ContractItem)
                 .filter(ContractItem.contract_id == contract.id, ContractItem.organization_id == organization_id)
                 .order_by(ContractItem.line_number).all())
        return contract, items

    def _contract_invoice_items(self, organization_id: int, invoice_id: Optional[int], items, fraction,
                                currency: str) -> List[InvoiceItem]:
        """One invoice line per contract item: its product, description, quantity, price (scaled for a short first
        term like the subscription price), line discount, VAT rate, VAT-inclusive setting and price type. Amounts
        are filled in by the shared invoice calculation."""
        out = []
        for n, ci in enumerate(items, start=1):
            description = (ci.description or "") + (fraction[2] if fraction else "")
            out.append(InvoiceItem(
                organization_id=organization_id,
                invoice_id=invoice_id,
                line_number=n,
                product_id=ci.product_id,
                description=description[:1000],
                quantity=Decimal(str(ci.quantity)),
                unit_price=self._scaled(ci.unit_price, fraction),
                discount_percentage=Decimal(str(ci.discount_percentage or 0)),
                tax_percentage=Decimal(str(ci.tax_percentage or 0)),
                is_tax_inclusive=bool(ci.is_tax_inclusive),
                resolved_price_type=ci.resolved_price_type,
                pricing_plan_id=ci.pricing_plan_id,
                price_source=ci.price_source,
                base_price=ci.base_price,
                resolved_price=ci.resolved_price,
                invoice_currency=currency,
                total=Decimal("0"),
            ))
        return out

    def _invoice_wording(self, organization_id: int, product_id: Optional[int]) -> str:
        """The product's Invoice description, or "" (no product, another organization's, or none written)."""
        if not product_id:
            return ""
        return (self.db.query(Product.invoice_description)
                .filter(Product.id == product_id, Product.organization_id == organization_id).scalar() or "").strip()

    def _direct_contract_invoice(self, contract, organization_id: int) -> Optional[Invoice]:
        """A non-cancelled invoice generated directly from the contract (not by a subscription)."""
        return (self.db.query(Invoice)
                .filter(Invoice.organization_id == organization_id, Invoice.contract_id == contract.id,
                        Invoice.subscription_id.is_(None), Invoice.status != InvoiceStatus.CANCELLED)
                .order_by(Invoice.id).first())

    def _skip_period_invoiced_by_contract(self, sub: Subscription, contract, direct: Invoice, billing_date: date,
                                          organization_id: int, created_by: Optional[int]) -> dict:
        """C4: the contract was already invoiced directly for this first period. Nothing is billed; the period counts
        as billed (the term advances exactly as after an invoice), and an event says why."""
        plan = sub.plan
        sub.current_term_start = billing_date
        sub.current_term_end = self._compute_next_billing_date(
            billing_date, plan.billing_period if plan else BillingPeriod.MONTHLY, organization_id)
        sub.next_billing_at = sub.current_term_end if self.compute_next_billing(sub) is not None else None
        sub.last_billed_at = utc_now_naive()
        reason = (f"Not billed: contract {contract.contract_number} was already invoiced directly "
                  f"(invoice {direct.invoice_number}) for the period starting {billing_date}.")
        self.db.add(SubscriptionEvent(
            organization_id=organization_id, subscription_id=sub.id, event_type="invoice_skipped", old_value=None,
            new_value={"reason": "contract_already_invoiced", "contract_invoice_number": direct.invoice_number,
                       "period_start": str(billing_date)},
            created_by=created_by,
        ))
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {"skipped": True, "reason": reason, "subscription_id": sub.id,
                "contract_invoice_number": direct.invoice_number, "next_billing_at": sub.next_billing_at}

    def _contract_preview_totals(self, sub: Subscription, contract, items) -> Dict[str, Decimal]:
        """The figures the contract-lines invoice will have, from the same calculation, without writing anything."""
        from app.modules.billing.services.invoice_service import InvoiceService

        currency = (sub.currency or contract.currency or "").upper()
        draft = Invoice(organization_id=sub.organization_id, currency=currency, status=InvoiceStatus.DRAFT,
                        discount_percentage=Decimal(str(contract.discount_percentage or 0)), paid_amount=Decimal("0"),
                        shipping_amount=Decimal("0"), round_off=Decimal("0"))
        draft.items = self._contract_invoice_items(sub.organization_id, None, items,
                                                   self._term_fraction(sub, sub.organization_id), currency)
        InvoiceService(self.db).apply_document_calculation(draft)
        return {"subtotal": draft.total_amount - draft.tax_amount, "tax": draft.tax_amount,
                "total": draft.total_amount}

    def backdated_periods(self, sub: Subscription, today: Optional[date] = None) -> int:
        """How many billing periods, starting at next_billing_at, have already
        ENDED (end <= today) -- i.e. how far back an automatic run would bill.
        0 = the period being billed is current (or in the future)."""
        today = today or date.today()
        start = sub.next_billing_at
        plan = sub.plan
        period = plan.billing_period if plan else BillingPeriod.MONTHLY
        if not start or period == BillingPeriod.ONE_TIME:
            return 0
        count = 0
        end = self._compute_next_billing_date(start, period, sub.organization_id)
        while end <= today and count < 1200:
            count += 1
            end = self._compute_next_billing_date(end, period, sub.organization_id)
        return count

    def billing_preview(self, sub: Subscription, today: Optional[date] = None,
                        max_backdated_periods: Optional[int] = 1) -> Dict[str, Any]:
        """What the billing job would do with a due subscription, without
        writing anything: action invoice / cancel / expire / needs_approval,
        the period it would bill and the estimated amount (subscription
        currency, from the same CalculationService line math)."""
        today = today or date.today()
        plan = sub.plan
        period = plan.billing_period if plan else BillingPeriod.MONTHLY
        start = sub.next_billing_at or today
        end = self._compute_next_billing_date(start, period, sub.organization_id)
        behind = self.backdated_periods(sub, today)
        if sub.cancel_at_period_end:
            action = "cancel_at_period_end"
        elif sub.last_billed_at and self._subscription_settings(sub.organization_id).get("enable_auto_renewal", True) is False:
            action = "expire"
        elif max_backdated_periods is not None and behind > max_backdated_periods:
            action = "needs_approval"
        else:
            action = "invoice"
        calc = CalculationService.calculate_line_item(
            quantity=Decimal(str(sub.quantity or 1)), unit_price=self._term_price(sub, sub.organization_id)[0],
            discount_percentage=Decimal(str(sub.discount_percentage or 0)),
            tax_percentage=Decimal(str(sub.tax_percentage or 0)),
            is_tax_inclusive=getattr(sub, "is_tax_inclusive", False) or False,
        )
        contract_billing = self._contract_billing(sub, sub.organization_id)
        if contract_billing is not None and contract_billing[1]:
            # C4: the invoice will bill the contract's lines; the preview shows the same figures.
            return {"action": action, "billing_date": start, "period_start": start, "period_end": end,
                    "backdated_periods": behind, "currency": sub.currency,
                    **self._contract_preview_totals(sub, *contract_billing)}
        return {
            "action": action,
            "billing_date": start,
            "period_start": start,
            "period_end": end,
            "backdated_periods": behind,
            "currency": sub.currency,
            "subtotal": round_money(calc["original_taxable_amount"], sub.currency),
            "tax": round_money(calc["original_tax_amount"], sub.currency),
            "total": round_money(calc["original_line_total"], sub.currency),
        }

    def generate_invoice(self, sub_id: int, organization_id: int, created_by: int,
                         max_backdated_periods: Optional[int] = None, manual: bool = False) -> dict:
        """
        Generate an invoice for a subscription that is due for billing.

        Uses existing InvoiceService to create the invoice — NO duplicate calculation engine.
        Resolves currency, exchange rate, and tax from the subscription's context.
        Returns dict with invoice_id and amounts.

        Concurrency contract: the subscription row is locked (SELECT FOR UPDATE)
        and the invoice, line item, subscription-term advance and event log are
        committed in ONE transaction. Two concurrent runs for the same
        subscription serialize on the lock; the second sees the already-issued
        invoice (deterministic number) and returns skipped instead of double
        charging or double-advancing the term.
        """
        sub = (
            self.db.query(Subscription)
            .filter(Subscription.id == sub_id, Subscription.organization_id == organization_id)
            .with_for_update()
            .first()
        )
        if not sub:
            raise NotFoundException("Subscription", sub_id)

        if sub.status != BillingSubscriptionStatus.ACTIVE:
            raise BadRequestException(f"Cannot generate invoice for {sub.status.value} subscription")

        # Eligibility guard (defense-in-depth): the scheduler and
        # SubscriptionRepository.list_due_for_billing already exclude
        # contract-blocked subscriptions from selection, but this method is
        # also reachable directly (manual single-subscription generation) —
        # it must independently refuse a subscription whose linked contract
        # has been cancelled/terminated, without mutating the subscription's
        # own status or next_billing_at.
        if sub.contract_id:
            from app.modules.billing.repositories.sales import ContractRepository
            contract = ContractRepository(self.db).get_by_id(sub.contract_id, organization_id)
            if contract.status in CONTRACT_BLOCKED_STATUSES:
                raise BadRequestException(
                    f"Cannot generate invoice: linked contract is {contract.status.value}"
                )

        # An admin pressing Generate Invoice: refuse with a reason and change
        # nothing. Checked under the lock so a double click cannot bill twice.
        if manual:
            reason = self._manual_block_reason(sub)
            if reason:
                return {"skipped": True, "reason": reason, "next_billing_at": sub.next_billing_at,
                        "latest_invoice": self._latest_invoice(sub)}

        ended = self._end_term_if_not_renewing(sub, organization_id)
        if ended is not None:
            return ended

        # The scheduler passes max_backdated_periods=1: it bills at most ONE
        # period that has already ended. A subscription further behind is
        # left for an admin to approve (manual generation passes None).
        if max_backdated_periods is not None:
            behind = self.backdated_periods(sub)
            if behind > max_backdated_periods:
                return {
                    "skipped": True, "needs_approval": True, "subscription_id": sub.id,
                    "backdated_periods": behind,
                    "reason": f"{behind} billing periods behind (next billing {sub.next_billing_at}); "
                              f"billing more than {max_backdated_periods} past period needs approval -- "
                              "generate it manually from the subscription.",
                }

        # Resolve currency from subscription (persisted) → customer → org config
        currency = sub.currency
        if not currency:
            customer = self.customer_service.get_customer(sub.customer_id, organization_id)
            currency = customer.currency if customer and hasattr(customer, 'currency') and customer.currency else None
        if not currency:
            currency = self.config_service.get_default_currency(organization_id)

        # Resolve exchange rate for reference/recording only.
        # Invoice amounts are always in the subscription's own currency.
        # The exchange rate is stored on the invoice for reporting conversion
        # but does NOT alter the invoice line-item amounts.
        config = self.config_service.get_configuration(organization_id)
        base_currency = (
            config.base_currency.value
            if hasattr(config.base_currency, "value")
            else str(config.base_currency or "USD")
        )
        currency = (currency or "").upper().strip()
        base_currency = (base_currency or "").upper().strip()

        if not currency:
            currency = base_currency

        # Always use rate=1 for the invoice (same currency as subscription).
        # Cross-currency conversion is handled at reporting level, not invoice level.
        # Record the reference rate for audit/tracking even if not used for amounts.
        invoice_exchange_rate = Decimal("1")
        reference_rate = None
        if currency != base_currency:
            try:
                ref_rate, _, _ = self.exchange_rate_service.get_rate(
                    organization_id, currency, base_currency,
                )
                if ref_rate is not None and ref_rate > 0:
                    reference_rate = ref_rate
            except BadRequestException:
                raise
            except Exception as e:
                logger.warning(
                    "Could not get exchange rate for %s->%s: %s",
                    currency, base_currency, e,
                )

        # Calculate line item amounts using CalculationService
        qty = Decimal(str(sub.quantity or 1))
        price, partial_note = self._term_price(sub, organization_id)
        disc_pct = Decimal(str(sub.discount_percentage or 0))
        tax_pct = Decimal(str(sub.tax_percentage or 0))
        is_tax_inclusive = getattr(sub, 'is_tax_inclusive', False) or False

        calc = CalculationService.calculate_line_item(
            quantity=qty,
            unit_price=price,
            discount_percentage=disc_pct,
            tax_percentage=tax_pct,
            exchange_rate=invoice_exchange_rate,
            is_tax_inclusive=is_tax_inclusive
        )

        # Build invoice data — deterministic number based on scheduled billing date
        # ensures same billing period always produces the same invoice number.
        # Combined with the unique (organization_id, invoice_number) constraint
        # this is the idempotency guarantee for the whole billing cycle.
        billing_date = sub.next_billing_at or date.today()
        invoice_number = f"SUB-{sub.subscription_number}-{billing_date.strftime('%Y%m%d')}"

        # Idempotency re-check under the row lock: if a previous run already
        # issued this period's invoice, do nothing (do NOT advance the term
        # again or double-charge).
        existing_invoice = (
            self.db.query(Invoice)
            .filter(
                Invoice.organization_id == organization_id,
                Invoice.subscription_id == sub.id,
                Invoice.invoice_number == invoice_number,
            )
            .first()
        )
        if existing_invoice is not None:
            logger.info(
                "Invoice already exists for subscription %s, period %s",
                sub.subscription_number, invoice_number,
            )
            return {"skipped": True, "reason": "Invoice already exists for this billing period"}

        # UK Part C, C4 (billing.contract_subscription_lines, default off): a subscription created from a contract
        # bills the contract's own lines and discount, and never bills a first period the contract was already
        # invoiced for directly. Off, or a contract without lines: exactly as before.
        contract_billing = self._contract_billing(sub, organization_id)
        warning = None
        if contract_billing is not None:
            contract, contract_items = contract_billing
            if sub.last_billed_at is None:
                direct = self._direct_contract_invoice(contract, organization_id)
                if direct is not None:
                    return self._skip_period_invoiced_by_contract(sub, contract, direct, billing_date,
                                                                  organization_id, created_by)
            if not contract_items:
                warning = contract_without_items_warning(self.db, organization_id)
                if warning:
                    logger.warning("C4: subscription %s bills contract %s, which has no line items (UK VAT seller)",
                                   sub.subscription_number, contract.contract_number)
                contract_billing = None
            elif (contract.currency or currency).upper().strip() != currency:
                raise BadRequestException(
                    f"Contract {contract.contract_number} is in {contract.currency} but subscription "
                    f"{sub.subscription_number} bills in {currency}; their lines cannot be billed in another currency."
                )

        # Issuing seller entity set at creation (ZB-TAX-ARCH-001 Phase 3a), so
        # a governed tax quote can be computed for this draft before issue.
        from app.modules.tax.legal_entity_service import LegalEntityService

        invoice = Invoice(
            organization_id=organization_id,
            seller_entity_id=LegalEntityService(self.db).renewal_entity(organization_id, sub).id,
            customer_id=sub.customer_id,
            subscription_id=sub.id,
            contract_id=getattr(sub, 'contract_id', None),
            invoice_number=invoice_number,
            status=InvoiceStatus.DRAFT,
            issue_date=billing_date,
            due_date=billing_date,
            currency=currency,
            exchange_rate=Decimal("1"),
            notes=f"Auto-generated from subscription {sub.subscription_number}",
            subtotal=round_money(calc["converted_subtotal"], currency),
            discount_amount=round_money(calc["converted_discount"], currency),
            tax_amount=round_money(calc["converted_tax_amount"], currency),
            total_amount=round_money(calc["converted_line_total"], currency),
            paid_amount=Decimal("0"),
            balance_due=round_money(calc["converted_line_total"], currency),
            is_recurring=True,
            created_by=created_by,
        )
        self.db.add(invoice)
        self.db.flush()

        plan = sub.plan
        from app.modules.billing.services.vat_invoice import service_period

        # Item 397: the time this invoice bills, kept with its lines (the term that is opened below).
        billed = service_period(billing_date, self._compute_next_billing_date(
            billing_date, plan.billing_period if plan else BillingPeriod.MONTHLY, organization_id))
        period_kept = {"service_period": billed} if billed else None
        if contract_billing is not None:
            # C4: one line per contract item and the contract discount, calculated by the same code as every other
            # invoice (recalculate_invoice's body, without its commit: this stays one transaction).
            from app.modules.billing.services.invoice_service import InvoiceService

            contract, contract_items = contract_billing
            invoice.discount_percentage = Decimal(str(contract.discount_percentage or 0))
            for line in self._contract_invoice_items(organization_id, invoice.id, contract_items,
                                                     self._term_fraction(sub, organization_id), currency):
                line.pricing_details = period_kept
                self.db.add(line)
            self.db.flush()
            self.db.expire(invoice, ["items"])
            InvoiceService(self.db).apply_document_calculation(invoice)
            billed_amount = invoice.total_amount
        else:
            billed_amount = calc["converted_line_total"]
            # Add invoice line item from subscription/plan data
            plan_name = plan.plan_name if plan else f"Plan #{sub.plan_id}"
            # Item 395: the product's Invoice description when it has one. Its Description is internal and never printed here.
            wording = self._invoice_wording(organization_id, sub.product_id)
            item_description = (f"{wording[:900]} (subscription {sub.subscription_number})" if wording
                                else f"Subscription {sub.subscription_number} — {plan_name}")
            if sub.quantity and sub.quantity > 1:
                item_description += f" (x{sub.quantity})"
            item_description += partial_note

            invoice_item = InvoiceItem(
                organization_id=organization_id,
                invoice_id=invoice.id,
                line_number=1,
                description=item_description,
                quantity=qty,
                unit_price=price,
                discount_percentage=disc_pct,
                tax_percentage=tax_pct,
                total=round_money(calc["converted_line_total"], currency),
                discount_amount=round_money(calc["converted_discount"], currency),
                tax_amount=round_money(calc["converted_tax_amount"], currency),
                is_tax_inclusive=is_tax_inclusive,
                invoice_currency=currency,
                converted_amount=round_money(calc["converted_line_total"], currency),
                product_id=getattr(sub, 'product_id', None),
                pricing_plan_id=getattr(sub, 'pricing_plan_id', None),
                price_source=getattr(sub, 'price_source', None),
                base_price=getattr(sub, 'base_price', None),
                resolved_price=getattr(sub, 'resolved_price', None),
                pricing_details=period_kept,
            )
            self.db.add(invoice_item)

        # Advance the subscription term in the SAME transaction.
        sub.current_term_start = billing_date
        sub.current_term_end = self._compute_next_billing_date(billing_date, plan.billing_period if plan else BillingPeriod.MONTHLY, organization_id)
        # This invoice billed the term just opened, in advance, so the next
        # one is due when that term ends. compute_next_billing() adds a period
        # to current_term_end, which put the next bill two periods out -- a
        # monthly subscription was invoiced every other month. It still
        # decides whether there is a next bill at all (one-time / no plan).
        sub.next_billing_at = sub.current_term_end if self.compute_next_billing(sub) is not None else None
        sub.last_billed_at = utc_now_naive()

        # Status history + subscription event, flushed with the same commit.
        self.db.add(InvoiceStatusHistory(
            organization_id=organization_id,
            invoice_id=invoice.id,
            from_status=None,
            to_status=InvoiceStatus.DRAFT,
            changed_by=created_by,
            reason=f"Auto-generated from subscription {sub.subscription_number}",
        ))
        self.db.add(SubscriptionEvent(
            organization_id=organization_id,
            subscription_id=sub.id,
            event_type="invoice_generated",
            old_value=None,
            new_value={
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "amount": str(billed_amount),
            },
            created_by=created_by,
        ))

        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(invoice)

        try:
            self.audit.log(
                organization_id, created_by, BillingAuditAction.CREATE, "Invoice", invoice.id,
                new_values={"invoice_number": invoice.invoice_number, "source": "subscription"},
            )
        except Exception as e:
            logger.warning("Could not write audit log for subscription invoice %s: %s", invoice.id, e)

        # UK Part D, D2: governed drafts with a tax date get their tax worked out (best effort). Subscription
        # drafts have no tax date yet, so in practice this waits until a person sets one.
        from app.modules.tax.auto_quote import auto_quote_new_draft

        auto_quote_new_draft(self.db, organization_id, invoice.id, created_by)
        result = {
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "amount": money_json(billed_amount, currency),
            "currency": currency,
        }
        if warning:
            result["warning"] = warning
        return result

    def process_due_subscriptions(self, organization_id: int, billing_date: str, created_by: int) -> dict:
        """
        Process all subscriptions due for billing on a given date.
        Returns summary of processed subscriptions.
        """
        due_subs = self.list_due_for_billing(organization_id, billing_date)
        results = {"processed": 0, "skipped": 0, "failed": 0, "invoices": []}
        
        for sub in due_subs:
            try:
                result = self.generate_invoice(sub.id, organization_id, created_by)
                if result.get("skipped"):
                    results["skipped"] += 1
                else:
                    results["processed"] += 1
                    results["invoices"].append(result)
            except Exception as e:
                logger.error("Failed to generate invoice for subscription %d: %s", sub.id, e)
                results["failed"] += 1
        
        return results

    def mark_past_due(self, sub_id: int, organization_id: int, updated_by: int) -> Subscription:
        sub = self.repo.get_by_id(sub_id, organization_id)
        if sub.status != BillingSubscriptionStatus.ACTIVE:
            raise BadRequestException("Only active subscriptions can become past due")
        sub.status = BillingSubscriptionStatus.PAST_DUE
        safe_commit_and_refresh(self.db, sub)
        self._log_event(organization_id, sub_id, "past_due", {"status": "active"}, {"status": "past_due"})
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Subscription", sub_id)
        email_sent_to = None
        email_delivered = False
        try:
            customer = self.customer_service.get_customer(sub.customer_id, organization_id)
            if customer and customer.email:
                plan = sub.plan
                days = (date.today() - sub.current_term_end).days if sub.current_term_end else 0
                email_sent_to = customer.email
                email_delivered = send_past_due_notice_email(
                    email=customer.email,
                    customer_name=customer.display_name or customer.company_name,
                    subscription_number=sub.subscription_number,
                    plan_name=plan.plan_name if plan else "",
                    days_overdue=str(max(days, 0)),
                    overdue_amount=str(sub.unit_price),
                    currency=sub.currency or "USD",
                    organization_id=organization_id,
                    db=self.db,
                )
        except Exception as e:
            logger.warning("Failed to send past due email for sub %d: %s", sub_id, e)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Subscription", sub_id,
            new_values={"email_sent_to": email_sent_to, "email_delivered": email_delivered},
        )
        return sub

    # ── Events ─────────────────────────────────────────────────────────────

    def _log_event(
        self, organization_id: int, subscription_id: int, event_type: str,
        old_value: Optional[dict] = None, new_value: Optional[dict] = None,
        reason: Optional[str] = None, created_by: Optional[int] = None,
    ) -> SubscriptionEvent:
        return self.event_repo.log_event(
            organization_id,
            subscription_id, event_type, old_value, new_value, reason, created_by,
        )

    def list_events(self, subscription_id: int, organization_id: int, limit: int = 50) -> List[SubscriptionEvent]:
        self.repo.get_by_id(subscription_id, organization_id)
        return self.event_repo.list_by_subscription(organization_id, subscription_id, limit)

    # ── Plans ──────────────────────────────────────────────────────────────

    def create_plan(self, organization_id: int, created_by: int, **data: Any) -> SubscriptionPlan:
        data = filter_allowed(data, PLAN_ALLOWED_FIELDS)
        # Subscription Settings -> Default Billing Period, Pricing Settings -> Default Trial Days.
        from app.modules.billing.services import org_settings
        config = self.config_service.get_configuration(organization_id)
        if not data.get("billing_period"):
            data["billing_period"] = org_settings.default_billing_period(config) or BillingPeriod.MONTHLY
        if data.get("trial_days") is None:
            data["trial_days"] = org_settings.default_trial_days(config)
        self._validate_plan_financials(data)
        if self.plan_repo.exists(organization_id, plan_code=data.get("plan_code")):
            raise AlreadyExistsException("SubscriptionPlan", "plan_code")
        plan = self.plan_repo.create(organization_id, **data)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "SubscriptionPlan", plan.id)
        return plan

    def update_plan(self, plan_id: int, organization_id: int, updated_by: int, **data: Any) -> SubscriptionPlan:
        data = filter_allowed(data, PLAN_ALLOWED_FIELDS)
        self._validate_plan_financials(data)
        self.plan_repo.get_by_id(plan_id, organization_id)
        if data.get("plan_code"):
            existing = self.plan_repo.get_by_code(organization_id, data["plan_code"])
            if existing and existing.id != plan_id:
                raise AlreadyExistsException("SubscriptionPlan", "plan_code")
        updated = self.plan_repo.update(plan_id, organization_id, **data)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "SubscriptionPlan", plan_id)
        return updated

    @staticmethod
    def _validate_plan_financials(data: Dict[str, Any]) -> None:
        """Backend-authoritative financial validation for plans.

        Rejects negative monetary values and invalid trial/billing cycles so
        the UI (which mirrors these rules) is never the only line of defence.
        Financial values are handled as Decimal by the model -- never float.
        """
        for field in ("unit_price", "setup_fee"):
            if data.get(field) is None:
                continue
            value = Decimal(str(data[field]))
            if value < 0:
                raise BadRequestException(f"{field} cannot be negative")
        for field in ("trial_days", "billing_cycles", "sort_order"):
            if data.get(field) is None:
                continue
            value = int(data[field])
            if value < 0:
                raise BadRequestException(f"{field} cannot be negative")

    def get_plan(self, plan_id: int, organization_id: int) -> SubscriptionPlan:
        return self.plan_repo.get_by_id(plan_id, organization_id)

    def get_plan_by_code(self, organization_id: int, code: str) -> Optional[SubscriptionPlan]:
        return self.plan_repo.get_by_code(organization_id, code)

    def list_plans(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, category: Optional[str] = None,
        sort_by: str = "sort_order", sort_order: str = "asc",
        active_only: bool = False,
    ) -> Dict[str, Any]:
        return self.plan_repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, category=category, active_only=active_only,
        )

    def list_public_plans(self, organization_id: int) -> List[SubscriptionPlan]:
        return self.plan_repo.list_public(organization_id)

    def activate_plan(self, plan_id: int, organization_id: int, updated_by: int) -> SubscriptionPlan:
        """Safely re-activate a plan.

        Only the owning organization's row is ever touched (org context is
        server-derived and never trusted from the client). Historical
        subscriptions are unaffected -- this only flips the catalog flag
        that controls whether the plan is selectable in Create Subscription.
        """
        plan = self.plan_repo.get_by_id(plan_id, organization_id)
        if plan.is_active:
            return plan
        plan.is_active = True
        self.plan_repo.db.commit()
        self.plan_repo.db.refresh(plan)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CREATE, "SubscriptionPlanActivate", plan.id)
        return plan

    def deactivate_plan(self, plan_id: int, organization_id: int, updated_by: int) -> SubscriptionPlan:
        """Safely deactivate a plan.

        Deactivation is non-destructive: the plan row is retained so
        historical subscriptions that reference it continue to resolve, but
        `is_active=False` keeps it out of the selectable catalog in Create
        Subscription. Existing subscriptions are never silently repriced.
        """
        plan = self.plan_repo.get_by_id(plan_id, organization_id)
        if not plan.is_active:
            return plan
        plan.is_active = False
        self.plan_repo.db.commit()
        self.plan_repo.db.refresh(plan)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "SubscriptionPlanDeactivate", plan.id)
        return plan

    # ── Reporting Aggregation ──────────────────────────────────────────────

    def get_subscription_analytics(
        self, organization_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
        months: int = 12,
    ) -> Dict[str, Any]:
        """Dashboard / Reports figures from every subscription (they were
        computed in the browser from the latest 100-200 rows).

        - status_counts / plan_distribution: subscriptions created in
          [date_from, date_to] (all when no range), every status.
        - churn_rate: cancelled + expired as a % of those subscriptions.
        - monthly_churn_rate: subscriptions cancelled in the last 30 days as a
          % of those active at the start of that window.
        - renewals_due_30d: active / paused with the term ending in 30 days.
        - mrr_trend: MRR at each month end for the last `months` months --
          subscriptions that had started and not yet ended, period-normalised
          and in base currency (current prices; one-time plans excluded).
          The old chart summed list prices by start month.
        - arpu / estimated_ltv: MRR per active subscription, and ARPU divided
          by the monthly churn rate (None while nothing has churned).
        """
        from datetime import timedelta as _td

        from app.modules.billing.services.metrics import _month_iter, build_currency_rates

        subs = (
            self.db.query(Subscription)
            .options(selectinload(Subscription.plan))
            .filter(Subscription.organization_id == organization_id)
            .all()
        )
        base = self.config_service.get_default_currency(organization_id)
        rates = build_currency_rates(self.db, organization_id, base)

        def created_on(sub):
            return sub.created_at.date() if sub.created_at else sub.start_date

        in_range = [
            s for s in subs
            if (not date_from or (created_on(s) and created_on(s) >= date_from))
            and (not date_to or (created_on(s) and created_on(s) <= date_to))
        ]
        counts = {status.value: 0 for status in BillingSubscriptionStatus}
        plans: Dict[str, int] = {}
        for s in in_range:
            key = getattr(s.status, "value", s.status)
            counts[key] = counts.get(key, 0) + 1
            name = s.plan.plan_name if s.plan else "Unassigned"
            plans[name] = plans.get(name, 0) + 1
        total = len(in_range)
        churned = counts.get("cancelled", 0) + counts.get("expired", 0)

        today = date.today()
        renewals = sum(
            1 for s in subs
            if s.status in (BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.PAUSED)
            and s.current_term_end and today < s.current_term_end <= today + _td(days=30)
        )

        def ended_on(sub):
            if sub.status == BillingSubscriptionStatus.CANCELLED:
                return sub.cancelled_at.date() if sub.cancelled_at else sub.current_term_end
            if sub.status == BillingSubscriptionStatus.EXPIRED:
                return sub.current_term_end
            return None

        def monthly_value(sub) -> Decimal:
            plan = sub.plan
            period = plan.billing_period if plan else BillingPeriod.MONTHLY
            if period == BillingPeriod.ONE_TIME:
                return Decimal("0")
            months_in = {BillingPeriod.QUARTERLY: 3, BillingPeriod.SEMI_ANNUAL: 6, BillingPeriod.ANNUAL: 12}.get(period, 1)
            amount = Decimal(str(sub.unit_price or 0)) * Decimal(str(sub.quantity or 1)) / Decimal(months_in)
            rate = Decimal(str(rates.get((sub.currency or base).upper(), 1.0)))
            return amount * rate

        def live_on(sub, day):
            ended = ended_on(sub)
            return sub.start_date is not None and sub.start_date <= day and (ended is None or ended > day)

        window_start = today.replace(day=1)
        for _ in range(max(months, 1) - 1):
            window_start = (window_start - _td(days=1)).replace(day=1)
        trend = []
        for month in _month_iter(window_start, today):
            nxt = (month.replace(day=28) + _td(days=4)).replace(day=1)
            point_day = min(nxt - _td(days=1), today)
            mrr = sum((monthly_value(s) for s in subs if live_on(s, point_day)), Decimal("0"))
            trend.append({"month": f"{month.year}-{month.month:02d}", "mrr": money_json(mrr, base)})

        start_30 = today - _td(days=30)
        active_at_start = sum(1 for s in subs if live_on(s, start_30))
        cancelled_30 = sum(
            1 for s in subs
            if s.status == BillingSubscriptionStatus.CANCELLED and s.cancelled_at
            and start_30 < s.cancelled_at.date() <= today
        )
        monthly_churn = (cancelled_30 / active_at_start * 100) if active_at_start else 0.0
        active_now = [s for s in subs if s.status == BillingSubscriptionStatus.ACTIVE]
        mrr_now = sum((monthly_value(s) for s in active_now), Decimal("0"))
        arpu = round_money(mrr_now / len(active_now), base) if active_now else Decimal("0")
        return {
            "reporting_currency": base,
            "status_counts": {**counts, "total": total},
            "plan_distribution": sorted(
                ({"plan_name": k, "count": v} for k, v in plans.items()), key=lambda r: -r["count"],
            ),
            "churn_rate": round(churned / total * 100, 2) if total else 0.0,
            "monthly_churn_rate": round(monthly_churn, 2),
            "renewals_due_30d": renewals,
            "mrr_trend": trend,
            "arpu": money_json(arpu, base),
            "estimated_ltv": money_json(arpu / (Decimal(str(monthly_churn)) / Decimal("100")), base) if monthly_churn > 0 else None,
        }

    def get_subscription_reporting(self, organization_id: int) -> Dict[str, Any]:
        """
        Compute MRR, ARR and currency breakdown for the organisation's
        active subscriptions.

        Currency-normalisation policy:
          * Each subscription amount is normalised to its billing-period
            (monthly ÷ 1, quarterly ÷ 3, annual ÷ 12, etc.)
          * The normalised monthly amount is converted to the org reporting
            currency using a current exchange rate from ExchangeRateService.
          * Subscriptions whose currency cannot be converted are excluded
            from the aggregate but reported separately.
          * Decimal-safe math throughout — no floating-point for totals.
        """
        active_subs = self.repo.list_active_with_plan(organization_id)
        config = self.config_service.get_configuration(organization_id)
        base_currency = (
            config.base_currency.value
            if hasattr(config.base_currency, "value")
            else str(config.base_currency or "USD")
        )

        BILLING_MONTHS = {
            BillingPeriod.MONTHLY: Decimal("1"),
            BillingPeriod.QUARTERLY: Decimal("3"),
            BillingPeriod.SEMI_ANNUAL: Decimal("6"),
            BillingPeriod.ANNUAL: Decimal("12"),
            BillingPeriod.ONE_TIME: Decimal("1"),
        }

        total_mrr = Decimal("0")
        total_arr = Decimal("0")
        currency_breakdown: Dict[str, Decimal] = {}
        convertible_count = 0
        excluded_count = 0

        # Pre-fetch exchange rates for all unique currency pairs once,
        # instead of calling get_rate() per subscription (avoids repeated live API calls)
        unique_pairs = set()
        for sub in active_subs:
            sub_currency = (sub.currency or "").upper().strip() or base_currency
            if sub_currency != base_currency:
                unique_pairs.add((sub_currency, base_currency))
        # Cached rates only, the same source as every other KPI
        # (services/metrics.py build_currency_rates) -- never a live
        # exchange-rate API call on a request path.
        from app.modules.billing.services.metrics import build_currency_rates
        cached_rates = build_currency_rates(self.db, organization_id, base_currency)
        rate_cache: Dict[tuple, Decimal] = {}
        for from_c, to_c in unique_pairs:
            if from_c in cached_rates:
                rate_cache[(from_c, to_c)] = Decimal(str(cached_rates[from_c]))
            else:
                logger.warning("No cached rate %s->%s for reporting", from_c, to_c)

        for sub in active_subs:
            price = Decimal(str(sub.unit_price or 0))
            qty = Decimal(str(sub.quantity or 1))
            raw_monthly = round_money(price * qty, base_currency)

            # Normalise to monthly
            plan = sub.plan
            period = plan.billing_period if plan else BillingPeriod.MONTHLY
            if period == BillingPeriod.ONE_TIME:
                # A one-off charge is not recurring revenue.
                continue
            divisor = BILLING_MONTHS.get(period, Decimal("1"))
            monthly_mrr = round_money(raw_monthly / divisor, base_currency)

            # Per-subscription currency (persisted on the subscription)
            sub_currency = (sub.currency or "").upper().strip()
            if not sub_currency:
                sub_currency = base_currency

            if sub_currency == base_currency:
                total_mrr += monthly_mrr
                currency_breakdown[sub_currency] = currency_breakdown.get(sub_currency, Decimal("0")) + monthly_mrr
                convertible_count += 1
                continue

            # Use pre-fetched rate if available
            rate = rate_cache.get((sub_currency, base_currency))
            if rate is not None:
                converted = convert_amount(monthly_mrr, rate, base_currency)
                total_mrr += converted
                currency_breakdown[sub_currency] = currency_breakdown.get(sub_currency, Decimal("0")) + monthly_mrr
                convertible_count += 1
            else:
                logger.warning(
                    "Cannot convert subscription %s currency %s to %s — excluded from aggregate",
                    sub.subscription_number, sub_currency, base_currency,
                )
                excluded_count += 1

        total_arr = round_money(total_mrr * Decimal("12"), base_currency)

        # Build breakdown list (original-currency values)
        breakdown_list = [
            {"currency": curr, "amount": str(amt)}
            for curr, amt in sorted(currency_breakdown.items())
        ]

        return {
            "reporting_currency": base_currency,
            "mrr": str(total_mrr),
            "arr": str(total_arr),
            "active_subscriptions": convertible_count + excluded_count,
            "convertible_subscriptions": convertible_count,
            "excluded_subscriptions": excluded_count,
            "currency_breakdown": breakdown_list,
        }
