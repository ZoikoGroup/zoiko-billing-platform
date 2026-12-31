"""Credit notes applied to an invoice (28 Dec 2026, item 96): what credited it, and whether credit rather than money settled it.
Read-only: the values are put on the loaded rows for the response, nothing is stored and the invoice's status is unchanged."""
from decimal import Decimal
from typing import Iterable

from sqlalchemy.orm import Session

ZERO = Decimal("0")


def attach_credits(db: Session, organization_id: int, invoices: Iterable) -> None:
    from app.modules.billing.models import CreditNote, CreditNoteApplication, InvoiceStatus

    invoices = list(invoices)
    found: dict[int, list] = {i.id: [] for i in invoices}
    if not found:
        return
    rows = (db.query(CreditNoteApplication.invoice_id, CreditNote.id, CreditNote.credit_note_number, CreditNoteApplication.amount)
            .join(CreditNote, CreditNote.id == CreditNoteApplication.credit_note_id)
            .filter(CreditNoteApplication.organization_id == organization_id, CreditNoteApplication.invoice_id.in_(list(found)))
            .order_by(CreditNoteApplication.id))
    for invoice_id, note_id, number, amount in rows:
        found[invoice_id].append({"credit_note_id": note_id, "credit_note_number": number, "amount": amount})
    from app.modules.billing.services.credit_limit import ANY
    from app.modules.billing.services.credit_note_progress import seller_countries

    notes: dict[int, list] = {i: [] for i in found}                       # items 133 and 134: which credit notes there are already
    for note in (db.query(CreditNote.id, CreditNote.invoice_id, CreditNote.credit_note_number, CreditNote.status, CreditNote.total_amount)
                 .filter(CreditNote.organization_id == organization_id, CreditNote.invoice_id.in_(list(found)),
                         CreditNote.status.in_(ANY), CreditNote.deleted_at.is_(None)).order_by(CreditNote.id)):
        notes[note.invoice_id].append({"id": note.id, "credit_note_number": note.credit_note_number,
                                       "status": note.status.value, "total_amount": str(note.total_amount)})
    countries = seller_countries(db, organization_id, [i.seller_entity_id for i in invoices])
    for inv in invoices:
        inv.credit_notes = notes[inv.id]
        inv.creditable_amount = max(ZERO, Decimal(str(inv.total_amount or 0)) - sum((Decimal(n["total_amount"]) for n in notes[inv.id]), ZERO))
        inv.seller_country = countries.get(inv.seller_entity_id)
        # Item 394: "Total excluding VAT" on the invoice page, worked out from the stored totals like on the PDF
        inv.total_excluding_tax = Decimal(str(inv.total_amount or 0)) - Decimal(str(inv.tax_amount or 0)) - Decimal(str(inv.round_off or 0))
        inv.credits = found[inv.id]
        inv.credited_amount = sum((Decimal(str(c["amount"])) for c in inv.credits), ZERO)
        inv.fully_credited = (inv.status == InvoiceStatus.PAID and inv.credited_amount > 0
                              and inv.credited_amount >= Decimal(str(inv.total_amount or 0)))
