from app.core.time_utils import utc_now_naive
import base64
import hashlib
import hmac
import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.core.security import signing_secret
from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    NotFoundException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    CommunicationEventStatus,
    CommunicationEventType,
    Invoice,
    InvoiceCommunication,
    InvoiceItem,
    InvoiceStatus,
    InvoiceStatusHistory,
    NumberFormat,
    PaymentAllocation,
    PriceSource,
    Product,
    SequenceReset,
    TaxRate,
)
from app.modules.billing.utils.document_dates import document_date
from app.modules.billing.services import first_invoice
from app.modules.billing.services import issued_details
from app.modules.billing.services.issuing_company import issuer_branding, issuing_config
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.services.document_sequence import DocumentSequenceService
from app.modules.billing.repositories.invoice import (
    InvoiceCommunicationRepository,
    InvoiceItemRepository,
    InvoiceRepository,
    InvoiceStatusHistoryRepository,
)
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.base import (
    filter_allowed, render_document_number, safe_commit_and_refresh, sequence_window_start,
)
from app.modules.billing.services.calculation_service import CalculationService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.billing.services.tax_service import TaxService
from app.modules.billing.utils.currency_guard import assert_currency_supported
from app.modules.billing.utils.currency_utils import format_amount, round_money, convert_amount, check_amount_decimals

logger = logging.getLogger("zoiko_billing")



INVOICE_ALLOWED_FIELDS = {
    "customer_id", "invoice_number", "invoice_type", "issue_date",
    "due_date", "discount_percentage", "shipping_amount", "round_off",
    "currency", "exchange_rate", "notes", "payment_terms", "po_number",
    "subscription_id", "quotation_id", "contract_id", "is_recurring",
    # ZB-TAX-ARCH-001 Phase 0: issuing seller entity + legal tax point date.
    "seller_entity_id", "tax_date",
}
# "status" is intentionally NOT an allowed field — invoice status may only
# change through the validated transition machine (finalize/mark_sent/cancel/
# void/payment/refund/write-off flows).
ITEM_ALLOWED_FIELDS = {
    "invoice_id", "line_number", "description", "quantity",
    "unit_price", "discount_percentage", "tax_percentage", "product_id",
    "original_currency", "original_amount", "exchange_rate",
    "is_tax_inclusive",
    "pricing_plan_id", "price_source", "base_price", "resolved_price",
    "resolved_price_type", "tax_rate_id", "pricing_details",
}


def plain_status(status) -> str:
    """InvoiceStatus.PARTIALLY_PAID, or its stored value, as people read it: "Partially paid"."""
    return str(getattr(status, "value", status) or "").replace("_", " ").strip().capitalize()


