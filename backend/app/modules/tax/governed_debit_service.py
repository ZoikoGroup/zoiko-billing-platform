"""
app/modules/tax/governed_debit_service.py
-----------------------------------------
Debit notes for governed invoices (P1-6; Doc 02: a correction after issue is a credit or debit note linked
to the original, never an edit of posted amounts).

The additional tax is computed from the ORIGINAL invoice's committed tax snapshot: the same components and
rates, the same currency decimals and rounding mode, never today's rates. Each line carries a positive
additional net amount. The note is created ISSUED with its number allocated in the same transaction
(document_numbering.allocate), so numbering is gap-free per seller entity, series and period; a failure
before the commit gives the number back. An invoice rounded once per document (Australia, GST Act s 9-90(2)(a))
rounds its debit note once too. Legacy (non-governed) invoices are refused here.
Every read and write is scoped by organization_id.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing.utils.document_dates import document_date
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.billing.debit_note_models import DebitNote, DebitNoteStatus, DebitNoteTaxLine
from app.modules.billing.models import BillingAuditAction, Invoice, InvoiceItem, InvoiceStatus
from app.modules.billing.services import document_numbering as numbering
from app.modules.billing.services.issuing_company import issuer_branding, issuing_config
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.tax.decision_reason import DECISION_REASON_MIN
from app.modules.tax.determination_service import _round, round_once
from app.modules.tax.enums import RoundingRule, TaxQuoteStatus
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote, TaxQuoteLine

HUNDRED = Decimal("100")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class GovernedDebitService:
    def __init__(self, db: Session):
        self.db = db
        self.audit = BillingAuditService(db)

    def _invoice(self, organization_id: int, invoice_id: int) -> Invoice:
        inv = self.db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()
        if inv is None:
            raise NotFoundException("Invoice", invoice_id)
        return inv

    def _plan(self, organization_id: int, invoice_id: int, lines: list):
        inv = self._invoice(organization_id, invoice_id)
        if inv.tax_quote_id is None:
            raise BadRequestException("This invoice has no governed tax snapshot; debit notes need one.")
        if inv.status in (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED):
            raise BadRequestException(f"A {inv.status.name} invoice cannot be debited.")
        if inv.seller_entity_id is None:
            raise BadRequestException("The invoice has no seller entity, so no number series applies.")
        quote = self.db.get(TaxQuote, inv.tax_quote_id)
        if quote is None or quote.organization_id != organization_id or quote.status != TaxQuoteStatus.COMMITTED:
            raise BadRequestException("The invoice's tax snapshot is not committed.")
        if quote.rounding_mode is None or quote.currency_decimals is None:
            raise BadRequestException("The invoice's tax snapshot does not record its rounding.")
        if not lines:
            raise BadRequestException("Add at least one line to debit.")
        by_item = {l.document_line_id: l for l in quote.lines}
        items = {i.id: i for i in self.db.query(InvoiceItem).filter(InvoiceItem.invoice_id == inv.id,
                                                                    InvoiceItem.organization_id == organization_id)}
        planned, seen, subtotal, tax = [], set(), Decimal("0"), Decimal("0")
        for request in lines:
            item_id = int(request["invoice_item_id"])
            net = Decimal(str(request["net_amount"]))
            if item_id in seen:
                raise BadRequestException(f"Invoice line {item_id} is listed twice.")
            seen.add(item_id)
            qline: Optional[TaxQuoteLine] = by_item.get(item_id)
            if qline is None:
                raise BadRequestException(f"Invoice line {item_id} is not part of this invoice's tax snapshot.")
            if net <= 0:
                raise BadRequestException("Each debited net amount must be greater than 0.")
            if net != _round(net, quote.currency_decimals, quote.rounding_mode):
                raise BadRequestException(f"The amount has more than {quote.currency_decimals} decimal places.")
            comps = []
            for c in qline.components:
                t = _round(net * Decimal(c.rate_percent) / HUNDRED, quote.currency_decimals, quote.rounding_mode)
                comps.append((c, t))
                tax += t
            subtotal += net
            planned.append((qline, net, comps, getattr(items.get(item_id), "description", None)))
        if quote.rounding_rule == RoundingRule.PER_DOCUMENT:             # Australia: added up unrounded, rounded once
            by_code = {}
            for qline, net, comps, _d in planned:
                for comp, _t in comps:
                    by_code.setdefault(comp.component_code, []).append(
                        ((qline.id, comp.id), net * Decimal(comp.rate_percent) / HUNDRED))
            shared = {}
            for parts in by_code.values():
                shared.update(zip([k for k, _ in parts],
                                  round_once([t for _, t in parts], quote.currency_decimals, quote.rounding_mode)))
            planned = [(q, net, [(c, shared[(q.id, c.id)]) for c, _ in comps], d) for q, net, comps, d in planned]
            tax = sum(shared.values(), Decimal("0"))
        return inv, quote, planned, subtotal, tax

    def require_adjustment_reason(self, organization_id: int, inv: Invoice, tax_amount, reason: str) -> None:
        """Australia, automatic GST: a debit note that adds GST is an adjustment note and needs a brief reason (C7)."""
        from app.modules.billing.services import au_gst_document as au
        from app.modules.billing.services.settings_service import BillingConfigurationService

        message, blocks = au.adjustment_check(
            self.db, organization_id, inv, BillingConfigurationService(self.db).get_configuration(organization_id),
            tax_amount=tax_amount, reason=reason or "")
        if message and blocks:
            raise BadRequestException(message)

    def preview(self, organization_id: int, invoice_id: int, *, lines: list) -> dict:
        inv, quote, planned, subtotal, tax = self._plan(organization_id, invoice_id, lines)
        return {"invoice_id": inv.id, "invoice_number": inv.invoice_number, "currency": quote.currency,
                "subtotal": subtotal, "tax_amount": tax, "total_amount": subtotal + tax,
                "lines": [{"invoice_item_id": q.document_line_id, "line_number": q.line_number, "net_amount": net,
                           "components": [{"component_code": c.component_code, "rate_percent": c.rate_percent,
                                           "tax_amount": t} for c, t in comps]} for q, net, comps, _d in planned]}

    def create(self, organization_id: int, actor_id: int, invoice_id: int, *, lines: list, reason: str,
               issue_date: Optional[date] = None, series_code: Optional[str] = None) -> DebitNote:
        if len((reason or "").strip()) < 3:
            raise BadRequestException("A debit note needs a reason.")
        # Item 103: the same request twice at once is handled one after the other, and charged once.
        from app.modules.billing.services import credit_limit, issued_details
        from app.modules.billing.services.settings_service import BillingConfigurationService

        BillingConfigurationService(self.db).get_configuration(organization_id)   # the first read saves it, which would end the lock
        pictures = issued_details.logos(self.db, organization_id)    # item 358: before the locks, a linked logo can be slow
        credit_limit.lock_invoice(self.db, organization_id, invoice_id)
        inv, quote, planned, subtotal, tax = self._plan(organization_id, invoice_id, lines)
        self.require_adjustment_reason(organization_id, inv, tax, reason)
        self._refuse_same_again(inv, planned, reason)
        entity = self.db.query(SellerLegalEntity).filter(SellerLegalEntity.id == inv.seller_entity_id,
                                                         SellerLegalEntity.organization_id == organization_id).first()
        if entity is None:
            raise BadRequestException("The invoice's seller entity could not be found.")
        day = issue_date or _now().date()
        from app.modules.tax import tenant_period_close as tpc

        original_day = day
        day, period_close = tpc.effective_date(self.db, organization_id, entity.id, day)   # a closed month moves to the next open day
        series = (series_code or numbering.DEFAULT_SERIES["debit_note"]).upper()
        period = numbering.period_key(entity.country_code, day)
        try:
            # The number is allocated in THIS transaction and committed with the note below.
            seq = numbering.allocate(self.db, organization_id, entity.id, "debit_note", series, period)
            note = DebitNote(
                organization_id=organization_id, seller_entity_id=entity.id, customer_id=inv.customer_id,
                invoice_id=inv.id, tax_quote_id=quote.id, debit_note_number=numbering.render_number(series, period, seq),
                series_code=series, period_key=period, sequence_number=seq, status=DebitNoteStatus.ISSUED,
                reason=reason.strip(), currency=quote.currency, subtotal=subtotal, tax_amount=tax,
                total_amount=subtotal + tax, issue_date=day, created_by=actor_id, created_at=_now())
            self.db.add(note)
            self.db.flush()
            for qline, net, comps, description in planned:
                for comp, t in comps:
                    self.db.add(DebitNoteTaxLine(
                        organization_id=organization_id, debit_note_id=note.id, invoice_id=inv.id,
                        tax_quote_line_id=qline.id, tax_quote_component_id=comp.id, component_code=comp.component_code,
                        rate_percent=comp.rate_percent, description=description, taxable_base=net, tax_amount=t,
                        created_at=_now()))
            issued_details.keep(self.db, note, pictures)             # item 358: in this same transaction
            self.audit.log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, "DebitNote", note.id,
                                     new_values={"invoice_id": inv.id, "number": note.debit_note_number})
            if period_close is not None:
                tpc.record_redirect(self.db, organization_id, "debit_note", note.id, original_day, day, period_close)
            from app.modules.zoikosuite import recording as zs_recording

            zs_recording.record_debit_note_issued(self.db, note)   # same transaction; off unless the rollout flag is on
            self.db.commit()
        except Exception:
            self.db.rollback()                               # the series counter goes back with it: no gap
            raise
        return note

    def _refuse_same_again(self, inv, planned, reason: str) -> None:
        """The same lines, amounts and reason as a debit note that still counts: a repeated request, not a second charge."""
        asked = sorted((q.id, net) for q, net, _c, _d in planned)
        for note in self.db.query(DebitNote).filter(DebitNote.organization_id == inv.organization_id, DebitNote.invoice_id == inv.id,
                                                    DebitNote.status == DebitNoteStatus.ISSUED, DebitNote.reason == reason.strip()):
            rows = self.db.query(DebitNoteTaxLine.tax_quote_line_id, DebitNoteTaxLine.taxable_base).filter(
                DebitNoteTaxLine.debit_note_id == note.id).distinct()
            if sorted((line, Decimal(str(net))) for line, net in rows) == asked:
                raise BadRequestException(f"Debit note {note.debit_note_number} already adds exactly this to {inv.invoice_number}. "
                                          "If this is a second charge, give it its own reason.")

    def get(self, organization_id: int, debit_note_id: int) -> DebitNote:
        row = self.db.query(DebitNote).filter(DebitNote.id == debit_note_id,
                                              DebitNote.organization_id == organization_id).first()
        if row is None:
            raise NotFoundException("Debit note", debit_note_id)
        return row

    def send_email(self, organization_id: int, actor_id: int, debit_note_id: int) -> dict:
        """Email an ISSUED debit note to its customer, the way CreditNoteService.send_credit_note_via_email does: an
        explicit send raises when the customer has no usable address; the PDF is attached when it can be rendered; a
        failed or switched-off delivery (SMTP blank) is reported as email_delivered false, not as an error; one audit
        entry. (Credit notes also keep a communications row; there is no such table for debit notes, so the audit
        entry is the record.)"""
        import logging

        from app.modules.billing.models import BillingCustomer
        from app.modules.billing.services.pdf_service import generate_debit_note_pdf
        from app.modules.billing.services.settings_service import BillingConfigurationService
        from app.modules.billing.utils.currency_utils import format_amount
        from app.services.email_service import send_debit_note_email

        log = logging.getLogger(__name__)
        note = self.get(organization_id, debit_note_id)
        if note.status != DebitNoteStatus.ISSUED:
            raise BadRequestException(f"Cannot email a debit note in '{note.status.value}' status.")
        customer = self.db.query(BillingCustomer).filter(BillingCustomer.id == note.customer_id,
                                                         BillingCustomer.organization_id == organization_id).first()
        if customer is None:
            raise NotFoundException("Customer", note.customer_id)
        email = (customer.email or "").strip()
        if not email or "@" not in email:
            raise BadRequestException(
                f"Customer '{customer.company_name}' does not have a valid email address. "
                "Please update the customer profile before sending.")
        invoice = self.db.query(Invoice).filter(Invoice.id == note.invoice_id, Invoice.organization_id == organization_id).first()
        org_config = BillingConfigurationService(self.db).get_configuration(organization_id)
        from app.modules.billing.services import issued_details

        shown = issued_details.customer(self.db, note, customer)     # the address it is sent to stays the customer's own
        pdf_bytes = None
        from app.modules.tax.document_statutory import EInvoiceQrUnreadable

        try:
            pdf_bytes = generate_debit_note_pdf(note, customer, org_config, db=self.db,
                                                invoice_number=invoice.invoice_number if invoice else None)
        except EInvoiceQrUnreadable:
            raise                               # never emailed without its QR code
        except Exception as exc:                                                    # noqa: BLE001
            log.warning("Failed to generate PDF for debit note %d, sending without attachment: %s", note.id, exc)
        delivered = False
        try:
            delivered = bool(send_debit_note_email(
                issuer=issuer_branding(self.db, organization_id, note),
                email=email, customer_name=shown.display_name or shown.company_name,
                debit_note_number=note.debit_note_number, issue_date=document_date(self.db, organization_id, note, note.issue_date),
                total_amount=format_amount(note.total_amount or 0, note.currency), currency=note.currency or "USD",
                reason=note.reason or "", organization_id=organization_id, db=self.db, pdf_bytes=pdf_bytes,
                pdf_filename=f"{(note.debit_note_number or f'debit-note-{note.id}').replace('/', '-')}.pdf",
                organization_name=getattr(issuing_config(self.db, note, org_config), "company_name", None) or ""))
        except Exception as exc:                                                    # noqa: BLE001
            log.warning("Failed to send debit note email for debit note %d: %s", note.id, exc)
        result = {"email_sent_to": email, "email_delivered": delivered}
        self.audit.log(organization_id, actor_id, BillingAuditAction.SEND, "DebitNote", note.id, new_values=result)
        return {"debit_note_id": note.id, "debit_note_number": note.debit_note_number, **result}

    def list_for_invoice(self, organization_id: int, invoice_id: int) -> list:
        from app.modules.billing.models import Invoice

        if self.db.query(Invoice.id).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first() is None:
            raise NotFoundException("Invoice", invoice_id)      # another tenant's id answers 404, not an empty list
        return (self.db.query(DebitNote).filter(DebitNote.organization_id == organization_id,
                                                DebitNote.invoice_id == invoice_id).order_by(DebitNote.id).all())

    def list_all(self, organization_id: int) -> list:
        """Every debit note of the organization, newest first (the debit note list screen)."""
        return (self.db.query(DebitNote).filter(DebitNote.organization_id == organization_id)
                .order_by(DebitNote.id.desc()).all())

    def void(self, organization_id: int, actor_id: int, debit_note_id: int, reason: str) -> DebitNote:
        """VOIDED keeps its number; the number is never reused. A Finance Approver's control: never by the person who asked for
        the note (`created_by`, also when it was approved first), not even when there is no other Finance Approver."""
        row = self.get(organization_id, debit_note_id)
        if row.status == DebitNoteStatus.VOIDED:
            raise BadRequestException("This debit note is already voided.")
        if row.created_by is not None and row.created_by == actor_id:
            raise ForbiddenException("You asked for this debit note; a different Finance Approver must void it.")
        if len((reason or "").strip()) < DECISION_REASON_MIN:
            raise BadRequestException(f"Voiding a debit note needs a reason of at least {DECISION_REASON_MIN} characters.")
        row.status, row.voided_at, row.voided_reason = DebitNoteStatus.VOIDED, _now(), reason.strip()
        self.audit.log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, "DebitNote", row.id,
                                 old_values={"status": "ISSUED"},
                                 new_values={"status": "VOIDED", "requested_by": row.created_by, "voided_by": actor_id,
                                             "reason": row.voided_reason})
        self.db.commit()
        return row


def view_debit_note(db: Session, row: DebitNote) -> dict:
    lines = (db.query(DebitNoteTaxLine).filter(DebitNoteTaxLine.debit_note_id == row.id,
                                               DebitNoteTaxLine.organization_id == row.organization_id)
             .order_by(DebitNoteTaxLine.id).all())
    from app.modules.tax.models import SellerLegalEntity

    seller = db.get(SellerLegalEntity, row.seller_entity_id) if row.seller_entity_id else None
    word = {"GB": "VAT", "AU": "GST"}.get(((seller.country_code if seller else None) or "").upper())       # item 394: the invoice's word
    return {"tax_name": word, "id": row.id, "debit_note_number": row.debit_note_number, "invoice_id": row.invoice_id,
            "customer_id": row.customer_id, "created_by": row.created_by,
            "status": row.status.name, "series_code": row.series_code, "period_key": row.period_key,
            "currency": row.currency, "subtotal": row.subtotal, "tax_amount": row.tax_amount,
            "total_amount": row.total_amount, "issue_date": row.issue_date, "reason": row.reason,
            "voided_at": row.voided_at, "voided_reason": row.voided_reason,
            "tax_lines": [{"component_code": l.component_code, "rate_percent": l.rate_percent,
                           "taxable_base": l.taxable_base, "tax_amount": l.tax_amount,
                           "tax_quote_line_id": l.tax_quote_line_id} for l in lines]}
