from app.core.time_utils import utc_now_naive
import logging
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ForbiddenException,
)
from app.modules.billing.models import (
    BillingAuditAction,
    CommunicationEventStatus,
    CommunicationEventType,
    CreditNote,
    CreditNoteApplication,
    CreditNoteStatus,
    CreditNoteStatusHistory,
    CreditNoteCommunication,
    InvoiceStatus,
)
from app.modules.billing.repositories.credit import (
    CreditNoteApplicationRepository,
    CreditNoteCommunicationRepository,
    CreditNoteRepository,
    CreditNoteStatusHistoryRepository,
)
from app.modules.billing.repositories.invoice import InvoiceRepository
from app.modules.billing.services import credit_limit, issued_details
from app.modules.billing.services.credit_note_progress import attach_progress
from app.modules.billing.services.issuing_company import issuer_branding
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.services.base import (
    filter_allowed, render_document_number, safe_commit_and_refresh, sequence_window_start,
)
from app.modules.billing.models import CreditNote as CreditNoteModel
from app.modules.billing.models import NumberFormat, SequenceReset
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.utils.document_dates import document_date
from app.modules.billing.utils.currency_utils import format_amount, round_money, check_amount_decimals
from app.modules.tax.decision_reason import require_decision_reason
from app.services.email_service import send_credit_note_email

logger = logging.getLogger("zoiko_billing")

def _email_event_id(kind: str, record_id, trigger: str) -> str:
    """Dedupe scope for a record email: the automatic send happens once per
    record; every manual resend is its own send."""
    if trigger == "manual_resend":
        import uuid
        return f"{kind}:{record_id}:resend:{uuid.uuid4().hex}"
    return f"{kind}:{record_id}:{trigger}"


CREDIT_NOTE_ALLOWED_FIELDS = {
    "customer_id", "credit_note_number", "credit_note_type",
    "subtotal", "discount_amount", "tax_amount",
    "total_amount", "remaining_amount", "issue_date",
    "invoice_id", "reason", "customer_note", "status", "is_active",
    "currency", "exchange_rate",
}

# Amounts are entered/rounded independently (subtotal, discount, tax, total);
# this tolerance absorbs harmless client-side floating-point rounding without
# masking a genuinely wrong total.
_TOTALS_TOLERANCE = Decimal("0.01")


