"""An invoice can never be credited for more than it charged (item 103, GAPS P0-5).

The invoice row is locked while a credit note is created, approved, issued or applied, so two requests at once act one after
the other, and the limit is checked each time from what is stored at that moment:

  create    every credit note that is not voided counts, drafts included
  approve   the ones already approved or issued count
  issue     the ones already issued count
  apply     the ones already applied count

A governed invoice is checked per line (net and each tax component) and as a whole (net, tax, gross). A manual-tax invoice has
no per-line credit, so its tax and its gross total are checked. Read-only apart from the lock."""
from collections import defaultdict
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.billing.models import CreditNote, CreditNoteStatus, Invoice
from app.modules.billing.utils.currency_utils import format_amount

S = CreditNoteStatus
APPLIED = (S.PARTIALLY_APPLIED, S.FULLY_APPLIED)
ISSUED = (S.ISSUED, *APPLIED)
APPROVED = (S.APPROVED, *ISSUED)
ANY = (S.DRAFT, *APPROVED)


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def lock_invoice(db: Session, organization_id: int, invoice_id: int) -> Optional[Invoice]:
    """The invoice, read again and locked until the next commit or rollback."""
    db.flush()
    return (db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
            .with_for_update().populate_existing().first())


def notes_on(db: Session, organization_id: int, invoice_id: int, statuses: Iterable, except_id: Optional[int] = None) -> list:
    q = db.query(CreditNote).filter(CreditNote.organization_id == organization_id, CreditNote.invoice_id == invoice_id,
                                    CreditNote.status.in_(list(statuses)), CreditNote.deleted_at.is_(None))
    if except_id is not None:
        q = q.filter(CreditNote.id != except_id)
    return q.populate_existing().order_by(CreditNote.id).all()


def refusal(invoice, others: list) -> str:
    """Why, in plain words, naming the credit notes that are already there."""
    number = getattr(invoice, "invoice_number", None) or "this invoice"
    if not others:
        return f"This would credit invoice {number} beyond 100% of what it charged."
    named = ", ".join(f"{n.credit_note_number} ({format_amount(n.total_amount or 0, n.currency)}, "
                      f"{n.status.value.replace('_', ' ')})" for n in others)
    word, verb = ("Credit note", "is") if len(others) == 1 else ("Credit notes", "are")
    return (f"This would credit invoice {number} beyond 100% of what it charged. {word} {named} {verb} already there. "
            "Void the one that is not needed, or credit a smaller amount.")


def _lines_exceeded(db: Session, organization_id: int, note, others: list) -> bool:
    from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteComponent, TaxQuoteLine

    rows = db.query(CreditNoteTaxLine).filter(CreditNoteTaxLine.organization_id == organization_id,
                                              CreditNoteTaxLine.credit_note_id.in_([note.id, *(o.id for o in others)])).all()
    mine = {r.tax_quote_line_id for r in rows if r.credit_note_id == note.id}
    net, tax = defaultdict(Decimal), defaultdict(Decimal)
    seen = set()
    for r in rows:
        if r.tax_quote_line_id not in mine:
            continue
        if (r.credit_note_id, r.tax_quote_line_id) not in seen:      # the net is repeated on every component's row
            seen.add((r.credit_note_id, r.tax_quote_line_id))
            net[r.tax_quote_line_id] -= _d(r.credited_base)
        if r.tax_quote_component_id is not None:
            tax[r.tax_quote_component_id] -= _d(r.credited_tax)
    charged_net = dict(db.query(TaxQuoteLine.id, TaxQuoteLine.taxable_base).filter(TaxQuoteLine.id.in_(list(net) or [-1])))
    charged_tax = dict(db.query(TaxQuoteComponent.id, TaxQuoteComponent.tax_amount).filter(
        TaxQuoteComponent.id.in_(list(tax) or [-1])))
    return (any(abs(v) > abs(_d(charged_net.get(k))) for k, v in net.items())
            or any(abs(v) > abs(_d(charged_tax.get(k))) for k, v in tax.items()))


def check(db: Session, organization_id: int, note, statuses: Iterable) -> None:
    """Locks the invoice, then refuses when `note` with the other credit notes in `statuses` credits more than 100% of it.
    `note` may be a stored credit note or, for a new manual one, a plain object with the same amounts and id None."""
    if not note.invoice_id:
        return
    invoice = lock_invoice(db, organization_id, note.invoice_id)
    if invoice is None or (note.currency and invoice.currency and note.currency != invoice.currency):
        return
    others = notes_on(db, organization_id, invoice.id, statuses, note.id)
    every = [note, *others]
    over = sum((_d(n.total_amount) for n in every), Decimal(0)) > _d(invoice.total_amount)
    over = over or sum((_d(n.tax_amount) for n in every), Decimal(0)) > _d(invoice.tax_amount)
    if not over and invoice.tax_quote_id is not None and note.id is not None:
        over = _lines_exceeded(db, organization_id, note, others)
    if over:
        raise BadRequestException(refusal(invoice, others))
