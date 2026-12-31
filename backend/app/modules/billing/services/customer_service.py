from app.core.time_utils import utc_now_naive
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    NotFoundException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    BillingCustomer,
    CustomerContact,
    CustomerStatus,
    CustomerType,
    SequenceReset,
)
from app.modules.billing.repositories.customer import (
    CustomerContactRepository,
    CustomerRepository,
    over_credit_limit_conditions,
)
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.document_sequence import DocumentSequenceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.issuing_company import check_own_company
from app.modules.billing.services.base import safe_commit_and_refresh, filter_allowed
from app.modules.billing.utils.currency_utils import money_json
from app.modules.billing.utils.org_time import org_now
from app.modules.billing.utils.validators import contains_emoji, validate_gst_format, validate_pan_format, validate_uk_vat_number

logger = logging.getLogger("zoiko_billing")


def _sanitize_audit_data(data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        k: float(v) if isinstance(v, Decimal) else v
        for k, v in data.items()
    }


CUSTOMER_ALLOWED_FIELDS = {
    "customer_code", "company_name", "display_name", "legal_name",
    "first_name", "last_name", "email", "alternate_email",
    "mobile", "phone", "website",
    "designation", "industry", "employee_count",
    "gst_number", "vat_number", "pan", "tin", "tax_category",
    "tax_id", "tax_id_type",
    "billing_address", "shipping_address",
    "billing_country", "shipping_country",
    "payment_terms",
    "currency", "credit_limit", "credit_days", "price_list", "price_list_id", "billed_by_entity_id",
    "customer_type", "status", "is_active", "notes",
    "tags", "custom_fields",
}
CONTACT_ALLOWED_FIELDS = {
    "first_name", "last_name", "email", "phone", "mobile",
    "job_title", "department", "is_primary", "notes",
}


