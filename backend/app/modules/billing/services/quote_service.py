from app.core.time_utils import utc_now_naive
import base64
import hashlib
import hmac
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union

from sqlalchemy.orm import Session

from app.config import settings
from app.core.security import signing_secret
from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    NotFoundException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    InvoiceType,
    PriceSource,
    PricingPlan,
    Product,
    QuoteStatus,
    Quotation,
    QuotationItem,
    TaxRate,
)
from app.modules.billing.repositories.sales import (
    QuotationItemRepository,
    QuotationRepository,
)
from app.modules.billing.services.issuing_company import issuer_branding
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.calculation_service import CalculationService
from app.modules.billing.services.base import safe_commit_and_refresh, filter_allowed
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.billing.utils.currency_guard import assert_currency_supported
from app.modules.billing.utils.currency_utils import VALID_CURRENCY_CODES, format_amount, round_money, convert_amount
from app.services.email_service import send_quote_email

logger = logging.getLogger("zoiko_billing")

QUOTE_ALLOWED_FIELDS = {
    "customer_id", "quote_number", "valid_until",
    "discount_percentage", "currency", "notes",
    "terms", "status", "quote_version", "subject",
    "seller_entity_id",
}
ITEM_ALLOWED_FIELDS = {
    "quotation_id", "line_number", "description", "quantity",
    "unit_price", "discount_percentage", "tax_percentage",
    "total_amount", "discount_amount", "tax_amount", "product_id",
    "is_tax_inclusive",
    "pricing_plan_id", "price_source", "base_price", "resolved_price",
    "resolved_price_type",
    "original_currency", "original_amount", "exchange_rate",
    "quote_currency", "converted_amount", "tax_rate_id", "pricing_details",
}


