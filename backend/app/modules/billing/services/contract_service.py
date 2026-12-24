from app.core.time_utils import utc_now_naive
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    NotFoundException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    BillingPeriod,
    BillingSubscriptionStatus,
    Contract,
    ContractItem,
    ContractStatus,
    Invoice,
    InvoiceStatus,
    PlanCategory,
    PriceSource,
    Product,
    Quotation,
    QuoteStatus,
    Subscription,
    SubscriptionPlan,
)
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.repositories.sales import ContractRepository
from app.modules.billing.repositories.subscription import SubscriptionPlanRepository, SubscriptionRepository
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.base import safe_commit_and_refresh
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.quote_service import QuoteService as QuotationService
from app.modules.billing.services.calculation_service import CalculationService
from app.modules.billing.utils.currency_guard import assert_currency_supported
from app.modules.billing.utils.currency_utils import round_money
from app.modules.billing.services.tax_service import TaxService
from app.modules.billing.services.base import filter_allowed
from app.services.email_service import send_contract_activated_email, send_contract_renewed_email

logger = logging.getLogger("zoiko_billing")


CONTRACT_ITEM_ALLOWED_FIELDS = {
    "product_id", "description", "quantity", "unit_price",
    "discount_percentage", "discount_amount", "tax_percentage",
    "tax_amount", "total_amount", "is_tax_inclusive",
    "pricing_plan_id", "price_source", "base_price", "resolved_price",
    "resolved_price_type",
}


def _require_end_after_start(start_date, end_date) -> None:
    """A contract ending before it starts was accepted as-is (QA created one
    starting 2026-11-03 and ending 2026-11-02)."""
    if start_date is not None and end_date is not None and end_date < start_date:
        raise BadRequestException("Contract end date cannot be before its start date.")