class CreditNoteService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CreditNoteRepository(db)
        self.app_repo = CreditNoteApplicationRepository(db)
        self.history_repo = CreditNoteStatusHistoryRepository(db)
        self.comms_repo = CreditNoteCommunicationRepository(db)
        self.invoice_repo = InvoiceRepository(db)
        self.invoice_service = InvoiceService(db)
        self.customer_service = CustomerService(db)
        self.audit = BillingAuditService(db)

    # ── Status Machine ──────────────────────────────────────────────────────

    def _validate_status_transition(self, current: CreditNoteStatus, target: CreditNoteStatus) -> None:
        valid = {
            CreditNoteStatus.DRAFT: [CreditNoteStatus.APPROVED, CreditNoteStatus.VOIDED],
            CreditNoteStatus.APPROVED: [CreditNoteStatus.ISSUED, CreditNoteStatus.VOIDED],
            CreditNoteStatus.ISSUED: [CreditNoteStatus.PARTIALLY_APPLIED, CreditNoteStatus.FULLY_APPLIED, CreditNoteStatus.VOIDED],
            CreditNoteStatus.PARTIALLY_APPLIED: [CreditNoteStatus.FULLY_APPLIED, CreditNoteStatus.VOIDED],
            CreditNoteStatus.FULLY_APPLIED: [CreditNoteStatus.VOIDED],
            CreditNoteStatus.VOIDED: [],
        }
        if target not in valid.get(current, []):
            raise BadRequestException(f"Cannot transition credit note from {current.value} to {target.value}")

    def _record_status_history(
        self, organization_id: int, cn_id: int, from_status: Optional[str], to_status: str,
        changed_by: Optional[int] = None, reason: Optional[str] = None,
    ) -> CreditNoteStatusHistory:
        return self.history_repo.log_status_change(organization_id, cn_id, from_status, to_status, changed_by, reason)

    def _governed_document_number(self, organization_id: int, data: Dict[str, Any], issue_date):
        """The governed number for a credit note on an invoice of a GOVERNED seller; None means legacy numbering.
        Also records the seller on the credit note so the unique index can see it."""
        from app.modules.billing.services import document_numbering
        from app.modules.tax.enums import EntityTaxRegime

        invoice_id = data.get("invoice_id")
        if not invoice_id:
            return None
        invoice = self.invoice_service.get_invoice(invoice_id, organization_id)
        entity_id = getattr(invoice, "seller_entity_id", None)
        if entity_id is None:
            return None
        from app.modules.tax.legal_entity_service import LegalEntityService

        entity = LegalEntityService(self.db).get_entity(entity_id, organization_id)
        if entity.tax_regime != EntityTaxRegime.GOVERNED:
            return None
        data["seller_entity_id"] = entity.id
        try:
            from datetime import datetime, timezone

            return document_numbering.allocate_document_number(
                self.db, entity, "credit_note", issue_date or datetime.now(timezone.utc).date())
        except ValueError as exc:
            raise BadRequestException(str(exc))

    def _generate_credit_note_number(self, organization_id: int, prepare: bool = False) -> str:
        """prepare: only make sure the counter exists. Creating it commits, which would end the invoice lock (item 103)."""
        from app.modules.billing.services.settings_service import BillingConfigurationService
        from app.modules.billing.services.document_sequence import DocumentSequenceService
        config_svc = BillingConfigurationService(self.db)
        config = config_svc.get_configuration(organization_id)
        prefix = config.credit_note_prefix or "CN-"
        fmt = config.credit_note_number_format or NumberFormat.PREFIX_YYYY_SEQ
        # Use credit_note_sequence_reset for correct numbering window;
        # fall back to invoice_sequence_reset if not configured.
        reset = getattr(config, "credit_note_sequence_reset", None) or getattr(config, "invoice_sequence_reset", SequenceReset.ANNUALLY)

        if prepare:
            DocumentSequenceService(self.db)._get_or_create(organization_id, "credit_note", reset, utc_now_naive())
            return ""
        return DocumentSequenceService(self.db).next_number(
            organization_id, "credit_note", prefix, fmt, reset,
        )

    def _validate_totals(self, subtotal: Any, discount_amount: Any, tax_amount: Any, total_amount: Any, currency: Optional[str]) -> None:
        subtotal = Decimal(str(subtotal or 0))
        discount_amount = Decimal(str(discount_amount or 0))
        tax_amount = Decimal(str(tax_amount or 0))
        total_amount = Decimal(str(total_amount or 0))
        # Credit notes are a lump-sum document (no line items): a caller may
        # legitimately supply only total_amount and leave subtotal/tax/discount
        # at their zero defaults. Only enforce subtotal - discount + tax == total
        # once the caller actually opts into a breakdown by supplying one of
        # those three — otherwise this would reject every pre-existing
        # lump-sum-only caller.
        if subtotal == 0 and discount_amount == 0 and tax_amount == 0:
            return
        if discount_amount > subtotal:
            raise BadRequestException(f"discount_amount ({discount_amount}) cannot exceed subtotal ({subtotal})")
        expected = round_money(subtotal - discount_amount + tax_amount, currency)
        provided = round_money(total_amount, currency)
        if abs(expected - provided) > _TOTALS_TOLERANCE:
            raise BadRequestException(
                f"total_amount ({provided}) does not match subtotal - discount + tax ({expected})"
            )

    # ── CRUD ─────────────────────────────────────────────────────────────────

    def create_credit_note(
        self, organization_id: int, created_by: int,
        customer_id: int, credit_note_number: str,
        credit_note_type: str, total_amount: Decimal,
        issue_date: date, _governed_snapshot=None, **data: Any,
    ) -> CreditNote:
        from app.modules.billing.services.settings_service import BillingConfigurationService

        data = filter_allowed(data, CREDIT_NOTE_ALLOWED_FIELDS)
        # A governed invoice's tax is an immutable snapshot: its credit notes
        # are built from that snapshot (GovernedCreditService), never from
        # client-entered amounts (ZB-TAX-ARCH-001 Phase 3a, T15).
        if data.get("invoice_id") and not _governed_snapshot:
            linked = self.invoice_service.get_invoice(data["invoice_id"], organization_id)
            if linked is not None and getattr(linked, "tax_quote_id", None) is not None:
                raise BadRequestException(
                    "This invoice's tax was determined by the governed tax engine. Create its credit note "
                    "from the invoice page, so the tax is reversed from the original invoice."
                )
        elif not data.get("invoice_id"):
            from app.modules.billing.services.credit_note_flow import needs_invoice_message

            refusal = needs_invoice_message(self.db, organization_id,
                                            self.customer_service.get_customer(customer_id, organization_id))
            if refusal:
                raise BadRequestException(refusal)

        # Resolve currency from invoice if linked
        if not data.get("currency") and data.get("invoice_id"):
            invoice = self.invoice_service.get_invoice(data["invoice_id"], organization_id)
            if invoice:
                data["currency"] = invoice.currency

        # Fall back to org default
        if not data.get("currency"):
            config_svc = BillingConfigurationService(self.db)
            data["currency"] = config_svc.get_default_currency(organization_id)

        from app.modules.billing.utils.currency_guard import assert_currency_supported
        assert_currency_supported(data.get("currency"), "credit notes")

        # Resolve exchange rate if not provided
        fx_audit: dict = {}
        if not data.get("exchange_rate") and data.get("currency"):
            from app.modules.billing.services.exchange_rate_service import ExchangeRateService, fx_audit_fields
            config_svc = BillingConfigurationService(self.db)
            org_config = config_svc.get_configuration(organization_id)
            base_currency = (
                org_config.base_currency.value
                if hasattr(org_config.base_currency, "value")
                else str(org_config.base_currency or "USD")
            )
            if data["currency"] != base_currency:
                rate_svc = ExchangeRateService(self.db)
                rate, fx_source, fx_date = rate_svc.get_rate(organization_id, data["currency"], base_currency)
                data["exchange_rate"] = rate
                fx_audit = fx_audit_fields(rate, fx_source, fx_date)

        data.setdefault("discount_amount", Decimal("0"))
        self._validate_totals(
            data.get("subtotal", 0), data.get("discount_amount", 0), data.get("tax_amount", 0),
            total_amount, data["currency"],
        )

        self.customer_service.get_customer(customer_id, organization_id)
        original_date = issue_date
        issue_date, period_close = self._apply_period_close(organization_id, data.get("invoice_id"), issue_date)

        def check_limit():
            """Item 103: locks the invoice, so two requests at once are checked one after the other."""
            if data.get("invoice_id"):
                credit_limit.check(self.db, organization_id, SimpleNamespace(
                    id=None, invoice_id=data["invoice_id"], currency=data["currency"], total_amount=total_amount,
                    tax_amount=data.get("tax_amount")), credit_limit.ANY)

        auto_number = not credit_note_number or credit_note_number.strip().lower() in ("auto", "auto-generated", "")
        if auto_number and _governed_snapshot is None:
            self._generate_credit_note_number(organization_id, prepare=True)
        check_limit()                                 # before a number is taken, and again just before saving
        governed_number = self._governed_document_number(organization_id, data, issue_date) if auto_number else None
        if governed_number is not None:
            # E02-MODEL (decided 9 Dec): a GOVERNED seller numbers credit notes per seller + series + period.
            credit_note_number = governed_number.number
            data.update(governed_number.columns())
        elif auto_number:
            credit_note_number = self._generate_credit_note_number(organization_id)
        if self.repo.exists(organization_id, credit_note_number=credit_note_number):
            if governed_number is not None:
                raise BadRequestException(
                    f"Credit note number {credit_note_number} is already used by another seller of this organization. "
                    "Give each governed seller its own credit note series.")
            raise AlreadyExistsException("CreditNote", "credit_note_number")

        try:
            if _governed_snapshot is not None:
                data["subtotal"], data["tax_amount"], total_amount, credit_note_type = _governed_snapshot.amounts()
            else:
                check_limit()
            cn = self.repo.create_no_commit(
                organization_id, customer_id=customer_id,
                credit_note_number=credit_note_number,
                credit_note_type=credit_note_type,
                total_amount=total_amount, remaining_amount=total_amount,
                issue_date=issue_date, created_by=created_by, **data,
            )
            if _governed_snapshot is not None:
                _governed_snapshot.save(cn)                  # its tax lines, in the same commit: it is never seen without them
        except Exception:
            self.db.rollback()                                    # the number goes back with it
            raise
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn.id, None, CreditNoteStatus.DRAFT.value, created_by)
        self.audit.log(organization_id, created_by, BillingAuditAction.CREATE, "CreditNote", cn.id, new_values={**data, **fx_audit})
        if period_close is not None:                  # the date moved out of a closed period: keep the original date
            from app.modules.tax import tenant_period_close as tpc

            tpc.record_redirect(self.db, organization_id, "credit_note", cn.id, original_date, issue_date, period_close)
            self.db.commit()
        from app.modules.tax.approval_thresholds import below_limit

        if below_limit(self.db, organization_id, cn.currency, cn.total_amount):
            # Below the organization's approved limit: no approval is needed (its Finance Approver approved the limit).
            cn.status, cn.approved_at, cn.approved_by = CreditNoteStatus.APPROVED, utc_now_naive(), None
            self._record_status_history(organization_id, cn.id, CreditNoteStatus.DRAFT.value, CreditNoteStatus.APPROVED.value,
                                        created_by, "Below the organization's approval limit")
            self.db.commit()
        else:
            self._notify_requested(organization_id, created_by, cn)
        return cn

    def update_credit_note(self, cn_id: int, organization_id: int, updated_by: int, **data: Any) -> CreditNote:
        data = filter_allowed(data, CREDIT_NOTE_ALLOWED_FIELDS)
        cn = self.repo.get_by_id(cn_id, organization_id)
        if cn.status != CreditNoteStatus.DRAFT:
            raise BadRequestException("Only draft credit notes can be edited")

        money_fields = ("subtotal", "discount_amount", "tax_amount", "total_amount", "remaining_amount",
                        "invoice_id", "currency", "exchange_rate")
        if any(k in data for k in money_fields) and self._is_governed_credit(cn_id, organization_id):
            raise BadRequestException("Amounts of a governed credit note come from the invoice's tax snapshot and "
                                      "cannot be edited; void it and create a new one.")

        if any(k in data for k in ("subtotal", "discount_amount", "tax_amount", "total_amount")):
            subtotal = data.get("subtotal", cn.subtotal)
            discount_amount = data.get("discount_amount", cn.discount_amount or 0)
            tax_amount = data.get("tax_amount", cn.tax_amount)
            total_amount = data.get("total_amount", cn.total_amount)
            self._validate_totals(subtotal, discount_amount, tax_amount, total_amount, cn.currency)
            # A draft can never have applications yet, so remaining_amount is
            # always exactly total_amount until issuance.
            data["remaining_amount"] = total_amount

        updated = self.repo.update(cn_id, organization_id, **data)
        self.audit.log(organization_id, updated_by, BillingAuditAction.UPDATE, "CreditNote", cn_id)
        return updated

    def _adjustment_check(self, cn: CreditNote) -> tuple:
        from app.modules.billing.services import au_gst_document as au
        from app.modules.billing.services.settings_service import BillingConfigurationService

        return au.adjustment_check(self.db, cn.organization_id, cn,
                                   BillingConfigurationService(self.db).get_configuration(cn.organization_id))

    def _require_adjustment_reason(self, cn: CreditNote, approving: bool = False) -> None:
        """Australia, automatic GST: no adjustment note without a brief reason (AU-19 s 4(1)(e))."""
        message, blocks = self._adjustment_check(cn)
        if message and blocks:
            if approving:                      # read by the Finance Approver, who cannot edit the note
                raise BadRequestException(
                    f"Credit note {cn.credit_note_number} can't be approved: its reason is missing or too short. {message} "
                    "Reject it and give this as the reason, or ask the person who created it to add one.")
            raise BadRequestException(message + " Void this credit note and create it again with a reason.")

    def adjustment_note_warning(self, cn: CreditNote) -> Optional[str]:
        """For the credit note page: the missing reason, while the note can still be issued or has been. None for every
        other seller, and once the note is voided or used up."""
        if cn.status in (CreditNoteStatus.VOIDED, CreditNoteStatus.FULLY_APPLIED):
            return None
        message, blocks = self._adjustment_check(cn)
        if message is None or cn.status not in (CreditNoteStatus.DRAFT, CreditNoteStatus.APPROVED):
            return message
        return message + (" It can't be approved or issued until a reason is added." if blocks else " You can still issue it.")

    def get_credit_note(self, cn_id: int, organization_id: int) -> CreditNote:
        return self.repo.get_by_id(cn_id, organization_id)

    def list_credit_notes(
        self, organization_id: int, page: int = 1, per_page: int = 20,
        search_term: Optional[str] = None, customer_id: Optional[int] = None,
        status: Optional[str] = None, credit_note_type: Optional[str] = None,
        sort_by: str = "created_at", sort_order: str = "desc",
    ) -> Dict[str, Any]:
        listed = self.repo.list_paginated(
            organization_id=organization_id, page=page, per_page=per_page,
            sort_by=sort_by if sort_by in self.SORTABLE else "created_at", sort_order=sort_order,
            search_term=search_term, customer_id=customer_id,
            status=status, credit_note_type=credit_note_type,
        )
        attach_progress(self.db, organization_id, listed["items"])
        return listed

    SORTABLE = ("created_at", "credit_note_number", "total_amount", "issue_date", "status")

    def with_progress(self, cn: CreditNote) -> CreditNote:
        """For the credit note page: who did each step and when. Plain attributes; nothing is saved."""
        from app.modules.billing.services.credit_note_flow import tax_name_of

        attach_progress(self.db, cn.organization_id, [cn])
        cn.tax_name = tax_name_of(self.db, cn.organization_id, cn.seller_entity_id or (cn.invoice.seller_entity_id if cn.invoice else None))
        return cn

    def _is_governed_credit(self, cn_id: int, organization_id: int) -> bool:
        from app.modules.tax.quote_models import CreditNoteTaxLine

        return self.db.query(CreditNoteTaxLine.id).filter(
            CreditNoteTaxLine.organization_id == organization_id, CreditNoteTaxLine.credit_note_id == cn_id,
        ).first() is not None

    def bulk_delete_credit_notes(self, organization_id: int, ids: List[int], updated_by: int) -> int:
        governed = [cn_id for cn_id in ids if self._is_governed_credit(cn_id, organization_id)]
        if governed:
            raise BadRequestException(
                f"Credit notes {sorted(governed)} reverse a governed tax snapshot and are retained; void them instead."
            )
        count = self.repo.bulk_delete(ids, organization_id)
        self.audit.log(organization_id, updated_by, BillingAuditAction.DELETE, "CreditNote", None, new_values={"deleted_ids": ids})
        return count

    # ── Status Transitions ─────────────────────────────────────────────────

    def approve_credit_note(self, cn_id: int, organization_id: int, updated_by: int, reason: Optional[str] = None,
                            confirm_self: bool = False) -> CreditNote:
        cn = self.repo.get_by_id(cn_id, organization_id)
        # §25 SoD: the user who created a credit note cannot approve it,
        # even if they hold a role that could approve someone else's.
        if cn.created_by == updated_by:
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, updated_by, confirm=confirm_self, approve=True, entity_type="CreditNote",
                      entity_id=cn_id, refusal=(
                "You cannot approve a credit note you created yourself. "
                "Ask another Finance Approver to review it."
            ))
        reason = require_decision_reason(reason, True)
        cn = self._locked(cn_id, organization_id)
        self._validate_status_transition(cn.status, CreditNoteStatus.APPROVED)
        self._require_adjustment_reason(cn, approving=True)      # an approved note can no longer be edited: ask for it now
        credit_limit.check(self.db, organization_id, cn, credit_limit.APPROVED)
        old_status = cn.status.value
        cn.status = CreditNoteStatus.APPROVED
        cn.approved_at = utc_now_naive()
        cn.approved_by = updated_by
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn_id, old_status, CreditNoteStatus.APPROVED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.APPROVE, "CreditNote", cn_id,
                       new_values={"requested_by": cn.created_by, "approved_by": updated_by, "reason": reason})
        self._notify_decided(organization_id, cn, True, reason, updated_by)
        return cn

    def reject_credit_note(self, cn_id: int, organization_id: int, updated_by: int, reason: str,
                           confirm_self: bool = False) -> CreditNote:
        """The checker turns a draft credit note down: it is voided with the reason (a draft has nothing applied and no
        tax effect). Never by the user who created it."""
        cn = self.repo.get_by_id(cn_id, organization_id)
        if cn.created_by == updated_by:
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, updated_by, confirm=confirm_self, approve=False, entity_type="CreditNote",
                      entity_id=cn_id, refusal=(
                "You cannot reject a credit note you created yourself. "
                "Ask another Finance Approver to review it."
            ))
        if cn.status != CreditNoteStatus.DRAFT:
            raise BadRequestException(f"Only a draft credit note can be rejected; this one is {cn.status.value}.")
        reason = require_decision_reason(reason, False)
        old_status = cn.status.value
        cn.status = CreditNoteStatus.VOIDED
        cn.voided_at = utc_now_naive()
        cn.voided_reason = f"Rejected by the Finance Approver: {reason.strip()}"
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn_id, old_status, CreditNoteStatus.VOIDED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.REJECT, "CreditNote", cn_id,
                       new_values={"requested_by": cn.created_by, "rejected_by": updated_by, "reason": reason})
        self._notify_decided(organization_id, cn, False, reason, updated_by)
        return cn

    def _apply_period_close(self, organization_id, invoice_id, issue_date):
        """A credit note dated in a closed period takes the next open day (TENANT_PERIOD_CLOSE=enforce); the original date
        is recorded after it is created. Returns (date to use, the close that moved it or None)."""
        from app.modules.tax import tenant_period_close as tpc

        if tpc.mode(organization_id) == "off" or issue_date is None:
            return issue_date, None
        entity_id = None
        if invoice_id:
            entity_id = getattr(self.invoice_service.get_invoice(invoice_id, organization_id), "seller_entity_id", None)
        return tpc.effective_date(self.db, organization_id, entity_id, issue_date)

    def _notify_requested(self, organization_id, created_by, cn) -> None:
        from app.modules.tax.approval_notices import approval_requested

        approval_requested(self.db, organization_id, created_by, f"Credit note {cn.credit_note_number}",
                           entity_type="CreditNote", entity_id=cn.id)
        self.db.commit()

    def _notify_decided(self, organization_id, cn, approved, reason, decided_by=None) -> None:
        from app.modules.tax.approval_notices import approval_decided

        approval_decided(self.db, organization_id, cn.created_by, f"Credit note {cn.credit_note_number}", approved,
                         reason=reason, entity_type="CreditNote", entity_id=cn.id, link=f"/billing/credit-notes/{cn.id}",
                         decided_by=decided_by, number=cn.credit_note_number, next_step="issue it")
        self.db.commit()

    def _locked(self, cn_id: int, organization_id: int) -> CreditNote:
        """The credit note, read again and locked until the next commit: two people (or a double click) act one after the other."""
        from app.modules.billing.services.settings_service import BillingConfigurationService

        BillingConfigurationService(self.db).get_configuration(organization_id)   # the first read saves it, which would end the lock
        cn = self.repo.get_by_id(cn_id, organization_id)
        return (self.db.query(CreditNoteModel).filter(CreditNoteModel.id == cn_id, CreditNoteModel.organization_id == organization_id)
                .with_for_update().populate_existing().first()) or cn

    def issue_and_apply(self, cn_id: int, organization_id: int, updated_by: int) -> CreditNote:
        """Issue an approved credit note and take it off its own invoice in one step (item 94): both happen, or neither.
        When the invoice has less left to pay than the credit, the rest stays on the credit note."""
        cn = self._locked(cn_id, organization_id)
        if cn.invoice_id is None:
            raise BadRequestException("This credit note is not for one invoice. Issue it, then choose the invoice to apply it to.")
        self._validate_status_transition(cn.status, CreditNoteStatus.ISSUED)
        self._require_adjustment_reason(cn)              # C6: the same check as issuing it on its own
        credit_limit.check(self.db, organization_id, cn, credit_limit.ISSUED)
        invoice = self.invoice_repo.get_by_id(cn.invoice_id, organization_id)
        amount = min(Decimal(str(cn.remaining_amount)), Decimal(str(invoice.balance_due or 0)))
        if amount <= 0 or invoice.status in (InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED):
            return self.issue_credit_note(cn_id, organization_id, updated_by)      # nothing left to pay: it stays as credit
        from app.modules.zoikosuite import recording as zs_recording

        old_status, cn.status = cn.status.value, CreditNoteStatus.ISSUED
        self.db.add(CreditNoteStatusHistory(organization_id=organization_id, credit_note_id=cn.id, from_status=old_status,
                                            to_status=CreditNoteStatus.ISSUED.value, changed_by=updated_by))
        try:
            self.db.flush()
            issued_details.keep(self.db, cn)                       # item 358: in this same transaction
            zs_recording.record_credit_note_issued(self.db, cn)    # same transaction; off unless the rollout flag is on
            self.apply_to_invoice(cn_id, organization_id, cn.invoice_id, amount, updated_by)
        except Exception:
            self.db.rollback()
            raise
        email_result = self._send_email_best_effort(cn, organization_id, updated_by, trigger="issued")
        cn.email_sent_to, cn.email_delivered = email_result.get("email_sent_to"), email_result.get("email_delivered")   # for the reply only
        self.audit.log(organization_id, updated_by, BillingAuditAction.SEND, "CreditNote", cn_id, new_values=email_result)
        return cn

    def issue_credit_note(self, cn_id: int, organization_id: int, updated_by: int) -> CreditNote:
        cn = self._locked(cn_id, organization_id)
        self._validate_status_transition(cn.status, CreditNoteStatus.ISSUED)
        self._require_adjustment_reason(cn)
        credit_limit.check(self.db, organization_id, cn, credit_limit.ISSUED)
        old_status = cn.status.value
        cn.status = CreditNoteStatus.ISSUED
        from app.modules.zoikosuite import recording as zs_recording

        self.db.flush()
        issued_details.keep(self.db, cn)                           # item 358: in this same transaction
        zs_recording.record_credit_note_issued(self.db, cn)        # same transaction; off unless the rollout flag is on
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn_id, old_status, CreditNoteStatus.ISSUED.value, updated_by)

        email_result = self._send_email_best_effort(cn, organization_id, updated_by, trigger="issued")
        cn.email_sent_to, cn.email_delivered = email_result.get("email_sent_to"), email_result.get("email_delivered")   # for the reply only
        self.audit.log(
            organization_id, updated_by, BillingAuditAction.SEND, "CreditNote", cn_id,
            new_values=email_result,
        )
        return cn

    def send_credit_note_via_email(self, cn_id: int, organization_id: int, sent_by: int) -> Dict[str, Any]:
        """Explicit (re)send — mirrors InvoiceService.send_invoice_via_email.
        Unlike issue_credit_note's best-effort send, this raises if the
        customer has no usable email since the caller explicitly asked to email it."""
        cn = self.repo.get_by_id(cn_id, organization_id)
        if cn.status not in (
            CreditNoteStatus.ISSUED, CreditNoteStatus.PARTIALLY_APPLIED, CreditNoteStatus.FULLY_APPLIED,
        ):
            raise BadRequestException(
                f"Cannot email a credit note in '{cn.status.value}' status. Issue it first."
            )
        result = self._send_email_best_effort(cn, organization_id, sent_by, trigger="manual_resend", raise_on_missing_email=True)
        self.audit.log(organization_id, sent_by, BillingAuditAction.SEND, "CreditNote", cn_id, new_values=result)
        return {
            "credit_note_id": cn.id,
            "credit_note_number": cn.credit_note_number,
            **result,
        }

    def _document_title(self, cn: CreditNote) -> str:
        """The heading of its PDF: "Adjustment Note" when it adjusts GST for an Australian company, else "Credit Note"."""
        from app.modules.billing.services import au_gst_document, uk_vat_document as doc

        return doc.AU_TERMS.adjustment_title if Decimal(str(cn.tax_amount or 0)) != 0 and au_gst_document.prints_reason(
            self.db, cn.organization_id, cn) else "Credit Note"

    def _email_details(self, cn: CreditNote, organization_id: int) -> Dict[str, Any]:
        """The same facts as the PDF: the invoice it is against, net and tax, and whether it was taken off that invoice."""
        from app.modules.billing.services.credit_note_flow import tax_name_of
        from app.modules.billing.services.pdf_service import _against_invoice
        from app.modules.billing.services.settings_service import BillingConfigurationService
        from app.modules.billing.utils.document_dates import date_style

        with date_style(self.db, cn, BillingConfigurationService(self.db).get_configuration(organization_id)):
            against = _against_invoice(self.db, cn) or ""
        tax = Decimal(str(cn.tax_amount or 0))
        applied = {a.invoice_number for a in self.app_repo.list_by_credit_note(organization_id, cn.id) if a.invoice_number}
        seller = cn.invoice.seller_entity_id if cn.invoice is not None else None
        applied_to = ", ".join(sorted(applied))
        return {"document_title": self._document_title(cn), "against_invoice": against, "applied_to": applied_to,
                "not_applied": "" if applied_to else "yes", "tax_name": tax_name_of(self.db, organization_id, seller),
                "net_amount": format_amount(Decimal(str(cn.total_amount or 0)) - tax, cn.currency) if tax else "",
                "tax_amount": format_amount(tax, cn.currency) if tax else ""}

    def _send_email_best_effort(
        self, cn: CreditNote, organization_id: int, actor_id: int, trigger: str,
        raise_on_missing_email: bool = False,
    ) -> Dict[str, Any]:
        customer = self.customer_service.get_customer(cn.customer_id, organization_id)
        email = (customer.email or "").strip()
        if not email or "@" not in email:
            if raise_on_missing_email:
                raise BadRequestException(
                    f"Customer '{customer.company_name}' does not have a valid email address. "
                    "Please update the customer profile before sending."
                )
            return {"email_sent_to": None, "email_delivered": False}

        shown = issued_details.customer(self.db, cn, customer)       # the address it is sent to stays the customer's own
        pdf_bytes = None
        try:
            from app.modules.billing.services.pdf_service import generate_credit_note_pdf
            from app.modules.billing.services.settings_service import BillingConfigurationService
            org_config = BillingConfigurationService(self.db).get_configuration(organization_id)
            pdf_bytes = generate_credit_note_pdf(cn, customer, org_config, db=self.db)
        except Exception as e:
            logger.warning("Failed to generate PDF for credit note %d, sending without attachment: %s", cn.id, e)

        email_delivered = False
        try:
            email_delivered = send_credit_note_email(
                issuer=issuer_branding(self.db, organization_id, cn),
                email=email,
                customer_name=shown.display_name or shown.company_name,
                credit_note_number=cn.credit_note_number,
                issue_date=document_date(self.db, organization_id, cn, cn.issue_date),
                total_amount=format_amount(cn.total_amount or 0, cn.currency),
                currency=cn.currency or "USD",
                customer_note=(cn.customer_note or "").strip(),          # item 135: never the internal reason
                details=self._email_details(cn, organization_id),
                organization_id=organization_id,
                db=self.db,
                pdf_bytes=pdf_bytes,
                pdf_filename=f"{cn.credit_note_number or f'credit-note-{cn.id}'}.pdf",
                # BUG-15: one dedupe key per credit_note send. Without it the email engine keyed on
                # template+recipient, so every credit note email after the first to a customer
                # was dropped as a duplicate. The automatic send is idempotent per record;
                # a manual resend is a new send each time.
                event_id=_email_event_id("credit_note", cn.id, trigger),
            )
        except Exception as e:
            logger.warning("Failed to send credit note email for credit note %d: %s", cn.id, e)

        comm_status = CommunicationEventStatus.DELIVERED if email_delivered else CommunicationEventStatus.FAILED
        event_type = CommunicationEventType.EMAIL_SENT if email_delivered else CommunicationEventType.EMAIL_FAILED
        self.comms_repo.record_event_safe(
            organization_id=organization_id,
            credit_note_id=cn.id,
            event_type=event_type,
            status=comm_status,
            recipient=email,
            subject=f"{self._document_title(cn)} {cn.credit_note_number}",
            body_preview=f"{self._document_title(cn).capitalize()} {cn.credit_note_number} sent to {email}",
            event_metadata={"email_delivered": email_delivered, "trigger": trigger},
            created_by=actor_id,
        )
        return {"email_sent_to": email, "email_delivered": email_delivered}

    def void_credit_note(self, cn_id: int, organization_id: int, reason: Optional[str] = None, updated_by: int = None) -> CreditNote:
        cn = self.repo.get_by_id(cn_id, organization_id)
        self._validate_status_transition(cn.status, CreditNoteStatus.VOIDED)
        # An applied credit note has already reduced the target invoice's
        # balance_due/paid_amount via record_payment. Voiding it here without
        # reversing those applications would permanently leave the invoice
        # balance reduced by credit that no longer exists (and, worse, the
        # VOIDED note would then be eligible for hard deletion). Credit notes
        # that have been applied must have their applications reversed first.
        applied = Decimal(str(self.app_repo.get_total_applied(organization_id, cn_id)))
        if applied > 0:
            raise BadRequestException(
                f"Cannot void credit note #{cn.id}: it has been applied to invoices "
                f"(total applied {applied}). Reverse its applications before voiding."
            )
        old_status = cn.status.value
        cn.status = CreditNoteStatus.VOIDED
        cn.voided_at = utc_now_naive()
        cn.voided_reason = reason
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn_id, old_status, CreditNoteStatus.VOIDED.value, updated_by, reason)
        self.audit.log(organization_id, updated_by, BillingAuditAction.VOID, "CreditNote", cn_id)
        return cn

    # ── Application ────────────────────────────────────────────────────────

    def apply_to_invoice(
        self, cn_id: int, organization_id: int, invoice_id: int,
        amount: Decimal, created_by: int,
    ) -> CreditNoteApplication:
        # P6: the credit note row is locked, fresh, before its remaining amount is read, so one note applied twice at
        # once cannot spend its credit twice (the invoice balance is changed by one atomic UPDATE in record_payment).
        cn = self._locked(cn_id, organization_id)
        if cn.status not in (CreditNoteStatus.ISSUED, CreditNoteStatus.PARTIALLY_APPLIED):
            raise BadRequestException("Credit note cannot be applied in its current status")
        credit_limit.check(self.db, organization_id, cn, credit_limit.APPLIED)
        invoice = self.invoice_repo.get_by_id(invoice_id, organization_id)
        if invoice.status in (InvoiceStatus.CANCELLED, InvoiceStatus.REFUNDED):
            raise BadRequestException("Cannot apply credit to a cancelled/refunded invoice")
        if cn.currency and invoice.currency and cn.currency != invoice.currency:
            raise BadRequestException(
                f"Credit note currency ({cn.currency}) must match the invoice's currency "
                f"({invoice.currency}). Cross-currency credit application is not supported."
            )
        check_amount_decimals(amount, cn.currency or invoice.currency, "Amount")        # B3: the currency's decimals (422)
        if amount > cn.remaining_amount:
            raise BadRequestException(f"Amount exceeds remaining credit of {cn.remaining_amount}")
        remaining_invoice = invoice.balance_due
        if amount > remaining_invoice:
            raise BadRequestException(
                f"Application amount {amount} exceeds remaining invoice balance {remaining_invoice}"
            )
        # Not committed here: the application, the spent credit and the invoice balance are saved together below.
        app = self.app_repo.create_no_commit(organization_id, credit_note_id=cn_id, invoice_id=invoice_id, amount=amount, created_by=created_by)
        old_status = cn.status.value
        cn.remaining_amount -= amount
        if cn.remaining_amount <= 0:
            cn.status = CreditNoteStatus.FULLY_APPLIED
        else:
            cn.status = CreditNoteStatus.PARTIALLY_APPLIED
        try:
            self.invoice_service.record_payment(invoice_id, organization_id, amount, created_by)
        except Exception:
            self.db.rollback()                                    # no application row and no spent credit without the balance
            raise
        safe_commit_and_refresh(self.db, cn)
        self._record_status_history(organization_id, cn_id, old_status, cn.status.value, created_by, reason=f"Applied {amount} to invoice #{invoice_id}")
        self.audit.log(organization_id, created_by, BillingAuditAction.UPDATE, "CreditNoteApplication", app.id)
        self.customer_service.sync_outstanding_balance(invoice.customer_id, organization_id)
        return app

    def list_applications(self, cn_id: int, organization_id: int) -> List[CreditNoteApplication]:
        self.repo.get_by_id(cn_id, organization_id)
        return self.app_repo.list_by_credit_note(organization_id, cn_id)

    def get_total_applied(self, cn_id: int, organization_id: int) -> float:
        self.repo.get_by_id(cn_id, organization_id)
        return self.app_repo.get_total_applied(organization_id, cn_id)

    def get_remaining_balance(self, cn_id: int, organization_id: int) -> Decimal:
        cn = self.repo.get_by_id(cn_id, organization_id)
        return cn.remaining_amount

    def get_outstanding_credits(self, organization_id: int) -> float:
        return self.repo.get_outstanding_total(organization_id)

    # ── Customer Credit Balance ─────────────────────────────────────────────

    def get_customer_credit_balance(self, organization_id: int, customer_id: int) -> Dict[str, Any]:
        self.customer_service.get_customer(customer_id, organization_id)
        notes = self.repo.list_by_customer(organization_id, customer_id, active_only=True)
        outstanding = sum(
            (Decimal(str(cn.remaining_amount)) for cn in notes if cn.status in ("issued", "partially_applied")),
            Decimal("0"),
        )
        return {
            "customer_id": customer_id,
            "outstanding_credit_balance": float(outstanding),
            "credit_note_count": len(notes),
        }

    # ── Status History ─────────────────────────────────────────────────────

    def list_status_history(self, cn_id: int, organization_id: int) -> List[CreditNoteStatusHistory]:
        self.repo.get_by_id(cn_id, organization_id)
        return self.history_repo.list_by_credit_note(organization_id, cn_id)

    # ── Communication History ─────────────────────────────────────────────

    def list_communications(self, cn_id: int, organization_id: int) -> List[CreditNoteCommunication]:
        self.repo.get_by_id(cn_id, organization_id)
        return self.comms_repo.list_by_credit_note_safe(organization_id, cn_id)

    def add_communication_note(
        self, cn_id: int, organization_id: int, created_by: int,
        note: str, **kwargs: Any,
    ) -> CreditNoteCommunication:
        self.repo.get_by_id(cn_id, organization_id)
        return self.comms_repo.record_event(
            organization_id=organization_id,
            credit_note_id=cn_id,
            event_type=CommunicationEventType.NOTE_ADDED,
            recipient=None,
            subject=None,
            body_preview=note[:500] if note else None,
            event_metadata={"note": note, **kwargs},
            created_by=created_by,
        )

    # ── Timeline ────────────────────────────────────────────────────────────

    def get_timeline(self, cn_id: int, organization_id: int) -> List[Dict[str, Any]]:
        cn = self.repo.get_by_id(cn_id, organization_id)
        entries = []
        titles = {"draft": "Created and sent for approval", "approved": "Approved", "issued": "Issued",
                  "partially_applied": "Partly applied", "fully_applied": "Applied in full", "voided": "Voided"}

        for sh in self.history_repo.list_by_credit_note(organization_id, cn_id):
            status = str(getattr(sh.to_status, "value", sh.to_status))
            before = str(getattr(sh.from_status, "value", sh.from_status) or "")
            rejected = status == "voided" and before == "draft" and "Rejected" in (cn.voided_reason or "")
            entries.append({
                "timestamp": sh.created_at,
                "event_type": "status_change",
                "title": "Rejected" if rejected else titles.get(status, status.replace("_", " ").capitalize()),
                # applying writes its own entry below, with the invoice number
                "description": None if status in ("partially_applied", "fully_applied") else sh.reason,
                "actor_id": sh.changed_by,
                "metadata": {
                    "from_status": sh.from_status,
                    "to_status": sh.to_status,
                    "status_history_id": sh.id,
                },
            })

        for comm in self.comms_repo.list_by_credit_note_safe(organization_id, cn_id):
            entries.append({
                "timestamp": comm.created_at,
                "event_type": comm.event_type,
                "title": {
                    CommunicationEventType.EMAIL_SENT: "Credit note emailed",
                    CommunicationEventType.EMAIL_DELIVERED: "Email delivered",
                    CommunicationEventType.EMAIL_BOUNCED: "Email bounced",
                    CommunicationEventType.EMAIL_FAILED: "Email failed",
                    CommunicationEventType.NOTE_ADDED: "Note added",
                    CommunicationEventType.MANUAL_RESEND: "Manual resend",
                }.get(comm.event_type, comm.event_type),
                "description": comm.subject or comm.body_preview,
                "actor_id": comm.created_by,
                "metadata": {
                    "recipient": comm.recipient,
                    "status": comm.status,
                    "communication_id": comm.id,
                    **(comm.event_metadata or {}),
                },
            })

        for app in self.app_repo.list_by_credit_note(organization_id, cn_id):
            entries.append({
                "timestamp": app.created_at,
                "event_type": "applied_to_invoice",
                "title": f"Applied {cn.currency} {format_amount(app.amount, cn.currency)} to {app.invoice_number or 'an invoice'}",
                "description": None,
                "actor_id": app.created_by,
                "metadata": {
                    "amount": str(app.amount),
                    "invoice_id": app.invoice_id,
                    "application_id": app.id,
                },
            })

        entries.sort(key=lambda e: e["timestamp"], reverse=True)
        from app.modules.tax.approval_notices import person_name

        names = {i: person_name(self.db, i) for i in {e["actor_id"] for e in entries if e["actor_id"]}}
        for e in entries:
            e["actor_name"] = names.get(e["actor_id"])
        return entries

    # ── Dashboard / Reporting ───────────────────────────────────────────────

    def get_dashboard_stats(self, organization_id: int) -> Dict[str, Any]:
        # Convert every credit note to the org's base currency before summing
        # -- see CreditNoteRepository.get_dashboard_stats's docstring. Same
        # BillingDashboardService._build_currency_rates() already used by
        # CustomerService.get_kpi_data / InvoiceRepository / PaymentRepository
        # dashboard aggregates, imported locally to avoid a service-to-service
        # import cycle at module load time.
        from app.modules.billing.services.dashboard_service import BillingDashboardService
        currency_rates = BillingDashboardService(self.db)._build_currency_rates(organization_id)
        return self.repo.get_dashboard_stats(organization_id, currency_rates=currency_rates)

    def get_status_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_status_distribution(organization_id)

    def get_type_distribution(self, organization_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_type_distribution(organization_id)

    def get_monthly_trend(self, organization_id: int, months: int = 12) -> List[Dict[str, Any]]:
        return self.repo.get_monthly_trend(organization_id, months)