class CustomerService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CustomerRepository(db)
        self.contact_repo = CustomerContactRepository(db)
        self.audit = BillingAuditService(db)

    def _validate_duplicate(
        self, organization_id: int, email: Optional[str] = None,
        code: Optional[str] = None,
        exclude_id: Optional[int] = None,
    ) -> None:
        # company_name is intentionally NOT enforced as unique here: there is
        # no DB constraint on it (only organization_id+customer_code is
        # unique), and the bulk import wizard's own duplicate detection only
        # checks customer_code/email. Blocking on company_name meant rows
        # that the import preview reported as "valid" (e.g. several distinct
        # customer accounts under the same company, a common real-world
        # case) would still fail at confirm time with a confusing
        # "already exists" error.
        if email:
            existing = self.repo.get_first(organization_id, email=email)
            if existing and (exclude_id is None or existing.id != exclude_id):
                raise AlreadyExistsException("Customer", "email")
        if code:
            existing = self.repo.get_first(organization_id, customer_code=code)
            if existing and (exclude_id is None or existing.id != exclude_id):
                raise AlreadyExistsException("Customer", "customer_code")

    def _resolve_org_currency(self, organization_id: int) -> str:
        """Resolve the organization's base/default currency.

        Delegates to BillingConfigurationService, the single authoritative
        source for this lookup (base_currency -> default_currency -> "USD").
        This is the last-resort fallback; callers should prefer
        customer/document currency.
        """
        try:
            return BillingConfigurationService(self.db).get_default_currency(organization_id)
        except Exception:
            logger.debug("Could not resolve org currency for org %s, falling back to USD", organization_id)
            return "USD"

    def _enforce_required_fields(
        self, organization_id: int, data: Dict[str, Any], current: Optional[BillingCustomer] = None,
    ) -> None:
        """Enforce Customer Settings' Require Billing Address / Require Tax ID.

        The requirement may be stored either as dedicated BillingConfiguration
        columns (require_billing_address / require_tax_id) or inside the
        customer_extra_settings JSON blob (legacy representation); the column
        is read first and the blob is consulted as a fallback so either writer
        is honoured.

        On create every required field must be present. On update only a field
        the caller is actually sending is checked (the UI resends the whole
        form), so a customer that predates the rule can still be edited as long
        as the save does not blank the field."""
        try:
            config = BillingConfigurationService(self.db).repo.get_by_organization(organization_id)
        except Exception:
            logger.debug("Could not read customer requirements for org %s", organization_id)
            return
        require_billing_address = bool(getattr(config, "require_billing_address", False))
        require_tax_id = bool(getattr(config, "require_tax_id", False))
        prefs = dict(getattr(config, "customer_extra_settings", None) or {}) if config else {}
        if not require_billing_address:
            require_billing_address = bool(prefs.get("require_billing_address"))
        if not require_tax_id:
            require_tax_id = bool(prefs.get("require_tax_id"))

        def value(field: str):
            if field in data:
                return data[field]
            return getattr(current, field, None) if current is not None else None

        def blank(v) -> bool:
            return v is None or not str(v).strip()

        if require_billing_address and (current is None or "billing_address" in data):
            if blank(value("billing_address")):
                raise BadRequestException(
                    "billing_address: A Billing address is required for new customers "
                    "(set in Customer Settings)."
                )
        tax_fields = ("tax_id", "gst_number", "vat_number", "pan", "tin")
        if require_tax_id and (current is None or any(f in data for f in tax_fields)):
            if all(blank(value(f)) for f in tax_fields):
                raise BadRequestException(
                    "tax_id: A Tax ID is required for new customers (set in Customer Settings)."
                )

    # Tax identifiers a customer can carry. "Require Tax ID" is satisfied by
    # any one of them: which identifier applies depends on the customer's
    # jurisdiction, and no backend rule maps country -> required identifier,
    # so none is singled out here.
    _TAX_ID_FIELDS = ("gst_number", "vat_number", "pan", "tin", "tax_id")
    # Bound on skipping numbers already taken by manually entered / legacy codes.
    _MAX_CODE_ATTEMPTS = 1000

    @classmethod
    def _enforce_creation_requirements(cls, config, data: Dict[str, Any]) -> None:
        """Customer Settings "Require Billing Address" / "Require Tax ID" from
        the dedicated column representation. CustomerService.create_customer
        enforces through _enforce_required_fields (which reads both
        representations); this stays for direct callers constructing a config
        object, and as defense-in-depth against any future writer skipping the
        shared path."""
        if getattr(config, "require_billing_address", False) and not str(data.get("billing_address") or "").strip():
            raise BadRequestException("billing_address: A billing address is required for new customers.")
        if getattr(config, "require_tax_id", False) and not any(str(data.get(f) or "").strip() for f in cls._TAX_ID_FIELDS):
            raise BadRequestException("tax_id: A tax ID (GST, VAT, PAN, TIN or other tax ID) is required for new customers.")

    def _code_taken(self, organization_id: int, code: str) -> bool:
        # The unique constraint (organization_id, customer_code) also covers
        # soft-deleted rows, so they must be checked too.
        return self.db.query(BillingCustomer.id).filter(
            BillingCustomer.organization_id == organization_id,
            BillingCustomer.customer_code == code,
        ).first() is not None

    #: Codes somebody typed in the same import file: the number series skips them (item 266).
    reserved_codes: frozenset = frozenset()

    def preview_codes(self, organization_id: int, count: int) -> List[str]:
        """The next `count` customer numbers, for an import preview. Uses none: the numbers are given when the rows are saved."""
        from app.modules.billing.models import DocumentSequence
        from app.modules.billing.services.base import render_document_number

        config = BillingConfigurationService(self.db).get_configuration(organization_id)
        prefix = config.customer_numbering_prefix if config.customer_numbering_prefix is not None else "CUST-"
        used = {c for (c,) in self.db.query(BillingCustomer.customer_code).filter(BillingCustomer.organization_id == organization_id)}
        used |= self.reserved_codes
        n = self.db.query(DocumentSequence.last_number).filter(DocumentSequence.organization_id == organization_id,
                                                               DocumentSequence.doc_type == "customer").scalar() or 0
        out: List[str] = []
        for number in range(n + 1, n + 1 + count + len(used)):
            code = render_document_number(prefix, config.customer_numbering_format, number, utc_now_naive())
            if code not in used:
                out.append(code)
            if len(out) == count:
                break
        return out

    def _next_customer_code(self, organization_id: int, config) -> str:
        """Server-side customer number from Customer Settings, using the same
        grammar and locked counter as invoices (DocumentSequence, doc_type
        "customer", never reset). Numbers already used by manually entered or
        legacy codes are skipped, never reassigned."""
        seq = DocumentSequenceService(self.db)
        prefix = config.customer_numbering_prefix if config.customer_numbering_prefix is not None else "CUST-"
        for _ in range(self._MAX_CODE_ATTEMPTS):
            code = seq.next_number(
                organization_id, "customer", prefix,
                config.customer_numbering_format, SequenceReset.NEVER,
            )
            if code not in self.reserved_codes and not self._code_taken(organization_id, code):
                return code
        raise BadRequestException("Could not allocate a free customer number; enter a customer code manually.")

    def _validate_price_list(self, organization_id: int, price_list_id: Optional[int]) -> None:
        """A customer's price list must belong to the same organization."""
        if not price_list_id:
            return
        from app.modules.billing.models import PriceList

        owned = self.db.query(PriceList.id).filter(
            PriceList.id == price_list_id, PriceList.organization_id == organization_id,
        ).first()
        if owned is None:
            raise BadRequestException("Invalid price list.")

    def create_customer(
        self, organization_id: int, created_by: int, **data: Any,
    ) -> BillingCustomer:
        data = filter_allowed(data, CUSTOMER_ALLOWED_FIELDS)
        self._validate_price_list(organization_id, data.get("price_list_id"))
        check_own_company(self.db, organization_id, data.get("billed_by_entity_id"))
        config = BillingConfigurationService(self.db).get_configuration(organization_id)
        self._enforce_required_fields(organization_id, data)
        self._check_tax_numbers(organization_id, data)
        # Resolve empty/missing currency to organization base currency
        raw_currency = (data.get("currency") or "").strip()
        if not raw_currency:
            data["currency"] = self._resolve_org_currency(organization_id)
        if not data.get("display_name"):
            data["display_name"] = data.get("company_name") or f"{data.get('first_name', '')} {data.get('last_name', '')}".strip() or "Unnamed Customer"
        if not data.get("customer_type"):
            data["customer_type"] = config.default_customer_type or CustomerType.BUSINESS
        self._apply_customer_defaults(config, data)
        manual_code = str(data.get("customer_code") or "").strip()
        self._validate_duplicate(
            organization_id,
            email=data.get("email"),
            code=manual_code or None,
        )
        self._enforce_creation_requirements(config, data)
        # A number is drawn only after every check passed, so a rejected
        # request never consumes one.
        data["customer_code"] = manual_code or self._next_customer_code(organization_id, config)
        # create_no_commit + log_no_commit + a single commit below makes the
        # customer row and its audit entry atomic: previously each was its
        # own commit, so a failure writing the audit row (e.g. a transient DB
        # error) still left the customer durably created while the request
        # itself surfaced as a 500 -- a partial-success/false-failure.
        customer = self.repo.create_no_commit(organization_id, **data)
        self.audit.log_no_commit(
            organization_id, created_by, BillingAuditAction.CREATE,
            "BillingCustomer", customer.id,
            new_values=_sanitize_audit_data(data),
        )
        try:
            safe_commit_and_refresh(self.db, customer)
        except IntegrityError:
            # Backstop for a concurrent create that took the same code between
            # the pre-check and the commit (uq_billing_customers_org_code).
            raise AlreadyExistsException("Customer", "customer_code")
        logger.info(f"[BILLING] Customer created: org={organization_id} id={customer.id}")
        from app.modules.notifications import in_app

        in_app.notify_and_commit(
            self.db, organization_id, in_app.CUSTOMER_CREATED,
            f"New customer {customer.display_name or customer.company_name}",
            customer.email or None, link=f"/billing/customers/{customer.id}",
            entity_type="customer", entity_id=customer.id,
        )
        return customer

    _TERMS_DAYS = {"due_on_receipt": 0, "net_7": 7, "net_10": 10, "net_15": 15, "net_30": 30, "net_45": 45, "net_60": 60, "net_90": 90}

    def _apply_customer_defaults(self, config, data: Dict[str, Any]) -> None:
        """Customer Settings defaults for anything the create request left
        blank: payment terms, credit limit (a positive default only), and
        credit days (the configured default, else the terms' day count)."""
        def blank(key):
            return data.get(key) in (None, "")

        if blank("payment_terms"):
            terms = getattr(config, "default_payment_terms", None)
            data["payment_terms"] = (getattr(terms, "value", terms) or "net_30")
        if blank("credit_limit"):
            limit = getattr(config, "credit_limit", None)
            if limit is not None and Decimal(str(limit)) > 0:
                data["credit_limit"] = limit
        if blank("credit_days"):
            extra = getattr(config, "customer_extra_settings", None) or {}
            days = extra.get("default_credit_days")
            if days in (None, ""):
                days = self._TERMS_DAYS.get(str(data.get("payment_terms")))
            if days not in (None, ""):
                data["credit_days"] = int(days)

    @staticmethod
    def _check_uk_vat_number(number: Optional[str], billing_country: Optional[str]) -> None:
        from app.modules.auth.country_currency import resolve_country_code

        try:
            validate_uk_vat_number(number, resolve_country_code(billing_country) if billing_country else None)
        except ValueError as exc:
            raise BadRequestException(str(exc))

    def _check_tax_numbers(self, organization_id: int, data: Dict[str, Any], customer: Optional[BillingCustomer] = None) -> None:
        """Item 381: a new or changed VAT number, ABN or GSTIN of a customer has to be right. A number that starts with GB or XI
        is a UK one wherever the customer is; without letters it is one when they are in the UK."""
        from app.core import company_numbers as numbers

        def now(key):
            return data[key] if key in data else getattr(customer, key, None)

        country = numbers.country_code(now("billing_country"))
        if data.get("vat_number"):
            text = str(data["vat_number"]).strip().upper()
            uk = text[:2] in ("GB", "XI") or (country == "GB" and text[:1].isdigit())
            data["vat_number"] = numbers.checked(self.db, organization_id, data["vat_number"], "GB" if uk else None,
                                                 old=getattr(customer, "vat_number", None))
        if data.get("gst_number"):
            data["gst_number"] = numbers.checked(self.db, organization_id, data["gst_number"], country or "IN",
                                                 old=getattr(customer, "gst_number", None))
        kind = now("tax_id_type")                     # the ABN box of an Australian customer is saved here, without a type
        if data.get("tax_id") and (numbers.type_is_checked(kind, country) if kind else country == "AU"):
            data["tax_id"] = numbers.checked(self.db, organization_id, data["tax_id"], country, old=getattr(customer, "tax_id", None))

    def update_customer(
        self, customer_id: int, organization_id: int, updated_by: int, **data: Any,
    ) -> BillingCustomer:
        clear_company = "billed_by_entity_id" in data and data["billed_by_entity_id"] is None
        data = filter_allowed(data, CUSTOMER_ALLOWED_FIELDS)
        if clear_company:
            data["billed_by_entity_id"] = None      # "Not chosen" can be chosen again
        self._validate_price_list(organization_id, data.get("price_list_id"))
        customer = self.repo.get_by_id(customer_id, organization_id)
        if data.get("billed_by_entity_id") != customer.billed_by_entity_id:
            check_own_company(self.db, organization_id, data.get("billed_by_entity_id"))
        self._enforce_required_fields(organization_id, data, current=customer)
        old_values = {
            "company_name": customer.company_name,
            "email": customer.email,
            "customer_code": customer.customer_code,
            "status": customer.status.value if customer.status else None,
        }
        if data.get("email") and data["email"] != customer.email:
            self._validate_duplicate(organization_id, email=data["email"], exclude_id=customer_id)
        if data.get("customer_code") and data["customer_code"] != customer.customer_code:
            self._validate_duplicate(organization_id, code=data["customer_code"], exclude_id=customer_id)
        # gst_number/pan: only strictly format-check when the value is
        # actually being changed. The frontend resends the customer's full
        # field set on every save, so unconditionally re-validating would
        # keep rejecting saves of unrelated fields on any customer whose
        # gst_number/pan predates this format check (e.g. bulk-imported data,
        # which never format-checks these) or was entered before validation
        # existed.
        for field_name, validator_fn in (("gst_number", validate_gst_format), ("pan", validate_pan_format)):
            if field_name not in data:
                continue
            existing_norm = (getattr(customer, field_name) or "").strip().upper()
            incoming_norm = (data[field_name] or "").strip().upper()
            if incoming_norm == existing_norm:
                data[field_name] = getattr(customer, field_name)
            else:
                try:
                    data[field_name] = validator_fn(data[field_name])
                except ValueError as exc:
                    raise BadRequestException(str(exc))
        if (data.get("vat_number") or "").strip() != (customer.vat_number or "").strip():       # only a changed number, as above
            self._check_uk_vat_number(data.get("vat_number"), data.get("billing_country", customer.billing_country))
        self._check_tax_numbers(organization_id, data, customer)
        updated = self.repo.update(customer_id, organization_id, **data)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.UPDATE,
            "BillingCustomer", customer_id,
            old_values=_sanitize_audit_data(old_values), new_values=_sanitize_audit_data(data),
        )
        return updated

    def get_customer(self, customer_id: int, organization_id: int) -> BillingCustomer:
        return self.repo.get_by_id(customer_id, organization_id)

    def credit_check(
        self, customer_id: int, organization_id: int, amount: Any = 0, currency: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Would `amount` (in `currency`) take this customer over their credit
        limit? Outstanding is the canonical figure (open invoices' balance,
        BillingMetrics.outstanding); everything is compared in the org's base
        currency. A credit limit of 0 / blank means NO limit.

        "block" is the Customer Setting "Block invoices over credit limit"
        (customer_extra_settings.block_invoices_over_credit_limit, default
        off): off -> a warning the admin can proceed past; on -> issuing the
        invoice is refused."""
        from app.modules.billing.services.metrics import BillingMetrics, build_currency_rates
        from app.modules.billing.services.settings_service import BillingConfigurationService
        from app.modules.billing.utils.currency_utils import format_amount, money_json, round_money

        config_service = BillingConfigurationService(self.db)
        customer = self.get_customer(customer_id, organization_id)
        limit = Decimal(str(customer.credit_limit or 0))
        config = config_service.get_configuration(organization_id)
        block = (getattr(config, "customer_extra_settings", None) or {}).get("block_invoices_over_credit_limit") is True
        base = config_service.get_default_currency(organization_id)
        result = {"has_limit": limit > 0, "over_limit": False, "block": block, "currency": base,
                  "credit_limit": None, "outstanding": None, "after": None, "message": None}
        if limit <= 0:
            return result
        rates = build_currency_rates(self.db, organization_id, base)

        def to_base(value, cur):
            return Decimal(str(value or 0)) * Decimal(str(rates.get((cur or base).upper(), 1.0)))

        limit_base = to_base(limit, customer.currency)
        outstanding = Decimal(str(BillingMetrics(self.db, organization_id, rates).outstanding(customer_id=customer_id)))
        after = outstanding + to_base(amount, currency or customer.currency)
        over = after > limit_base
        result.update({
            "over_limit": over,
            "credit_limit": money_json(limit_base, base),
            "outstanding": money_json(outstanding, base),
            "after": money_json(after, base),
        })
        if over:
            result["message"] = (
                f"{customer.display_name or customer.company_name} would owe {format_amount(after, base)} {base}, "
                f"over their credit limit of {format_amount(limit_base, base)} {base}"
                f" (currently owes {format_amount(outstanding, base)})."
            )
        return result

    def sync_outstanding_balance(self, customer_id: int, organization_id: int) -> BillingCustomer:
        """Recompute a customer's outstanding_balance from their live unpaid
        invoices. Shared by PaymentService.allocate_payment/deallocate_payment
        and CreditNoteService.apply_to_invoice — any operation that moves an
        invoice's balance_due must call this afterward to keep the customer's
        cached balance in sync.

        Uses the SAME aggregation as the dashboard (status filter + is_active
        + currency conversion to the org's base currency) so the cached value
        is always consistent with the org-wide outstanding figure (Issue 1)."""
        from app.modules.billing.models import Invoice
        from app.modules.billing.services.dashboard_service import BillingDashboardService
        customer = self.get_customer(customer_id, organization_id)
        from app.modules.billing.services.metrics import BillingMetrics
        outstanding = BillingMetrics(self.db, organization_id).outstanding(customer_id=customer_id)
        return self.repo.save(customer, outstanding_balance=Decimal(str(outstanding)))

    def get_customer_by_code(self, organization_id: int, code: str) -> Optional[BillingCustomer]:
        return self.repo.get_by_code(organization_id, code)

    def list_customers(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_type: Optional[str] = None,
        status: Optional[str] = None, sort_by: str = "company_name",
        sort_order: str = "asc", active_only: bool = True,
        country: Optional[str] = None, currency: Optional[str] = None,
        industry: Optional[str] = None, credit_limit_min: Optional[float] = None,
        credit_limit_max: Optional[float] = None,
        payment_terms: Optional[str] = None,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
        over_credit_limit: bool = False,
        include_inactive: bool = False,
    ) -> Dict[str, Any]:
        filters = {}
        # Deactivated/suspended customers have is_active=False. An explicit
        # status filter (e.g. ?status=inactive from the dashboard's Inactive
        # card) or include_inactive (the Customers page's "All") must look
        # past is_active, or those customers can never be listed at all.
        if include_inactive or status:
            active_only = False
        if over_credit_limit:
            # Same population as the dashboard KPI, which counts every
            # non-deleted customer -- including deactivated/suspended ones.
            active_only = False
        if customer_type:
            filters["customer_type"] = customer_type
        if status:
            filters["status"] = status
        if country:
            filters["billing_country"] = country
        if currency:
            filters["currency"] = currency
        if industry:
            filters["industry"] = industry
        if payment_terms:
            filters["payment_terms"] = payment_terms
        
        result = self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order, active_only=active_only,
            search_term=search_term,
            credit_limit_min=credit_limit_min,
            credit_limit_max=credit_limit_max,
            date_from=date_from,
            date_to=date_to,
            over_credit_limit=over_credit_limit,
            **filters,
        )

        return result

    def search_customers(self, organization_id: int, term: str, limit: int = 20) -> List[BillingCustomer]:
        result = self.repo.list_paginated(
            organization_id=organization_id,
            search_term=term,
            active_only=True,
            page=1,
            per_page=limit
        )
        return result.get("items", [])

    def activate_customer(self, customer_id: int, organization_id: int, updated_by: int) -> BillingCustomer:
        customer = self.repo.get_by_id(customer_id, organization_id)
        if customer.status == CustomerStatus.ACTIVE:
            raise BadRequestException("Customer is already active")
        customer = self.repo.save(customer, status=CustomerStatus.ACTIVE, is_active=True)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer_id)
        return customer

    def deactivate_customer(self, customer_id: int, organization_id: int, updated_by: int) -> BillingCustomer:
        customer = self.repo.get_by_id(customer_id, organization_id)
        if customer.status == CustomerStatus.INACTIVE:
            raise BadRequestException("Customer is already inactive")
        customer = self.repo.save(customer, status=CustomerStatus.INACTIVE, is_active=False)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer_id)
        return customer

    def suspend_customer(self, customer_id: int, organization_id: int, updated_by: int) -> BillingCustomer:
        customer = self.repo.get_by_id(customer_id, organization_id)
        customer = self.repo.save(customer, status=CustomerStatus.SUSPENDED, is_active=False)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer_id)
        return customer

    # ── Contacts ─────────────────────────────────────────────────────────

    def add_contact(self, organization_id: int, customer_id: int, created_by: int, **data: Any) -> CustomerContact:
        data = filter_allowed(data, CONTACT_ALLOWED_FIELDS)
        self.repo.get_by_id(customer_id, organization_id)
        contact = self.contact_repo.create(organization_id, customer_id=customer_id, **data)
        if data.get("is_primary"):
            # Exactly one primary per customer: the same rule set_primary
            # enforces. Creating a contact as primary used to leave the
            # previous primary flagged too.
            contact = self.contact_repo.set_primary(organization_id, contact.id)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "CustomerContact", contact.id)
        return contact

    def update_contact(self, customer_id: int, contact_id: int, organization_id: int, updated_by: int, **data: Any) -> CustomerContact:
        data = filter_allowed(data, CONTACT_ALLOWED_FIELDS)
        self.repo.get_by_id(customer_id, organization_id)
        contact = self.contact_repo.get_by_id_and_customer(contact_id, organization_id, customer_id)
        for field, value in data.items():
            if hasattr(contact, field) and value is not None:
                setattr(contact, field, value)
        safe_commit_and_refresh(self.db, contact)
        if data.get("is_primary") is True:
            # Same single-primary rule as set_primary. is_primary=False is
            # accepted as-is: it is how a primary ("starred") contact is
            # un-starred, leaving the customer with no primary contact.
            contact = self.contact_repo.set_primary(organization_id, contact.id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "CustomerContact", contact_id)
        return contact

    def remove_contact(self, customer_id: int, contact_id: int, organization_id: int, updated_by: int) -> None:
        self.repo.get_by_id(customer_id, organization_id)
        self.contact_repo.get_by_id_and_customer(contact_id, organization_id, customer_id)
        self.contact_repo.soft_delete(contact_id, organization_id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.DELETE, "CustomerContact", contact_id)

    def set_primary_contact(self, customer_id: int, contact_id: int, organization_id: int, updated_by: int) -> CustomerContact:
        self.repo.get_by_id(customer_id, organization_id)
        self.contact_repo.get_by_id_and_customer(contact_id, organization_id, customer_id)
        contact = self.contact_repo.set_primary(organization_id, contact_id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "CustomerContact", contact_id)
        return contact

    def list_contacts(self, organization_id: int, customer_id: int) -> List[CustomerContact]:
        self.repo.get_by_id(customer_id, organization_id)
        return self.contact_repo.list_by_customer(organization_id, customer_id)

    # ── Counts ──────────────────────────────────────────────────────────

    def count_customers(self, organization_id: int, active_only: bool = True) -> int:
        return self.repo.count(organization_id, active_only=active_only)

    def exists_by_email(self, organization_id: int, email: str) -> bool:
        return self.repo.exists(organization_id, email=email)

    # ── Hard Delete ───────────────────────────────────────────────────────

    def _customers_with_documents(self, organization_id: int, ids: List[int]) -> List[int]:
        """Customers that have any billing document (invoice of any status, quotation, payment, subscription,
        contract, credit note, debit note, refund). Permanent deletion is refused for them: the database's RESTRICT
        key is not a guard we can rely on (SQLite does not enforce it), and an issued document must never lose its
        customer. They are archived (deactivated) instead."""
        from app.modules.billing.debit_note_models import DebitNote
        from app.modules.billing.models import Contract, CreditNote, Invoice, Payment, Quotation, Refund, Subscription

        held = set()
        for model in (Invoice, Quotation, Payment, Subscription, Contract, CreditNote, Refund, DebitNote):
            held.update(cid for (cid,) in self.db.query(model.customer_id).filter(
                model.organization_id == organization_id, model.customer_id.in_(ids)).distinct())
        return sorted(held)

    def _refuse_if_documents(self, organization_id: int, ids: List[int]) -> None:
        held = self._customers_with_documents(organization_id, ids)
        if held:
            raise BadRequestException(
                f"Customers {held} have invoices or other billing documents and cannot be permanently deleted. "
                "Archive (deactivate) them instead; their documents stay intact."
            )

    def hard_delete_customer(self, customer_id: int, organization_id: int) -> None:
        self._refuse_if_documents(organization_id, [customer_id])
        self.repo.hard_delete(customer_id, organization_id)
        logger.info(f"[BILLING] Customer hard-deleted: org={organization_id} id={customer_id}")

    def restore_customer(self, customer_id: int, organization_id: int, updated_by: int) -> BillingCustomer:
        customer = self.repo.restore(customer_id, organization_id)
        if customer is None:
            raise NotFoundException("BillingCustomer", customer_id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer_id)
        logger.info(f"[BILLING] Customer restored: org={organization_id} id={customer_id}")
        return customer

    def bulk_delete_customers(self, organization_id: int, ids: List[int]) -> int:
        self._refuse_if_documents(organization_id, ids)
        # Customers holding recorded tax evidence (ZB-TAX-ARCH-001 Phase 2) are
        # retained: refuse clearly instead of failing on the RESTRICT foreign key.
        from app.modules.tax.models import CustomerExemptionCertificate, CustomerTaxAddress, CustomerTaxId

        held = set()
        for model in (CustomerTaxAddress, CustomerTaxId, CustomerExemptionCertificate):
            held.update(cid for (cid,) in self.db.query(model.customer_id).filter(
                model.organization_id == organization_id, model.customer_id.in_(ids)).distinct())
        if held:
            raise BadRequestException(
                f"Customers {sorted(held)} hold recorded tax evidence and cannot be permanently deleted; "
                "deactivate them instead."
            )
        deleted = self.repo.bulk_hard_delete(ids, organization_id)
        logger.info(f"[BILLING] Bulk hard-delete: org={organization_id} ids={ids} count={deleted}")
        return deleted

    # ── Import-template leftovers ─────────────────────────────────────────
    # Older imports saved the CSV template's "# Field: note" instruction lines
    # as customers (company "# Billing Country: ...", display name "IN"). The
    # importer now skips them; these two methods find and retire the rows that
    # were already saved. Retiring is a soft delete (status inactive,
    # deleted_at set) and a row with any billing document is left alone.

    def find_template_rows(self, organization_id: int) -> List[Dict[str, Any]]:
        from sqlalchemy import or_
        from app.modules.billing.models import (
            Contract, CreditNote, Invoice, Payment, Quotation, Refund, Subscription,
        )

        rows = (
            self.db.query(BillingCustomer)
            .filter(
                BillingCustomer.organization_id == organization_id,
                BillingCustomer.deleted_at.is_(None),
                or_(
                    BillingCustomer.company_name.like("#%"),
                    BillingCustomer.display_name.like("#%"),
                    BillingCustomer.company_name.like(" #%"),
                ),
            )
            .order_by(BillingCustomer.id)
            .all()
        )
        found = []
        for c in rows:
            linked = sum(
                self.db.query(model).filter(model.organization_id == organization_id, model.customer_id == c.id).count()
                for model in (Invoice, Quotation, Payment, Subscription, Contract, CreditNote, Refund)
            )
            found.append({
                "customer": c,
                "id": c.id,
                "code": c.customer_code,
                "company_name": c.company_name,
                "display_name": c.display_name,
                "status": getattr(c.status, "value", c.status),
                "linked_documents": linked,
            })
        return found

    def cleanup_template_rows(self, organization_id: int, apply: bool = False,
                              updated_by: Optional[int] = None) -> Dict[str, Any]:
        found = self.find_template_rows(organization_id)
        removed, skipped = [], []
        now = utc_now_naive()
        for row in found:
            if row["linked_documents"]:
                skipped.append(row)
                continue
            if apply:
                row["customer"].status = CustomerStatus.INACTIVE
                row["customer"].is_active = False
                row["customer"].deleted_at = now
            removed.append(row)
        if apply and removed:
            self.db.commit()
            if updated_by is not None:
                for row in removed:
                    self.audit.log(organization_id, updated_by, BillingAuditAction.DELETE, "BillingCustomer", row["id"])
            logger.info(f"[BILLING] Template-row cleanup: org={organization_id} removed={len(removed)} skipped={len(skipped)}")
        return {"found": found, "deactivated": removed, "skipped": skipped, "applied": apply}

    # ── Bulk Status Update ────────────────────────────────────────────────

    def bulk_update_status(self, organization_id: int, ids: List[int], status: str, updated_by: int) -> int:
        customers = self.repo.get_by_ids(ids, organization_id)
        now = datetime.now(timezone.utc)
        for customer in customers:
            self.repo._apply(customer, status=CustomerStatus(status))
            customer.updated_at = now
        safe_commit_and_refresh(self.db, *customers)
        for customer in customers:
            self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer.id)
        logger.info(f"[BILLING] Bulk status update: org={organization_id} status={status} count={len(customers)}")
        return len(customers)

    # ── Analytics ─────────────────────────────────────────────────────────

    def get_customer_analytics(self, organization_id: int, customer_id: int) -> Dict[str, Any]:
        from app.modules.billing.models import Invoice, Payment, Quotation, Contract, Subscription, CreditNote, Refund, PaymentAllocation
        from app.modules.billing.services.dashboard_service import BillingDashboardService
        customer = self.repo.get_by_id(customer_id, organization_id)

        # Live canonical figures (services/metrics.py), never the cached
        # customer.total_revenue column: billed revenue for this customer,
        # cleared payments, and the open balance -- the per-customer values
        # sum to the org-wide dashboard numbers.
        from app.modules.billing.services.metrics import BillingMetrics
        metrics = BillingMetrics(self.db, organization_id)
        total_revenue = metrics.billed_revenue(customer_id=customer_id)
        outstanding = metrics.outstanding(customer_id=customer_id)

        # All previously loaded every invoice/payment row for this customer
        # into Python, then walked a nested loop over `i.payment_allocations`
        # (an unloaded relationship) per paid invoice -- one extra query per
        # invoice (N+1) just to compute an average. Replaced with plain SQL
        # aggregates, matching the org-wide pattern already used in
        # get_kpi_data's avg_collection_days query.
        total_invoices = metrics.billed_count(customer_id=customer_id)
        total_paid = metrics.collected_revenue(customer_id=customer_id)
        avg_invoice = round(total_revenue / max(total_invoices, 1), 2)

        avg_payment_time_days = self.db.query(
            func.coalesce(func.avg(Payment.payment_date - Invoice.issue_date), 0)
        ).select_from(PaymentAllocation).join(
            Payment, PaymentAllocation.payment_id == Payment.id
        ).join(
            Invoice, PaymentAllocation.invoice_id == Invoice.id
        ).filter(
            Invoice.organization_id == organization_id,
            Invoice.customer_id == customer_id,
            Payment.status == "cleared",
            Payment.payment_date.isnot(None),
            Invoice.issue_date.isnot(None),
        ).scalar() or 0
        avg_payment_time = round(float(avg_payment_time_days), 1)

        open_quotations = self.db.query(func.count(Quotation.id)).filter(
            Quotation.organization_id == organization_id,
            Quotation.customer_id == customer_id,
            Quotation.status.in_(["draft", "sent"]),
        ).scalar() or 0
        
        active_contracts = self.db.query(func.count(Contract.id)).filter(
            Contract.organization_id == organization_id,
            Contract.customer_id == customer_id,
            Contract.status == "active",
        ).scalar() or 0
        
        active_subscriptions = self.db.query(func.count(Subscription.id)).filter(
            Subscription.organization_id == organization_id,
            Subscription.customer_id == customer_id,
            Subscription.status == "active",
        ).scalar() or 0
        
        credit_notes = self.db.query(func.coalesce(func.sum(CreditNote.total_amount), 0)).filter(
            CreditNote.organization_id == organization_id,
            CreditNote.customer_id == customer_id,
        ).scalar() or 0
        
        refunds = self.db.query(func.coalesce(func.sum(Refund.amount), 0)).filter(
            Refund.organization_id == organization_id,
            Refund.customer_id == customer_id,
            Refund.status == "completed",
        ).scalar() or 0
        
        return {
            "total_revenue": total_revenue,
            "total_invoices": total_invoices,
            "outstanding_balance": outstanding,
            "total_paid": total_paid,
            "avg_invoice_value": avg_invoice,
            "avg_payment_time_days": avg_payment_time,
            "open_quotations": open_quotations,
            "active_contracts": active_contracts,
            "active_subscriptions": active_subscriptions,
            "credit_notes_total": float(credit_notes),
            "refunds_total": float(refunds),
        }

    # ── Activity / Audit ──────────────────────────────────────────────────

    def get_customer_activity(self, organization_id: int, customer_id: int, limit: int = 100) -> List[Any]:
        from app.modules.billing.models import BillingAuditLog
        return self.db.query(BillingAuditLog).filter(
            BillingAuditLog.organization_id == organization_id,
            BillingAuditLog.entity_type == "BillingCustomer",
            BillingAuditLog.entity_id == customer_id,
        ).order_by(BillingAuditLog.timestamp.desc()).limit(limit).all()

    # ── Export ────────────────────────────────────────────────────────────

    def export_customers(self, organization_id: int, fmt: str = "json") -> List[BillingCustomer]:
        return self.repo.list_all(organization_id, active_only=False)

    # ── KPI Dashboard ─────────────────────────────────────────────────────

    def get_kpi_data(
        self,
        organization_id: int,
        period: str = "all_time",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.modules.billing.models import Invoice, Payment, Quotation, Subscription, Contract, CreditNote, Refund
        from app.modules.billing.services.dashboard_service import BillingDashboardService

        # This platform supports per-customer/per-invoice currency overrides
        # (see quote_service.py/invoice_service.py's currency precedence), so
        # an org can legitimately have Payments/Invoices/CreditNotes/Refunds
        # in more than one currency. A raw SUM() across all of them would
        # silently blend currencies into one meaningless number (e.g. add INR
        # and USD amounts together) -- convert every row to the org's base
        # currency first, the same real-exchange-rate approach already used
        # by get_outstanding_by_customer below and by invoice/payment repos'
        # dashboard aggregates.
        currency_rates = BillingDashboardService(self.db)._build_currency_rates(organization_id)

        def _rate_case(column):
            clauses = [(column == curr, rate) for curr, rate in currency_rates.items() if rate != 1.0]
            return case(*clauses, else_=1.0) if clauses else 1

        # created_at/updated_at are stored timezone-aware; keep `now` and the
        # parsed period bounds timezone-aware too so comparisons/filters against
        # those columns stay consistent instead of mixing naive and aware values.
        now = datetime.now(timezone.utc)
        period_end = None

        if date_from or date_to:
            # Custom range takes precedence over the named period bucket.
            try:
                period_start = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc) if date_from else None
            except ValueError:
                period_start = None
            try:
                period_end = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc) if date_to else None
            except ValueError:
                period_end = None
            if period_end:
                period_end = period_end.replace(hour=23, minute=59, second=59, microsecond=999999)
        # Compute period start based on filter
        elif period == "today":
            period_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "last_7_days":
            period_start = now - timedelta(days=7)
        elif period == "last_30_days":
            period_start = now - timedelta(days=30)
        elif period == "this_month":
            period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        elif period == "this_quarter":
            quarter_month = ((now.month - 1) // 3) * 3 + 1
            period_start = now.replace(month=quarter_month, day=1, hour=0, minute=0, second=0, microsecond=0)
        elif period == "this_year":
            period_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            period_start = None

        thirty_days_ago = now - timedelta(days=30)
        
        from app.modules.billing.repositories.customer import customer_counts

        counts = customer_counts(self.db, organization_id)  # the one definition, shared with the other dashboards
        total, active, inactive = counts["total"], counts["active"], counts["inactive"]
        
        # Soft-deleted customers are excluded, matching `total` above
        # (BaseRepository.count filters deleted_at): a deleted customer used to
        # still count as "new" and as "over credit limit".
        new_customers_30d = self.db.query(func.count(self.repo.model.id)).filter(
            self.repo.model.organization_id == organization_id,
            self.repo.model.deleted_at.is_(None),
            self.repo.model.created_at >= thirty_days_ago,
        ).scalar() or 0

        # This calendar month where the organization is; created_at is stored in UTC.
        month_start = org_now(self.db, organization_id).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        new_this_month = self.db.query(func.count(self.repo.model.id)).filter(
            self.repo.model.organization_id == organization_id,
            self.repo.model.deleted_at.is_(None),
            self.repo.model.created_at >= month_start.astimezone(timezone.utc),
        ).scalar() or 0
        
        customers_with_outstanding = self.db.query(func.count(func.distinct(Invoice.customer_id))).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.status.in_(["sent", "overdue", "partially_paid"]),
            Invoice.balance_due > 0,
        ).scalar() or 0
        
        customers_over_credit_limit = self.db.query(func.count(self.repo.model.id)).filter(
            self.repo.model.organization_id == organization_id,
            self.repo.model.deleted_at.is_(None),
            *over_credit_limit_conditions(),
        ).scalar() or 0
        
        # Revenue figures use the canonical definitions (services/metrics.py)
        # so this page agrees with the overview dashboard: total_revenue is
        # billed revenue, collected_revenue is cleared payments. Customer
        # status never filters them -- an inactive customer's history counts.
        from app.modules.billing.services.metrics import BillingMetrics, open_invoice_clause
        metrics = BillingMetrics(self.db, organization_id, currency_rates)
        rev_start = period_start.date() if period_start else None
        rev_end = period_end.date() if period_end else None
        total_revenue = metrics.billed_revenue()
        collected_revenue = metrics.collected_revenue()
        period_revenue = metrics.billed_revenue(rev_start, rev_end)
        period_collected = metrics.collected_revenue(rev_start, rev_end)

        total_customers_count = max(total, 1)
        avg_revenue_per_customer = round(total_revenue / total_customers_count, 2)
        
        outstanding = metrics.outstanding()

        paid_invoices = self.db.query(func.count(Invoice.id)).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.status == "paid",
        ).scalar() or 0
        total_invoices = metrics.billed_count()
        avg_invoice_value = round(total_revenue / max(total_invoices, 1), 2)

        # Period invoice figures use the same issue_date window as
        # period_revenue, so period_avg_invoice_value = revenue / invoices.
        period_total_invoices = metrics.billed_count(rev_start, rev_end)
        period_paid_q = self.db.query(func.count(Invoice.id)).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,
            Invoice.status == "paid",
        )
        if rev_start:
            period_paid_q = period_paid_q.filter(Invoice.issue_date >= rev_start)
        if rev_end:
            period_paid_q = period_paid_q.filter(Invoice.issue_date <= rev_end)
        period_paid_invoices = period_paid_q.scalar() or 0
        period_avg_invoice_value = round(period_revenue / max(period_total_invoices, 1), 2)

        # Period-filtered new customers
        new_customers_filter = [
            self.repo.model.organization_id == organization_id,
            self.repo.model.created_at >= (period_start or thirty_days_ago),
        ]
        if period_end:
            new_customers_filter.append(self.repo.model.created_at <= period_end)
        period_new_customers = self.db.query(func.count(self.repo.model.id)).filter(
            *new_customers_filter
        ).scalar() or 0
        
        open_quotations = self.db.query(func.count(Quotation.id)).filter(
            Quotation.organization_id == organization_id,
            Quotation.status.in_(["draft", "sent"]),
        ).scalar() or 0
        
        active_contracts = self.db.query(func.count(Contract.id)).filter(
            Contract.organization_id == organization_id,
            Contract.status == "active",
        ).scalar() or 0
        
        active_subscriptions = self.db.query(func.count(Subscription.id)).filter(
            Subscription.organization_id == organization_id,
            Subscription.status == "active",
        ).scalar() or 0
        
        credit_notes_total = float(self.db.query(func.coalesce(func.sum(CreditNote.total_amount * _rate_case(CreditNote.currency)), 0)).filter(
            CreditNote.organization_id == organization_id,
            CreditNote.status == "issued",
        ).scalar() or 0)

        refunds_total = float(self.db.query(func.coalesce(func.sum(Refund.amount * _rate_case(Refund.currency)), 0)).filter(
            Refund.organization_id == organization_id,
            Refund.status == "completed",
        ).scalar() or 0)
        
        revenue_by_customer = metrics.billed_by_customer(rev_start, rev_end, limit=10)
        status_rows = self.db.query(self.repo.model.status, func.count(self.repo.model.id)).filter(
            self.repo.model.organization_id == organization_id,
            self.repo.model.deleted_at.is_(None),
        ).group_by(self.repo.model.status).all()
        customers_by_status = {getattr(st, "value", st): int(n) for st, n in status_rows}
        # New customers per calendar month, last 12 months (empty months
        # included), over every non-deleted customer -- the Customer Reports
        # chart used to build this from the first 200 customers it listed.
        from app.modules.billing.services.metrics import monthly_totals
        new_customers_by_month = [
            {"month": p["month"], "count": p["count"]}
            for p in monthly_totals(
                self.db, self.repo.model.created_at, self.repo.model.id * 0,
                [self.repo.model.organization_id == organization_id, self.repo.model.deleted_at.is_(None)],
            )
        ]
        open_invoice_count = int(self.db.query(func.count(Invoice.id)).filter(
            Invoice.organization_id == organization_id, open_invoice_clause(),
        ).scalar() or 0)
        outstanding_by_customer = metrics.outstanding_by_customer()
        names = self._customer_names(organization_id, [r["customer_id"] for r in outstanding_by_customer])

        from app.modules.billing.models import PaymentAllocation
        avg_collection_days = self.db.query(
            func.coalesce(func.avg(Payment.payment_date - Invoice.issue_date), 0)
        ).select_from(PaymentAllocation).join(
            Payment, PaymentAllocation.payment_id == Payment.id
        ).join(
            Invoice, PaymentAllocation.invoice_id == Invoice.id
        ).filter(
            Payment.organization_id == organization_id,
            Payment.status == "cleared",
            Payment.payment_date.isnot(None),
            Invoice.issue_date.isnot(None),
        ).scalar() or 0
        
        return {
            "total_customers": total,
            "active_customers": active,
            "inactive_customers": inactive,
            "new_this_month": new_this_month,
            "new_customers_30d": new_customers_30d,
            "customers_with_outstanding_balance": customers_with_outstanding,
            "customers_over_credit_limit": customers_over_credit_limit,
            "total_revenue": total_revenue,
            "collected_revenue": collected_revenue,
            "period_revenue": period_revenue,
            "period_collected_revenue": period_collected,
            "avg_revenue_per_customer": avg_revenue_per_customer,
            "avg_collection_time_days": round(float(avg_collection_days), 1),
            "outstanding_balance": outstanding,
            "credit_utilization": round((outstanding / total_revenue * 100) if total_revenue else 0, 2),
            "avg_invoice_value": avg_invoice_value,
            "total_invoices": total_invoices,
            "paid_invoices": paid_invoices,
            "open_quotations": open_quotations,
            "active_contracts": active_contracts,
            "active_subscriptions": active_subscriptions,
            "credit_notes_total": credit_notes_total,
            "refunds_total": refunds_total,
            "period_total_invoices": period_total_invoices,
            "period_paid_invoices": period_paid_invoices,
            "period_avg_invoice_value": period_avg_invoice_value,
            "period_new_customers": period_new_customers,
            "revenue_by_customer": revenue_by_customer,
            "customers_by_status": customers_by_status,
            "new_customers_by_month": new_customers_by_month,
            "open_invoices": open_invoice_count,
            "overdue_invoices": metrics.overdue_count(),
            "overdue_amount": metrics.overdue(),
            "outstanding_by_customer": [
                {
                    "customer_id": r["customer_id"],
                    "customer_name": names.get(r["customer_id"], f"Customer #{r['customer_id']}"),
                    "outstanding": float(r["outstanding"]),
                }
                for r in outstanding_by_customer
            ],
        }

    def _customer_names(self, organization_id: int, ids) -> Dict[int, str]:
        ids = {i for i in ids if i}
        if not ids:
            return {}
        rows = self.db.query(self.repo.model.id, self.repo.model.display_name, self.repo.model.company_name).filter(
            self.repo.model.organization_id == organization_id, self.repo.model.id.in_(ids),
        ).all()
        return {cid: (display or company or f"Customer #{cid}") for cid, display, company in rows}

    def get_recent_activity(self, organization_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        """Real customer-facing events across all customers, newest first:
        invoice issued, payment received, quote accepted -- with the
        customer's display name and the event date."""
        from app.modules.billing.models import (
            Invoice, InvoiceStatus, InvoiceStatusHistory, Payment, PaymentStatus, Quotation,
        )

        events: List[Dict[str, Any]] = []
        issued = (
            self.db.query(InvoiceStatusHistory.created_at, Invoice)
            .join(Invoice, Invoice.id == InvoiceStatusHistory.invoice_id)
            .filter(
                InvoiceStatusHistory.organization_id == organization_id,
                InvoiceStatusHistory.to_status == InvoiceStatus.SENT,
                InvoiceStatusHistory.from_status == InvoiceStatus.DRAFT,
            )
            .order_by(InvoiceStatusHistory.created_at.desc()).limit(limit).all()
        )
        for at, inv in issued:
            events.append({"type": "invoice_issued", "at": at, "customer_id": inv.customer_id,
                           "reference": inv.invoice_number, "amount": float(inv.total_amount or 0),
                           "currency": inv.currency, "link": f"/billing/invoices/{inv.id}"})
        payments = (
            self.db.query(Payment)
            .filter(Payment.organization_id == organization_id, Payment.is_active == True,
                    Payment.status == PaymentStatus.CLEARED)
            .order_by(Payment.payment_date.desc(), Payment.id.desc()).limit(limit).all()
        )
        for pmt in payments:
            events.append({"type": "payment_received", "at": pmt.cleared_at or pmt.payment_date,
                           "customer_id": pmt.customer_id, "reference": pmt.payment_number,
                           "amount": float(pmt.amount or 0), "currency": pmt.currency,
                           "link": f"/billing/payments/{pmt.id}"})
        quotes = (
            self.db.query(Quotation)
            .filter(Quotation.organization_id == organization_id, Quotation.accepted_at.isnot(None))
            .order_by(Quotation.accepted_at.desc()).limit(limit).all()
        )
        for q in quotes:
            events.append({"type": "quote_accepted", "at": q.accepted_at, "customer_id": q.customer_id,
                           "reference": q.quote_number, "amount": float(q.total_amount or 0),
                           "currency": q.currency, "link": f"/billing/quotations/{q.id}"})

        def _key(e):
            at = e["at"]
            if at is None:
                return datetime.min.replace(tzinfo=timezone.utc)
            if not isinstance(at, datetime):
                at = datetime(at.year, at.month, at.day)
            return at if at.tzinfo else at.replace(tzinfo=timezone.utc)

        events.sort(key=_key, reverse=True)
        events = events[:limit]
        names = self._customer_names(organization_id, [e["customer_id"] for e in events])
        for e in events:
            e["customer_name"] = names.get(e["customer_id"], f"Customer #{e['customer_id']}")
            e["at"] = e["at"].isoformat() if e["at"] else None
        return events

    # ── Credit Balance ────────────────────────────────────────────────────

    def adjust_credit_balance(
        self, customer_id: int, organization_id: int, amount: Decimal,
        adj_type: str, reason: str, updated_by: int,
    ) -> Dict[str, Any]:
        customer = self.repo.get_by_id(customer_id, organization_id)
        from app.modules.billing.utils.currency_utils import round_money
        cur = customer.currency
        prev = round_money(customer.credit_balance or 0, cur)
        adj = round_money(amount, cur)                       # R2-15: the customer currency's minor units
        if adj_type == "increase":
            new_balance = prev + adj
        elif adj_type == "decrease":
            new_balance = prev - adj
            if new_balance < 0:
                raise BadRequestException("Credit balance cannot be negative")
        else:
            if adj < 0:
                raise BadRequestException("Adjusted balance cannot be negative")
            new_balance = adj
        self.repo.save(customer, credit_balance=new_balance)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "BillingCustomer", customer_id)
        return {
            "customer_id": customer_id,
            "previous_balance": money_json(prev, cur),
            "new_balance": money_json(customer.credit_balance, cur),
            "adjustment": money_json(adj, cur),
            "type": adj_type,
            "message": f"Credit balance {adj_type} of {adj} completed",
        }

    # ── Customer Documents ────────────────────────────────────────────────

    def list_documents(self, organization_id: int, customer_id: int) -> List[Any]:
        from app.modules.billing.repositories.document import CustomerDocumentRepository
        repo = CustomerDocumentRepository(self.db)
        self.repo.get_by_id(customer_id, organization_id)
        return repo.list_by_customer(organization_id, customer_id)

    def add_document(self, organization_id: int, customer_id: int, uploaded_by: int, **data: Any) -> Any:
        from app.modules.billing.repositories.document import CustomerDocumentRepository
        repo = CustomerDocumentRepository(self.db)
        self.repo.get_by_id(customer_id, organization_id)
        doc = repo.create(organization_id, customer_id=customer_id, uploaded_by=uploaded_by, **data)
        self.audit.log(organization_id, uploaded_by, BillingAuditAction.CREATE, "CustomerDocument", doc.id)
        return doc

    def delete_document(self, document_id: int, customer_id: int, organization_id: int) -> None:
        from app.modules.billing.repositories.document import CustomerDocumentRepository
        repo = CustomerDocumentRepository(self.db)
        self.repo.get_by_id(customer_id, organization_id)
        repo.hard_delete(document_id, organization_id)

    # ── Customer Notes ────────────────────────────────────────────────────

    def list_notes(self, organization_id: int, customer_id: int) -> List[Any]:
        from app.modules.billing.repositories.notes import CustomerNoteRepository
        repo = CustomerNoteRepository(self.db)
        self.repo.get_by_id(customer_id, organization_id)
        return repo.list_by_customer(organization_id, customer_id)

    def add_note(self, organization_id: int, customer_id: int, created_by: int, **data: Any) -> Any:
        from app.modules.billing.repositories.notes import CustomerNoteRepository
        repo = CustomerNoteRepository(self.db)
        self.repo.get_by_id(customer_id, organization_id)
        note = repo.create(organization_id, customer_id=customer_id, created_by=created_by, **data)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "CustomerNote", note.id)
        return note

    def update_note(self, note_id: int, customer_id: int, organization_id: int, updated_by: int, **data: Any) -> Any:
        from app.modules.billing.repositories.notes import CustomerNoteRepository
        repo = CustomerNoteRepository(self.db)
        note = repo.get_by_id(note_id, organization_id)
        for field, value in data.items():
            if hasattr(note, field) and value is not None:
                setattr(note, field, value)
        note.updated_by = updated_by
        safe_commit_and_refresh(self.db, note)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "CustomerNote", note_id)
        return note

    def delete_note(self, note_id: int, customer_id: int, organization_id: int) -> None:
        from app.modules.billing.repositories.notes import CustomerNoteRepository
        repo = CustomerNoteRepository(self.db)
        repo.hard_delete(note_id, organization_id)

    # ── Customer Statement ────────────────────────────────────────────────

    def generate_statement(
        self, customer_id: int, organization_id: int,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        from app.modules.billing.models import Invoice, PaymentAllocation, CreditNote
        customer = self.repo.get_by_id(customer_id, organization_id)
        invoices = self.db.query(Invoice).filter(
            Invoice.organization_id == organization_id,
            Invoice.customer_id == customer_id,
            Invoice.is_active == True,
        ).order_by(Invoice.issue_date.asc()).all()

        credit_notes = self.db.query(CreditNote).filter(
            CreditNote.organization_id == organization_id,
            CreditNote.customer_id == customer_id,
            CreditNote.status == "issued",
        ).order_by(CreditNote.issue_date.asc()).all()

        period_invoices = []
        total_invoiced = Decimal("0")
        total_paid = Decimal("0")
        total_credited = Decimal("0")

        for inv in invoices:
            inv_allocations = self.db.query(PaymentAllocation).filter(
                PaymentAllocation.invoice_id == inv.id,
                PaymentAllocation.organization_id == organization_id,
            ).all()
            inv_paid = sum(Decimal(str(a.amount)) for a in inv_allocations)
            total_invoiced += inv.total_amount
            total_paid += inv_paid
            period_invoices.append({
                "invoice_id": inv.id,
                "invoice_number": inv.invoice_number,
                "issue_date": inv.issue_date.isoformat(),
                "due_date": inv.due_date.isoformat() if inv.due_date else None,
                "total_amount": float(inv.total_amount),
                "paid_amount": float(inv_paid),
                "balance_due": float(inv.balance_due),
                "status": inv.status.value,
            })

        for cn in credit_notes:
            total_credited += cn.total_amount

        closing_balance = float(
            sum(i.balance_due for i in invoices if i.status not in ("paid", "cancelled", "refunded"))
        )

        return {
            "customer_id": customer_id,
            "customer_name": customer.display_name or customer.company_name,
            "customer_code": customer.customer_code,
            "currency": customer.currency or self._resolve_org_currency(organization_id),
            "date_from": date_from,
            "date_to": date_to,
            "opening_balance": float(customer.outstanding_balance or 0),
            "closing_balance": closing_balance,
            "total_invoiced": float(total_invoiced),
            "total_paid": float(total_paid),
            "total_credited": float(total_credited),
            "invoices": period_invoices,
        }

    # ── Import ────────────────────────────────────────────────────────────

    def import_customers(self, organization_id: int, created_by: int, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        from sqlalchemy.exc import IntegrityError
        import csv, io, json
        
        parsed_items = []
        for item in items:
            if isinstance(item, str):
                try:
                    item = json.loads(item)
                except (json.JSONDecodeError, TypeError):
                    skipped = 1
                    return {"success": False, "imported": 0, "skipped": 1, "errors": [f"Invalid JSON in import: {item[:100]}"]}
            if isinstance(item, dict):
                parsed_items.append(item)
            elif hasattr(item, "read"):
                content = item.read()
                if isinstance(content, bytes):
                    content = content.decode("utf-8-sig")
                try:
                    from app.modules.billing.services.import_rows import is_comment_row

                    reader = csv.DictReader(io.StringIO(content))
                    for row in reader:
                        if is_comment_row(row.values()):
                            continue  # template instruction line ("# Field: note"), never a customer
                        parsed_items.append({k.strip(): v.strip() for k, v in row.items() if k and v})
                except Exception:
                    try:
                        parsed_items = json.loads(content)
                        if isinstance(parsed_items, dict):
                            parsed_items = [parsed_items]
                    except (json.JSONDecodeError, TypeError):
                        pass
        
        from app.modules.commercial.entitlement_enforcement import customer_capacity

        imported = 0
        skipped = 0
        errors = []
        seen_codes = set()
        remaining, limit_message = customer_capacity(self.db, organization_id)
        
        for idx, item in enumerate(parsed_items):
            try:
                data = filter_allowed(item, CUSTOMER_ALLOWED_FIELDS)
                if not data.get("customer_code") or not data.get("company_name"):
                    skipped += 1
                    errors.append(f"Row {idx + 1}: Missing customer_code or company_name")
                    continue
                code = data["customer_code"]
                if code in seen_codes:
                    skipped += 1
                    errors.append(f"Row {idx + 1}: Duplicate customer_code in import: {code}")
                    continue
                existing = self.repo.get_first(organization_id, customer_code=code)
                if existing:
                    skipped += 1
                    errors.append(f"Row {idx + 1}: Duplicate customer_code: {code}")
                    continue
                if data.get("email"):
                    email_exists = self.repo.get_first(organization_id, email=data["email"])
                    if email_exists:
                        skipped += 1
                        errors.append(f"Row {idx + 1}: Duplicate email: {data['email']}")
                        continue
                # Same name rule as CustomerCreate (BUG-14); this path writes the model directly.
                emoji_fields = [label for field, label in (
                    ("company_name", "Company name"), ("display_name", "Display name"),
                    ("legal_name", "Legal name"), ("first_name", "First name"), ("last_name", "Last name"),
                ) if isinstance(data.get(field), str) and contains_emoji(data[field])]
                if emoji_fields:
                    skipped += 1
                    errors.append(f"Row {idx + 1}: {', '.join(emoji_fields)} can't contain emojis")
                    continue
                if not data.get("display_name"):
                    data["display_name"] = data["company_name"]
                if not data.get("currency"):
                    from app.modules.billing.repositories.settings import BillingConfigurationRepository
                    cfg_repo = BillingConfigurationRepository(self.db)
                    config = cfg_repo.get_by_organization(organization_id)
                    data["currency"] = config.base_currency.value if config and config.base_currency else "USD"
                if remaining is not None and remaining <= 0:
                    skipped += 1
                    errors.append(f"Row {idx + 1}: {limit_message}")
                    continue
                seen_codes.add(code)
                self.repo.create(organization_id, **data)
                imported += 1
                if remaining is not None:
                    remaining -= 1
            except (IntegrityError, ValueError, TypeError, AlreadyExistsException) as e:
                self.db.rollback()
                skipped += 1
                errors.append(str(e)[:200])
                logger.warning(f"[BILLING] Import row {idx + 1} skipped: {e}")
            except Exception as e:
                self.db.rollback()
                skipped += 1
                errors.append(f"Row {idx + 1}: {str(e)[:200]}")
                logger.error(f"[BILLING] Import unexpected error row {idx + 1}: {e}", exc_info=True)
        if imported:
            self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "BillingCustomer", 0)
        return {"success": len(errors) == 0, "imported": imported, "skipped": skipped, "errors": errors}