class ContractService:
    def __init__(self, db: Session):
        self.db = db
        self._subscription_problem: Optional[str] = None
        self.repo = ContractRepository(db)
        self.sub_repo = SubscriptionRepository(db)
        self.plan_repo = SubscriptionPlanRepository(db)
        self.customer_service = CustomerService(db)
        self.quote_service = QuotationService(db)
        self.invoice_service = InvoiceService(db)
        self.audit = BillingAuditService(db)
        self.config_service = BillingConfigurationService(db)
        self.tax_service = TaxService(db)

    def _apply_contract_settings(self, organization_id: int, contract_number: Optional[str],
                                 data: Dict[str, Any]) -> str:
        """Contract Settings for a new contract: server-assigned number
        (prefix + format) when none is given, and the default notice period,
        term (end date = start + term days), auto-renew, renewal term and
        terms (into notes) for whatever the request left blank."""
        from datetime import timedelta as _td

        from app.modules.billing.services.document_sequence import next_formatted_code

        config = self.config_service.get_configuration(organization_id)
        number = (contract_number or "").strip()
        if not number:
            if getattr(config, "auto_generate_contract_number", True) is False:
                raise BadRequestException("Enter a contract number (automatic numbering is off in Contract Settings).")
            number = next_formatted_code(
                self.db, organization_id, "contract", config.default_contract_prefix or "CTR-",
                config.contract_number_format, lambda code: self.repo.exists(organization_id, contract_number=code),
            )
        if data.get("notice_period_days") in (None, "") and config.default_notice_period_days:
            data["notice_period_days"] = config.default_notice_period_days
        if not data.get("end_date") and data.get("start_date") and config.default_contract_term_days:
            data["end_date"] = data["start_date"] + _td(days=int(config.default_contract_term_days))
        if "auto_renew" not in data and config.auto_renew_default is not None:
            data["auto_renew"] = bool(config.auto_renew_default)
        if data.get("renewal_term_days") in (None, "") and data.get("auto_renew") and config.default_renewal_term_days:
            data["renewal_term_days"] = config.default_renewal_term_days
        if not (data.get("notes") or "").strip() and config.default_terms_and_conditions:
            data["notes"] = config.default_terms_and_conditions
        return number

    def create_contract(
        self, organization_id: int, created_by: int, customer_id: int,
        contract_number: Optional[str] = None, **data: Any,
    ) -> Contract:
        self.customer_service.get_customer(customer_id, organization_id)
        contract_number = self._apply_contract_settings(organization_id, contract_number, data)
        if self.repo.exists(organization_id, contract_number=contract_number):
            raise AlreadyExistsException("Contract", "contract_number")
        _require_end_after_start(data.get("start_date"), data.get("end_date"))
        if "discount_percentage" in data:
            data["discount_percentage"] = self._valid_discount(data["discount_percentage"])
        if "currency" not in data or not data.get("currency"):
            customer = self.customer_service.get_customer(customer_id, organization_id)
            data["currency"] = customer.currency or self.config_service.get_default_currency(organization_id)
        assert_currency_supported(data["currency"], "contracts")
        contract = self.repo.create(
            organization_id, customer_id=customer_id,
            contract_number=contract_number, **data,
        )
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Contract", contract.id, new_values=data)
        return contract

    def update_contract(self, contract_id: int, organization_id: int, updated_by: int, **data: Any) -> Contract:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status not in (ContractStatus.DRAFT, ContractStatus.ACTIVE):
            raise BadRequestException("Contract cannot be modified in its current status")
        if data.get("contract_number") and data["contract_number"] != contract.contract_number:
            if self.repo.exists(organization_id, contract_number=data["contract_number"]):
                raise AlreadyExistsException("Contract", "contract_number")
        _require_end_after_start(data.get("start_date", contract.start_date), data.get("end_date", contract.end_date))
        # Recording the customer's signature (Contract Settings -> "Require
        # customer signature" blocks activation until it is) stamps when.
        if data.get("signed_by_customer") and not contract.signed_by_customer and not contract.signed_at:
            data["signed_at"] = utc_now_naive()
        if "discount_percentage" in data:
            data["discount_percentage"] = self._valid_discount(data["discount_percentage"])
        updated = self.repo.update(contract_id, organization_id, **data)
        if "discount_percentage" in data:
            # C3: the value follows the discount (only lines already on the contract count).
            self._refresh_contract_value(updated)
            safe_commit_and_refresh(self.db, updated)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Contract", contract_id)
        return updated

    def get_contract(self, contract_id: int, organization_id: int) -> Contract:
        return self.repo.get_by_id(contract_id, organization_id)

    def get_contract_by_number(self, organization_id: int, number: str) -> Optional[Contract]:
        return self.repo.get_by_number(organization_id, number)

    def list_contracts(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        quotation_id: Optional[int] = None,
        status: Optional[str] = None, sort_by: str = "created_at",
        sort_order: str = "desc",
        date_from: Optional[str] = None, date_to: Optional[str] = None,
        expiring_within_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, customer_id=customer_id, status=status,
            quotation_id=quotation_id,
            date_from=date_from, date_to=date_to,
            expiring_within_days=expiring_within_days,
        )

    def list_active_contracts(self, organization_id: int) -> List[Contract]:
        return self.repo.list_active(organization_id)

    def list_expiring_contracts(self, organization_id: int, within_days: int = 30) -> List[Contract]:
        return self.repo.list_expiring(organization_id, within_days)

    def get_contract_summary(
        self, organization_id: int,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        status: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        query = self.db.query(Contract).filter(Contract.organization_id == organization_id, Contract.is_active == True)
        if customer_id:
            query = query.filter(Contract.customer_id == customer_id)
        if status:
            query = query.filter(Contract.status == status)
        if search_term:
            term = f"%{search_term}%"
            query = query.filter((Contract.contract_number.ilike(term)) | (Contract.contract_name.ilike(term)))
        # Active / MRR / ARR / expiring are STOCK figures about every live contract:
        # filtering them by created_at hid contracts created before the period
        # (with the default 30 days, almost all of them). The period only counts
        # contracts CREATED in it ("new_in_period").
        contracts = query.all()
        new_in_period = 0
        for c in contracts:
            created = c.created_at.date() if c.created_at else None
            if created is None:
                continue
            if date_from and created < date.fromisoformat(str(date_from)[:10]):
                continue
            if date_to and created > date.fromisoformat(str(date_to)[:10]):
                continue
            new_in_period += 1
        today = date.today()
        cutoff_30d = today + timedelta(days=30)
        # Values in the org's base currency with the cached rates every other
        # KPI uses (services/metrics.py); contracts in different currencies
        # used to be added together as-is.
        from app.modules.billing.services.metrics import build_currency_rates
        rates = build_currency_rates(self.db, organization_id)

        total = len(contracts)
        active_count = 0
        expiring_count = 0
        expired_count = 0
        draft_count = 0
        terminated_count = 0
        cancelled_count = 0
        total_value = Decimal("0")
        active_value = Decimal("0")
        mrr = Decimal("0")
        renewals = 0
        status_counts: Dict[str, int] = {}
        value_by_status: Dict[str, Decimal] = {}
        period_counts: Dict[str, int] = {}
        # New contracts per start month, last 12 months (empty months kept).
        from app.modules.billing.services.metrics import _month_iter
        trend_start = today.replace(day=1)
        for _ in range(11):
            trend_start = (trend_start - timedelta(days=1)).replace(day=1)
        trend: Dict[str, Dict[str, Any]] = {
            f"{m.year}-{m.month:02d}": {"key": f"{m.year}-{m.month:02d}", "month": m.strftime("%b %Y"),
                                        "count": 0, "value": Decimal("0")}
            for m in _month_iter(trend_start, today)
        }

        for c in contracts:
            val = Decimal(str(c.value or 0)) * Decimal(str(rates.get((c.currency or "").upper(), 1.0)))
            total_value += val
            st = (getattr(c.status, "value", c.status) or "").lower()
            status_counts[st] = status_counts.get(st, 0) + 1
            value_by_status[st] = value_by_status.get(st, Decimal("0")) + val
            period_key = (c.billing_period or "unspecified").lower()
            period_counts[period_key] = period_counts.get(period_key, 0) + 1
            started = c.start_date or (c.created_at.date() if c.created_at else None)
            if started:
                bucket = trend.get(f"{started.year}-{started.month:02d}")
                if bucket is not None:
                    bucket["count"] += 1
                    bucket["value"] += val
            if st == "active":
                active_count += 1
                active_value += val
                if c.auto_renew:
                    renewals += 1
                if c.end_date and today <= c.end_date <= cutoff_30d:
                    expiring_count += 1
                period = (c.billing_period or "").lower()
                if period == "monthly":
                    mrr += val
                elif period == "quarterly":
                    mrr += val / Decimal("3")
                elif period == "semi_annual":
                    mrr += val / Decimal("6")
                elif period == "annual":
                    mrr += val / Decimal("12")
                else:
                    mrr += val / Decimal("12")
            elif st == "expired":
                expired_count += 1
            elif st == "draft":
                draft_count += 1
            elif st == "terminated":
                terminated_count += 1
            elif st == "cancelled":
                cancelled_count += 1

        arr = mrr * Decimal("12")
        return {
            "total": total,
            "new_in_period": new_in_period,
            "active_count": active_count,
            "expiring_count": expiring_count,
            "expired_count": expired_count,
            "draft_count": draft_count,
            "terminated_count": terminated_count,
            "cancelled_count": cancelled_count,
            "total_value": float(round_money(total_value)),
            "active_value": float(round_money(active_value)),
            "mrr": float(round_money(mrr)),
            "arr": float(round_money(arr)),
            # Full-dataset breakdowns for the dashboard charts (base currency);
            # they were drawn from the latest 100 contracts.
            "renewals": renewals,
            "status_counts": status_counts,
            "value_by_status": {k: float(round_money(v)) for k, v in value_by_status.items()},
            "billing_period_counts": period_counts,
            "monthly_trend": [
                {**b, "value": float(round_money(b["value"]))} for b in trend.values()
            ],
        }

    def activate_contract(self, contract_id: int, organization_id: int, updated_by: int) -> Contract:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status != ContractStatus.DRAFT:
            raise BadRequestException("Only draft contracts can be activated")
        # Contract Settings signatures: activating is the organization's
        # signature; a required customer signature must be recorded first.
        config = self.config_service.get_configuration(organization_id)
        if getattr(config, "require_customer_signature", False) and not contract.signed_by_customer:
            raise BadRequestException("The customer must sign this contract before it can be activated. Edit the contract and tick \"Signed by customer\" (required in Contract Settings).")
        if getattr(config, "require_org_signature", False) and not contract.signed_by_org:
            contract.signed_by_org = True
            contract.signed_at = contract.signed_at or utc_now_naive()

        # Check if subscription already exists for this contract (idempotency)
        existing_sub = self.sub_repo.get_first(organization_id, contract_id=contract_id)

        # Transition: DRAFT -> ACTIVE
        contract.status = ContractStatus.ACTIVE
        contract.start_date = date.today()
        safe_commit_and_refresh(self.db, contract)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Contract", contract_id)

        # Create subscription if one doesn't already exist for this contract
        created_subscription = False
        subscription_warning = None
        if not existing_sub:
            self._subscription_problem = None
            created_subscription = self._create_subscription_from_contract(
                contract, organization_id, updated_by,
            )
            # C4: the user is told when no subscription was made (it used to be only logged). Activation itself is
            # unchanged: the contract is active either way.
            subscription_warning = self._subscription_problem
        from app.modules.billing.services.subscription_service import (
            contract_lines_enabled, contract_without_items_warning,
        )

        if (subscription_warning is None and contract_lines_enabled(organization_id)
                and not self.get_contract_items(contract_id, organization_id)):
            subscription_warning = contract_without_items_warning(self.db, organization_id)
        contract.subscription_created = bool(created_subscription)
        contract.subscription_warning = subscription_warning

        email_sent_to = None
        email_delivered = False
        try:
            customer = self.customer_service.get_customer(contract.customer_id, organization_id)
            if customer and customer.email:
                email_sent_to = customer.email
                email_delivered = send_contract_activated_email(
                    email=customer.email,
                    customer_name=customer.display_name or customer.company_name,
                    contract_number=contract.contract_number,
                    start_date=str(contract.start_date),
                    end_date=str(contract.end_date) if contract.end_date else "N/A",
                    total_amount=str(contract.value),
                    currency=contract.currency or self.config_service.get_default_currency(organization_id),
                    organization_id=organization_id,
                    db=self.db,
                )
        except Exception as e:
            logger.warning("Failed to send contract activated email for contract %d: %s", contract_id, e)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Contract", contract_id,
            new_values={
                "email_sent_to": email_sent_to,
                "email_delivered": email_delivered,
                "subscription_created": created_subscription,
            },
        )
        return contract

    def _create_subscription_from_contract(
        self, contract: Contract, organization_id: int, created_by: int,
    ) -> bool:
        """Create a Subscription from a Contract's billing information.

        Returns True if a subscription was created, False if skipped due to
        missing required data (e.g. no billing_period or customer).
        """
        if not contract.customer_id:
            logger.info("Contract %d has no customer_id, skipping subscription creation", contract.id)
            return False

        billing_period = contract.billing_period or BillingPeriod.MONTHLY
        value = contract.value or Decimal("0")
        if value <= 0:
            logger.info("Contract %d has zero/negative value (%s), skipping subscription creation", contract.id, value)
            self._subscription_problem = ("No subscription was created because the contract value is 0, so this "
                                          "contract will not be billed automatically.")
            return False

        # Find or create a SubscriptionPlan that matches this contract's billing period
        plan_code = f"CONTRACT-{billing_period.value.upper()}"
        plan = self.plan_repo.get_by_code(organization_id, plan_code)
        if not plan:
            plan = self.plan_repo.create(
                organization_id,
                plan_code=plan_code,
                plan_name=f"Contract Plan ({billing_period.value})",
                description=f"Auto-created plan for contract-based subscriptions with {billing_period.value} billing",
                category=PlanCategory.SUBSCRIPTION,
                billing_period=billing_period,
                unit_price=str(value),
                is_active=True,
                is_public=False,
            )
            self.audit.log(
                organization_id, created_by, BillingAuditAction.CREATE,
                "SubscriptionPlan", plan.id,
                new_values={"plan_code": plan_code, "source": "contract_activation"},
            )

        # Generate subscription number from contract number
        subscription_number = f"SUB-{contract.contract_number}"

        # Avoid duplicate subscription numbers (very unlikely but defensive)
        if self.sub_repo.exists(organization_id, subscription_number=subscription_number):
            subscription_number = f"{subscription_number}-{int(utc_now_naive().strftime('%Y%m%d%H%M%S'))}"

        try:
            sub = Subscription(
                organization_id=organization_id,
                customer_id=contract.customer_id,
                plan_id=plan.id,
                contract_id=contract.id,
                subscription_number=subscription_number,
                status=BillingSubscriptionStatus.ACTIVE,
                currency=contract.currency or self.config_service.get_default_currency(organization_id),
                quantity=1,
                unit_price=value,
                start_date=contract.start_date or date.today(),
                current_term_start=contract.start_date or date.today(),
                current_term_end=contract.end_date or (contract.start_date or date.today()) + timedelta(days=30),
                next_billing_at=contract.next_billing_date or date.today(),
                is_active=True,
                created_by=created_by,
            )
            self.db.add(sub)
            self.db.flush()

            # Audit the subscription creation
            self.audit.log(
                organization_id, created_by, BillingAuditAction.CREATE,
                "Subscription", sub.id,
                new_values={
                    "subscription_number": subscription_number,
                    "contract_id": contract.id,
                    "plan_id": plan.id,
                    "source": "contract_activation",
                },
            )
            logger.info(
                "Created subscription %s for contract %d during activation",
                subscription_number, contract.id,
            )
            return True
        except Exception as e:
            logger.warning(
                "Failed to create subscription for contract %d during activation: %s",
                contract.id, e,
            )
            # C4: drop the half-made subscription (the contract's activation was committed before this) and say so.
            self.db.rollback()
            self._subscription_problem = ("The contract is active, but its subscription could not be created, so it "
                                          "will not be billed automatically. Create the subscription from the "
                                          "Subscriptions page, or try again.")
            return False

    def terminate_contract(self, contract_id: int, organization_id: int, updated_by: int, reason: Optional[str] = None) -> Contract:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status != ContractStatus.ACTIVE:
            raise BadRequestException("Only active contracts can be terminated")
        contract.status = ContractStatus.TERMINATED
        contract.end_date = date.today()
        contract.terminated_reason = reason
        safe_commit_and_refresh(self.db, contract)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Contract", contract_id)
        self._cancel_linked_subscriptions(contract_id, organization_id, updated_by, f"Contract terminated{': ' + reason if reason else ''}")
        return contract

    def renew_contract(self, contract_id: int, organization_id: int, updated_by: int, new_end_date: Optional[date] = None) -> Contract:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status != ContractStatus.ACTIVE and contract.status != ContractStatus.EXPIRED:
            raise BadRequestException("Contract cannot be renewed")
        if contract.auto_renew and contract.renewal_term_days:
            base = contract.end_date if contract.status == ContractStatus.ACTIVE and contract.end_date else date.today()
            contract.end_date = base + timedelta(days=contract.renewal_term_days)
        elif new_end_date:
            if new_end_date <= date.today():
                raise BadRequestException("New end date must be in the future")
            if contract.end_date and new_end_date <= contract.end_date:
                raise BadRequestException("New end date must be later than the current contract end date")
            contract.end_date = new_end_date
        else:
            raise BadRequestException("No renewal terms configured and no end date provided")
        contract.status = ContractStatus.ACTIVE
        safe_commit_and_refresh(self.db, contract)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Contract", contract_id)
        email_sent_to = None
        email_delivered = False
        try:
            customer = self.customer_service.get_customer(contract.customer_id, organization_id)
            if customer and customer.email:
                email_sent_to = customer.email
                email_delivered = send_contract_renewed_email(
                    email=customer.email,
                    customer_name=customer.display_name or customer.company_name,
                    contract_number=contract.contract_number,
                    new_end_date=str(contract.end_date),
                    total_amount=str(contract.value),
                    currency=contract.currency or self.config_service.get_default_currency(organization_id),
                    organization_id=organization_id,
                    db=self.db,
                )
        except Exception as e:
            logger.warning("Failed to send contract renewed email for contract %d: %s", contract_id, e)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Contract", contract_id,
            new_values={"email_sent_to": email_sent_to, "email_delivered": email_delivered},
        )
        return contract

    def cancel_contract(self, contract_id: int, organization_id: int, updated_by: int) -> Contract:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status in (ContractStatus.CANCELLED, ContractStatus.TERMINATED):
            raise BadRequestException("Contract is already ended")
        contract.status = ContractStatus.CANCELLED
        safe_commit_and_refresh(self.db, contract)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CANCEL, "Contract", contract_id)
        self._cancel_linked_subscriptions(contract_id, organization_id, updated_by, "Contract cancelled")
        return contract

    def _cancel_linked_subscriptions(self, contract_id: int, organization_id: int, updated_by: int, reason: str) -> None:
        """Activating a contract creates a subscription for it; ending the
        contract left that subscription ACTIVE, so it kept billing a customer
        whose contract was over. End it through the normal cancel path (event
        + audit log). Already cancelled / expired subscriptions are skipped."""
        from app.modules.billing.services.subscription_service import SubscriptionService

        linked = self.db.query(Subscription).filter(
            Subscription.organization_id == organization_id,
            Subscription.contract_id == contract_id,
            Subscription.status.in_([BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.PAUSED, BillingSubscriptionStatus.PAST_DUE]),
        ).all()
        sub_svc = SubscriptionService(self.db)
        for sub in linked:
            sub_svc.cancel_subscription(sub.id, organization_id, reason=reason, updated_by=updated_by)

    def soft_delete_contract(self, contract_id: int, organization_id: int, deleted_by: int) -> None:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status == ContractStatus.ACTIVE:
            raise BadRequestException("Active contracts cannot be deleted. Cancel or terminate first.")
        self.repo.soft_delete(contract_id, organization_id)
        self.audit.log(organization_id, deleted_by, BillingAuditAction.DELETE, "Contract", contract_id)

    # ── Contract Items ──────────────────────────────────────────────

    def set_contract_items(self, contract_id: int, organization_id: int, items_data: List[Dict[str, Any]], *, commit: bool = True) -> List[ContractItem]:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status not in (ContractStatus.DRAFT, ContractStatus.ACTIVE):
            raise BadRequestException("Cannot modify items on a contract in its current status")

        self.db.query(ContractItem).filter(
            ContractItem.contract_id == contract_id,
            ContractItem.organization_id == organization_id,
        ).delete()
        self.db.flush()

        created_items = []
        grand_total = Decimal("0")

        for idx, item_data in enumerate(items_data):
            filtered = filter_allowed(item_data, CONTRACT_ITEM_ALLOWED_FIELDS)
            product_id = filtered.get("product_id")
            if product_id is not None:
                price_source = filtered.get("price_source")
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
                        filtered["base_price"] = Decimal(str(product.default_price or 0))
                    filtered["resolved_price"] = Decimal(str(filtered.get("unit_price", 0)))
                    filtered["pricing_plan_id"] = None
                else:
                    resolver = PriceResolver(self.db)
                    result = resolver.resolve(
                        organization_id=organization_id,
                        product_id=product_id,
                        pricing_plan_id=filtered.get("pricing_plan_id"),
                        quantity=Decimal(str(filtered.get("quantity", 1))),
                    )
                    filtered["base_price"] = result.base_price
                    filtered["resolved_price"] = result.resolved_price
                    filtered["pricing_plan_id"] = result.pricing_plan_id
                    filtered["price_source"] = result.price_source
                    filtered["unit_price"] = result.resolved_price
                    filtered["resolved_price_type"] = result.resolved_price_type
            qty = Decimal(str(filtered.get("quantity", 1)))
            price = Decimal(str(filtered.get("unit_price", 0)))
            disc_pct = Decimal(str(filtered.get("discount_percentage", 0)))
            calc = CalculationService.calculate_line_item(
                quantity=qty,
                unit_price=price,
                discount_percentage=disc_pct,
                tax_percentage=Decimal(str(filtered.get("tax_percentage", 0))),
                # C3: a VAT-inclusive price already contains its VAT (it was added a second time before).
                is_tax_inclusive=bool(filtered.get("is_tax_inclusive") or False),
                price_semantics=filtered.get("resolved_price_type") or "unit",
            )
            total_line = round_money(calc["converted_line_total"], contract.currency)
            item_discount = round_money(calc["converted_discount"], contract.currency)
            item_tax = round_money(calc["converted_tax_amount"], contract.currency)

            filtered["discount_amount"] = item_discount
            filtered["tax_amount"] = item_tax
            filtered["total_amount"] = total_line

            item = ContractItem(
                organization_id=organization_id,
                contract_id=contract_id,
                line_number=idx + 1,
                **filtered,
            )
            self.db.add(item)
            created_items.append(item)
            grand_total += total_line

        self.db.flush()

        contract.value = self._contract_value(contract, created_items, round_money(grand_total, contract.currency))

        # commit=False: part of the caller's transaction (quotation conversion)
        log = self.audit.log if commit else self.audit.log_no_commit
        log(organization_id, None, BillingAuditAction.UPDATE, "Contract", contract_id)
        return created_items

    @staticmethod
    def _valid_discount(value: Any) -> Decimal:
        try:
            pct = Decimal(str(value if value not in (None, "") else 0))
        except Exception:
            raise BadRequestException("Contract discount must be a number between 0 and 100.")
        if pct < 0 or pct > 100:
            raise BadRequestException("Contract discount must be a number between 0 and 100.")
        return pct

    def _contract_value(self, contract: Contract, items: List[ContractItem], line_sum: Decimal) -> Decimal:
        """C3: the contract value is what an invoice for its lines would total. Without a document discount it is the
        sum of the line totals, exactly as before. With one, the same shared calculation an invoice uses (the
        document totals, the organization's rounding preferences, and billing.discount_before_tax) is applied."""
        discount = Decimal(str(contract.discount_percentage or 0))
        if discount <= 0 or not items:
            return line_sum
        from app.modules.billing.services.calculation_service import compute_document, discount_before_tax_enabled
        from app.modules.billing.services.document_prefs import get_document_prefs

        before_tax = discount_before_tax_enabled(contract.organization_id)
        items_data = [{
            "quantity": Decimal(str(i.quantity)),
            "unit_price": Decimal(str(i.unit_price)),
            "discount_percentage": Decimal(str(i.discount_percentage or 0)),
            "tax_percentage": Decimal(str(i.tax_percentage or 0)),
            "exchange_rate": Decimal("1"),
            "is_tax_inclusive": bool(i.is_tax_inclusive),
            "price_semantics": i.resolved_price_type or "unit",
        } for i in items]
        totals = CalculationService.summarize_document_totals(items_data, discount, currency=contract.currency,
                                                              discount_before_tax=before_tax)
        prefs = get_document_prefs(self.db, contract.organization_id)
        if prefs.applied:
            totals = compute_document(items_data, discount, contract.currency, prefs, discount_before_tax=before_tax)
        return round_money(totals["total_amount"], contract.currency)

    def _refresh_contract_value(self, contract: Contract) -> None:
        items = self.db.query(ContractItem).filter(
            ContractItem.contract_id == contract.id,
            ContractItem.organization_id == contract.organization_id,
        ).all()
        if not items:
            return                                  # a contract without lines keeps the value it was given
        line_sum = round_money(sum((Decimal(str(i.total_amount or 0)) for i in items), Decimal("0")),
                               contract.currency)
        contract.value = self._contract_value(contract, items, line_sum)

    def get_contract_items(self, contract_id: int, organization_id: int) -> List[ContractItem]:
        contract = self.repo.get_by_id(contract_id, organization_id)
        return self.db.query(ContractItem).filter(
            ContractItem.contract_id == contract_id,
            ContractItem.organization_id == organization_id,
        ).order_by(ContractItem.line_number).all()

    # ── Quotation → Contract Conversion ──────────────────────────────

    def convert_quotation_to_contract(
        self, organization_id: int, created_by: int,
        quotation_id: int, **data: Any,
    ) -> Contract:
        quotation = self.quote_service.get_quote(quotation_id, organization_id)
        if quotation.status != QuoteStatus.ACCEPTED:
            raise BadRequestException("Only accepted quotations can be converted to contracts")

        # get_configuration() lazily seeds AND COMMITS a missing billing
        # configuration, and the price resolver / currency fallback below
        # reach it. Do that (if ever needed) here, before the transaction
        # opens, so nothing inside it can commit a partial contract -- or
        # release the quotation lock taken below.
        self.config_service.get_configuration(organization_id)

        # One transaction: the contract, its items, the quotation's status
        # change and the audit entry commit together or not at all. Before,
        # the contract committed on its own and the quotation stayed
        # "accepted" -- so it still counted as open pipeline next to the
        # contract created from it (Batch 7 BUG-06), unlike invoice conversion
        # which already marks the quotation "converted".
        try:
            # Lock the quotation row (SELECT ... FOR UPDATE) and re-check it:
            # concurrent conversions of the same quotation serialise here, so
            # the second sees CONVERTED / the first contract and fails with
            # the same 400 / 409 as a sequential retry. Without this, two
            # requests with different contract numbers both created a
            # contract (contracts.quotation_id is not unique).
            quotation = (
                self.db.query(Quotation)
                .filter(Quotation.id == quotation_id, Quotation.organization_id == organization_id)
                .populate_existing()
                .with_for_update()
                .one()
            )
            if quotation.status != QuoteStatus.ACCEPTED:
                raise BadRequestException("Only accepted quotations can be converted to contracts")

            existing = self.db.query(Contract).filter(
                Contract.organization_id == organization_id,
                Contract.quotation_id == quotation_id,
                Contract.deleted_at.is_(None),
            ).first()
            if existing:
                raise AlreadyExistsException("Contract", f"already exists for quotation {quotation_id}")

            # BUG-14: a converted contract gets the same "CTR-00001" style
            # number as every other contract (Contract Settings prefix and
            # format), not "CON-<quote number>". The quote stays linked
            # through quotation_id.
            contract_number = (data.get("contract_number") or "").strip()
            if not contract_number:
                from app.modules.billing.services.document_sequence import next_formatted_code
                config = self.config_service.get_configuration(organization_id)
                contract_number = next_formatted_code(
                    self.db, organization_id, "contract", config.default_contract_prefix or "CTR-",
                    config.contract_number_format, lambda code: self.repo.exists(organization_id, contract_number=code),
                )
            contract_name = data.get("contract_name") or f"Contract from {quotation.quote_number}"
            start_date = data.get("start_date") or date.today()
            end_date = data.get("end_date")
            _require_end_after_start(start_date, end_date)
            notes = data.get("notes") or quotation.notes

            if self.repo.exists(organization_id, contract_number=contract_number):
                raise AlreadyExistsException("Contract", "contract_number")

            contract = self.repo.create_no_commit(
                organization_id=organization_id,
                customer_id=quotation.customer_id,
                quotation_id=quotation_id,
                contract_number=contract_number,
                contract_name=contract_name,
                status=ContractStatus.DRAFT,
                start_date=start_date,
                end_date=end_date,
                value=quotation.total_amount or Decimal("0"),
                # C3: the quotation's document discount stays on the contract (it was dropped before).
                discount_percentage=Decimal(str(quotation.discount_percentage or 0)),
                currency=quotation.currency or self.config_service.get_default_currency(organization_id),
                notes=notes,
                created_by=created_by,
            )

            items = self.quote_service.list_items(quotation_id, organization_id)
            if items:
                ci_data = []
                for qi in items:
                    ci_data.append({
                        "product_id": qi.product_id,
                        "description": qi.description,
                        "quantity": qi.quantity,
                        "unit_price": qi.unit_price,
                        "discount_percentage": qi.discount_percentage,
                        "tax_percentage": qi.tax_percentage,
                        "is_tax_inclusive": qi.is_tax_inclusive,
                        "pricing_plan_id": getattr(qi, "pricing_plan_id", None),
                        "price_source": getattr(qi, "price_source", None),
                        "base_price": getattr(qi, "base_price", None),
                        "resolved_price": getattr(qi, "resolved_price", None),
                        "resolved_price_type": getattr(qi, "resolved_price_type", None),
                    })
                self.set_contract_items(contract.id, organization_id, ci_data, commit=False)

            quotation.status = QuoteStatus.CONVERTED
            self.audit.log_no_commit(organization_id, created_by, BillingAuditAction.CREATE, "Contract", contract.id)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        self.db.refresh(contract)
        return contract

    # ── Contract → Invoice ──────────────────────────────────────────

    def generate_invoice_from_contract(
        self, contract_id: int, organization_id: int, created_by: int,
        invoice_number: Optional[str] = None,
        issue_date: Optional[date] = None,
        due_date: Optional[date] = None,
        resolve_tax: bool = False,
    ) -> Invoice:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if contract.status != ContractStatus.ACTIVE:
            raise BadRequestException("Only active contracts can generate invoices")

        from app.modules.billing.services.subscription_service import (
            _LIVE_SUBSCRIPTION_STATUSES, contract_lines_enabled,
        )

        if contract_lines_enabled(organization_id):
            # C4: never bill a contract both directly and through its subscription.
            live = (self.db.query(Subscription)
                    .filter(Subscription.organization_id == organization_id, Subscription.contract_id == contract_id,
                            Subscription.status.in_(_LIVE_SUBSCRIPTION_STATUSES))
                    .first())
            if live is not None:
                raise BadRequestException(
                    f"Contract {contract.contract_number} is billed through its subscription "
                    f"{live.subscription_number}, so it cannot also be invoiced directly. Generate its invoices "
                    "from the subscription."
                )

        existing = (
            self.db.query(Invoice)
            .filter(
                Invoice.contract_id == contract_id,
                Invoice.organization_id == organization_id,
                Invoice.status != InvoiceStatus.CANCELLED,
            )
            .first()
        )
        if existing:
            raise AlreadyExistsException(
                f"Contract {contract_id} already has invoice {existing.invoice_number} (status={existing.status.value})"
            )

        invoice_issue_date = issue_date or date.today()
        invoice_due_date = due_date or (invoice_issue_date + timedelta(days=30))

        items = self.get_contract_items(contract_id, organization_id)
        subtotal = Decimal("0")

        invoice_items_data = []
        for ci in items:
            subtotal += ci.quantity * ci.unit_price
            invoice_items_data.append({
                "product_id": ci.product_id,
                "description": ci.description,
                "quantity": ci.quantity,
                "unit_price": ci.unit_price,
                "discount_percentage": ci.discount_percentage or Decimal("0"),
                "tax_percentage": ci.tax_percentage or Decimal("0"),
                "is_tax_inclusive": ci.is_tax_inclusive or False,
                "pricing_plan_id": getattr(ci, "pricing_plan_id", None),
                "price_source": getattr(ci, "price_source", None),
                "base_price": getattr(ci, "base_price", None),
                "resolved_price": getattr(ci, "resolved_price", None),
                "resolved_price_type": getattr(ci, "resolved_price_type", None),
            })

        # Optional server-side tax resolution
        if resolve_tax and subtotal > 0:
            resolved_taxes = self.tax_service.calculate_taxes(
                organization_id, subtotal,
                jurisdiction=contract.jurisdiction if hasattr(contract, 'jurisdiction') else None,
                currency_code=contract.currency,
            )
            if resolved_taxes:
                total_tax_pct = sum(Decimal(str(t.get("tax_percentage", 0))) for t in resolved_taxes)
                # A single resolved rate has an unambiguous source. When
                # calculate_taxes() legitimately combines more than one active
                # rate into total_tax_pct, no single TaxRate id would honestly
                # represent the combined line, so tax_rate_id is deliberately
                # left unset rather than picking one of them arbitrarily.
                resolved_tax_rate_id = resolved_taxes[0]["tax_rate_id"] if len(resolved_taxes) == 1 else None
                for item_data in invoice_items_data:
                    item_data["tax_percentage"] = total_tax_pct
                    item_data["tax_rate_id"] = resolved_tax_rate_id

        # Use the contract's invoice service to create invoice
        inv = self.invoice_service.create_invoice(
            organization_id=organization_id,
            created_by=created_by,
            customer_id=contract.customer_id,
            invoice_number=invoice_number or "auto",
            _skip_recalculate=True,
            contract_id=contract_id,
            issue_date=invoice_issue_date,
            due_date=invoice_due_date,
            currency=contract.currency or self.config_service.get_default_currency(organization_id),
        )

        from app.modules.billing.models import InvoiceItem

        for idx, idata in enumerate(invoice_items_data):
            qty = Decimal(str(idata["quantity"]))
            price = Decimal(str(idata["unit_price"]))
            disc_pct = Decimal(str(idata.get("discount_percentage", 0)))
            tax_pct = Decimal(str(idata.get("tax_percentage", 0)))
            calc = CalculationService.calculate_line_item(
                quantity=qty,
                unit_price=price,
                discount_percentage=disc_pct,
                tax_percentage=tax_pct,
                is_tax_inclusive=bool(idata.get("is_tax_inclusive", False)),
                # C3: a lump-sum or graduated price is the line total, never multiplied by the quantity.
                price_semantics=idata.get("resolved_price_type") or "unit",
            )
            inv_currency = inv.currency
            total_line = round_money(calc["converted_line_total"], inv_currency)

            ii = InvoiceItem(
                organization_id=organization_id,
                invoice_id=inv.id,
                line_number=idx + 1,
                product_id=idata.get("product_id"),
                description=idata["description"],
                quantity=qty,
                unit_price=calc["converted_unit_price"],
                discount_percentage=disc_pct,
                discount_amount=round_money(calc["converted_discount"], inv_currency),
                tax_percentage=tax_pct,
                tax_amount=round_money(calc["converted_tax_amount"], inv_currency),
                tax_rate_id=idata.get("tax_rate_id"),
                total=total_line,
                is_tax_inclusive=idata.get("is_tax_inclusive", False),
                pricing_plan_id=idata.get("pricing_plan_id"),
                price_source=idata.get("price_source"),
                base_price=idata.get("base_price"),
                resolved_price=idata.get("resolved_price"),
                resolved_price_type=idata.get("resolved_price_type"),
            )
            self.db.add(ii)
        # C3: the contract's document discount goes on the invoice BEFORE it is recalculated, so the shared
        # calculation applies it (with billing.discount_before_tax on or off).
        inv.discount_percentage = Decimal(str(contract.discount_percentage or 0))
        self.db.flush()
        # Recalculate invoice totals now that items exist (was skipped during create)
        self.invoice_service.recalculate_invoice(inv.id, organization_id)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Invoice", inv.id)
        # UK Part D, D2: a governed seller's draft with a tax date gets its tax worked out (best effort; manual
        # sellers and drafts without a tax date are left exactly as before).
        from app.modules.tax.auto_quote import auto_quote_new_draft

        auto_quote_new_draft(self.db, organization_id, inv.id, created_by)
        return inv

    def create_amendment(
        self, contract_id: int, organization_id: int, changed_by: int,
        amendment_date: date, effective_date: date, reason: Optional[str],
        previous_values: Optional[dict], new_values: Optional[dict]
    ) -> Any:
        contract = self.repo.get_by_id(contract_id, organization_id)
        if not contract:
            raise BadRequestException("Contract not found")
        
        from app.modules.billing.models import ContractAmendment
        existing_amendments = self.db.query(ContractAmendment).filter(
            ContractAmendment.contract_id == contract_id,
            ContractAmendment.organization_id == organization_id
        ).all()
        next_num = len(existing_amendments) + 1

        amendment = ContractAmendment(
            organization_id=organization_id,
            contract_id=contract_id,
            amendment_number=next_num,
            amendment_date=amendment_date,
            effective_date=effective_date,
            reason=reason,
            changed_by=changed_by,
            previous_values=previous_values or {},
            new_values=new_values or {}
        )
        self.db.add(amendment)

        contract.contract_version = (contract.contract_version or 1) + 1
        if new_values:
            for k, v in new_values.items():
                if hasattr(contract, k) and k not in ('id', 'organization_id', 'contract_number'):
                    if k in ('start_date', 'end_date', 'signed_at'):
                        if isinstance(v, str):
                            try:
                                v = date.fromisoformat(v)
                            except ValueError:
                                try:
                                    v = datetime.fromisoformat(v)
                                except ValueError:
                                    pass
                    if k == "discount_percentage":
                        v = self._valid_discount(v)
                    setattr(contract, k, v)
            if "discount_percentage" in new_values:
                self._refresh_contract_value(contract)       # C3: the value follows the discount

        safe_commit_and_refresh(self.db, contract)
        self.db.refresh(amendment)
        self.audit.log(organization_id, changed_by, BillingAuditAction.UPDATE, "ContractAmendment", amendment.id)
        return amendment

    def list_amendments(self, contract_id: int, organization_id: int) -> List[Any]:
        from app.modules.billing.models import ContractAmendment
        return self.db.query(ContractAmendment).filter(
            ContractAmendment.contract_id == contract_id,
            ContractAmendment.organization_id == organization_id
        ).order_by(ContractAmendment.amendment_number.asc()).all()