class QuoteService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = QuotationRepository(db)
        self.item_repo = QuotationItemRepository(db)
        self.customer_service = CustomerService(db)
        self.audit = BillingAuditService(db)
        self.config_service = BillingConfigurationService(db)
        self.exchange_rate_service = ExchangeRateService(db)

    # ── Quotation Settings (quotation_extra_settings blob) ────────────────

    def get_quotation_prefs(self, organization_id: int) -> Dict[str, Any]:
        """Effective Quotation Settings with defaults applied. Customer
        acceptance is required unless the org explicitly turns it off, which
        is the behaviour quotes always had."""
        try:
            config = self.config_service.repo.get_by_organization(organization_id)
        except Exception:
            config = None
        raw = dict(getattr(config, "quotation_extra_settings", None) or {}) if config else {}
        return {
            "require_customer_acceptance": raw.get("require_customer_acceptance", True) is not False,
            "discount_approval_threshold": raw.get("discount_approval_threshold"),
            "expiry_reminder_days": raw.get("expiry_reminder_days"),
        }

    VERSION_HEADER_FIELDS = (
        "subject", "subtotal", "discount_percentage", "discount_amount", "tax_amount", "total_amount",
        "currency", "valid_until", "notes", "terms", "status",
    )
    VERSION_ITEM_FIELDS = (
        "line_number", "product_id", "description", "quantity", "unit_price", "discount_percentage",
        "discount_amount", "tax_percentage", "tax_amount", "total_amount",
    )

    def _record_version(self, quote: Quotation, actor_id: Optional[int], reason: str) -> None:
        """Quotation Settings -> Version History: with it on, the state a quote is in BEFORE each edit is
        saved as a numbered version and the quote's version number moves up. Off (the default): nothing."""
        from app.modules.billing.models import QuotationVersion
        from app.modules.billing.services import org_settings

        config = self.config_service.repo.get_by_organization(quote.organization_id)
        if not org_settings.quote_version_history(config):
            return

        def plain(value):
            value = getattr(value, "value", value)
            if isinstance(value, Decimal):
                return str(value)
            return value.isoformat() if hasattr(value, "isoformat") else value

        number = int(quote.quote_version or 1)
        snapshot = {
            "header": {f: plain(getattr(quote, f, None)) for f in self.VERSION_HEADER_FIELDS},
            "items": [{f: plain(getattr(i, f, None)) for f in self.VERSION_ITEM_FIELDS}
                      for i in (quote.items or [])],
        }
        self.db.add(QuotationVersion(
            organization_id=quote.organization_id, quotation_id=quote.id, version_number=number,
            snapshot=snapshot, reason=reason, created_by=actor_id,
        ))
        quote.quote_version = number + 1
        self.db.flush()

    def list_versions(self, quote_id: int, organization_id: int) -> List[Dict[str, Any]]:
        from app.modules.billing.models import QuotationVersion

        self.repo.get_by_id(quote_id, organization_id)
        rows = (self.db.query(QuotationVersion)
                .filter(QuotationVersion.quotation_id == quote_id, QuotationVersion.organization_id == organization_id)
                .order_by(QuotationVersion.version_number.desc()).all())
        return [{"version_number": r.version_number, "reason": r.reason, "created_by": r.created_by,
                 "created_at": r.created_at.isoformat() if r.created_at else None, "snapshot": r.snapshot}
                for r in rows]

    def _generate_quote_number(self, organization_id: int) -> str:
        """Next quote number from the org's prefix + Quote Number Format +
        sequence reset, via the concurrency-safe per-org sequence table. Skips
        any number already taken by a manually typed quote."""
        from app.modules.billing.models import NumberFormat, SequenceReset
        from app.modules.billing.services.document_sequence import DocumentSequenceService

        config = self.config_service.get_configuration(organization_id)
        prefix = config.quote_prefix or "QTE-"
        fmt = config.quote_number_format or NumberFormat.PREFIX_YYYY_SEQ
        reset = config.quote_sequence_reset or SequenceReset.ANNUALLY
        seq = DocumentSequenceService(self.db)
        for _ in range(25):
            number = seq.next_number(organization_id, "quote", prefix, fmt, reset)
            if not self.repo.exists(organization_id, quote_number=number):
                return number
        raise BadRequestException("Could not generate a unique quotation number. Please try again.")

    @staticmethod
    def max_discount_percentage(quote: Quotation) -> Decimal:
        """Highest discount on the quote, as a percentage: the header discount
        and every line's discount (percentage or amount-based)."""
        highest = Decimal(str(quote.discount_percentage or 0))
        for item in quote.items or []:
            pct = Decimal(str(getattr(item, "discount_percentage", None) or 0))
            gross = Decimal(str(item.quantity or 0)) * Decimal(str(item.unit_price or 0))
            amount = Decimal(str(getattr(item, "discount_amount", None) or 0))
            if gross > 0 and amount > 0:
                pct = max(pct, amount / gross * Decimal("100"))
            highest = max(highest, pct)
        return highest

    def create_quote(
        self, organization_id: int, created_by: int, customer_id: int,
        quote_number: Optional[str] = None, **data: Any,
    ) -> Quotation:
        data = filter_allowed(data, QUOTE_ALLOWED_FIELDS)
        customer = self.customer_service.get_customer(customer_id, organization_id)
        quote_number = (quote_number or "").strip() or self._generate_quote_number(organization_id)
        if self.repo.exists(organization_id, quote_number=quote_number):
            raise AlreadyExistsException("Quotation", "quote_number")
        # Currency: explicit > customer's own currency > org default -- same
        # precedence already used for invoices/contracts/subscriptions. Never
        # silently falls through to the Quotation.currency column's own USD
        # default when the client omits it.
        from app.modules.billing.services import org_settings
        data["currency"] = (
            data.get("currency") or customer.currency
            or org_settings.quote_default_currency(self.config_service.repo.get_by_organization(organization_id))
            or self.config_service.get_default_currency(organization_id)
        )
        assert_currency_supported(data["currency"], "quotes")
        # Issuing seller entity (ZB-TAX-ARCH-001 Phase 2), resolved exactly as
        # for invoices: the tenant's own active entity, or its default.
        from app.modules.tax.legal_entity_service import LegalEntityService

        data["seller_entity_id"] = (
            LegalEntityService(self.db).resolve_issuing_entity(organization_id, data["seller_entity_id"])
            if data.get("seller_entity_id") is not None
            else LegalEntityService(self.db).default_issuing_entity(organization_id, customer)
        ).id
        # Quotation Settings defaults for what the request left blank:
        # default terms and validity (quotation_extra_settings.default_validity_days,
        # 30 when unset).
        config = self.config_service.get_configuration(organization_id)
        if not (data.get("terms") or "").strip() and getattr(config, "quote_terms_and_conditions", None):
            data["terms"] = config.quote_terms_and_conditions
        if not data.get("valid_until"):
            extra = getattr(config, "quotation_extra_settings", None) or {}
            try:
                days = int(extra.get("default_validity_days") or 30)
            except (TypeError, ValueError):
                days = 30
            data["valid_until"] = date.today() + timedelta(days=max(days, 1))
        quote = self.repo.create(
            organization_id,
            customer_id=customer_id, quote_number=quote_number,
            status=QuoteStatus.DRAFT, **data,
        )
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Quotation", quote.id, new_values=data)
        return quote

    def update_quote(self, quote_id: int, organization_id: int, updated_by: int, **data: Any) -> Quotation:
        data = filter_allowed(data, QUOTE_ALLOWED_FIELDS)
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can be edited")
        self._record_version(quote, updated_by, "quote edited")
        if "seller_entity_id" in data:
            from app.modules.tax.legal_entity_service import LegalEntityService

            data["seller_entity_id"] = LegalEntityService(self.db).resolve_issuing_entity(
                organization_id, data["seller_entity_id"],
            ).id
        updated = self.repo.update(quote_id, organization_id, **data)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Quotation", quote_id)
        return updated

    def get_quote(self, quote_id: int, organization_id: int) -> Quotation:
        return self.repo.get_by_id(quote_id, organization_id)

    def get_quote_by_number(self, organization_id: int, number: str) -> Optional[Quotation]:
        return self.repo.get_by_number(organization_id, number)

    def list_quotes(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        status: Optional[str] = None, sort_by: Optional[str] = None,
        sort_order: str = "desc", date_from=None, date_to=None,
    ) -> Dict[str, Any]:
        return self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, customer_id=customer_id, status=status,
            date_from=date_from, date_to=date_to,
        )

    def get_quotation_summary(self, organization_id: int) -> Dict[str, Any]:
        """KPI tiles for the quotations list page, computed over the full
        org dataset -- not just whatever page of results the list endpoint
        happens to be returning.

        Batch 7 BUG-06: the "Pipeline Value" tile covers PIPELINE_STATUSES
        only and never sums different currencies together:
          * totals_by_currency -- [{currency, total, count}] for the pipeline,
            the org's default currency first, then ISO codes A-Z, then
            "Unknown" (missing / invalid codes) last. total is a 2-dp string.
          * pipeline_value -- the pipeline total when it is in exactly one
            valid currency (0 when empty), otherwise None -- including when
            the only bucket is "Unknown" (an amount with no valid currency).
          * total_value (kept for compatibility) -- the lifetime total over
            every status, populated only when all quotations share one
            currency, otherwise None.
        """
        summary = self.repo.get_summary_stats(organization_id)
        try:
            default_currency = self.config_service.get_default_currency(organization_id)
        except Exception:
            default_currency = None

        pipeline = self._currency_buckets(
            self.repo.get_totals_by_currency(organization_id, self.PIPELINE_STATUSES),
            default_currency,
        )
        lifetime = self._currency_buckets(
            self.repo.get_totals_by_currency(organization_id), default_currency,
        )
        summary["pipeline_statuses"] = list(self.PIPELINE_STATUSES)
        summary["default_currency"] = default_currency
        summary["totals_by_currency"] = pipeline
        if not pipeline:
            summary["pipeline_value"] = 0
        elif len(pipeline) == 1 and pipeline[0]["currency"] != self.UNKNOWN_CURRENCY:
            summary["pipeline_value"] = float(pipeline[0]["total"])
        else:
            summary["pipeline_value"] = None
        if len(lifetime) > 1:
            summary["total_value"] = None
        summary.update(self._quote_outcome_metrics(organization_id, summary))
        return summary

    def _quote_outcome_metrics(self, organization_id: int, summary: Dict[str, Any]) -> Dict[str, Any]:
        """Server-side quotation KPIs, in the org's base currency.

        acceptance_rate  won / decided, where won = accepted + converted and
                         decided = won + rejected + expired. Quotes still sent
                         or in draft are undecided and do not count against it.
        won_value        quoted total of accepted + converted quotes.
        quoted_value     quoted total of every quote except cancelled.
        converted_value  billed revenue (services/metrics.py definition) of
                         invoices created from quotes -- revenue, not quoted value.
        """
        from sqlalchemy import func as _f

        from app.modules.billing.models import Invoice
        from app.modules.billing.services.metrics import BillingMetrics, billed_invoice_clause, rate_case

        metrics = BillingMetrics(self.db, organization_id)
        q_rate = rate_case(Quotation.currency, metrics.currency_rates)

        def quoted(statuses):
            return float(self.db.query(_f.coalesce(_f.sum(Quotation.total_amount * q_rate), 0)).filter(
                Quotation.organization_id == organization_id, Quotation.is_active == True,  # noqa: E712
                Quotation.status.in_(statuses),
            ).scalar() or 0)

        won = int(summary.get("accepted_count", 0)) + int(summary.get("converted_count", 0))
        decided = won + int(summary.get("rejected_count", 0)) + int(summary.get("expired_count", 0))
        converted_value = float(self.db.query(
            _f.coalesce(_f.sum(Invoice.total_amount * rate_case(Invoice.currency, metrics.currency_rates)), 0)
        ).filter(
            Invoice.organization_id == organization_id, Invoice.quotation_id.isnot(None), billed_invoice_clause(),
        ).scalar() or 0)
        return {
            "won_count": won,
            "decided_count": decided,
            "acceptance_rate": round(won / decided * 100, 1) if decided else 0.0,
            "won_value": quoted(["accepted", "converted"]),
            "quoted_value": quoted(["draft", "sent", "accepted", "rejected", "converted", "expired"]),
            "converted_value": converted_value,
        }

    PIPELINE_STATUSES = (QuoteStatus.DRAFT.value, QuoteStatus.SENT.value, QuoteStatus.ACCEPTED.value)
    UNKNOWN_CURRENCY = "Unknown"

    @classmethod
    def _currency_buckets(cls, rows, default_currency: Optional[str]) -> List[Dict[str, Any]]:
        totals: Dict[str, Decimal] = {}
        counts: Dict[str, int] = {}
        for currency, total, count in rows:
            code = (currency or "").strip().upper()
            if code not in VALID_CURRENCY_CODES:
                code = cls.UNKNOWN_CURRENCY
            totals[code] = totals.get(code, Decimal("0")) + Decimal(str(total or 0))
            counts[code] = counts.get(code, 0) + int(count or 0)

        def order(code):
            if code == cls.UNKNOWN_CURRENCY:
                return (2, code)
            return (0, code) if code == default_currency else (1, code)

        return [
            {"currency": code, "total": str(round_money(totals[code])), "count": counts[code]}
            for code in sorted(totals, key=order)
        ]

    # ── Items ─────────────────────────────────────────────────────────────

    def _validate_tax_rate_ownership(self, organization_id: int, tax_rate_id: Optional[int]) -> None:
        """A client-supplied tax_rate_id must belong to this organization --
        never trust it blindly (same org-scoped-or-reject principle as every
        other cross-tenant guard in this codebase)."""
        if tax_rate_id is None:
            return
        owned = self.db.query(TaxRate).filter(
            TaxRate.id == tax_rate_id, TaxRate.organization_id == organization_id,
        ).first()
        if owned is None:
            raise BadRequestException("Invalid tax rate.")

    def _resolve_item_fields(
        self, quote: Quotation, organization_id: int, data: Dict[str, Any]
    ) -> str:
        """Apply product pricing resolution to one item payload and return the
        effective price semantics. Shared by add_item and bulk_add_items so
        single and batched adds stay byte-for-byte identical."""
        price_semantics = "unit"
        product_id = data.get("product_id")
        if product_id is not None:
            price_source = (data.get("price_source") or "").lower()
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
                data["price_source"] = PriceSource.NEGOTIATED.value
            elif quote.status == QuoteStatus.DRAFT:
                # The pricing engine (precedence, currency pricing, rules,
                # discounts) prices the line in the quote's currency.
                from app.modules.billing.services.pricing_engine import PricingEngine

                quote_currency = quote.currency or self.config_service.get_default_currency(organization_id)
                discount_code = data.pop("discount_code", None)
                priced = PricingEngine(self.db).apply_to_line_data(
                    organization_id, data, quote_currency, quote.customer_id,
                    discount_codes=[discount_code] if discount_code else None,
                )
                price_semantics = priced.resolved_price_type or "unit"
                data["quote_currency"] = quote_currency
                data["converted_amount"] = priced.unit_price
        if not data.get("line_number"):
            existing_lines = [item.line_number for item in (quote.items or []) if item.line_number is not None]
            data["line_number"] = (max(existing_lines) + 1) if existing_lines else 1
        # Tax is decided on the quote: a line without a rate gets the
        # product's / org default rate (services/line_tax.py).
        from app.modules.billing.services.line_tax import apply_default_line_tax
        apply_default_line_tax(self.db, organization_id, data,
                               quote.currency or self.config_service.get_default_currency(organization_id))
        return price_semantics

    def _compute_item_amounts(
        self, quote: Quotation, data: Dict[str, Any], price_semantics: str,
    ) -> Dict[str, Any]:
        qty = Decimal(str(data.get("quantity", 1)))
        price = Decimal(str(data.get("unit_price", 0)))
        disc_pct = Decimal(str(data.get("discount_percentage", 0)))
        tax_pct = Decimal(str(data.get("tax_percentage", 0)))
        calc = CalculationService.calculate_line_item(qty, price, disc_pct, Decimal("0"), tax_pct, Decimal("1.0"), is_tax_inclusive=data.get("is_tax_inclusive", False), price_semantics=price_semantics)
        quote_currency = quote.currency or self.config_service.get_default_currency(quote.organization_id)
        data["discount_amount"] = round_money(calc["original_discount"], quote_currency)
        data["tax_amount"] = round_money(calc["original_tax_amount"], quote_currency)
        data["total_amount"] = round_money(calc["original_line_total"], quote_currency)
        return data

    def add_item(self, quote_id: int, organization_id: int, **data: Any) -> QuotationItem:
        data = filter_allowed(data, ITEM_ALLOWED_FIELDS)
        self._validate_tax_rate_ownership(organization_id, data.get("tax_rate_id"))
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can have items added")
        self._record_version(quote, None, "item added")
        price_semantics = self._resolve_item_fields(quote, organization_id, data)
        self._compute_item_amounts(quote, data, price_semantics)
        item = self.item_repo.create(organization_id, quotation_id=quote_id, **data)
        self.recalculate_quote(quote_id, organization_id)
        return item

    def bulk_add_items(
        self, quote_id: int, organization_id: int, items: List[Dict[str, Any]],
    ) -> List[QuotationItem]:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can have items added")
        if not items:
            return []
        self._record_version(quote, None, "items added")
        prepared: List[Dict[str, Any]] = []
        for item in items:
            data = filter_allowed(item, ITEM_ALLOWED_FIELDS)
            self._validate_tax_rate_ownership(organization_id, data.get("tax_rate_id"))
            price_semantics = self._resolve_item_fields(quote, organization_id, data)
            self._compute_item_amounts(quote, data, price_semantics)
            prepared.append(data)
        result = self.item_repo.bulk_create_for_quotation(organization_id, quote_id, prepared)
        self.recalculate_quote(quote_id, organization_id)
        return result
        price = Decimal(str(data.get("unit_price", 0)))
        disc_pct = Decimal(str(data.get("discount_percentage", 0)))
        tax_pct = Decimal(str(data.get("tax_percentage", 0)))
        calc = CalculationService.calculate_line_item(qty, price, disc_pct, Decimal("0"), tax_pct, Decimal("1.0"), is_tax_inclusive=data.get("is_tax_inclusive", False), price_semantics=price_semantics)
        quote_currency = quote.currency or self.config_service.get_default_currency(organization_id)
        data["discount_amount"] = round_money(calc["original_discount"], quote_currency)
        data["tax_amount"] = round_money(calc["original_tax_amount"], quote_currency)
        data["total_amount"] = round_money(calc["original_line_total"], quote_currency)
        return self.item_repo.create(organization_id, quotation_id=quote_id, **data)

    def update_item(self, quote_id: int, item_id: int, organization_id: int, **data: Any) -> QuotationItem:
        data = filter_allowed(data, ITEM_ALLOWED_FIELDS - {"quotation_id", "total_amount", "discount_amount", "tax_amount"})
        self._validate_tax_rate_ownership(organization_id, data.get("tax_rate_id"))
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can have items modified")
        self._record_version(quote, None, "item changed")
        item = self.item_repo.get_by_id(item_id, organization_id)
        if item.quotation_id != quote_id:
            raise NotFoundException("QuotationItem", item_id)
        updated = self.item_repo.update(item_id, organization_id, **data)
        self.recalculate_quote(quote_id, organization_id)
        return updated

    def remove_item(self, quote_id: int, item_id: int, organization_id: int) -> None:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can have items removed")
        self._record_version(quote, None, "item removed")
        item = self.item_repo.get_by_id(item_id, organization_id)
        if item.quotation_id != quote_id:
            raise NotFoundException("QuotationItem", item_id)
        self.item_repo.hard_delete(item_id, organization_id)
        self.recalculate_quote(quote_id, organization_id)

    def bulk_set_items(self, quote_id: int, organization_id: int, items: List[Dict[str, Any]]) -> List[QuotationItem]:
        existing = self.repo.get_by_id(quote_id, organization_id)
        if existing.status == QuoteStatus.DRAFT:
            self._record_version(existing, None, "items replaced")
        self.item_repo.delete_by_quotation(organization_id, quote_id)
        cleaned = [filter_allowed(item, ITEM_ALLOWED_FIELDS) for item in items]
        from app.modules.billing.services.line_tax import apply_default_line_tax
        quote = self.repo.get_by_id(quote_id, organization_id)
        for item_data in cleaned:
            self._validate_tax_rate_ownership(organization_id, item_data.get("tax_rate_id"))
            if quote.status == QuoteStatus.DRAFT and item_data.get("product_id") is not None:
                price_semantics = self._resolve_item_fields(quote, organization_id, item_data)
                self._compute_item_amounts(quote, item_data, price_semantics)
            apply_default_line_tax(self.db, organization_id, item_data,
                                   quote.currency or self.config_service.get_default_currency(organization_id))
        result = self.item_repo.bulk_create_for_quotation(organization_id, quote_id, cleaned)
        self.recalculate_quote(quote_id, organization_id)
        return result

    def duplicate_quote(self, quote_id: int, organization_id: int, created_by: int) -> Quotation:
        source = self.repo.get_by_id(quote_id, organization_id)
        new_number = f"{source.quote_number}-COPY"
        n = 1
        while self.repo.exists(organization_id, quote_number=new_number):
            n += 1
            new_number = f"{source.quote_number}-COPY-{n}"
        new_quote = self.repo.create(
            organization_id,
            customer_id=source.customer_id,
            quote_number=new_number,
            status=QuoteStatus.DRAFT,
            quote_version=1,
            subject=source.subject,
            currency=source.currency,
            discount_percentage=source.discount_percentage,
            notes=source.notes,
            terms=source.terms,
            valid_until=source.valid_until,
        )
        for item in source.items:
            self.item_repo.create(
                organization_id,
                quotation_id=new_quote.id,
                line_number=item.line_number,
                product_id=item.product_id,
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                discount_percentage=item.discount_percentage,
                tax_percentage=item.tax_percentage,
                is_tax_inclusive=item.is_tax_inclusive,
                total_amount=item.total_amount,
                discount_amount=item.discount_amount,
                tax_amount=item.tax_amount,
                pricing_plan_id=getattr(item, "pricing_plan_id", None),
                price_source=getattr(item, "price_source", None),
                base_price=getattr(item, "base_price", None),
                resolved_price=getattr(item, "resolved_price", None),
                original_currency=getattr(item, "original_currency", None),
                original_amount=getattr(item, "original_amount", None),
                exchange_rate=getattr(item, "exchange_rate", None),
                quote_currency=getattr(item, "quote_currency", None),
                converted_amount=getattr(item, "converted_amount", None),
            )
        self.recalculate_quote(new_quote.id, organization_id)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Quotation", new_quote.id,
                       new_values={"duplicated_from": quote_id})
        return self.repo.get_by_id(new_quote.id, organization_id)

    def list_items(self, quote_id: int, organization_id: int) -> List[QuotationItem]:
        self.repo.get_by_id(quote_id, organization_id)
        return self.item_repo.list_by_quotation(organization_id, quote_id)

    # ── Calculations ───────────────────────────────────────────────────────
    #
    # Quotes are calculated through the same CalculationService used by
    # contracts, subscriptions and invoices, so a quote and the invoice
    # generated from it always agree on tax-inclusive pricing and totals.

    def calculate_totals(
        self, items: List[Dict[str, Any]],
        discount_percentage: Decimal = Decimal("0"),
        currency: Optional[str] = None,
        discount_before_tax: bool = False,
    ) -> Dict[str, Any]:
        # Delegates to CalculationService.summarize_document_totals — the single
        # source of truth shared with InvoiceService.calculate_invoice_totals, so a
        # quote and the invoice generated from it always agree on totals math.
        return CalculationService.summarize_document_totals(items, discount_percentage, currency=currency,
                                                            discount_before_tax=discount_before_tax)

    def recalculate_quote(self, quote_id: int, organization_id: int) -> Quotation:
        quote = self.repo.get_by_id(quote_id, organization_id)
        items_data = []
        for item in quote.items:
            entry = {
                "quantity": item.quantity,
                "discount_percentage": item.discount_percentage,
                "tax_percentage": item.tax_percentage,
                "is_tax_inclusive": bool(item.is_tax_inclusive),
            }
            if item.original_amount is not None:
                entry["unit_price"] = item.original_amount
                entry["exchange_rate"] = item.exchange_rate or Decimal("1")
            else:
                entry["unit_price"] = item.unit_price
                entry["exchange_rate"] = Decimal("1")
            entry["price_semantics"] = getattr(item, "resolved_price_type", None) or "unit"
            items_data.append(entry)
        # UK Part B, B2: the tenant's billing.discount_before_tax flag (default off), as for invoices.
        from app.modules.billing.services.calculation_service import discount_before_tax_enabled

        before_tax = discount_before_tax_enabled(quote.organization_id)
        totals = self.calculate_totals(items_data, quote.discount_percentage, currency=quote.currency,
                                       discount_before_tax=before_tax)
        # Org rounding preferences (see InvoiceService.recalculate_invoice).
        from app.modules.billing.services.calculation_service import compute_document
        from app.modules.billing.services.document_prefs import get_document_prefs

        prefs = get_document_prefs(self.db, quote.organization_id)
        if prefs.applied and items_data:
            doc = compute_document(items_data, quote.discount_percentage, quote.currency, prefs,
                                   discount_before_tax=before_tax)
            totals = {
                "subtotal": doc["subtotal"], "discount_amount": doc["discount_amount"],
                "tax_amount": doc["tax_amount"], "total_amount": doc["total_amount"],
                "items": [{"index": i, "total_amount": ln["total"], "discount_amount": ln["discount_amount"],
                           "tax_amount": ln["tax_amount"]} for i, ln in enumerate(doc["lines"])],
            }
        quote.subtotal = totals["subtotal"]
        quote.discount_amount = totals["discount_amount"]
        quote.tax_amount = totals["tax_amount"]
        quote.total_amount = totals["total_amount"]
        for ci in totals.get("items", []):
            idx = ci["index"]
            if idx < len(quote.items):
                quote.items[idx].total_amount = ci["total_amount"]
                quote.items[idx].discount_amount = ci["discount_amount"]
                quote.items[idx].tax_amount = ci["tax_amount"]
        safe_commit_and_refresh(self.db, quote)
        # D-UKD-15: a GOVERNED seller's draft gets its VAT worked out from tax codes and the customer's tax address,
        # replacing the typed rates. Manual sellers: nothing happens. Best effort: a failure never undoes the save.
        from app.modules.tax.determination_service import entity_regime
        from app.modules.tax.enums import EntityTaxRegime

        if (quote.status == QuoteStatus.DRAFT
                and entity_regime(self.db, organization_id, quote.seller_entity_id) == EntityTaxRegime.GOVERNED):
            try:
                from app.modules.tax.auto_quote import ensure_quotation_quote

                ensure_quotation_quote(self.db, organization_id, None, quote_id)
            except Exception:                               # noqa: BLE001 - never block saving a quotation
                self.db.rollback()
                logger.warning("D-UKD-15: automatic VAT failed for quotation %s", quote_id, exc_info=True)
            quote = self.repo.get_by_id(quote_id, organization_id)
            self.db.refresh(quote)
        return quote

    # ── Status Transitions ─────────────────────────────────────────────────


    def email_document_fields(self, quote, organization_id: int, currency: str) -> dict:
        """Line items and totals for quote emails, formatted by the billing
        service (document_lines) so the email template calculates nothing.
        Shared by the send path and the expiry reminder."""
        from app.modules.billing.services.document_lines import format_document_totals, format_line_items

        totals = format_document_totals(quote, currency)
        return {
            "line_items": format_line_items(self.db, organization_id, quote.items or [], currency, total_attr="total_amount"),
            "subtotal": totals["subtotal"],
            "discount_amount": totals["discount_amount"],
            "discount_percentage": totals["discount_percentage"],
            "tax_amount": totals["tax_amount"],
            "total_amount": totals["total_amount"],
        }

    def send_quote(
        self, quote_id: int, organization_id: int, updated_by: int, actor_role: Optional[str] = None,
    ) -> Quotation:
        """Validate customer email, generate the PDF, deliver the email, and
        ONLY THEN update status to SENT.

        PDF generation and email delivery must both succeed before the quote
        is marked sent — either failing leaves the quote in its prior status
        untouched (no status mutation, no commit). Note: send_quote_email/
        send_approval_email never raise on SMTP failure — they return False —
        so both an exception and a False return are treated as delivery
        failure here.
        """
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.DRAFT:
            raise BadRequestException("Only draft quotes can be sent")
        # D-UKD-15: a GOVERNED seller's quotation is sent only with its VAT worked out (never 0% by default).
        from app.modules.tax.auto_quote import quotation_vat_held

        held = quotation_vat_held(self.db, organization_id, updated_by, quote_id)
        if held:
            raise BadRequestException(held)
        quote = self.repo.get_by_id(quote_id, organization_id)

        # Discount Approval Threshold: a discount above the org's threshold
        # needs an Organization Admin (or Super Admin) to send it; billing
        # admins cannot approve their own deep discounts. actor_role=None
        # (internal callers) is not gated.
        threshold = self.get_quotation_prefs(organization_id)["discount_approval_threshold"]
        if threshold is not None and actor_role is not None:
            highest = self.max_discount_percentage(quote)
            if highest > Decimal(str(threshold)) and actor_role not in ("org_admin", "super_admin"):
                raise BadRequestException(
                    f"This quotation has a {highest.quantize(Decimal('0.01'))}% discount, above the "
                    f"{Decimal(str(threshold)).normalize()}% approval threshold. "
                    "An Organization Admin must approve and send it."
                )

        customer = self.customer_service.get_customer(quote.customer_id, organization_id)
        email = (customer.email or "").strip() if customer else ""
        if not email or "@" not in email:
            raise BadRequestException(
                f"Customer '{customer.company_name if customer else quote.customer_id}' does not have a valid email address. "
                "Please update the customer profile before sending."
            )

        currency = quote.currency or self.config_service.get_default_currency(organization_id)
        items = quote.items or []

        from app.modules.billing.utils.money_display import display_prefs_from_config, doc_date

        _pattern = display_prefs_from_config(self.config_service.get_configuration(organization_id))["date_pattern"]

        def _fmt_date(d) -> str:
            return doc_date(d, "%d %b %Y", _pattern).lstrip("0") if d else "N/A"

        doc_fields = self.email_document_fields(quote, organization_id, currency)

        # PDF generation must succeed before the quote can be marked SENT —
        # a failed PDF is no longer silently downgraded to "send without
        # attachment". Nothing has been mutated on `quote` yet, so a plain
        # rollback leaves the session clean.
        try:
            from app.modules.billing.services.pdf_service import generate_quote_pdf
            org_config = self.config_service.get_configuration(organization_id)
            # This email sends the quotation, so its copy says Sent. The stored status still changes only after delivery.
            pdf_bytes = generate_quote_pdf(quote, customer, items, org_config, db=self.db, status=QuoteStatus.SENT)
        except Exception as e:
            logger.warning("Failed to generate PDF for quote %d, quote was not sent: %s", quote_id, e)
            self.db.rollback()
            raise BadRequestException("Failed to generate the quote PDF. Quote was not marked as sent.")

        # Displayed status reflects the target state (what the recipient is
        # being told), independent of `quote.status`, which is deliberately
        # not mutated until delivery is confirmed below.
        status_label = QuoteStatus.SENT.value.replace("_", " ").title()
        review_url = f"{settings.FRONTEND_URL.rstrip('/')}/estimate/{self._public_quote_token(quote.id)}"
        try:
            email_sent = send_quote_email(
                issuer=issuer_branding(self.db, organization_id, quote),
                email=email,
                customer_name=customer.display_name or customer.company_name,
                recipient_first_name=customer.first_name or "",
                quote_number=quote.quote_number,
                issue_date=_fmt_date(quote.created_at.date()) if quote.created_at else _fmt_date(date.today()),
                valid_until=_fmt_date(quote.valid_until),
                currency=currency,
                status=status_label,
                notes=quote.notes or "",
                **doc_fields,
                reference=quote.subject or "",
                review_url=review_url,
                organization_id=organization_id,
                db=self.db,
                pdf_bytes=pdf_bytes,
                pdf_filename=f"{quote.quote_number}.pdf",
            )
        except Exception as e:
            logger.warning("Failed to send quote email for quote %d: %s", quote_id, e)
            email_sent = False

        if not email_sent:
            self.db.rollback()
            raise BadRequestException("Failed to send the quote email. Quote was not marked as sent.")

        # Both PDF generation and email delivery succeeded — only now is the
        # quote actually transitioned to SENT and committed.
        quote.status = QuoteStatus.SENT
        safe_commit_and_refresh(self.db, quote)

        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "Quotation", quote_id,
            new_values={"email_sent_to": email, "email_delivered": True},
        )
        return quote

    def accept_quote(self, quote_id: int, organization_id: int, updated_by: int) -> Quotation:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.SENT:
            raise BadRequestException("Only sent quotes can be accepted")
        quote.status = QuoteStatus.ACCEPTED
        quote.accepted_at = utc_now_naive()
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(organization_id, updated_by, BillingAuditAction.APPROVE, "Quotation", quote_id)
        self._notify_quote_bell(quote, "accepted")
        return quote

    def _notify_quote_bell(self, quote: Quotation, outcome: str, reason: str = "") -> None:
        from app.modules.notifications.in_app import QUOTE_ACCEPTED, notify_and_commit

        customer = quote.customer
        name = (customer.display_name or customer.company_name) if customer else f"customer #{quote.customer_id}"
        total = format_amount(quote.total_amount or 0, quote.currency)
        kind = QUOTE_ACCEPTED if outcome == "accepted" else "quote_rejected"
        body = f"{name} {outcome} {quote.currency} {total}." + (f" Reason: {reason}" if reason else "")
        notify_and_commit(self.db, quote.organization_id, kind, f"Quote {quote.quote_number} {outcome}", body,
                          link=f"/billing/quotations/{quote.id}", entity_type="quotation", entity_id=quote.id)

    def reject_quote(self, quote_id: int, organization_id: int, reason: str, updated_by: int) -> Quotation:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status not in (QuoteStatus.SENT, QuoteStatus.DRAFT):
            raise BadRequestException("Quote cannot be rejected in its current status")
        quote.status = QuoteStatus.REJECTED
        quote.rejected_reason = reason
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(organization_id, updated_by, BillingAuditAction.REJECT, "Quotation", quote_id)
        return quote

    def cancel_quote(self, quote_id: int, organization_id: int, updated_by: int) -> Quotation:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status in (QuoteStatus.CONVERTED, QuoteStatus.CANCELLED):
            raise BadRequestException("Quote cannot be cancelled")
        quote.status = QuoteStatus.CANCELLED
        quote.public_link_version = (getattr(quote, "public_link_version", 1) or 1) + 1
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CANCEL, "Quotation", quote_id)
        return quote

    def revoke_public_link(self, quote_id: int, organization_id: int, updated_by: Optional[int] = None) -> Dict[str, Any]:
        """Revoke active public quote link by bumping public_link_version."""
        quote = self.repo.get_by_id(quote_id, organization_id)
        quote.public_link_version = (getattr(quote, "public_link_version", 1) or 1) + 1
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(
            organization_id,
            updated_by,
            BillingAuditAction.UPDATE,
            "Quotation",
            quote_id,
            new_values={"public_link_version": quote.public_link_version},
        )
        return {
            "quote_id": quote_id,
            "public_link_version": quote.public_link_version,
            "status": "revoked",
        }

    def check_expired(self, quote_id: int, organization_id: int) -> bool:
        quote = self.repo.get_by_id(quote_id, organization_id)
        if quote.status != QuoteStatus.SENT:
            return False
        if quote.valid_until and quote.valid_until < date.today():
            quote.status = QuoteStatus.EXPIRED
            safe_commit_and_refresh(self.db, quote)
            return True
        return False

    # ── Public Estimate Review (token-signed) ─────────────────────────────

    def _public_quote_token(self, quote_or_id: Union[Quotation, int]) -> str:
        """Stateless, signed v2 token for the public estimate link.
        Format: base64url("v2.{quote_id}.{version}.{expires_ts}.{hmac}")
        HMAC-SHA256 over "v2|quote|{quote_id}|{version}|{expires_ts}".
        """
        if isinstance(quote_or_id, Quotation):
            q_id = quote_or_id.id
            version = getattr(quote_or_id, "public_link_version", 1) or 1
        else:
            q_id = int(quote_or_id)
            q = self.db.query(Quotation.public_link_version).filter(Quotation.id == q_id).first()
            version = q[0] if q and q[0] is not None else 1

        ttl_days = getattr(settings, "PUBLIC_INVOICE_LINK_TTL_DAYS", 90) or 90
        now_utc = datetime.now(timezone.utc)
        expires_ts = int((now_utc + timedelta(days=ttl_days)).timestamp())
        secret = signing_secret()

        payload = f"v2|quote|{q_id}|{version}|{expires_ts}"
        sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        raw = f"v2.{q_id}.{version}.{expires_ts}.{sig}"
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    def _resolve_public_quote(self, token: str) -> Quotation:
        if not token:
            raise NotFoundException("Quotation", 0)
        secret = signing_secret()
        now_ts = int(datetime.now(timezone.utc).timestamp())

        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
            parts = raw.split(".")

            # v2 format: v2.{quote_id}.{version}.{expires_ts}.{hmac}
            if len(parts) == 5 and parts[0] == "v2":
                _, quote_id_str, version_str, expires_str, sig = parts
                if not quote_id_str.isdigit() or not version_str.isdigit() or not expires_str.isdigit():
                    raise ValueError("invalid format")

                quote_id = int(quote_id_str)
                version = int(version_str)
                expires_ts = int(expires_str)

                # Check expiry
                if expires_ts < now_ts:
                    raise NotFoundException("Quotation", 0)

                # Verify HMAC: scoped to quotes to prevent cross-type confusion
                expected = hmac.new(
                    secret.encode(),
                    f"v2|quote|{quote_id}|{version}|{expires_ts}".encode(),
                    hashlib.sha256,
                ).hexdigest()

                if not hmac.compare_digest(sig, expected):
                    raise ValueError("bad signature")

            # Legacy format: {quote_id}.{hmac}
            elif len(parts) == 2 and parts[0].isdigit():
                quote_id_str, sig = parts
                quote_id = int(quote_id_str)
                # UK Part B, B3: old links are rejected unless PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL is a valid date
                # that is today or later (an old link cannot say whether it is an invoice or a quote link). When
                # allowed they count as version 1, so a revoked document never opens.
                from app.modules.billing.services.public_link_policy import legacy_public_links_allowed

                if not legacy_public_links_allowed():
                    raise ValueError("old-format public links are not accepted")
                version = 1

                expected = hmac.new(
                    secret.encode(),
                    quote_id_str.encode(),
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    raise ValueError("bad signature")

                logger.info("Legacy public quote token used for quote %d", quote_id)
            else:
                raise ValueError("unrecognized token format")

        except Exception:
            raise NotFoundException("Quotation", 0)

        quote = self.db.query(Quotation).filter(Quotation.id == quote_id).first()
        if quote is None or getattr(quote, "deleted_at", None) is not None:
            raise NotFoundException("Quotation", 0)

        # Version match check (for v2 tokens)
        if version is not None and getattr(quote, "public_link_version", 1) != version:
            raise NotFoundException("Quotation", 0)

        # Cancelled quotes cannot be resolved publicly
        if quote.status == QuoteStatus.CANCELLED:
            raise NotFoundException("Quotation", 0)

        return quote

    def get_public_quote(self, token: str) -> Dict[str, Any]:
        """Public-safe snapshot of a quote for the customer-facing estimate
        page. Only fields the recipient should see are exposed — no internal
        pricing plan / tax-rate details, no org internals."""
        quote = self._resolve_public_quote(token)
        if quote.status == QuoteStatus.SENT:
            self.check_expired(quote.id, quote.organization_id)
            quote = self.repo.get_by_id(quote.id, quote.organization_id)

        from app.services.email_service import _get_org_branding
        branding = {**_get_org_branding(quote.organization_id, db=self.db), **issuer_branding(self.db, quote.organization_id, quote)}
        customer = quote.customer
        items = sorted(quote.items or [], key=lambda i: i.line_number or 0)

        from app.modules.billing.utils.money_display import display_prefs_from_config, doc_date

        _pattern = display_prefs_from_config(self.config_service.get_configuration(quote.organization_id))["date_pattern"]

        def _fmt_date(d) -> Optional[str]:
            return doc_date(d, "%d %b %Y", _pattern) if d else None

        return {
            "id": quote.id,
            "quote_number": quote.quote_number,
            "subject": quote.subject,
            "status": quote.status.value if quote.status else "draft",
            "issue_date": _fmt_date(quote.created_at.date()) if quote.created_at else None,
            "valid_until": _fmt_date(quote.valid_until),
            "currency": quote.currency or self.config_service.get_default_currency(quote.organization_id),
            "subtotal": str(quote.subtotal or 0),
            "discount_percentage": str(quote.discount_percentage or 0),
            "discount_amount": str(quote.discount_amount or 0),
            "tax_amount": str(quote.tax_amount or 0),
            "total_amount": str(quote.total_amount or 0),
            "notes": quote.notes,
            "terms": quote.terms,
            "accepted_at": quote.accepted_at.strftime("%d %b %Y %H:%M") if quote.accepted_at else None,
            "rejected_reason": quote.rejected_reason,
            "customer": {
                "name": (customer.display_name or customer.company_name) if customer else "",
                "email": (customer.email or "") if customer else "",
                "phone": (customer.phone or "") if customer else "",
                "billing_address": (customer.billing_address or "") if customer else "",
            },
            "items": [
                {
                    "line_number": item.line_number,
                    "description": item.description,
                    "quantity": str(item.quantity),
                    "unit_price": str(item.unit_price),
                    "discount_percentage": str(item.discount_percentage or 0),
                    "tax_percentage": str(item.tax_percentage or 0),
                    "total_amount": str(item.total_amount),
                }
                for item in items
            ],
            "company": {
                "name": branding.get("company_name", "Zoiko Billing"),
                "logo_url": branding.get("logo_url", ""),
                "support_email": branding.get("support_email", ""),
                "website": branding.get("website", ""),
                "billing_address": branding.get("billing_address", ""),
            },
        }

    def _quote_response_admin_emails(self, organization_id: int) -> List[str]:
        from app.modules.auth.models import User, UserRole
        users = self.db.query(User).filter(
            User.organization_id == organization_id,
            User.role.in_([UserRole.ORG_ADMIN, UserRole.BILLING_ADMIN]),
            User.is_active.is_(True),
        ).all()
        emails = []
        for user in users:
            email = (user.email or "").strip()
            if email and "@" in email and email not in emails:
                emails.append(email)
        return emails

    def _notify_admins_quote_response(self, quote: Quotation, action: str, reason: str = "") -> int:
        from app.services.email_service import send_quote_response_notification_email
        emails = self._quote_response_admin_emails(quote.organization_id)
        if not emails:
            return 0
        customer = quote.customer
        customer_name = (customer.display_name or customer.company_name) if customer else ""
        currency = quote.currency or self.config_service.get_default_currency(quote.organization_id)
        total = format_amount(quote.total_amount or 0, currency)
        sent = 0
        for email in emails:
            try:
                if send_quote_response_notification_email(
                    email,
                    quote_number=quote.quote_number,
                    action=action,
                    reason=reason,
                    customer_name=customer_name,
                    total_amount=total,
                    currency=currency,
                    organization_id=quote.organization_id,
                    db=self.db,
                ):
                    sent += 1
            except Exception as exc:
                logger.warning("Failed to notify admin %s about quote %s: %s", email, quote.quote_number, exc)
        return sent

    def accept_quote_public(self, token: str) -> Quotation:
        """Accept a quote from the public estimate page. Sends the
        org-admins the accepted notification email."""
        quote = self._resolve_public_quote(token)
        if quote.status != QuoteStatus.SENT:
            raise BadRequestException("This estimate can no longer be accepted.")
        self.check_expired(quote.id, quote.organization_id)
        quote = self.repo.get_by_id(quote.id, quote.organization_id)
        if quote.status != QuoteStatus.SENT:
            raise BadRequestException("This estimate has expired and can no longer be accepted.")
        quote.status = QuoteStatus.ACCEPTED
        quote.accepted_at = utc_now_naive()
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(
            quote.organization_id, quote.created_by or 1,
            BillingAuditAction.APPROVE, "Quotation", quote.id,
        )
        self._notify_admins_quote_response(quote, "accepted")
        self._notify_quote_bell(quote, "accepted")
        return quote

    def reject_quote_public(self, token: str, reason: str) -> Quotation:
        quote = self._resolve_public_quote(token)
        if quote.status not in (QuoteStatus.SENT, QuoteStatus.DRAFT):
            raise BadRequestException("This estimate can no longer be rejected.")
        quote.status = QuoteStatus.REJECTED
        quote.rejected_reason = reason
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(
            quote.organization_id, quote.created_by or 1,
            BillingAuditAction.REJECT, "Quotation", quote.id,
        )
        self._notify_admins_quote_response(quote, "rejected", reason)
        self._notify_quote_bell(quote, "rejected", reason)
        return quote

    # ── Convert to Invoice ─────────────────────────────────────────────────

    def convert_to_invoice(
        self, quote_id: int, organization_id: int, created_by: int,
        invoice_number: str, issue_date: date, due_date: date,
    ) -> Invoice:
        quote = self.repo.get_by_id(quote_id, organization_id)
        # Customer Acceptance Required (default on): only ACCEPTED quotes
        # convert. When the org has turned it off, a SENT quote may be
        # converted directly (e.g. approved offline / by phone).
        allowed = {QuoteStatus.ACCEPTED}
        if not self.get_quotation_prefs(organization_id)["require_customer_acceptance"]:
            allowed.add(QuoteStatus.SENT)
        if quote.status not in allowed:
            raise BadRequestException(
                "Only accepted quotes can be converted to invoices"
                if QuoteStatus.SENT not in allowed
                else "Only sent or accepted quotes can be converted to invoices"
            )
        from app.modules.billing.services.invoice_service import InvoiceService
        inv_service = InvoiceService(self.db)
        inv = inv_service.create_invoice(
            organization_id=organization_id, created_by=created_by,
            customer_id=quote.customer_id, invoice_number=invoice_number,
            _skip_recalculate=True,
            invoice_type=InvoiceType.STANDARD, issue_date=issue_date,
            due_date=due_date,
            discount_percentage=quote.discount_percentage,
            currency=quote.currency, quotation_id=quote_id,
            seller_entity_id=quote.seller_entity_id,
        )
        # GOVERNED entities invoice exactly what was quoted: no re-pricing,
        # and the tax-rate link and price semantics travel with the line
        # (ZB-TAX-ARCH-001 Phase 3a fix (d)). Whether legacy conversion
        # should re-price is an open product question (TAX_PHASE3A.md).
        from app.modules.tax.determination_service import entity_regime
        from app.modules.tax.enums import EntityTaxRegime

        governed = entity_regime(self.db, organization_id, quote.seller_entity_id) == EntityTaxRegime.GOVERNED
        for item in quote.items:
            # The invoice carries the ACCEPTED quote's prices: never re-priced
            # against today's price lists, rules or discounts.
            governed_extra = {
                "keep_quoted_price": True,
                "tax_rate_id": getattr(item, "tax_rate_id", None),
                "resolved_price_type": getattr(item, "resolved_price_type", None),
                "pricing_details": getattr(item, "pricing_details", None),
            }
            inv_service.add_item(
                invoice_id=inv.id, organization_id=organization_id,
                line_number=item.line_number,
                description=item.description, quantity=item.quantity,
                unit_price=item.unit_price,
                discount_percentage=item.discount_percentage,
                discount_amount=item.discount_amount,
                tax_percentage=item.tax_percentage, tax_amount=item.tax_amount,
                is_tax_inclusive=item.is_tax_inclusive,
                total=item.total_amount,
                product_id=item.product_id,
                pricing_plan_id=getattr(item, "pricing_plan_id", None),
                price_source=getattr(item, "price_source", None),
                base_price=getattr(item, "base_price", None),
                resolved_price=getattr(item, "resolved_price", None),
                original_currency=getattr(item, "original_currency", None),
                original_amount=getattr(item, "original_amount", None),
                exchange_rate=getattr(item, "exchange_rate", None),
                **governed_extra,
            )
        inv_service.recalculate_invoice(inv.id, organization_id)
        if quote.status == QuoteStatus.SENT:
            quote.accepted_at = utc_now_naive()  # acceptance waived by org settings
        quote.status = QuoteStatus.CONVERTED
        quote.converted_to_invoice_id = inv.id
        safe_commit_and_refresh(self.db, quote)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Invoice", inv.id)
        return inv