class InvoiceService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = InvoiceRepository(db)
        self.item_repo = InvoiceItemRepository(db)
        self.history_repo = InvoiceStatusHistoryRepository(db)
        self.comms_repo = InvoiceCommunicationRepository(db)
        self.customer_service = CustomerService(db)
        self.audit = BillingAuditService(db)
        self.config_service = BillingConfigurationService(db)
        self.exchange_rate_service = ExchangeRateService(db)
        self.tax_service = TaxService(self.db)
        self.sequence_service = DocumentSequenceService(db)

    def _validate_status_transition(self, current: InvoiceStatus, target: InvoiceStatus) -> None:
        valid = {
            InvoiceStatus.DRAFT: [InvoiceStatus.SENT, InvoiceStatus.CANCELLED],
            InvoiceStatus.SENT: [InvoiceStatus.PAID, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED, InvoiceStatus.WRITTEN_OFF],
            InvoiceStatus.PARTIALLY_PAID: [InvoiceStatus.PAID, InvoiceStatus.OVERDUE, InvoiceStatus.CANCELLED, InvoiceStatus.WRITTEN_OFF],
            InvoiceStatus.OVERDUE: [InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.CANCELLED, InvoiceStatus.WRITTEN_OFF],
            InvoiceStatus.PAID: [InvoiceStatus.REFUNDED],
            InvoiceStatus.CANCELLED: [],
            InvoiceStatus.REFUNDED: [],
            InvoiceStatus.WRITTEN_OFF: [InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE],
        }
        if target not in valid.get(current, []):
            raise BadRequestException(f"Cannot transition invoice from {current.value} to {target.value}")

    def _record_status_history(self, organization_id: int, invoice_id: int, from_status: Optional[str], to_status: str, changed_by: Optional[int] = None, reason: Optional[str] = None) -> InvoiceStatusHistory:
        return self.history_repo.log_status_change(organization_id, invoice_id, from_status, to_status, changed_by, reason)

    def _legal_entities(self):
        # Imported lazily: legal_entity_service imports billing.services
        # (audit_service), whose package __init__ imports this module, so a
        # module-level import made `import app.modules.tax.legal_entity_service`
        # fail when it ran first (ZB-TAX-ARCH-001 Phase 2 import-cycle fix).
        from app.modules.tax.legal_entity_service import LegalEntityService

        return LegalEntityService(self.db)

    def _is_governed(self, inv: Invoice) -> bool:
        """GOVERNED seller entities issue only through the tax gate
        (ZB-TAX-ARCH-001 Phase 3a); everyone else keeps the legacy path."""
        from app.modules.tax.issuance_gate import is_governed

        return is_governed(self.db, inv)

    def _refuse_missing_seller(self, inv: Invoice, organization_id: int, actor_id: Optional[int]) -> None:
        """Decision 6 (9 Dec): a GOVERNED organization cannot issue a seller-less invoice through the legacy path.
        The refusal is a stable 400 (SELLER_ENTITY_MISSING) and appears in the tax Exceptions list."""
        from app.core.exceptions import ZoikoException
        from app.modules.tax.issuance_gate import requires_seller_entity

        if not requires_seller_entity(self.db, inv):
            return
        message = ("This organization issues tax through governed seller entities, so the invoice needs an issuing "
                   "seller legal entity before it can be issued. Set the seller entity and issue again.")
        from app.modules.tax.operation_service import OperationService

        operations = OperationService(self.db)
        operations.begin(organization_id, "invoice", inv.id, actor_id)
        operations.record_hold(organization_id, "invoice", inv.id, "SELLER_ENTITY_MISSING", message)
        raise ZoikoException(status_code=400, error_code="SELLER_ENTITY_MISSING", message=message)

    def _state_changed(self, message: str = "The invoice changed while this request was running. Reload it and try again."):
        from app.core.exceptions import ConflictException

        return ConflictException(message, error_code="INVOICE_STATE_CHANGED", extra={"retryable": False})

    def _claim_status(self, inv: Invoice, allowed, to_status: InvoiceStatus) -> None:
        """P6: the one atomic status write (a conditional UPDATE, as finalize's claim). The status the caller read must
        still be the status in the database; otherwise nothing is written and the caller answers 409
        INVOICE_STATE_CHANGED, so a stale read can never overwrite what another request just did (a void over an
        issued invoice, a second finalize)."""
        n = self.db.query(Invoice).filter(Invoice.id == inv.id, Invoice.organization_id == inv.organization_id,
                                          Invoice.status.in_(list(allowed))).update(
            {Invoice.status: to_status}, synchronize_session=False)
        if not n:
            self.db.rollback()
            raise self._state_changed()

    def _claim_issue(self, inv: Invoice) -> None:
        """P3: the one atomic DRAFT -> SENT claim. finalize commits in steps, so a lock taken earlier does not last to
        the end; this conditional UPDATE does: of two concurrent finalizes the second waits for the first to commit,
        updates 0 rows and is refused before any history, audit, number or notification is written."""
        n = self.db.query(Invoice).filter(Invoice.id == inv.id, Invoice.status == InvoiceStatus.DRAFT).update(
            {Invoice.status: InvoiceStatus.SENT}, synchronize_session=False)
        if not n:
            from app.core.exceptions import ConflictException

            now = self.db.query(Invoice.status).filter(Invoice.id == inv.id).scalar()
            if now == InvoiceStatus.SENT:
                raise ConflictException("This invoice was finalized by another request.", error_code="ALREADY_FINALIZED",
                                        extra={"retryable": False})
            raise self._state_changed()

    def _lock_invoice(self, invoice_id: int, organization_id: int):
        """P6: SELECT ... FOR UPDATE on the invoice row; returns its status as stored NOW. Columns only, so objects
        already loaded (and not yet flushed) are left untouched. Every path that writes an invoice's lines takes this
        FIRST (finalize too), so they queue instead of deadlocking on the lines."""
        self.repo.get_by_id(invoice_id, organization_id)                       # 404 for another tenant
        row = (self.db.query(Invoice.status).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
               .with_for_update().first())
        return row[0] if row else None

    def _lock_for_issue(self, invoice_id: int, organization_id: int) -> None:
        """Before a DRAFT is issued or emailed: hold the invoice row and check the draft was not issued meanwhile. The
        second of two identical requests waits here for the first, then is told it was issued; nothing is sent twice."""
        stored = self._lock_invoice(invoice_id, organization_id)
        if stored == InvoiceStatus.DRAFT:
            return
        self.db.rollback()
        if stored == InvoiceStatus.SENT:
            from app.core.exceptions import ConflictException

            raise ConflictException("This invoice was finalized by another request.", error_code="ALREADY_FINALIZED",
                                    extra={"retryable": False})
        raise self._state_changed()

    def _stored_status(self, invoice_id: int):
        return self.db.query(Invoice.status).filter(Invoice.id == invoice_id).scalar()

    def _lock_draft(self, invoice_id: int, organization_id: int) -> None:
        """An edit needs the invoice to be a DRAFT at WRITE time, not only when the request first read it."""
        if self._lock_invoice(invoice_id, organization_id) != InvoiceStatus.DRAFT:
            self.db.rollback()
            raise self._state_changed("The invoice is no longer a draft (it was finalized or changed). Reload it.")

    def _apply_balance_delta(self, invoice_id: int, organization_id: int, *, paid_delta=Decimal("0"),
                             balance_delta=Decimal("0"), forbid_statuses=(), min_balance=None, min_paid=None) -> None:
        """P6: paid_amount / balance_due change with ONE atomic UPDATE (SET balance_due = balance_due + :x), never a
        read-modify-write of values read earlier. The conditions (not cancelled, balance still >= amount, paid still
        >= amount) are part of the same statement, so two concurrent applications cannot both pass a stale check
        and drive a balance negative. 0 rows -> 409 INVOICE_STATE_CHANGED, nothing written."""
        from sqlalchemy import func

        q = self.db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
        if forbid_statuses:
            q = q.filter(~Invoice.status.in_(list(forbid_statuses)))
        if min_balance is not None:
            q = q.filter(func.coalesce(Invoice.balance_due, 0) >= min_balance)
        if min_paid is not None:
            q = q.filter(func.coalesce(Invoice.paid_amount, 0) >= min_paid)
        n = q.update({Invoice.paid_amount: func.coalesce(Invoice.paid_amount, 0) + paid_delta,
                      Invoice.balance_due: func.coalesce(Invoice.balance_due, 0) + balance_delta},
                     synchronize_session=False)
        if not n:
            self.db.rollback()
            raise self._state_changed("The invoice balance or status changed while this request was running. "
                                      "Reload it and try again.")

    def complete_governed_issue(self, inv: Invoice, quote, actor_id: Optional[int], commit: bool = True,
                                reason: Optional[str] = None) -> Invoice:
        """DRAFT -> SENT from a validated governed quote, as ONE unit: tax
        figures from the quote, the committed tax date and currency, the
        status, the quote link, history and audit. Used by the synchronous
        gate and by provider issuance's transaction 2 (commit=False there:
        the outbox row is completed in the same commit)."""
        from app.modules.billing.models import InvoiceStatusHistory

        gate = self._governed_gate()
        old_status = inv.status.value
        self._claim_issue(inv)
        gate.apply(inv, quote)
        inv.status = InvoiceStatus.SENT
        inv.sent_at = utc_now_naive()
        issued_details.keep(self.db, inv)                         # item 358: in this same transaction
        gate.commit(inv, quote, actor_id)
        self.db.add(InvoiceStatusHistory(organization_id=inv.organization_id, invoice_id=inv.id,
                                         from_status=old_status, to_status=InvoiceStatus.SENT.value,
                                         changed_by=actor_id, reason=reason))
        self.audit.log_no_commit(inv.organization_id, actor_id, BillingAuditAction.SEND, "Invoice", inv.id,
                                 new_values={"tax_quote_id": quote.id})
        from app.modules.tax.operation_service import OperationService

        OperationService(self.db).record_issued(inv.organization_id, "invoice", inv.id, quote.id)
        from app.modules.zoikosuite import recording as zs_recording

        zs_recording.record_invoice_issued(self.db, inv)          # same transaction; off unless the rollout flag is on
        if commit:
            safe_commit_and_refresh(self.db, inv)
            self._notify_invoice_event(inv, "invoice_issued", f"Invoice {inv.invoice_number} issued", self._issued_body(inv))
            first_invoice.tell_once(self.db, inv.id, inv.organization_id)            # item 376
        else:
            self.db.flush()
        return inv

    def _void_provider_transaction(self, inv: Invoice, actor_id: Optional[int]) -> None:
        """A cancelled or voided provider-committed invoice voids its provider
        transaction by reference, in the same commit (Phase 4a-2)."""
        if inv.tax_quote_id is None:
            return
        from app.modules.tax.provider_issuance import ProviderIssuanceService

        ProviderIssuanceService(self.db).enqueue_cancellation(inv, actor_id)

    def _governed_gate(self):
        if getattr(self, "governed_gate", None) is None:
            from app.modules.tax.issuance_gate import GovernedIssuanceGate

            self.governed_gate = GovernedIssuanceGate(self.db)
        return self.governed_gate

    def _close_payment_links(self, inv: Invoice, organization_id: int, reason: str) -> None:
        """UK Part D, D6: after the commit, close the invoice's open Stripe Checkout Session / unpaid PaymentIntent.
        Never raises: the cancellation or payment already stands. Nothing is called when no attempt is stored."""
        if not (getattr(inv, "stripe_checkout_session_id", None) or getattr(inv, "stripe_payment_intent_id", None)):
            return
        from app.modules.billing.services.stripe_service import close_payment_links

        close_payment_links(self.db, organization_id, inv.id, reason)

    def _stamp_issue_tax_context(self, inv: Invoice, organization_id: int) -> None:
        """Fix the tax context an invoice is issued under, at the moment it
        leaves DRAFT (ZB-TAX-ARCH-001 Phase 0).

        * seller_entity_id: backstop for invoices created by paths that don't
          go through create_invoice (recurring billing, assistant actions,
          pre-Phase-0 drafts) — they are issued by the org default entity.
        * tax_date: under the LEGACY_MANUAL regime the tax point defaults to
          the issue date, which is exactly what the pre-framework code
          implicitly assumed. The GOVERNED regime (Phase 3) will instead
          require an explicitly determined tax point and fail closed.
        """
        if inv.seller_entity_id is None:
            inv.seller_entity_id = self._legal_entities().ensure_default_entity(organization_id).id
        if inv.tax_date is None:
            inv.tax_date = inv.issue_date

    def _record_invoice_tax_snapshots(self, invoice_id: int, organization_id: int, created_by: int) -> None:
        """Persist tax snapshot rows for a finalized invoice.

        Groups invoice line items by tax_rate_id (where available) and
        creates one Tax record per group. Items with no tax or no
        tax_rate_id are grouped into a single aggregate record when their
        combined tax amount is > 0.

        Called during finalize_invoice / send_invoice_via_email after the
        invoice status is set to SENT.  Failures are logged but never
        block the invoice from being issued — tax snapshots are an
        informational audit trail, not a gate.
        """
        try:
            from app.modules.billing.models import Tax
            from app.modules.billing.services.tax_service import TaxService

            # Idempotent: re-sending an already-issued invoice used to add a
            # second set of rows every time (ZB-TAX-ARCH-001 Phase 3a fix (b)).
            # Existing duplicates are reported, never deleted, here.
            already = self.db.query(Tax.id).filter(
                Tax.organization_id == organization_id, Tax.invoice_id == invoice_id, Tax.is_active.is_(True),
            ).first()
            if already is not None:
                return

            items = self.item_repo.list_by_invoice(organization_id, invoice_id)
            if not items:
                return

            # UK Part B, B2: with billing.discount_before_tax on, the stored line already carries the invoice
            # discount, so the taxable amount is the stored net (total - tax). Off: exactly as before.
            from app.modules.billing.services.calculation_service import discount_before_tax_enabled

            stored_net = discount_before_tax_enabled(organization_id)

            # Group line items by tax_rate_id for consolidated snapshots
            grouped: Dict[Optional[int], Dict[str, Any]] = {}
            for item in items:
                tax_pct = Decimal(str(item.tax_percentage or 0))
                tax_amt = Decimal(str(item.tax_amount or 0))
                if tax_pct <= 0 and tax_amt <= 0:
                    continue
                if stored_net:
                    taxable = Decimal(str(item.total or 0)) - tax_amt
                else:
                    taxable = Decimal(str(item.quantity or 0)) * Decimal(str(item.unit_price or 0))
                    taxable -= Decimal(str(item.discount_amount or 0))
                    if item.is_tax_inclusive:
                        # Tax is already included in the line total; extract base
                        if tax_pct > 0:
                            taxable = (taxable * Decimal("100")) / (Decimal("100") + tax_pct)

                rate_key = getattr(item, "tax_rate_id", None)
                if rate_key not in grouped:
                    grouped[rate_key] = {
                        "taxable_amount": Decimal("0"),
                        "tax_amount": Decimal("0"),
                        "tax_percentage": tax_pct,
                        "invoice_id": invoice_id,
                        "tax_rate_id": rate_key,
                    }
                grouped[rate_key]["taxable_amount"] += taxable
                grouped[rate_key]["tax_amount"] += tax_amt

            if not grouped:
                return

            tax_svc = TaxService(self.db)
            snapshot_records = []
            for rate_key, data in grouped.items():
                # Resolve jurisdiction and tax_type from the TaxRate if available
                jurisdiction = None
                tax_type = None
                is_reverse_charge = False
                if rate_key:
                    try:
                        from app.modules.billing.models import TaxRate
                        rate_obj = self.db.query(TaxRate).filter(TaxRate.id == rate_key).first()
                        if rate_obj:
                            jurisdiction = rate_obj.jurisdiction
                            tax_type = rate_obj.tax_type.value if rate_obj.tax_type else None
                    except Exception:
                        pass

                snapshot_records.append({
                    "invoice_id": invoice_id,
                    "tax_rate_id": rate_key,
                    "taxable_amount": data["taxable_amount"],
                    "tax_amount": data["tax_amount"],
                    "tax_percentage": data["tax_percentage"],
                    "jurisdiction": jurisdiction,
                    "tax_type": tax_type,
                    "is_reverse_charge": is_reverse_charge,
                })

            if snapshot_records:
                tax_svc.record_taxes(organization_id, created_by, snapshot_records)
                logger.info(
                    "Recorded %d tax snapshot(s) for invoice %d",
                    len(snapshot_records), invoice_id,
                )
        except Exception as e:
            # Tax snapshot recording must never block invoice issuance
            logger.warning(
                "Failed to record tax snapshots for invoice %d: %s",
                invoice_id, e,
            )

    def preview_invoice_number(self, organization_id: int, prefix: Optional[str] = None,
                               number_format: Optional[str] = None, sequence_reset: Optional[str] = None) -> Dict[str, Any]:
        """The number the NEXT invoice would get, rendered by the real numbering
        logic (DocumentSequenceService.peek_next_number: the org's live sequence,
        reset window and zero-padding), optionally with settings the admin has
        not saved yet. Read-only: nothing is consumed or locked."""
        config = self.config_service.get_configuration(organization_id)
        fmt_value = number_format or getattr(config.invoice_number_format, "value", config.invoice_number_format) or NumberFormat.PREFIX_YYYY_SEQ.value
        reset_value = sequence_reset or getattr(config.invoice_sequence_reset, "value", config.invoice_sequence_reset) or SequenceReset.ANNUALLY.value
        try:
            fmt = NumberFormat(fmt_value)
            reset = SequenceReset(reset_value)
        except ValueError:
            raise BadRequestException("Unknown number format or sequence reset.")
        use_prefix = prefix if prefix is not None else (config.invoice_prefix or "INV-")
        preview = self.sequence_service.peek_next_number(organization_id, "invoice", use_prefix, fmt, reset)
        # Duplicate prevention in the real flow: a number already taken (manual entry) is skipped on issue.
        return {"next_number": preview, "prefix": use_prefix, "format": fmt.value, "sequence_reset": reset.value,
                "padding": 5, "auto_generate": bool(getattr(config, "auto_generate_invoice_number", True))}

    def _governed_document_number(self, organization_id: int, data: Dict[str, Any], document_type: str):
        """The governed number for a document of this seller, or None for a legacy seller (numbering unchanged)."""
        from app.modules.billing.services import document_numbering
        from app.modules.billing.utils.org_time import org_today
        from app.modules.tax.enums import EntityTaxRegime

        entity_id = data.get("seller_entity_id")
        if entity_id is None:
            return None
        entity = self._legal_entities().get_entity(entity_id, organization_id)
        if entity.tax_regime != EntityTaxRegime.GOVERNED:
            return None
        day = data.get("issue_date") or org_today(self.db, organization_id)
        try:
            return document_numbering.allocate_document_number(self.db, entity, document_type, day)
        except ValueError as exc:
            raise BadRequestException(str(exc))

    def _generate_invoice_number(self, organization_id: int) -> str:
        """Generate invoice number using billing configuration format.

        Uses the concurrency-safe per-org sequence table (SELECT FOR UPDATE)
        instead of count()+1, so concurrent issuance and voiding can never
        collide or reuse numbers.
        """
        config = self.config_service.get_configuration(organization_id)
        prefix = config.invoice_prefix or "INV-"
        fmt = config.invoice_number_format or NumberFormat.PREFIX_YYYY_SEQ
        reset = config.invoice_sequence_reset or SequenceReset.ANNUALLY

        return self.sequence_service.next_number(
            organization_id, "invoice", prefix, fmt, reset,
        )

    # ── Currency Conversion (Phase 1) ────────────────────────────────────────
    # NOTE (Phase 2): _get_exchange_rate, _convert_currency, and
    # _validate_exchange_rates were removed here — dead code confirmed via
    # repo-wide search (zero callers, including tests). _apply_currency_conversion
    # below is the live currency-conversion path actually used by bulk_set_items().

    def _apply_currency_conversion(self, item_data: Dict[str, Any], invoice_currency: str, organization_id: int) -> Dict[str, Any]:
        """Apply currency conversion to item data if currencies differ.
        
        Fetches the rate from ExchangeRateService (live API → cached → legacy) and
        stores the rate source and timestamp on the item for audit trail.
        """
        original_currency = item_data.get("original_currency")
        original_amount = item_data.get("original_amount")
        
        if not original_currency or not original_amount:
            return item_data
        
        # If currencies are the same, no conversion needed
        if original_currency == invoice_currency:
            item_data["invoice_currency"] = invoice_currency
            item_data["exchange_rate"] = Decimal("1")
            item_data["converted_amount"] = Decimal(str(original_amount))
            item_data["unit_price"] = Decimal(str(original_amount))
            item_data["exchange_rate_timestamp"] = utc_now_naive()
            return item_data
        
        # Fetch rate from ExchangeRateService
        try:
            rate, source, timestamp = self.exchange_rate_service.get_rate(
                organization_id, original_currency, invoice_currency
            )
        except BadRequestException:
            raise
        
        from app.modules.billing.services.exchange_rate_service import fx_source_label
        logger.info("Invoice line exchange rate %s->%s = %s (%s, as of %s)", original_currency, invoice_currency, rate,
                    fx_source_label(source), timestamp)

        converted_amount = convert_amount(original_amount, rate, invoice_currency)

        item_data["invoice_currency"] = invoice_currency
        item_data["exchange_rate"] = rate
        item_data["converted_amount"] = converted_amount
        item_data["unit_price"] = converted_amount
        item_data["exchange_rate_timestamp"] = timestamp or utc_now_naive()
        
        return item_data

    def calculate_invoice_totals(self, items: List[Dict[str, Any]], discount_percentage: Decimal = Decimal("0"), currency: Optional[str] = None,
                                 discount_before_tax: bool = False) -> Dict[str, Decimal]:
        # Delegates to CalculationService.summarize_document_totals — the single
        # source of truth shared with QuoteService.calculate_totals, so an invoice
        # and the quote it was generated from can never drift on totals math.
        totals = CalculationService.summarize_document_totals(items, discount_percentage, currency=currency,
                                                              discount_before_tax=discount_before_tax)
        return {
            "subtotal": totals["subtotal"],
            "discount_amount": totals["discount_amount"],
            "tax_amount": totals["tax_amount"],
            "total_amount": totals["total_amount"],
        }

    @staticmethod
    def _invoice_request_hash(
        customer_id: int,
        invoice_number: Optional[str],
        data: Dict[str, Any],
    ) -> str:
        """Return a stable fingerprint for an idempotent draft-invoice request."""
        payload = {
            "customer_id": customer_id,
            "invoice_number": invoice_number,
            **data,
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def find_idempotent_invoice(
        self,
        organization_id: int,
        customer_id: int,
        invoice_number: Optional[str],
        idempotency_key: Optional[str],
        data: Dict[str, Any],
        request_hash: Optional[str] = None,
    ) -> Optional[Invoice]:
        """Return a prior draft for a matching retry, or raise on reuse.

        Routers can call this before entitlement/quota checks so a retry of an
        already-committed request still receives its original response rather
        than being rejected by a later monthly limit.
        """
        idempotency_key = (idempotency_key or "").strip() or None
        if not idempotency_key:
            return None
        if len(idempotency_key) > 255:
            raise BadRequestException("Idempotency-Key must be 255 characters or fewer")

        request_hash = request_hash or self._invoice_request_hash(
            customer_id,
            invoice_number,
            filter_allowed(data, INVOICE_ALLOWED_FIELDS),
        )
        existing = (
            self.db.query(Invoice)
            .filter(
                Invoice.organization_id == organization_id,
                Invoice.idempotency_key == idempotency_key,
            )
            .first()
        )
        if existing is None:
            return None
        if (
            existing.idempotency_request_hash
            and existing.idempotency_request_hash != request_hash
        ):
            raise BadRequestException(
                "Idempotency-Key was already used with a different invoice request"
            )
        return existing

    def create_invoice(
        self,
        organization_id: int,
        created_by: int,
        customer_id: int,
        invoice_number: Optional[str],
        _skip_recalculate: bool = False,
        idempotency_key: Optional[str] = None,
        **data: Any,
    ) -> Invoice:
        data = filter_allowed(data, INVOICE_ALLOWED_FIELDS)
        idempotency_key = (idempotency_key or "").strip() or None
        if idempotency_key and len(idempotency_key) > 255:
            raise BadRequestException("Idempotency-Key must be 255 characters or fewer")
        request_hash = (
            self._invoice_request_hash(customer_id, invoice_number, data)
            if idempotency_key
            else None
        )

        if idempotency_key:
            existing = self.find_idempotent_invoice(
                organization_id,
                customer_id,
                invoice_number,
                idempotency_key,
                data,
                request_hash=request_hash,
            )
            if existing is not None:
                return existing

        customer = self.customer_service.get_customer(customer_id, organization_id)

        # Every invoice is issued by a seller legal entity (ZB-TAX-ARCH-001
        # §02). Resolved after the idempotency hash so the hash reflects only
        # what the client actually sent.
        # Nobody picked a company: the customer's "Billed by", else the default.
        data["seller_entity_id"] = (
            self._legal_entities().resolve_issuing_entity(organization_id, data["seller_entity_id"])
            if data.get("seller_entity_id") is not None
            else self._legal_entities().default_issuing_entity(organization_id, customer)
        ).id

        # Use customer's currency if not explicitly provided, else org default
        if "currency" not in data or not data["currency"]:
            data["currency"] = customer.currency or self.config_service.get_default_currency(organization_id)
        assert_currency_supported(data["currency"], "invoices")
        for field, label in (("shipping_amount", "Shipping amount"), ("round_off", "Round off")):   # B3: currency's decimals
            check_amount_decimals(data.get(field), data["currency"], label)

        auto_numbering = not invoice_number or invoice_number.strip().lower() in ("auto", "auto-generated", "")

        # Billing Configuration -> Invoicing defaults for what the request
        # left blank: notes ("Invoice Notes"), the due date (the payment
        # terms' days, else "Default Due Days"), and numbering ("Auto-generate
        # invoice numbers" off -> a number must be given).
        inv_config = self.config_service.get_configuration(organization_id)
        if not (data.get("notes") or "").strip() and (getattr(inv_config, "invoice_notes", None) or "").strip():
            data["notes"] = inv_config.invoice_notes
        if not data.get("due_date"):
            from app.modules.billing.utils.org_time import org_today
            issue = data.get("issue_date") or org_today(self.db, organization_id)
            data.setdefault("issue_date", issue)
            terms = (data.get("payment_terms") or getattr(customer, "payment_terms", None) or "")
            terms = getattr(terms, "value", terms)
            days = CustomerService._TERMS_DAYS.get(str(terms).lower())
            if days is None:
                days = int(getattr(inv_config, "default_due_days", None) or 30)
            data["due_date"] = issue + timedelta(days=days)
        if auto_numbering and getattr(inv_config, "auto_generate_invoice_number", True) is False:
            raise BadRequestException(
                "Enter an invoice number (automatic numbering is off in Billing Configuration → Invoicing)."
            )

        governed_number = self._governed_document_number(organization_id, data, "invoice")
        if governed_number is not None and auto_numbering:
            # E02-MODEL (decided 9 Dec): a GOVERNED seller numbers per seller + series + period. The number is drawn
            # in this transaction and committed with the invoice, so there is no gap and no reuse.
            invoice_number = governed_number.number
            data.update(governed_number.columns())
            if self.repo.exists(organization_id, invoice_number=invoice_number):
                raise BadRequestException(
                    f"Invoice number {invoice_number} is already used by another seller of this organization. Give each "
                    "governed seller its own invoice series.")
        elif auto_numbering:
            # Auto-generated numbers must never fail on a collision. The
            # sequence can drift behind existing invoices (e.g. rows seeded
            # before document_sequences existed, or a stale counter), so if the
            # generated number is already taken, draw the next one instead of
            # erroring. Manual numbers keep the strict AlreadyExistsException.
            for _ in range(1000):
                invoice_number = self._generate_invoice_number(organization_id)
                if not self.repo.exists(organization_id, invoice_number=invoice_number):
                    break
            else:
                raise AlreadyExistsException(
                    "Invoice",
                    f"invoice_number '{invoice_number}'",
                )
        elif self.repo.exists(organization_id, invoice_number=invoice_number):
            raise AlreadyExistsException(
                "Invoice",
                f"invoice_number '{invoice_number}'",
            )

        try:
            inv = self.repo.create(
                organization_id,
                customer_id=customer_id,
                invoice_number=invoice_number,
                idempotency_key=idempotency_key,
                idempotency_request_hash=request_hash,
                status=InvoiceStatus.DRAFT,
                **data,
            )
        except AlreadyExistsException:
            if idempotency_key:
                existing = self.find_idempotent_invoice(
                    organization_id,
                    customer_id,
                    invoice_number,
                    idempotency_key,
                    data,
                    request_hash=request_hash,
                )
                if existing is not None:
                    return existing
            if governed_number is not None and auto_numbering:
                raise BadRequestException(
                    f"Invoice number {invoice_number} is already used. Give each governed seller its own invoice series.")
            if not auto_numbering:
                # Manual number: exists() passed but the DB unique constraint
                # (organization_id, invoice_number) fired between check and insert.
                raise AlreadyExistsException(
                    "Invoice",
                    f"invoice_number '{invoice_number}'",
                )
            # Auto-numbering race backstop: another request grabbed the number
            # between exists() and create(). Retry with the next sequence value.
            for _ in range(1000):
                invoice_number = self._generate_invoice_number(organization_id)
                if self.repo.exists(organization_id, invoice_number=invoice_number):
                    continue
                try:
                    inv = self.repo.create(
                        organization_id,
                        customer_id=customer_id,
                        invoice_number=invoice_number,
                        idempotency_key=idempotency_key,
                        idempotency_request_hash=request_hash,
                        status=InvoiceStatus.DRAFT,
                        **data,
                    )
                    break
                except AlreadyExistsException:
                    continue
            else:
                raise AlreadyExistsException(
                    "Invoice",
                    f"invoice_number '{invoice_number}'",
                )
        # Set balance_due = total_amount for new invoices (no payments yet).
        # This is a safety net; recalculate_invoice or the caller will set the authoritative value.
        total = Decimal(str(data.get("total_amount", 0)))
        inv.balance_due = total
        if _skip_recalculate:
            safe_commit_and_refresh(self.db, inv)
        # Recalculate invoice totals using CalculationService (backend authority)
        if not _skip_recalculate:
            try:
                self.recalculate_invoice(inv.id, organization_id)
            except Exception as e:
                logger.warning("Could not recalculate invoice %d during creation: %s", inv.id, e)
        self._record_status_history(organization_id, inv.id, None, InvoiceStatus.DRAFT, created_by)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Invoice", inv.id, new_values=data)
        return inv

    def update_invoice(self, invoice_id: int, organization_id: int, updated_by: int, **data: Any) -> Invoice:
        data = filter_allowed(data, INVOICE_ALLOWED_FIELDS)
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status != InvoiceStatus.DRAFT:
            raise BadRequestException("Only draft invoices can be edited")
        self._lock_draft(invoice_id, organization_id)
        for field, label in (("shipping_amount", "Shipping amount"), ("round_off", "Round off")):   # B3
            check_amount_decimals(data.get(field), inv.currency, label)
        if "seller_entity_id" in data:
            data["seller_entity_id"] = self._legal_entities().resolve_issuing_entity(
                organization_id, data["seller_entity_id"],
            ).id
        from app.modules.tax import uk_tax_point_confirm

        typed = uk_tax_point_confirm.typed(self.db, inv, data.get("tax_date"))
        updated = self.repo.update(invoice_id, organization_id, **data)
        # Recalculate after discount_percentage change
        try:
            self.recalculate_invoice(invoice_id, organization_id)
        except Exception as e:
            logger.warning("Could not recalculate invoice %d during update: %s", invoice_id, e)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Invoice", invoice_id,
                       new_values={"tax_date": str(data["tax_date"]), "tax_point_suggestion": typed} if typed else None)
        return updated

    def get_invoice(self, invoice_id: int, organization_id: int) -> Invoice:
        inv = self.repo.db.query(Invoice).options(
            joinedload(Invoice.customer)
        ).filter(
            Invoice.id == invoice_id,
            Invoice.organization_id == organization_id
        ).first()
        if not inv:
            return self.repo.get_by_id(invoice_id, organization_id)
        return inv

    def tax_invoice_warning(self, inv: Invoice) -> Optional[str]:
        """What an Australian tax invoice, or an Indian draft that needs an e-invoice, is missing, for the invoice page. None for
        every other seller, and once the invoice is paid or cancelled."""
        from app.modules.billing.services import au_gst_document as au

        if inv.status in (InvoiceStatus.PAID, InvoiceStatus.CANCELLED):
            return None
        message, blocks = au.issue_check(self.db, inv.organization_id, inv, inv.customer,
                                         self.config_service.get_configuration(inv.organization_id))
        if message is None and inv.status == InvoiceStatus.DRAFT:
            from app.modules.billing.services import in_gst_document

            message = in_gst_document.issue_problem(self.db, inv.organization_id, inv)
            blocks = True
        if message is None:
            return self._einvoice_details_warning(inv)
        if inv.status != InvoiceStatus.DRAFT:
            return message + "."
        return message + (". It can't be issued until this is fixed." if blocks else ". You can still issue it.")

    def issue_warnings(self, inv: Invoice) -> List[dict]:
        """Items 365 to 367: what to look at before a draft is issued or an invoice is emailed. It never blocks anything."""
        from app.modules.billing.services import issue_warnings

        if inv.status not in (InvoiceStatus.DRAFT, InvoiceStatus.SENT):
            return []
        return issue_warnings.for_document(self.db, inv.organization_id, inv, [i.product_id for i in inv.items],
                                           issuing=inv.status == InvoiceStatus.DRAFT)

    def _einvoice_details_warning(self, inv: Invoice) -> Optional[str]:
        """India, only with the tenant flag india_einvoice_inv01_v12 on (default OFF)."""
        if inv.status != InvoiceStatus.DRAFT or not self._is_governed(inv):
            return None
        from app.modules.tax.einvoice_service import EInvoiceService

        found = EInvoiceService(self.db).details_warning(inv.organization_id, inv)
        if found is None:
            return None
        message, blocks = found
        return message + (" It can't be issued until this is fixed." if blocks else " You can still issue it.")

    def get_by_number(self, organization_id: int, number: str) -> Optional[Invoice]:
        return self.repo.get_by_number(organization_id, number)

    def list_invoices(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        status: Optional[str] = None, invoice_type: Optional[str] = None,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
        sort_by: str = "created_at", sort_order: str = "desc",
        currency: Optional[str] = None, min_amount: Optional[float] = None,
        max_amount: Optional[float] = None, payment_status: Optional[str] = None,
        is_overdue: Optional[bool] = None, owner_id: Optional[int] = None,
        contract_id: Optional[int] = None, subscription_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        listed = self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by, sort_order=sort_order,
            search_term=search_term, customer_id=customer_id,
            status=status, invoice_type=invoice_type,
            date_from=date_from, date_to=date_to,
            currency=currency, min_amount=min_amount,
            max_amount=max_amount, is_overdue=is_overdue,
            owner_id=owner_id, contract_id=contract_id,
            subscription_id=subscription_id,
        )
        from app.modules.billing.services.invoice_credits import attach_credits

        attach_credits(self.db, organization_id, listed["items"])
        return listed

    # ── Enterprise Dashboard ────────────────────────────────────────────────

    def get_enterprise_dashboard_stats(
        self, organization_id: int, date_from: Optional[str] = None, date_to: Optional[str] = None,
        currency_rates: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        return self.repo.get_enterprise_dashboard_stats(organization_id, date_from=date_from, date_to=date_to, currency_rates=currency_rates)

    def get_invoice_trend(self, organization_id: int, months: int = 12, currency_rates: Optional[Dict[str, float]] = None) -> List:
        return self.repo.get_invoice_trend(organization_id, months, currency_rates=currency_rates)

    def get_revenue_trend(self, organization_id: int, months: int = 12, currency_rates: Optional[Dict[str, float]] = None) -> List:
        """Last `months` calendar months of billed (`revenue`) and collected
        (`collected`) revenue -- the canonical series from services/metrics.py,
        the same one behind the overview dashboard's Revenue Trend."""
        from app.modules.billing.services.dashboard_service import BillingDashboardService
        from app.modules.billing.services.metrics import BillingMetrics

        start, end, _ = BillingDashboardService._series_window(months, None, None, None)
        return BillingMetrics(self.db, organization_id, currency_rates).revenue_series(start, end, "month")

    def get_payment_collection_trend(self, organization_id: int, months: int = 12) -> List:
        return self.repo.get_payment_collection_trend(organization_id, months)

    def get_status_distribution(self, organization_id: int) -> List:
        return self.repo.get_status_distribution(organization_id)

    def get_recent_activity(self, organization_id: int, limit: int = 10) -> List:
        return self.repo.get_recent_activity(organization_id, limit)

    def get_top_customers(
        self, organization_id: int, date_from: Optional[str] = None, date_to: Optional[str] = None, limit: int = 5,
    ) -> List:
        """Top customers by billed revenue in the range (canonical definition,
        inactive customers included)."""
        from app.modules.billing.services.metrics import BillingMetrics

        start = self.repo._parse_date_boundary(date_from, "date_from").date() if date_from else None
        end = self.repo._parse_date_boundary(date_to, "date_to").date() if date_to else None
        rows = BillingMetrics(self.db, organization_id).billed_by_customer(start, end, limit=limit)
        return [{**r, "total_amount": r["revenue"]} for r in rows]

    # Line fields copied as-is by duplicate_invoice: the copy keeps the source
    # invoice's prices instead of re-pricing every product line.
    _DUPLICATE_LINE_FIELDS = (
        "product_id", "item_type", "description", "quantity", "unit_price", "discount_percentage",
        "tax_percentage", "tax_rate_id", "is_tax_inclusive", "sort_order", "original_currency",
        "original_amount", "exchange_rate", "pricing_plan_id", "price_source", "pricing_details",
        "base_price", "resolved_price", "resolved_price_type",
    )

    def duplicate_invoice(self, invoice_id: int, organization_id: int, created_by: int) -> Invoice:
        """Copy an invoice (any status) into a new draft dated today, in one
        server call (BUG-12).

        The page used to do this in two requests: create an empty draft, then
        re-send every line through the item endpoint, which re-priced product
        lines through the pricing engine. A line the engine could no longer
        price (archived product, changed plan, no price in that currency) made
        the second request fail with a server error and left an empty draft
        behind. Here the lines keep the source invoice's own prices, and if
        copying fails the new draft is removed, so the user is never left with
        a half-made copy."""
        from app.modules.billing.utils.org_time import org_today

        src = self.repo.get_by_id(invoice_id, organization_id)
        src_items = self.item_repo.list_by_invoice(organization_id, invoice_id)
        today = org_today(self.db, organization_id)
        term_days = None
        if src.issue_date and src.due_date:
            term_days = max(0, (src.due_date - src.issue_date).days)

        def _value(v):
            return getattr(v, "value", v)

        header = {
            "issue_date": today,
            "due_date": today + timedelta(days=term_days) if term_days is not None else None,
            "currency": src.currency,
            "notes": src.notes,
            "payment_terms": _value(src.payment_terms),
            "po_number": src.po_number,
            "discount_percentage": src.discount_percentage,
            "shipping_amount": src.shipping_amount,
            "round_off": src.round_off,
            "seller_entity_id": src.seller_entity_id,
        }
        header = {k: v for k, v in header.items() if v is not None}
        copy = self.create_invoice(
            organization_id=organization_id, created_by=created_by, customer_id=src.customer_id,
            invoice_number=None, _skip_recalculate=True, **header,
        )
        try:
            currency = copy.currency or src.currency
            for idx, item in enumerate(sorted(src_items, key=lambda i: (i.line_number or 0, i.id))):
                data = {f: _value(getattr(item, f, None)) for f in self._DUPLICATE_LINE_FIELDS}
                data = {k: v for k, v in data.items() if v is not None}
                data.setdefault("description", "Item")
                if data.get("pricing_details"):        # the copy does not bill the same time again (item 397)
                    data["pricing_details"] = {k: v for k, v in data["pricing_details"].items() if k != "service_period"}
                data = self._calculate_populate_item_financials_or_use(data, currency)
                data["line_number"] = idx + 1
                self.item_repo.create_no_commit(organization_id, invoice_id=copy.id, **data)
            self.recalculate_invoice(copy.id, organization_id)   # commits the lines
        except Exception:
            self.db.rollback()
            try:
                self.repo.bulk_delete([copy.id], organization_id)
            except Exception:   # pragma: no cover - best effort cleanup
                logger.exception("Could not remove the incomplete copy %s of invoice %s", copy.id, invoice_id)
            raise
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "Invoice", copy.id,
                       new_values={"duplicated_from": invoice_id, "source_invoice_number": src.invoice_number})
        return self.get_invoice(copy.id, organization_id)

    def bulk_delete_invoices(self, organization_id: int, ids: List[int], updated_by: int) -> int:
        count = self.repo.bulk_delete(ids, organization_id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.DELETE, "Invoice", None, new_values={"deleted_ids": ids})
        return count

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

    def _validate_product_ownership(self, organization_id: int, product_id: Optional[int]) -> None:
        """A client-supplied product_id must belong to this organization.
        bulk_set_items (the path the Create Invoice wizard saves through) never
        checked it, so another tenant's product could be attached to a line."""
        if product_id is None:
            return
        owned = self.db.query(Product.id).filter(
            Product.id == product_id, Product.organization_id == organization_id,
        ).first()
        if owned is None:
            raise BadRequestException("Invalid product.")

    def add_item(self, invoice_id: int, organization_id: int, keep_quoted_price: bool = False, **data: Any) -> InvoiceItem:
        """keep_quoted_price: the line's unit price is already agreed (quote ->
        invoice for a GOVERNED entity, ZB-TAX-ARCH-001 Phase 3a fix (d)) and
        must not be re-resolved against today's price list."""
        discount_code = data.get("discount_code")
        data = filter_allowed(data, ITEM_ALLOWED_FIELDS)
        self._validate_tax_rate_ownership(organization_id, data.get("tax_rate_id"))
        inv = self.repo.get_by_id(invoice_id, organization_id)
        # A line sent without a tax rate gets the product's / org default
        # rate (services/line_tax.py); an explicit rate, even 0, is kept.
        from app.modules.billing.services.line_tax import apply_default_line_tax
        apply_default_line_tax(self.db, organization_id, data, inv.currency)
        if inv.status != InvoiceStatus.DRAFT:
            raise BadRequestException("Cannot add items to a finalized invoice. Create a credit note or adjustment instead.")
        self._lock_draft(invoice_id, organization_id)
        # Check for duplicate or missing line_number
        existing_items = self.item_repo.list_by_invoice(organization_id, invoice_id)
        if not data.get("line_number"):
            existing_lines = [item.line_number for item in existing_items if item.line_number is not None]
            data["line_number"] = (max(existing_lines) + 1) if existing_lines else 1
        elif any(item.line_number == data["line_number"] for item in existing_items):
            raise BadRequestException(f"Line number {data['line_number']} already exists on this invoice")
        product_id = data.get("product_id")
        if product_id is not None and not keep_quoted_price:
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
                data["resolved_price_type"] = data.get(
                    "resolved_price_type", "unit"
                )
            else:
                self._price_line(inv, organization_id, data, discount_code)
        # Recalculate financials server-side so unit_price/discount/tax/total
        # are 100% consistent with the price resolution semantics (unit vs
        # graduated/lump-sum), exactly like bulk_set_items does.
        data = self._calculate_populate_item_financials_or_use(data, inv.currency)
        item = self.item_repo.create(organization_id, invoice_id=invoice_id, **data)
        self.recalculate_invoice(invoice_id, organization_id)
        return item

    def _calculate_line_total(self, item_data: Dict[str, Any], currency: Optional[str] = None) -> Decimal:
        """Calculate line item total: (qty * unit_price) - discount + tax"""
        qty = Decimal(str(item_data.get("quantity", 1)))
        if item_data.get("original_amount") is not None:
            price = Decimal(str(item_data.get("original_amount")))
            rate = Decimal(str(item_data.get("exchange_rate", 1)))
        else:
            price = Decimal(str(item_data.get("unit_price", 0)))
            rate = Decimal("1.0")
        disc_pct = Decimal(str(item_data.get("discount_percentage", 0)))
        tax_pct = Decimal(str(item_data.get("tax_percentage", 0)))
        is_tax_inclusive = bool(item_data.get("is_tax_inclusive", False))
        res = CalculationService.calculate_line_item(qty, price, disc_pct, tax_percentage=tax_pct, exchange_rate=rate, is_tax_inclusive=is_tax_inclusive)
        return round_money(res["converted_line_total"], currency)

    def _price_line(self, inv: Invoice, organization_id: int, data: Dict[str, Any],
                    discount_code: Optional[str] = None) -> None:
        """Price a product line through the pricing engine, in the invoice's
        currency (the engine applies currency pricing / FX itself, so any
        client-side original_* conversion is dropped)."""
        from app.modules.billing.services.pricing_engine import PricingEngine

        currency = inv.currency or self.config_service.get_default_currency(organization_id)
        PricingEngine(self.db).apply_to_line_data(
            organization_id, data, currency, inv.customer_id,
            discount_codes=[discount_code] if discount_code else None,
        )
        for key in ("original_currency", "original_amount"):
            data.pop(key, None)
        data["exchange_rate"] = Decimal("1")

    def bulk_set_items(self, invoice_id: int, organization_id: int, items: List[Dict[str, Any]]) -> List[InvoiceItem]:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status != InvoiceStatus.DRAFT:
            raise BadRequestException("Cannot modify items on a finalized invoice. Create a credit note or adjustment instead.")
        self._lock_draft(invoice_id, organization_id)
        
        # Get invoice currency for conversion
        invoice_currency = inv.currency or self.config_service.get_default_currency(organization_id)
        from app.modules.billing.services.line_tax import apply_default_line_tax
        
        # Replace-all in ONE transaction: every line is validated, priced and
        # inserted before anything is committed (recalculate_invoice commits
        # last). Previously the delete and each insert committed on their own,
        # so a failure on line N left the invoice with the old lines deleted
        # and only lines 1..N-1 saved.
        try:
            # The time a subscription's line bills stays with the line of the same number and product (item 397).
            periods = {(i.line_number, i.product_id): (i.pricing_details or {}).get("service_period")
                       for i in self.item_repo.list_by_invoice(organization_id, invoice_id)}
            self.item_repo.delete_by_invoice(organization_id, invoice_id, commit=False)
            created_items = []
            for idx, it in enumerate(items):
                item_data = filter_allowed(it, ITEM_ALLOWED_FIELDS)
                self._validate_tax_rate_ownership(organization_id, item_data.get("tax_rate_id"))
                apply_default_line_tax(self.db, organization_id, item_data, invoice_currency)
                self._validate_product_ownership(organization_id, item_data.get("product_id"))
                # Product lines are priced by the pricing engine (drafts only --
                # this method refuses issued invoices); a hand-entered price is
                # sent as price_source "negotiated" and kept. A line with no
                # product_id is a manual (free-text) line: its description and
                # price are kept as entered.
                if item_data.get("product_id") is not None and                         (item_data.get("price_source") or "").lower() != PriceSource.NEGOTIATED.value:
                    self._price_line(inv, organization_id, item_data, it.get("discount_code"))

                # Handle currency conversion if product currency differs from invoice currency
                if item_data.get("original_currency") and item_data.get("original_amount"):
                    item_data = self._apply_currency_conversion(item_data, invoice_currency, organization_id)

                # Recalculate financials to be 100% correct in DB
                item_data = self._calculate_populate_item_financials_or_use(item_data, invoice_currency)
                item_data["line_number"] = idx + 1
                item_data["pricing_details"] = {k: v for k, v in (item_data.get("pricing_details") or {}).items() if k != "service_period"}
                period = periods.get((idx + 1, item_data.get("product_id")))
                if period:
                    item_data["pricing_details"]["service_period"] = period
                item_data["pricing_details"] = item_data["pricing_details"] or None
                created_items.append(self.item_repo.create_no_commit(organization_id, invoice_id=invoice_id, **item_data))

            # Recalculate invoice totals after items are set (commits the whole replace)
            self.recalculate_invoice(invoice_id, organization_id)
        except Exception:
            self.db.rollback()
            raise
        return created_items

    def _calculate_populate_item_financials_or_use(self, item_data: Dict[str, Any], currency: Optional[str] = None) -> Dict[str, Any]:
        qty = Decimal(str(item_data.get("quantity", 1)))
        if item_data.get("original_amount") is not None:
            price = Decimal(str(item_data.get("original_amount")))
            rate = Decimal(str(item_data.get("exchange_rate", 1)))
        else:
            price = Decimal(str(item_data.get("unit_price", 0)))
            rate = Decimal("1.0")
        disc_pct = Decimal(str(item_data.get("discount_percentage", 0)))
        tax_pct = Decimal(str(item_data.get("tax_percentage", 0)))
        is_tax_inclusive = bool(item_data.get("is_tax_inclusive", False))
        semantics = item_data.get("resolved_price_type") or "unit"
        res = CalculationService.calculate_line_item(
            qty, price, disc_pct, tax_percentage=tax_pct, exchange_rate=rate,
            is_tax_inclusive=is_tax_inclusive, price_semantics=semantics,
        )

        # We always populate these to keep DB correct
        item_data["converted_amount"] = round_money(res["converted_unit_price"], currency)
        item_data["unit_price"] = round_money(res["converted_unit_price"], currency)
        item_data["discount_amount"] = round_money(res["converted_discount"], currency)
        item_data["tax_amount"] = round_money(res["converted_tax_amount"], currency)
        item_data["total"] = round_money(res["converted_line_total"], currency)
        return item_data

    def list_items(self, invoice_id: int, organization_id: int) -> List[InvoiceItem]:
        self.repo.get_by_id(invoice_id, organization_id)
        return self.item_repo.list_by_invoice(organization_id, invoice_id)

    def recalculate_invoice(self, invoice_id: int, organization_id: int) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status != InvoiceStatus.DRAFT:
            raise BadRequestException("Cannot recalculate a finalized invoice. Only draft invoices can be recalculated.")
        self._lock_draft(invoice_id, organization_id)
        self.db.expire(inv)
        self.apply_document_calculation(inv)
        safe_commit_and_refresh(self.db, inv)
        return inv

    def apply_document_calculation(self, inv: Invoice) -> None:
        """The draft invoice's line and document amounts from its items (the body of recalculate_invoice), WITHOUT
        committing, so a caller that builds an invoice inside its own transaction (UK Part C, C4: a subscription
        billing a contract's lines) uses exactly the same calculation. recalculate_invoice = lock + this + commit."""
        # UK Part B, B2: with the tenant's billing.discount_before_tax flag on, the invoice discount reduces each
        # line before tax. Off (the default): exactly as before. Only drafts are ever recalculated.
        from app.modules.billing.services.calculation_service import discount_before_tax_enabled

        before_tax = discount_before_tax_enabled(inv.organization_id)
        document_discount = Decimal(str(inv.discount_percentage or 0)) if before_tax else Decimal("0")

        items_data = []
        for item in inv.items:
            qty = Decimal(str(item.quantity))
            if item.original_amount is not None:
                price = Decimal(str(item.original_amount))
                rate = Decimal(str(item.exchange_rate or 1))
            else:
                price = Decimal(str(item.unit_price))
                rate = Decimal("1.0")
            disc_pct = Decimal(str(item.discount_percentage or 0))
            tax_pct = Decimal(str(item.tax_percentage or 0))
            is_tax_inclusive = bool(getattr(item, "is_tax_inclusive", False))
            semantics = getattr(item, "resolved_price_type", None) or "unit"

            res = CalculationService.calculate_line_item(
                qty, price, disc_pct, tax_percentage=tax_pct, exchange_rate=rate,
                is_tax_inclusive=is_tax_inclusive, price_semantics=semantics,
                document_discount_percentage=document_discount,
            )

            # Sync individual item values in DB
            item.converted_amount = round_money(res["converted_unit_price"], inv.currency)
            item.unit_price = round_money(res["converted_unit_price"], inv.currency)
            item.discount_amount = round_money(res["converted_discount"], inv.currency)
            item.tax_amount = round_money(res["converted_tax_amount"], inv.currency)
            item.total = round_money(res["converted_line_total"], inv.currency)

            items_data.append({
                "quantity": qty,
                "unit_price": price,
                "discount_percentage": disc_pct,
                "tax_percentage": tax_pct,
                "exchange_rate": rate,
                "is_tax_inclusive": is_tax_inclusive,
                "price_semantics": semantics,
            })
            
        totals = self.calculate_invoice_totals(items_data, inv.discount_percentage, currency=inv.currency,
                                               discount_before_tax=before_tax)

        # Org rounding preferences (Payments: rounding method/precision; Tax: per
        # line / per invoice). Only for orgs whose document preferences apply;
        # everyone else keeps the maths above. Lines, tax and totals reconcile.
        from app.modules.billing.services.calculation_service import compute_document
        from app.modules.billing.services.document_prefs import get_document_prefs

        prefs = get_document_prefs(self.db, inv.organization_id)
        if prefs.applied and items_data:
            doc = compute_document(items_data, inv.discount_percentage, inv.currency, prefs,
                                   discount_before_tax=before_tax)
            for it, line in zip(inv.items, doc["lines"]):
                it.tax_amount, it.discount_amount, it.total = line["tax_amount"], line["discount_amount"], line["total"]
            totals = {"subtotal": doc["subtotal"], "discount_amount": doc["discount_amount"],
                      "tax_amount": doc["tax_amount"], "total_amount": doc["total_amount"]}

        inv.subtotal = totals["subtotal"]
        inv.discount_amount = totals["discount_amount"]
        inv.tax_amount = totals["tax_amount"]

        # Shipping and round-off are invoice-level adjustments applied after tax —
        # not part of CalculationService's line-item/document math, just added on
        # top of its result here, same as a formal invoice's "Shipping" and
        # "Round Off" lines. shipping_amount/round_off are not currency-converted
        # (they're entered directly in the invoice's own currency), only rounded.
        shipping = round_money(inv.shipping_amount or Decimal("0"), inv.currency)
        round_adjustment = round_money(inv.round_off or Decimal("0"), inv.currency)
        inv.shipping_amount = shipping
        inv.round_off = round_adjustment
        inv.total_amount = totals["total_amount"] + shipping + round_adjustment
        inv.balance_due = inv.total_amount - (inv.paid_amount or Decimal("0"))

    # ── Status Transitions ─────────────────────────────────────────────────

    def _require_line_items(self, invoice_id: int, organization_id: int) -> None:
        """An invoice with no line items has nothing to bill: finalizing or
        emailing one issued a numbered invoice for just its shipping amount
        (or for 0.00). A fully-discounted invoice with real lines is still
        allowed -- only the empty case is rejected."""
        if not self.item_repo.list_by_invoice(organization_id, invoice_id):
            raise BadRequestException("Add at least one line item before issuing this invoice.")

    def _enforce_credit_limit(self, inv: Invoice) -> None:
        """Customer Setting "Block invoices over credit limit": refuse to
        issue an invoice that takes the customer over their credit limit.
        With the setting off (default) the forms only warn."""
        check = self.customer_service.credit_check(
            inv.customer_id, inv.organization_id, inv.total_amount, inv.currency,
        )
        if check["over_limit"] and check["block"]:
            raise BadRequestException(
                check["message"] + " Invoices over the credit limit are blocked in Customer Settings."
            )

    def complete_save(self, invoice_id: int, organization_id: int, actor_id: int) -> Invoice:
        """The last step of "Save" in the invoice form, per Invoicing -> Draft
        Behaviour: "Save as draft" leaves the invoice a draft for review;
        "Issue immediately" issues it on save (numbering, status, and the
        auto-send setting all apply exactly as for Finalize). An invoice with no
        line items stays a draft. Orgs whose document preferences do not apply
        keep today's behaviour (a saved invoice is a draft)."""
        from app.modules.billing.services.document_prefs import get_document_prefs

        inv = self.repo.get_by_id(invoice_id, organization_id)
        prefs = get_document_prefs(self.db, organization_id)
        if inv.status == InvoiceStatus.DRAFT and prefs.applied and prefs.draft_behaviour == "auto_finalize" and inv.items:
            return self.finalize_invoice(invoice_id, organization_id, actor_id)
        return inv

    def finalize_with_operation(self, invoice_id: int, organization_id: int, updated_by: int,
                                expected_revision: Optional[int] = None, enforce_credit_limit: bool = True):
        """R2-4: finalize for callers that opted in with expected_revision. Returns (invoice, operation): the
        operation is set only when work continues asynchronously (provider outbox in flight, or waiting for the
        tax authority), so the route answers 202 and the caller follows GET /api/v1/tax/operations/{id}.
        Refusals and holds raise exactly as finalize_invoice does (the operation records them as HELD)."""
        from app.modules.tax.einvoice_service import StatutoryPending
        from app.modules.tax.operation_models import OperationState
        from app.modules.tax.operation_service import OperationService

        invoice = None
        try:
            invoice = self.finalize_invoice(invoice_id, organization_id, updated_by,
                                            enforce_credit_limit=enforce_credit_limit,
                                            expected_revision=expected_revision)
        except StatutoryPending:
            pass                      # the authority's answer is not known yet: the operation stays STATUTORY_PENDING
        row = OperationService(self.db).latest_for(organization_id, "invoice", invoice_id)
        if invoice is None:
            invoice = self.repo.get_by_id(invoice_id, organization_id)
        waiting = row is not None and row.state in (OperationState.FINALIZING, OperationState.STATUTORY_PENDING)
        return invoice, (row if waiting and invoice.status != InvoiceStatus.SENT else None)

    def finalize_invoice(self, invoice_id: int, organization_id: int, updated_by: int,
                         enforce_credit_limit: bool = True, expected_revision: Optional[int] = None) -> Invoice:
        # ZB-SA-CMD-003 §18 — real, server-enforced circuit breaker (not a
        # UI-only switch): a Super Admin can pause new invoice finalization
        # platform-wide via BillingKillSwitchService. Converted to a plain
        # BadRequestException (400) here rather than letting the raw
        # BillingBlockedError propagate to the generic 500 handler.
        from app.modules.super_admin.kill_switch_service import (
            TENANT_INVOICE_FINALIZATION,
            BillingBlockedError,
            BillingKillSwitchService,
        )

        try:
            BillingKillSwitchService(self.db).require_enabled(TENANT_INVOICE_FINALIZATION)
        except BillingBlockedError as exc:
            raise BadRequestException(str(exc))

        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status == InvoiceStatus.DRAFT:
            self._lock_for_issue(invoice_id, organization_id)     # P6: the invoice row first, as every edit does
        # R2-17: the counter is bumped by database triggers, which an object already loaded in this session
        # cannot see, so it is read from the row itself.
        stored_revision = self.db.query(Invoice.revision).filter(Invoice.id == inv.id).scalar() or 1
        if expected_revision is not None and stored_revision != expected_revision:
            # R2-4 (Doc 02 section 04): the caller saw an older version of this invoice. Nothing has been done.
            from app.core.exceptions import ConflictException

            raise ConflictException(
                "The invoice changed since you loaded it. Reload it, check the lines and totals, and finalize again.",
                error_code="REVISION_CONFLICT",
                extra={"current_revision": stored_revision, "expected_revision": expected_revision, "retryable": False},
            )
        self._validate_status_transition(inv.status, InvoiceStatus.SENT)
        self._require_line_items(invoice_id, organization_id)
        self._require_customer_tax_id(inv, organization_id)
        self._require_uk_buyer_name_and_address(inv, organization_id)
        self._refuse_missing_seller(inv, organization_id, updated_by)
        self._apply_period_close(inv, organization_id)
        old_status = inv.status.value
        if self._is_governed(inv):
            # Tax comes from the committed governed quote, never from the
            # client-sent percentages the legacy recalculation would use.
            # P1-3: the operation exists (committed) before any check or provider call; a refusal leaves it HELD.
            from app.modules.tax.operation_service import OperationService

            operations = OperationService(self.db)
            operations.begin(organization_id, "invoice", invoice_id, updated_by)
            gate = self._governed_gate()
            try:
                quote = gate.prepare(inv, updated_by)
                self._ensure_statutory_registration(inv, quote, operations, updated_by, gate.is_remote(quote))
                if gate.is_remote(quote):
                    # Provider tax: transactional outbox (Phase 4a-1). Returns SENT,
                    # or a locked DRAFT that reconciliation finishes.
                    return gate.provider_issuance().issue(inv, quote, updated_by)
                return self.complete_governed_issue(inv, quote, updated_by)
            except BadRequestException as exc:
                self.db.rollback()
                if self._stored_status(invoice_id) == InvoiceStatus.SENT:      # another request issued it meanwhile
                    self._lock_for_issue(invoice_id, organization_id)          # answers 409 ALREADY_FINALIZED
                from app.modules.tax.einvoice_service import StatutoryPending

                if not isinstance(exc, StatutoryPending):
                    # StatutoryPending (P1-5) stays STATUTORY_PENDING: the authority's answer is not known yet.
                    operations.record_hold(organization_id, "invoice", invoice_id,
                                           getattr(exc, "code", None) or type(exc).__name__.upper()[:60],
                                           str(getattr(exc, "message", exc)))
                raise
        from app.modules.tax import certification_enforcement as cert

        cert.audit_legacy_manual(self.db, inv)             # R2-2 / Q1: log only, never blocks legacy manual tax
        self.recalculate_invoice(invoice_id, organization_id)
        if enforce_credit_limit:
            self._enforce_credit_limit(inv)
        self._stamp_issue_tax_context(inv, organization_id)
        self._claim_issue(inv)
        inv.status = InvoiceStatus.SENT
        inv.sent_at = utc_now_naive()
        issued_details.keep(self.db, inv)                         # item 358: committed together with the status
        self._record_status_history(organization_id, invoice_id, old_status, InvoiceStatus.SENT, updated_by)
        self._record_invoice_tax_snapshots(invoice_id, organization_id, updated_by)
        from app.modules.zoikosuite import recording as zs_recording

        self.db.flush()
        zs_recording.record_invoice_issued(self.db, inv)          # same transaction; off unless the rollout flag is on
        self.audit.log(organization_id, updated_by, BillingAuditAction.SEND, "Invoice", invoice_id)
        safe_commit_and_refresh(self.db, inv)
        self._notify_invoice_event(inv, "invoice_issued", f"Invoice {inv.invoice_number} issued", self._issued_body(inv))
        self._after_issue(inv, updated_by, emailed=False)
        first_invoice.tell_once(self.db, invoice_id, organization_id)                # item 376
        return self.repo.get_by_id(invoice_id, organization_id)

    def _apply_period_close(self, inv: Invoice, organization_id: int) -> None:
        """TENANT_PERIOD_CLOSE=enforce: an invoice dated in a closed period is not issued into it. A legacy (manual tax)
        invoice takes the next open day and the original date is recorded; a governed invoice carries a committed tax
        quote for its date, so it is refused with the reason and must be re-dated to an open period and re-quoted."""
        from app.modules.tax import tenant_period_close as tpc

        if tpc.mode(organization_id) == "off" or inv.issue_date is None:
            return
        original = inv.issue_date
        effective, close = tpc.effective_date(self.db, organization_id, inv.seller_entity_id, original)
        if close is None:
            return
        if self._is_governed(inv):
            raise BadRequestException("This month is closed. Choose a date in an open month and get a new tax quote.")
        inv.issue_date = effective
        if inv.tax_date == original:
            inv.tax_date = effective
        if inv.due_date is not None:                        # payment terms stay the same length
            inv.due_date = effective + (inv.due_date - original)
        tpc.record_redirect(self.db, organization_id, "invoice", inv.id, original, effective, close)

    def _refuse_unregistered_einvoice(self, inv: Invoice) -> None:
        """Emailing a draft issues it, but only finalize registers an Indian e-invoice. Without this check the customer
        would receive an invoice with no IRN and no signed QR code."""
        from app.modules.tax.einvoice_service import EInvoiceService

        if self._is_governed(inv) and EInvoiceService(self.db).needs_irn(inv.organization_id, inv):
            raise BadRequestException("This invoice needs an e-invoice. Finalize it first, then email it.")

    def _ensure_statutory_registration(self, inv: Invoice, quote, operations, actor_id, is_remote: bool) -> None:
        """P1-5: an invoice that needs an Indian IRN is issued only after the authority registered it. The
        operation goes to STATUTORY_PENDING (committed) first; failure leaves it pending or held, never issued."""
        from app.modules.tax.einvoice_service import EInvoiceService, StatutoryRejected

        service = EInvoiceService(self.db)
        if not service.needs_irn(inv.organization_id, inv):
            return
        if is_remote:
            raise StatutoryRejected("Provider-computed tax cannot be registered with the Indian e-invoice portal "
                                    "yet; this invoice cannot be issued.", "IRP_PROVIDER_UNSUPPORTED")
        row = operations.active_for(inv.organization_id, "invoice", inv.id)
        if row is not None:
            operations.statutory_pending(row, quote.id)
            self.db.commit()
        service.register(inv.organization_id, actor_id, inv, quote, operation_id=getattr(row, "operation_id", None))

    def _require_customer_tax_id(self, inv: Invoice, organization_id: int) -> None:
        """Billing Configuration -> Require Tax ID: with it on, an invoice is not issued to a customer who has
        no tax ID (tax id, GST, VAT or PAN). Off by default."""
        extra = getattr(self.config_service.get_configuration(organization_id), "customer_extra_settings", None) or {}
        if extra.get("require_tax_id_on_invoices") is not True:
            return
        customer = inv.customer
        if customer is not None and all(
            not str(getattr(customer, f, "") or "").strip() for f in ("tax_id", "gst_number", "vat_number", "pan")
        ):
            name = getattr(customer, "display_name", None) or getattr(customer, "company_name", None) or f"#{customer.id}"
            raise BadRequestException(
                f"Customer {name} has no tax ID, and the organization requires one on every invoice. "
                "Add a tax ID to the customer, or turn off \"Require tax ID\" in Billing Configuration."
            )

    def _require_uk_buyer_name_and_address(self, inv: Invoice, organization_id: int) -> None:
        """VAT Regulations 1995 reg 14(1)(e): a UK VAT invoice to a VAT-registered business buyer is not issued
        without the buyer's name and address (uk_vat_document.missing_buyer_particular). Every issue path calls this
        before the invoice leaves DRAFT; nothing has changed when it refuses."""
        from app.modules.billing.services import uk_vat_document as ukdoc

        unfit = ukdoc.unfit_seller(self.db, organization_id, inv)       # spec v2.0 section 7: a test company, or only a brand name
        if unfit:
            raise ukdoc.UkInvoiceRefused(*unfit)
        message = ukdoc.missing_buyer_particular(self.db, organization_id, inv, inv.customer,
                                                 self.config_service.get_configuration(organization_id))
        if message is None:                    # reg 14(1)(d): the seller's own name, address and VAT number (governed VAT)
            message = ukdoc.missing_seller_particular(self.db, organization_id, inv,
                                                      self.config_service.get_configuration(organization_id))
        if message is None:                    # item 109: tax typed by hand by a UK company with no VAT number
            message = ukdoc.manual_vat_without_number(
                self.db, organization_id, inv, self.config_service.get_configuration(organization_id),
                any(Decimal(str(i.tax_percentage or 0)) > 0 or Decimal(str(i.tax_amount or 0)) > 0
                    for i in self.item_repo.list_by_invoice(organization_id, inv.id)))
        if message is None:                    # Australia: the ABN and the other tax-invoice items (GST Act s 29-70)
            from app.modules.billing.services import au_gst_document as au

            message, blocks = au.issue_check(self.db, organization_id, inv, inv.customer,
                                             self.config_service.get_configuration(organization_id))
            if not blocks:                     # tax typed by hand: a warning on the invoice page, never a refusal
                message = None
        if message is None:                    # India, automatic GST only: the seller's GSTIN (rule 46(a))
            from app.modules.billing.services import in_gst_document

            message = in_gst_document.issue_problem(self.db, organization_id, inv)
        if message in ukdoc.REFUSAL_CODES:
            raise ukdoc.UkInvoiceRefused(ukdoc.REFUSAL_CODES[message], message)
        if message:
            raise BadRequestException(message)

    def refuse_typed_vat_without_number(self, invoice_id: int, organization_id: int, rates) -> None:
        """Item 109, at the moment the VAT is typed: the same rule as at issue, before anything is saved."""
        from app.modules.billing.services import uk_vat_document as ukdoc

        if not any(Decimal(str(r or 0)) > 0 for r in rates):
            return
        message = ukdoc.manual_vat_without_number(self.db, organization_id, self.repo.get_by_id(invoice_id, organization_id),
                                                  self.config_service.get_configuration(organization_id), True)
        if message:
            raise BadRequestException(message)

    def _notify_invoice_event(self, inv: Invoice, kind: str, title: str, body: str) -> None:
        """Bell notification for the org's admins, committed on its own
        right after the event it describes (never blocks the event)."""
        from app.modules.notifications import in_app

        try:
            if in_app.notify_org(self.db, inv.organization_id, kind, title, body,
                                 link=f"/billing/invoices/{inv.id}", entity_type="invoice", entity_id=inv.id):
                self.db.commit()
        except Exception:  # noqa: BLE001
            self.db.rollback()
            logger.exception("In-app notification failed for invoice %s", inv.id)

    def _issued_body(self, inv: Invoice, email: Optional[str] = None) -> str:
        customer = inv.customer
        name = (customer.display_name or customer.company_name) if customer else f"customer #{inv.customer_id}"
        total = format_amount(inv.total_amount or 0, inv.currency)
        body = f"{inv.currency} {total} billed to {name}."
        return body + (f" Emailed to {email}." if email else "")

    # ── Invoicing Settings flows run after an invoice is issued ──────────

    def _after_issue(self, inv: Invoice, actor_id: Optional[int], emailed: bool) -> None:
        """Invoicing Settings that act once an invoice is issued:
        - enable_auto_apply_credits: apply the customer's open credit notes
          (same currency, oldest first) to the new balance;
        - auto_send_invoices: email an invoice that was issued without being
          sent (Finalize); the Send action already emails it.
        Each step is best-effort: a failure is logged and never undoes the
        issue itself."""
        # Discounts used by this invoice's lines count against their usage
        # limits from the moment it is issued (never for drafts).
        try:
            from app.modules.billing.services.pricing_engine import PricingEngine

            PricingEngine(self.db).log_discount_usage_for_invoice(inv)
        except Exception:  # noqa: BLE001
            self.db.rollback()
            logger.exception("Discount usage logging failed for invoice %s", inv.id)
        # Keep the customer's cached outstanding_balance (Over Credit Limit
        # KPI / list filter) current: it was only refreshed on payments.
        try:
            self.customer_service.sync_outstanding_balance(inv.customer_id, inv.organization_id)
        except Exception:  # noqa: BLE001
            self.db.rollback()
            logger.exception("Outstanding balance sync failed for invoice %s", inv.id)
        config = self.config_service.get_configuration(inv.organization_id)
        if getattr(config, "enable_auto_apply_credits", False):
            try:
                self.auto_apply_credits(inv.id, inv.organization_id, actor_id)
            except Exception:  # noqa: BLE001
                self.db.rollback()
                logger.exception("Auto-apply credits failed for invoice %s", inv.id)
        if not emailed and getattr(config, "auto_send_invoices", False):
            try:
                self.send_invoice_via_email(inv.id, inv.organization_id, actor_id)
            except Exception:  # noqa: BLE001
                self.db.rollback()
                logger.exception("Auto-send failed for invoice %s", inv.id)

    def auto_apply_credits(self, invoice_id: int, organization_id: int, actor_id: Optional[int]) -> Decimal:
        """Apply the customer's issued / partially applied credit notes in the
        invoice's currency, oldest first, until the balance or the credit runs
        out. Returns the amount applied."""
        from app.modules.billing.models import CreditNote, CreditNoteStatus
        from app.modules.billing.services.credit_note_service import CreditNoteService

        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status not in (InvoiceStatus.SENT, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID):
            return Decimal("0")
        credits = (
            self.db.query(CreditNote)
            .filter(
                CreditNote.organization_id == organization_id,
                CreditNote.customer_id == inv.customer_id,
                CreditNote.status.in_([CreditNoteStatus.ISSUED, CreditNoteStatus.PARTIALLY_APPLIED]),
                CreditNote.remaining_amount > 0,
                CreditNote.deleted_at.is_(None),
            )
            .order_by(CreditNote.issue_date, CreditNote.id)
            .all()
        )
        applied = Decimal("0")
        cn_service = CreditNoteService(self.db)
        for cn in credits:
            inv = self.repo.get_by_id(invoice_id, organization_id)
            balance = Decimal(str(inv.balance_due or 0))
            if balance <= 0:
                break
            if cn.currency and inv.currency and cn.currency != inv.currency:
                continue
            amount = min(Decimal(str(cn.remaining_amount)), balance)
            cn_service.apply_to_invoice(cn.id, organization_id, invoice_id, amount, actor_id)
            applied += amount
        return applied

    LATE_FEE_SUFFIX = "-LATE"

    def apply_late_fee(self, invoice_id: int, organization_id: int, actor_id: Optional[int]) -> Optional[Invoice]:
        """At most ONE late-fee invoice per overdue invoice, ever.

        Fee source:
        - Dunning Levels: when any active level has a fee, the fee is that of
          the lowest such level the invoice has reached (min_days_overdue),
          i.e. level fee_amount + fee_percentage of the balance due
          (dunning_service.level_fee). Not reached yet -> no fee yet; the
          overdue job retries on later runs.
        - Otherwise the Invoicing Settings late payment fee (flat + %).
        A flat amount counts only for an invoice in the currency it was set in; any other invoice gets the percentage part.

        Idempotency: the fee invoice is "<invoice>-LATE". Any invoice with that
        number -- voided, cancelled or soft-deleted included -- means the fee
        was already issued; the (organization_id, invoice_number) unique
        constraint also stops a concurrent second one. Fee invoices never get
        a fee of their own (_is_late_fee_invoice). The overdue invoice is not edited.
        """
        from sqlalchemy.exc import IntegrityError

        from app.modules.billing.services.dunning_service import flat_fee, late_fee_level, level_fee, org_has_dunning_fees

        inv = self.repo.get_by_id(invoice_id, organization_id)
        if self._is_late_fee_invoice(inv):
            return None
        number = f"{inv.invoice_number}{self.LATE_FEE_SUFFIX}"
        already = self.db.query(Invoice.id).filter(
            Invoice.organization_id == organization_id, Invoice.invoice_number == number,
        ).first()
        if already is not None:
            return None
        balance = Decimal(str(inv.balance_due or 0))
        if balance <= 0:
            return None

        today = utc_now_naive().date()
        base = self.config_service.get_default_currency(organization_id)
        if org_has_dunning_fees(self.db, organization_id):
            days_overdue = (today - inv.due_date).days if inv.due_date else 0
            level = late_fee_level(self.db, organization_id, days_overdue)
            if level is None:
                return None
            raw_fee = level_fee(level, balance, inv.currency, base)
            source = f"dunning level {level.level_number} ({level.name})"
        else:
            config = self.config_service.get_configuration(organization_id)
            flat = flat_fee(getattr(config, "late_payment_fee_flat", 0), getattr(config, "late_payment_fee_currency", None),
                            base, inv.currency)
            pct = Decimal(str(getattr(config, "late_payment_fee_percentage", 0) or 0))
            if flat <= 0 and pct <= 0:
                return None
            raw_fee = flat + balance * pct / Decimal("100")
            source = "Invoicing Settings"
        fee = round_money(raw_fee, inv.currency)
        if fee <= 0:
            return None
        try:
            fee_inv = self.create_invoice(
                organization_id=organization_id, created_by=actor_id, customer_id=inv.customer_id,
                invoice_number=number, issue_date=today, due_date=today, currency=inv.currency,
                notes=f"Late payment fee for invoice {inv.invoice_number} ({source}).",
            )
        except (AlreadyExistsException, IntegrityError):
            self.db.rollback()
            return None  # a concurrent run issued it
        self.add_item(fee_inv.id, organization_id, description=f"Late payment fee - {inv.invoice_number}",
                      quantity=Decimal("1"), unit_price=fee, tax_percentage=Decimal("0"))
        # A late fee is owed regardless of the credit limit.
        return self.finalize_invoice(fee_inv.id, organization_id, actor_id, enforce_credit_limit=False)

    def _is_late_fee_invoice(self, inv) -> bool:
        """A fee invoice is "<base>-LATE" where invoice <base> exists for the
        same customer (an ordinary invoice may happen to end in "-LATE")."""
        number = inv.invoice_number or ""
        if not number.endswith(self.LATE_FEE_SUFFIX):
            return False
        base = number[: -len(self.LATE_FEE_SUFFIX)]
        return self.db.query(Invoice.id).filter(
            Invoice.organization_id == inv.organization_id,
            Invoice.invoice_number == base,
            Invoice.customer_id == inv.customer_id,
        ).first() is not None

    def apply_pending_late_fees(self, organization_id: int) -> int:
        """Late fees for invoices already OVERDUE that have none yet (a
        dunning level with a fee may be reached days after the invoice went
        overdue). Idempotent; returns how many fee invoices were issued."""
        rows = self.db.query(Invoice.id).filter(
            Invoice.organization_id == organization_id,
            Invoice.is_active == True,  # noqa: E712
            Invoice.status == InvoiceStatus.OVERDUE,
            Invoice.balance_due > 0,
        ).all()
        issued = 0
        for (invoice_id,) in rows:
            if self.apply_late_fee(invoice_id, organization_id, None) is not None:
                issued += 1
        return issued

    def mark_sent(self, invoice_id: int, organization_id: int, updated_by: int) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status == InvoiceStatus.SENT:
            return inv
        return self.finalize_invoice(invoice_id, organization_id, updated_by)

    def send_invoice_via_email(self, invoice_id: int, organization_id: int, sent_by: int) -> Dict[str, Any]:
        """Validate customer email, generate the PDF, deliver the email, and
        ONLY THEN update status to SENT.

        PDF generation and email delivery must both succeed before the
        invoice is marked sent — either failing leaves the invoice in its
        prior status untouched (no status mutation, no sent_at, no commit).
        Note: send_invoice_email/send_approval_email never raise on SMTP
        failure — they return False — so both an exception and a False
        return are treated as delivery failure here.
        """
        from app.services.email_service import send_invoice_email

        started = utc_now_naive()

        # ZB-SA-CMD-003 §9.2 — "Pause customer billing communications":
        # stops outbound customer billing emails while preserving generated
        # artifacts (the invoice itself is untouched).
        from app.modules.super_admin.kill_switch_service import (
            TENANT_BILLING_COMMUNICATIONS,
            BillingBlockedError,
            BillingKillSwitchService,
        )

        try:
            BillingKillSwitchService(self.db).require_enabled(TENANT_BILLING_COMMUNICATIONS)
        except BillingBlockedError as exc:
            raise BadRequestException(str(exc))

        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status == InvoiceStatus.SENT and inv.sent_at is not None and inv.sent_at > started:
            self._lock_for_issue(invoice_id, organization_id)      # sent while this request was starting: a double click

        if inv.status == InvoiceStatus.DRAFT:
            # Emailing a draft issues it, so it obeys the same "pause invoice
            # finalization" breaker as finalize_invoice (Phase 0 finding 1).
            from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION

            try:
                BillingKillSwitchService(self.db).require_enabled(TENANT_INVOICE_FINALIZATION)
            except BillingBlockedError as exc:
                raise BadRequestException(str(exc))

        if inv.status not in (InvoiceStatus.DRAFT, InvoiceStatus.SENT):
            raise BadRequestException(f"Cannot send invoice in '{inv.status.value}' status. Only draft or sent invoices can be emailed.")

        customer = self.customer_service.get_customer(inv.customer_id, organization_id)
        email = (customer.email or "").strip()
        if not email or "@" not in email:
            raise BadRequestException(
                f"Customer '{customer.company_name}' does not have a valid email address. "
                "Please update the customer profile before sending."
            )

        self._require_line_items(invoice_id, organization_id)
        issuing = inv.status == InvoiceStatus.DRAFT
        if issuing:
            self._lock_for_issue(invoice_id, organization_id)
            self._require_uk_buyer_name_and_address(inv, organization_id)
            self._refuse_missing_seller(inv, organization_id, sent_by)
            self._refuse_unregistered_einvoice(inv)
            self._enforce_credit_limit(inv)  # emailing a draft issues it
        governed_quote = None
        if inv.status == InvoiceStatus.DRAFT and self._is_governed(inv):
            gate = self._governed_gate()
            try:
                governed_quote = gate.prepare(inv, sent_by)
            except BadRequestException:
                if self._stored_status(invoice_id) == InvoiceStatus.SENT:      # another request issued it meanwhile
                    self._lock_for_issue(invoice_id, organization_id)          # answers 409 ALREADY_FINALIZED
                raise
            if gate.is_remote(governed_quote):
                issuing = False                      # the outbox has its own claim
                # Provider tax: issue through the outbox first; no PDF or email
                # until the invoice is SENT (Phase 4a-1).
                issuance = gate.provider_issuance()
                inv = issuance.issue(inv, governed_quote, sent_by)
                governed_quote = None
                if inv.status != InvoiceStatus.SENT:
                    # Recorded on the outbox row: emailed exactly once after
                    # the invoice is issued (Phase 4a-1 fix 5).
                    issuance.request_send(inv.id, sent_by)
                    return {
                        "invoice_id": inv.id, "invoice_number": inv.invoice_number, "status": "ISSUING",
                        "email_sent_to": None, "email_delivered": False, "sent_at": None,
                        "message": "Issuing — waiting on the tax provider. The invoice will be emailed once, "
                                   "as soon as it is issued.",
                    }
            else:
                gate.apply(inv, governed_quote)      # rolled back with everything else if delivery fails
        elif inv.status == InvoiceStatus.DRAFT:
            self.recalculate_invoice(invoice_id, organization_id)
            inv = self.repo.get_by_id(invoice_id, organization_id)
            # Rolled back together with the status change if delivery fails.
            self._stamp_issue_tax_context(inv, organization_id)

        if issuing:                    # again: working out the tax may have committed, which ends the first lock
            self._lock_for_issue(invoice_id, organization_id)
            issued_details.take(self.db, inv)          # item 358: this email already shows what is saved with the status below
        old_status = inv.status.value
        shown = issued_details.customer(self.db, inv, customer)      # the address it is sent to stays the customer's own

        review_url = f"{settings.FRONTEND_URL.rstrip('/')}/invoice/{self._public_invoice_token(invoice_id)}"

        issue_date_str = document_date(self.db, organization_id, inv, inv.issue_date or inv.created_at or utc_now_naive())
        due_date_str = document_date(self.db, organization_id, inv, inv.due_date or utc_now_naive())
        items = self.item_repo.list_by_invoice(organization_id, invoice_id)
        # Line items and totals formatted by the billing service
        # (document_lines); the email template only displays them, in the
        # same order as the public invoice page.
        from app.modules.billing.services.document_lines import format_document_totals, format_line_items, tax_layout_totals
        from app.modules.billing.utils.money_display import money_display

        doc_currency = inv.currency or self.config_service.get_default_currency(organization_id)
        # Billing Configuration display settings (precision, show discount /
        # tax breakdown / shipping) apply to the email's amounts and rows.
        with money_display(issued_details.config(self.db, inv, self.config_service.get_configuration(organization_id))):
            totals = format_document_totals(inv, doc_currency, paid_amount=inv.paid_amount or 0)
            line_items = format_line_items(self.db, organization_id, items, doc_currency, total_attr="total")
            own_config = issued_details.config(self.db, inv, self.config_service.get_configuration(organization_id))
            layout = tax_layout_totals(self.db, inv, items, issuing_config(self.db, inv, own_config), doc_currency)

        # PDF generation must succeed before the invoice can be marked SENT —
        # a failed PDF is no longer silently downgraded to "send without
        # attachment". Nothing has been mutated on `inv` yet, so a plain
        # rollback (defensive — covers any DB-level error inside PDF
        # generation, not just Python-level ones) leaves the session clean.
        from app.modules.tax.document_statutory import EInvoiceQrUnreadable

        try:
            from app.modules.billing.services.pdf_service import generate_invoice_pdf
            org_config = self.config_service.get_configuration(organization_id)
            # This email issues the invoice, so its copy is the issued one (never the DRAFT watermark). The stored
            # status still changes only after delivery.
            pdf_bytes = generate_invoice_pdf(inv, customer, items, org_config, db=self.db, status=InvoiceStatus.SENT)
        except EInvoiceQrUnreadable:
            self.db.rollback()
            issued_details.drop(inv)
            raise                               # the message says why; never emailed without its QR code
        except Exception as e:
            logger.warning("Failed to generate PDF for invoice %d, invoice was not sent: %s", invoice_id, e)
            self.db.rollback()
            issued_details.drop(inv)
            raise BadRequestException("Failed to generate the invoice PDF. Invoice was not marked as sent.")

        from app.modules.billing.services import vat_invoice

        new_design = vat_invoice.view(self.db, inv, items, customer, org_config)      # item 397: the same texts as the PDF
        try:
            email_sent = send_invoice_email(
                issuer=issuer_branding(self.db, organization_id, inv),
                email=email,
                customer_name=shown.display_name or shown.company_name,
                recipient_first_name=customer.first_name or "",
                invoice_number=inv.invoice_number or f"#{inv.id}",
                issue_date=issue_date_str,
                due_date=due_date_str,
                total_amount=totals["total_amount"],
                currency=doc_currency,
                status="Issued",
                balance_due=totals["balance_due"],
                subtotal=totals["subtotal"],
                discount_amount=totals["discount_amount"],
                discount_percentage=totals["discount_percentage"],
                tax_amount=totals["tax_amount"],
                shipping_amount=totals.get("shipping_amount", ""),
                amount_paid=totals["amount_paid"],
                total_excluding_tax=layout.get("total_excluding_tax", ""),
                prices_include_tax=layout.get("prices_include_tax", False),
                layout_tax_label=layout.get("tax_label", ""),
                reference=inv.po_number or "",
                notes=inv.notes or "",
                line_items=line_items,
                vat_invoice=new_design,
                organization_id=organization_id,
                # The email pipeline commits its own log rows. In this session that would end the lock on the draft
                # before it is marked SENT, and a second request would email it again.
                db=None if issuing else self.db,
                pdf_bytes=pdf_bytes,
                pdf_filename=f"{inv.invoice_number or f'invoice-{inv.id}'}.pdf",
                review_url=review_url,
                # One event per explicit send: draft AND sent invoices may be
                # (re)emailed, so each user-initiated send is distinct. Without
                # an event_id the dedupe key was template+recipient, which
                # refused every invoice after the first to the same customer.
                event_id=f"invoice_sent:{invoice_id}:{uuid.uuid4().hex}",
                target_record_id=str(invoice_id),
            )
        except Exception as e:
            logger.warning("Failed to send invoice email for invoice %d: %s", invoice_id, e)
            email_sent = False

        if not email_sent:
            self.db.rollback()
            issued_details.drop(inv)
            failed_inv = self.repo.get_by_id(invoice_id, organization_id)
            self._notify_invoice_event(
                failed_inv, "email_failed", f"Invoice {failed_inv.invoice_number or invoice_id} email failed",
                f"The email to {email} could not be delivered, so the invoice was not marked as sent. "
                "Check Email delivery status in organization settings.",
            )
            raise BadRequestException("Failed to send the invoice email. Invoice was not marked as sent.")

        # Both PDF generation and email delivery succeeded — only now is the
        # invoice actually transitioned to SENT and committed (with the
        # governed tax quote, when there is one, in the same transaction).
        inv.status = InvoiceStatus.SENT
        inv.sent_at = utc_now_naive()
        if issuing:
            issued_details.save(self.db, inv)
        if governed_quote is not None:
            self._governed_gate().commit(inv, governed_quote, sent_by)
        from app.modules.zoikosuite import recording as zs_recording

        self.db.flush()
        zs_recording.record_invoice_issued(self.db, inv)          # same transaction; off unless the rollout flag is on
        self.db.commit()
        self.db.refresh(inv)
        # Emailing is "invoice sent" (Notifications switch notify_invoice_sent);
        # finalize without email is "invoice created" (notify_invoice_created).
        self._notify_invoice_event(inv, "invoice_sent", f"Invoice {inv.invoice_number} sent", self._issued_body(inv, email))
        if old_status == InvoiceStatus.DRAFT.value:
            self._after_issue(inv, sent_by, emailed=True)
            inv = self.repo.get_by_id(invoice_id, organization_id)

        self._record_status_history(organization_id, invoice_id, old_status, InvoiceStatus.SENT.value, sent_by, "Sent via email")
        if inv.tax_quote_id is None:
            self._record_invoice_tax_snapshots(invoice_id, organization_id, sent_by)
        self.audit.log(
            organization_id, sent_by, BillingAuditAction.SEND, "Invoice", invoice_id,
            new_values={"email_sent_to": email, "email_delivered": True},
        )
        # Snapshot everything the response needs now, before attempting the
        # communication log — a failure there rolls back and expires ORM
        # objects, and the response must not depend on `inv` staying loaded.
        response = {
            "invoice_id": inv.id,
            "invoice_number": inv.invoice_number,
            "status": inv.status.value,
            "email_sent_to": email,
            "email_delivered": True,
            "sent_at": inv.sent_at.isoformat() if inv.sent_at else None,
            "message": f"Invoice emailed to {email}",
        }

        # Logging the communication is a secondary side effect — its failure
        # (e.g. table unavailable) must never be reported to the caller as an
        # email delivery failure, since the email itself already went out.
        self.comms_repo.record_event_safe(
            organization_id=organization_id,
            invoice_id=invoice_id,
            event_type=CommunicationEventType.EMAIL_SENT,
            status=CommunicationEventStatus.DELIVERED,
            recipient=email,
            subject=f"Invoice {response['invoice_number']}",
            body_preview=f"Invoice {response['invoice_number']} sent to {email}",
            event_metadata={"email_delivered": True, "attempt_via": "manual"},
            created_by=sent_by,
        )
        if old_status == InvoiceStatus.DRAFT.value:
            first_invoice.tell_once(self.db, invoice_id, organization_id)      # item 376

        return response

    # ── Public Invoice View / Payment (no auth — token in the emailed link) ──

    def _public_invoice_token(self, invoice_or_id: Union[Invoice, int]) -> str:
        """Stateless, signed v2 token for the public invoice/payment link.
        Format: base64url("v2.{invoice_id}.{version}.{expires_ts}.{hmac}")
        HMAC-SHA256 over "v2|id|version|expires_ts" (also matching "v2|invoice|id|version|expires_ts").
        """
        if isinstance(invoice_or_id, Invoice):
            inv_id = invoice_or_id.id
            version = getattr(invoice_or_id, "public_link_version", 1) or 1
        else:
            inv_id = int(invoice_or_id)
            inv = self.db.query(Invoice.public_link_version).filter(Invoice.id == inv_id).first()
            version = inv[0] if inv and inv[0] is not None else 1

        ttl_days = getattr(settings, "PUBLIC_INVOICE_LINK_TTL_DAYS", 90) or 90
        now_utc = datetime.now(timezone.utc)
        expires_ts = int((now_utc + timedelta(days=ttl_days)).timestamp())
        secret = signing_secret()

        # HMAC over "v2|id|version|expires_ts" as specified by ZB-SEC-PRIV-001
        payload = f"v2|{inv_id}|{version}|{expires_ts}"
        sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        raw = f"v2.{inv_id}.{version}.{expires_ts}.{sig}"
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    def _resolve_public_invoice(self, token: str) -> Invoice:
        if not token:
            raise NotFoundException("Invoice", 0)
        secret = signing_secret()
        now_ts = int(datetime.now(timezone.utc).timestamp())

        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
            parts = raw.split(".")

            # v2 format: v2.{invoice_id}.{version}.{expires_ts}.{hmac}
            if len(parts) == 5 and parts[0] == "v2":
                _, invoice_id_str, version_str, expires_str, sig = parts
                if not invoice_id_str.isdigit() or not version_str.isdigit() or not expires_str.isdigit():
                    raise ValueError("invalid format")

                invoice_id = int(invoice_id_str)
                version = int(version_str)
                expires_ts = int(expires_str)

                # Check expiry
                if expires_ts < now_ts:
                    raise NotFoundException("Invoice", 0)

                # Verify HMAC: supports standard spec ("v2|id|version|expires_ts") and scoped ("v2|invoice|...")
                expected_spec = hmac.new(
                    secret.encode(),
                    f"v2|{invoice_id}|{version}|{expires_ts}".encode(),
                    hashlib.sha256,
                ).hexdigest()
                expected_scoped = hmac.new(
                    secret.encode(),
                    f"v2|invoice|{invoice_id}|{version}|{expires_ts}".encode(),
                    hashlib.sha256,
                ).hexdigest()

                if not (hmac.compare_digest(sig, expected_spec) or hmac.compare_digest(sig, expected_scoped)):
                    raise ValueError("bad signature")

            # Legacy format: {invoice_id}.{hmac}
            elif len(parts) == 2 and parts[0].isdigit():
                invoice_id_str, sig = parts
                invoice_id = int(invoice_id_str)
                # UK Part B, B3: old links are rejected unless PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL is a valid date
                # that is today or later (an old link cannot say whether it is an invoice or a quote link). When
                # allowed they count as version 1, so a revoked document never opens.
                from app.modules.billing.services.public_link_policy import legacy_public_links_allowed

                if not legacy_public_links_allowed():
                    raise ValueError("old-format public links are not accepted")
                version = 1

                expected = hmac.new(
                    secret.encode(),
                    invoice_id_str.encode(),
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    raise ValueError("bad signature")

                logger.info("Legacy public invoice token used for invoice %d", invoice_id)
            else:
                raise ValueError("unrecognized token format")

        except Exception:
            raise NotFoundException("Invoice", 0)

        inv = self.db.query(Invoice).options(
            joinedload(Invoice.customer)
        ).filter(Invoice.id == invoice_id).first()

        if inv is None or inv.deleted_at is not None:
            raise NotFoundException("Invoice", 0)

        # Version match check (for v2 tokens)
        if version is not None and getattr(inv, "public_link_version", 1) != version:
            raise NotFoundException("Invoice", 0)

        # Voided / cancelled invoices cannot be resolved
        if inv.status == InvoiceStatus.CANCELLED or getattr(inv, "is_active", True) is False:
            raise NotFoundException("Invoice", 0)

        return inv

    def get_public_invoice_link(self, invoice_id: int, organization_id: int) -> Dict[str, str]:
        """Authenticated lookup of the signed v2 link that gets emailed to
        the customer, so the internal invoice-detail UI's "preview" button can
        open a link that actually resolves."""
        inv = self.repo.get_by_id(invoice_id, organization_id)  # tenant-isolation check; raises NotFoundException
        token = self._public_invoice_token(inv)
        return {
            "token": token,
            "url": f"{settings.FRONTEND_URL.rstrip('/')}/invoice/{token}",
        }

    def revoke_public_link(self, invoice_id: int, organization_id: int, updated_by: Optional[int] = None) -> Dict[str, Any]:
        """Revoke active public invoice link by bumping public_link_version."""
        inv = self.repo.get_by_id(invoice_id, organization_id)
        inv.public_link_version = (getattr(inv, "public_link_version", 1) or 1) + 1
        safe_commit_and_refresh(self.db, inv)
        self.audit.log(
            organization_id,
            updated_by,
            BillingAuditAction.UPDATE,
            "Invoice",
            invoice_id,
            new_values={"public_link_version": inv.public_link_version},
        )
        self._close_payment_links(inv, organization_id, "closed to payment (its link was revoked)")
        return {
            "invoice_id": invoice_id,
            "public_link_version": inv.public_link_version,
            "status": "revoked",
        }

    def get_public_invoice(self, token: str) -> Dict[str, Any]:
        """Public-safe snapshot of an invoice for the customer-facing view &
        payment page. Only fields the recipient should see are exposed — no
        internal pricing/tax-rate details, no org internals, no audit trail."""
        from app.services.email_service import _get_org_branding
        from app.modules.billing.services.stripe_service import StripeService

        inv = self._resolve_public_invoice(token)
        branding = {**_get_org_branding(inv.organization_id, db=self.db), **issuer_branding(self.db, inv.organization_id, inv)}
        config = issued_details.config(self.db, inv, self.config_service.get_configuration(inv.organization_id))
        customer = issued_details.customer(self.db, inv, inv.customer)
        items = sorted(inv.items or [], key=lambda i: i.line_number or 0)

        currency = inv.currency or self.config_service.get_default_currency(inv.organization_id)

        from app.modules.billing.utils.money_display import display_number, display_prefs_from_config

        prefs = display_prefs_from_config(config)

        def _money(v) -> str:
            # Billing Configuration currency precision (display only).
            if prefs["precision"] is None:
                return format_amount(v if v is not None else 0, currency)
            from app.modules.billing.utils.money_display import money_display

            with money_display(config):
                return display_number(v if v is not None else 0, currency)

        def _fmt_date(d) -> Optional[str]:
            return document_date(self.db, inv.organization_id, inv, d, config) if d else None

        balance = Decimal(str(inv.balance_due if inv.balance_due is not None else inv.total_amount or 0))
        paid = Decimal(str(inv.paid_amount or 0))
        payable = balance > 0 and inv.status in (
            InvoiceStatus.SENT, InvoiceStatus.OVERDUE, InvoiceStatus.PARTIALLY_PAID,
        )
        if inv.status == InvoiceStatus.PAID or (balance <= 0 and inv.status in (InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID)):
            payment_status = "paid"
        elif paid > 0 and balance > 0:
            payment_status = "partially_paid"
        elif inv.status in (InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED, InvoiceStatus.WRITTEN_OFF):
            payment_status = "uncollectable"
        else:
            payment_status = "unpaid"

        # Billing Configuration -> Payments "Payment methods shown to customers"
        # (supported_payment_methods) is the one list the public page offers
        # offline methods from (bank transfer, UPI, cash, offline). Card
        # payment is offered when Stripe Connect is ready (below). Migration
        # b6c7d8e9f0a1 folded the old per-method toggles into this list.
        gateways = [str(m).strip().lower() for m in (config.supported_payment_methods or []) if str(m).strip()]

        # Both conditions every payment path enforces (platform key + the
        # org's active, charge-enabled Connect account), with a safe reason
        # code when either fails -- logged server-side and sent to the page
        # so it can say what is actually wrong.
        from app.modules.billing.services.stripe_connect_service import online_payment_readiness
        readiness = online_payment_readiness(self.db, inv.organization_id, log=payable)
        stripe_configured = readiness["available"]

        payload = {
            "id": inv.id,
            "invoice_number": inv.invoice_number,
            "invoice_type": inv.invoice_type.value if inv.invoice_type else "standard",
            "status": inv.status.value if inv.status else "draft",
            "issue_date": _fmt_date(inv.issue_date),
            "due_date": _fmt_date(inv.due_date),
            "paid_at": inv.paid_at.strftime("%d %b %Y %H:%M") if inv.paid_at else None,
            "currency": currency,
            "subtotal": _money(inv.subtotal),
            "discount_percentage": str(inv.discount_percentage or 0),
            "discount_amount": _money(inv.discount_amount),
            "tax_amount": _money(inv.tax_amount),
            "shipping_amount": _money(inv.shipping_amount),
            "round_off": _money(inv.round_off),
            "total_amount": _money(inv.total_amount),
            "paid_amount": _money(paid),
            "balance_due": _money(balance),
            "notes": inv.notes,
            # Payment Settings -> Payment notes (e.g. bank details, how to pay), shown under the invoice.
            "payment_notes": (getattr(config, "payment_extra_settings", None) or {}).get("payment_notes") or "",
            # Billing Configuration -> Invoicing display switches and currency
            # symbol position, applied by the public invoice page.
            "display": {
                "show_discount": prefs["show_discount"],
                "show_tax_breakdown": prefs["show_tax_breakdown"],
                "show_shipping": prefs["show_shipping"],
                "currency_position": prefs["position"],
                # Tax tab: label printed beside tax ("GST"), and the Invoicing
                # watermark / template the page renders.
                "tax_label": branding.get("tax_name") or prefs["tax_label"],
                "hide_tax_column": prefs["hide_tax_column"],
                "watermark": prefs["watermark"],
                "template": prefs["template"],
            },
            # Seller block: "GSTIN: ..." when set in Tax settings.
            "seller_registration": prefs["registration_line"],
            "po_number": inv.po_number,
            "payment_terms": inv.payment_terms or (config.default_payment_terms.value if config.default_payment_terms else None),
            "customer": {
                "name": (customer.display_name or customer.company_name) if customer else "",
                "email": (customer.email or "") if customer else "",
                "phone": (customer.phone or "") if customer else "",
                "mobile": (customer.mobile or "") if customer else "",
                "billing_address": (customer.billing_address or "") if customer else "",
                "shipping_address": (customer.shipping_address or "") if customer else "",
                "gst_number": (customer.gst_number or "") if customer else "",
                "vat_number": (customer.vat_number or "") if customer else "",
                "pan": (customer.pan or "") if customer else "",
            },
            "items": [
                {
                    "line_number": item.line_number,
                    "item_type": item.item_type.value if item.item_type else "product",
                    "description": item.description,
                    "quantity": str(item.quantity),
                    "unit_price": _money(item.unit_price),
                    "discount_percentage": str(item.discount_percentage or 0),
                    "discount_amount": _money(item.discount_amount),
                    "tax_percentage": str(item.tax_percentage or 0),
                    "tax_amount": _money(item.tax_amount),
                    "total_amount": _money(item.total),
                }
                for item in items
            ],
            "company": {
                "name": branding.get("company_name", "Zoiko Billing"),
                "logo_url": config.invoice_logo_url or branding.get("own_logo_url", ""),
                "support_email": branding.get("support_email", ""),
                "website": branding.get("website", ""),
                "billing_address": branding.get("billing_address", ""),
            },
            "payment": {
                "payment_status": payment_status,
                "amount_paid": _money(paid),
                "balance_due": _money(balance),
                "payable": bool(payable),
                "due_date": _fmt_date(inv.due_date),
                "payment_terms": inv.payment_terms or (config.default_payment_terms.value if config.default_payment_terms else None),
                "gateways": gateways,
                "stripe": {
                    "configured": stripe_configured,
                    "reason": readiness["reason"],
                    "publishable_key": StripeService.publishable_key() if stripe_configured else None,
                },
            },
        }
        return self._with_uk_vat(payload, inv, items, config, _money, _fmt_date)

    def _with_uk_vat(self, payload: Dict[str, Any], inv, items, config, money, fmt_date) -> Dict[str, Any]:
        """UK Part A: the UK VAT invoice fields for the public page. Only adds keys (none is removed or renamed);
        for any invoice that does not get the UK VAT layout, uk_vat_layout is False and the new values are empty."""
        from app.modules.billing.services import uk_vat_document as ukdoc

        config = issuing_config(self.db, inv, config)
        uk = ukdoc.invoice_facts(self.db, inv, items, config)
        payload["uk_vat_layout"] = uk is not None and uk.seller.uk_layout
        # Australia (28 Dec 2026): the same fields with Australian words; tax_layout says which country's layout it is.
        payload["tax_layout"] = uk.seller.country_code if uk is not None else None
        payload["tax_word"] = uk.seller.terms.tax if uk is not None else None
        payload["seller_tax_number"] = f"{uk.seller.terms.number_label} {uk.seller.vat_number}" if uk is not None else None
        payload["document_title"] = (uk.seller.terms.invoice_title if uk is not None and uk.seller.au_layout
                                     and (inv.tax_amount or 0) != 0 else None)
        if uk is None and (inv.tax_amount or 0) != 0:
            from app.modules.billing.services import in_gst_document as india

            if india.governed_seller(self.db, inv.organization_id, inv) is not None:
                payload["document_title"] = india.TITLE
        buyer = issued_details.customer(self.db, inv, inv.customer)
        payload["buyer_tax_lines"] = (ukdoc.buyer_lines(self.db, inv.organization_id, buyer, uk.seller.terms)
                                      if uk is not None and uk.seller.au_layout and buyer is not None else [])
        from app.modules.billing.services import vat_invoice

        payload["vat_invoice"] = vat_invoice.view(self.db, inv, items, inv.customer, config)     # item 397; None = the page as before
        if payload["vat_invoice"] is not None:
            payload["notes"] = payload["vat_invoice"]["notes"]
        payload["tax_point"] = fmt_date(uk.tax_point) if uk is not None and uk.tax_point else None
        payload["total_excluding_tax"] = money(uk.total_excluding_vat) if uk is not None else None
        payload["seller_vat_number"] = uk.seller.vat_number if payload["uk_vat_layout"] else None
        for item, row in zip(items, payload["items"]):
            line = uk.lines.get(item.id) if uk is not None else None
            row["net_amount"] = money(line.net) if line is not None else None
            row["price_includes_tax"] = bool(item.is_tax_inclusive)
            row["tax_rate_label"] = line.rate_label if line is not None else None
        return payload

    def create_public_checkout_session(self, token: str) -> Dict[str, Any]:
        """Create a Stripe Checkout session from the public invoice link.

        This is the hook the frontend "Pay now" button calls. When Stripe is
        not configured (STRIPE_SECRET_KEY unset or tenant has not connected/activated
        Stripe Connect), it returns a graceful placeholder so the payment UI
        can display a friendly notice instead of failing raw.
        """
        from app.modules.billing.services.stripe_service import StripeService

        inv = self._resolve_public_invoice(token)
        if not StripeService.is_configured():
            return {
                "configured": False,
                "checkout_url": None,
                "invoice_number": inv.invoice_number,
                "message": "Online card payments are not enabled yet. Please contact the sender to complete payment.",
            }
        svc = StripeService(self.db)
        try:
            # Return only to the configured application origin. Checkout's
            # redirect parameters are supplied by an unauthenticated browser,
            # so never trust them as destinations (open-redirect/phishing).
            # FRONTEND_URL, or the local app when checkout was started from an
            # allowed loopback origin (local development) -- see
            # checkout_return_base; never an arbitrary Origin header.
            from app.core.cors import checkout_return_base

            invoice_url = f"{checkout_return_base()}/invoice/{token}"
            result = svc.create_checkout_session(
                organization_id=inv.organization_id,
                invoice_id=inv.id,
                success_url=f"{invoice_url}?paid=true&session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{invoice_url}?cancelled=true",
                created_by=None,
            )
            result["configured"] = True
            return result
        except BadRequestException as exc:
            msg = str(exc)
            if (
                "Stripe is not connected" in msg
                or "Stripe connection is not active" in msg
                or "charges are disabled" in msg
                or "payment certification is complete" in msg
            ):
                return {
                    "configured": False,
                    "checkout_url": None,
                    "invoice_number": inv.invoice_number,
                    "message": "Online card payments are not enabled yet for this merchant. Please contact the sender to complete payment.",
                }
            raise

    def record_payment(self, invoice_id: int, organization_id: int, amount: Decimal, updated_by: int) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status in (InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED):
            raise BadRequestException(f"Cannot record payment on a {inv.status.value} invoice")
        if amount <= 0:
            raise BadRequestException("Payment amount must be positive")
        if inv.balance_due <= 0:
            raise BadRequestException("Invoice is already fully paid")
        if amount > inv.balance_due:
            raise BadRequestException(
                f"Payment amount {amount} exceeds remaining balance {inv.balance_due}"
            )
        old_status = inv.status.value
        # balance_due is decremented incrementally from its current
        # (already-correct) value, not recomputed as total_amount -
        # paid_amount, which would silently discard any write-off reduction
        # already applied to balance_due independently of paid_amount (see
        # record_write_off). This method is the credit-note settlement path
        # (CreditNoteService.apply_to_invoice) as well as any other direct
        # caller — a credit note is not cash, but it reduces the same
        # collectible balance_due that cash payments draw down.
        self._apply_balance_delta(invoice_id, organization_id, paid_delta=amount, balance_delta=-amount,
                                  forbid_statuses=(InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED), min_balance=amount)
        self.db.refresh(inv)
        if inv.balance_due <= 0:
            inv.status = InvoiceStatus.PAID
            inv.paid_at = utc_now_naive()
        else:
            inv.status = InvoiceStatus.PARTIALLY_PAID
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(organization_id, invoice_id, old_status, inv.status.value, updated_by)
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.PAY, "Invoice", invoice_id,
            new_values={"amount": str(amount), "balance_due": str(inv.balance_due), "status": inv.status.value},
        )
        self._close_payment_links(inv, organization_id, "paid another way (a payment or credit was recorded)")
        return inv

    def record_refund(self, invoice_id: int, organization_id: int, amount: Decimal, updated_by: int) -> Invoice:
        """Inverse of record_payment — reopens invoice balance when money is
        refunded back out. Called by RefundService.complete_refund for
        invoice-sourced refunds; never mutates a cancelled invoice."""
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status == InvoiceStatus.CANCELLED:
            raise BadRequestException("Cannot record a refund on a cancelled invoice")
        if amount <= 0:
            raise BadRequestException("Refund amount must be positive")
        if amount > (inv.paid_amount or Decimal("0")):
            raise BadRequestException(
                f"Refund amount {amount} exceeds the invoice's paid amount {inv.paid_amount}"
            )
        old_status = inv.status.value
        # balance_due is reopened incrementally, not recomputed as
        # total_amount - paid_amount, which would silently discard any
        # write-off reduction already applied to balance_due independently
        # of paid_amount (see record_write_off).
        self._apply_balance_delta(invoice_id, organization_id, paid_delta=-amount, balance_delta=amount,
                                  forbid_statuses=(InvoiceStatus.CANCELLED,), min_paid=amount)
        self.db.refresh(inv)
        if inv.paid_amount <= 0:
            inv.status = InvoiceStatus.REFUNDED
        elif inv.balance_due > 0:
            inv.status = InvoiceStatus.PARTIALLY_PAID
        else:
            inv.status = InvoiceStatus.PAID
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(
            organization_id, invoice_id, old_status, inv.status.value, updated_by,
            reason=f"Refunded {amount}",
        )
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.REFUND, "Invoice", invoice_id,
            new_values={"amount": str(amount), "balance_due": str(inv.balance_due), "status": inv.status.value},
        )
        return inv

    def record_write_off(self, invoice_id: int, organization_id: int, amount: Decimal, updated_by: int) -> Invoice:
        """Reduce an invoice's outstanding balance because collection has been
        given up on. Unlike record_payment/record_refund, no money moves and
        paid_amount is untouched — only balance_due shrinks. Called by
        WriteOffService.execute_write_off for invoice-sourced write-offs;
        never mutates a cancelled or already fully-paid invoice."""
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status in (InvoiceStatus.CANCELLED, InvoiceStatus.PAID, InvoiceStatus.REFUNDED):
            raise BadRequestException(f"Cannot write off a {inv.status.value} invoice")
        if amount <= 0:
            raise BadRequestException("Write-off amount must be positive")
        if amount > (inv.balance_due or Decimal("0")):
            raise BadRequestException(
                f"Write-off amount {amount} exceeds the invoice's outstanding balance {inv.balance_due}"
            )
        old_status = inv.status.value
        self._apply_balance_delta(invoice_id, organization_id, balance_delta=-amount, min_balance=amount,
                                  forbid_statuses=(InvoiceStatus.CANCELLED, InvoiceStatus.PAID, InvoiceStatus.REFUNDED))
        self.db.refresh(inv)
        if inv.balance_due <= 0:
            inv.status = InvoiceStatus.WRITTEN_OFF
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(
            organization_id, invoice_id, old_status, inv.status.value, updated_by,
            reason=f"Written off {amount}",
        )
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.WRITE_OFF, "Invoice", invoice_id,
            new_values={"amount": str(amount), "balance_due": str(inv.balance_due), "status": inv.status.value},
        )
        self._close_payment_links(inv, organization_id, "written off")
        return inv

    def reverse_write_off(self, invoice_id: int, organization_id: int, amount: Decimal, updated_by: int) -> Invoice:
        """Inverse of record_write_off — reopens invoice balance when a
        write-off is reversed. Called by WriteOffService.reverse_write_off;
        never mutates a cancelled invoice."""
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status == InvoiceStatus.CANCELLED:
            raise BadRequestException("Cannot reverse a write-off on a cancelled invoice")
        if amount <= 0:
            raise BadRequestException("Reversal amount must be positive")
        old_status = inv.status.value
        self._apply_balance_delta(invoice_id, organization_id, balance_delta=amount, forbid_statuses=(InvoiceStatus.CANCELLED,))
        self.db.refresh(inv)
        if inv.balance_due > 0:
            if (inv.paid_amount or Decimal("0")) > 0:
                inv.status = InvoiceStatus.PARTIALLY_PAID
            elif inv.due_date and inv.due_date < utc_now_naive().date():
                inv.status = InvoiceStatus.OVERDUE
            else:
                inv.status = InvoiceStatus.SENT
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(
            organization_id, invoice_id, old_status, inv.status.value, updated_by,
            reason=f"Write-off reversed {amount}",
        )
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.REVERSE, "Invoice", invoice_id,
            new_values={"amount": str(amount), "balance_due": str(inv.balance_due), "status": inv.status.value},
        )
        return inv

    def cancel_invoice(self, invoice_id: int, organization_id: int, reason: Optional[str] = None, updated_by: int = None) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        self._validate_status_transition(inv.status, InvoiceStatus.CANCELLED)
        old_status = inv.status.value
        self._claim_status(inv, [inv.status], InvoiceStatus.CANCELLED)      # P6: only if still in the status we read
        inv.status = InvoiceStatus.CANCELLED
        inv.cancelled_at = utc_now_naive()
        inv.cancellation_reason = reason
        inv.public_link_version = (getattr(inv, "public_link_version", 1) or 1) + 1
        self._void_provider_transaction(inv, updated_by)
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(organization_id, invoice_id, old_status, InvoiceStatus.CANCELLED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.CANCEL, "Invoice", invoice_id)
        self._close_payment_links(inv, organization_id, "cancelled")
        return inv

    def void_invoice(self, invoice_id: int, organization_id: int, reason: Optional[str] = None, updated_by: int = None) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        if inv.status in (InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED):
            raise BadRequestException("Invoice cannot be voided")
        if inv.status != InvoiceStatus.DRAFT:
            self._validate_status_transition(inv.status, InvoiceStatus.CANCELLED)
        old_status = inv.status.value
        self._claim_status(inv, [inv.status], InvoiceStatus.CANCELLED)      # P6: only if still in the status we read
        inv.status = InvoiceStatus.CANCELLED
        inv.cancelled_at = utc_now_naive()
        inv.cancellation_reason = reason or "Voided"
        # is_active is deliberately left alone: the invoice list filters on it,
        # so clearing it made a voided (issued, numbered) invoice vanish from
        # the list and the audit trail, unlike a cancelled one. CANCELLED
        # status already keeps it out of balances and outstanding totals.
        inv.public_link_version = (getattr(inv, "public_link_version", 1) or 1) + 1
        self._void_provider_transaction(inv, updated_by)
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(organization_id, invoice_id, old_status, InvoiceStatus.CANCELLED.value, updated_by, reason or "Voided")
        self.audit.log(organization_id, updated_by, BillingAuditAction.VOID, "Invoice", invoice_id)
        self._close_payment_links(inv, organization_id, "voided")

        try:
            from app.services.email_service import send_invoice_voided_email
            recipient_email = getattr(inv.customer, "email", None) if inv.customer else None
            customer_name = getattr(inv.customer, "display_name", "Valued Customer") if inv.customer else "Valued Customer"
            if recipient_email:
                send_invoice_voided_email(
                    issuer=issuer_branding(self.db, organization_id, inv),
                    email=recipient_email,
                    customer_name=customer_name,
                    invoice_number=inv.invoice_number,
                    reason=reason or "Voided",
                    organization_id=organization_id,
                    db=self.db,
                )
        except Exception as mail_exc:
            logger.warning("Failed to dispatch void_invoice email: %s", mail_exc)

        return inv

    def mark_overdue(self, invoice_id: int, organization_id: int, updated_by: int) -> Invoice:
        inv = self.repo.get_by_id(invoice_id, organization_id)
        self._validate_status_transition(inv.status, InvoiceStatus.OVERDUE)
        old_status = inv.status.value
        inv.status = InvoiceStatus.OVERDUE
        safe_commit_and_refresh(self.db, inv)
        self._record_status_history(organization_id, invoice_id, old_status, InvoiceStatus.OVERDUE.value, updated_by)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "Invoice", invoice_id)
        balance = format_amount(inv.balance_due or 0, inv.currency)
        self._notify_invoice_event(inv, "invoice_overdue", f"Invoice {inv.invoice_number} is overdue",
                                   f"{inv.currency} {balance} was due on {inv.due_date}.")
        return inv

    def process_overdue_invoices(self, organization_id: int, updated_by: int) -> Dict[str, Any]:
        """Manually, on-demand transition every SENT/PARTIALLY_PAID invoice
        in this org whose due_date has passed to OVERDUE.

        This is the org-scoped, on-demand counterpart to
        tasks/overdue_invoices.py's scheduled job (which only runs when
        ENABLE_RECURRING_BILLING_SCHEDULER is on, across every organization).
        Lets an operator force the transition for their own org without
        needing the global scheduler enabled -- e.g. right before checking
        the Collections Queue or running Dunning, or as the org's only
        mechanism at all if the scheduler is intentionally left off.
        Each invoice is processed independently; one failure never aborts
        the rest of the batch, matching the scheduled job's behavior.
        """
        from app.modules.billing.utils.org_time import org_today
        today = org_today(self.db, organization_id)
        candidates = (
            self.db.query(Invoice)
            .filter(
                Invoice.organization_id == organization_id,
                Invoice.is_active == True,
                Invoice.status.in_([InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID]),
                Invoice.due_date.isnot(None),
                # Payments "Grace Period (Days)": overdue only after the grace days.
                Invoice.due_date < today - timedelta(
                    days=max(int(getattr(self.config_service.get_configuration(organization_id),
                                         "grace_period_days", 0) or 0), 0)),
            )
            .all()
        )
        marked, failed, errors = 0, 0, []
        for inv in candidates:
            try:
                self.mark_overdue(invoice_id=inv.id, organization_id=organization_id, updated_by=updated_by)
                marked += 1
            except Exception as exc:
                failed += 1
                errors.append({"invoice_id": inv.id, "invoice_number": inv.invoice_number, "error": str(exc)})
        return {
            "found": len(candidates),
            "marked_overdue": marked,
            "failed": failed,
            "errors": errors,
        }

    # ── Queries ────────────────────────────────────────────────────────────

    def list_overdue(self, organization_id: int) -> List[Invoice]:
        # The /overdue endpoint serializes these through InvoiceResponse, whose
        # customer_* fields are model properties that lazy-load Invoice.customer
        # per row. Eager-load the relationship so N invoices don't trigger N
        # extra queries (N+1).
        return self.repo.list_overdue_with_customer(organization_id)

    def list_due_between(self, organization_id: int, start_date: str, end_date: str) -> List[Invoice]:
        return self.repo.list_due_between(organization_id, start_date, end_date)

    def get_outstanding_total(self, organization_id: int) -> float:
        return self.repo.get_outstanding_total(organization_id)

    def get_dashboard_stats(self, organization_id: int, period: Optional[str] = None, currency_rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        return self.repo.get_dashboard_stats(organization_id, period=period, currency_rates=currency_rates)

    # ── Status History ─────────────────────────────────────────────────────

    def list_status_history(self, invoice_id: int, organization_id: int) -> List[InvoiceStatusHistory]:
        self.repo.get_by_id(invoice_id, organization_id)
        return self.history_repo.list_by_invoice(organization_id, invoice_id)

    # ── Communication History ─────────────────────────────────────────────

    def list_communications(self, invoice_id: int, organization_id: int) -> List[InvoiceCommunication]:
        self.repo.get_by_id(invoice_id, organization_id)
        return self.comms_repo.list_by_invoice_safe(organization_id, invoice_id)

    def add_communication_note(
        self, invoice_id: int, organization_id: int, created_by: int,
        note: str, **kwargs: Any,
    ) -> InvoiceCommunication:
        self.repo.get_by_id(invoice_id, organization_id)
        return self.comms_repo.record_event(
            organization_id=organization_id,
            invoice_id=invoice_id,
            event_type=CommunicationEventType.NOTE_ADDED,
            recipient=None,
            subject=None,
            body_preview=note[:500] if note else None,
            event_metadata={"note": note, **kwargs},
            created_by=created_by,
        )

    # ── Invoice Timeline ──────────────────────────────────────────────────

    def get_timeline(self, invoice_id: int, organization_id: int) -> List[Dict[str, Any]]:
        self.repo.get_by_id(invoice_id, organization_id)
        entries = []

        for sh in self.history_repo.list_by_invoice(organization_id, invoice_id):
            entries.append({
                "timestamp": sh.created_at,
                "event_type": "status_change",
                "title": f"Status changed to {plain_status(sh.to_status)}",
                "description": sh.reason,
                "actor_id": sh.changed_by,
                "metadata": {
                    "from_status": sh.from_status,
                    "to_status": sh.to_status,
                    "status_history_id": sh.id,
                },
            })

        for comm in self.comms_repo.list_by_invoice_safe(organization_id, invoice_id):
            entries.append({
                "timestamp": comm.created_at,
                "event_type": comm.event_type,
                "title": {
                    CommunicationEventType.EMAIL_SENT: "Invoice emailed",
                    CommunicationEventType.EMAIL_DELIVERED: "Email delivered",
                    CommunicationEventType.EMAIL_BOUNCED: "Email bounced",
                    CommunicationEventType.EMAIL_FAILED: "Email failed",
                    CommunicationEventType.REMINDER_SENT: "Reminder sent",
                    CommunicationEventType.SMS_SENT: "SMS sent",
                    CommunicationEventType.NOTE_ADDED: "Note added",
                    CommunicationEventType.MANUAL_RESEND: "Manual resend",
                    CommunicationEventType.PAYMENT_RECEIPT_SENT: "Payment receipt sent",
                }.get(comm.event_type) or plain_status(comm.event_type),
                "description": comm.subject or comm.body_preview,
                "actor_id": comm.created_by,
                "metadata": {
                    "recipient": comm.recipient,
                    "status": comm.status,
                    "communication_id": comm.id,
                    **(comm.event_metadata or {}),
                },
            })

        allocations = (
            self.db.query(PaymentAllocation)
            .filter(
                PaymentAllocation.invoice_id == invoice_id,
                PaymentAllocation.organization_id == organization_id,
            )
            .all()
        )
        for alloc in allocations:
            entries.append({
                "timestamp": alloc.created_at,
                "event_type": "payment_allocated",
                "title": f"Payment of {alloc.amount} allocated",
                "description": f"Payment #{alloc.payment_id}",
                "actor_id": alloc.created_by,
                "metadata": {
                    "amount": str(alloc.amount),
                    "payment_id": alloc.payment_id,
                    "allocation_id": alloc.id,
                },
            })

        entries.sort(key=lambda e: e["timestamp"], reverse=True)
        return entries
