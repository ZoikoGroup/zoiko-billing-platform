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
    for inv in invoices:
        inv.credits = found[inv.id]
        inv.credited_amount = sum((Decimal(str(c["amount"])) for c in inv.credits), ZERO)
        inv.fully_credited = (inv.status == InvoiceStatus.PAID and inv.credited_amount > 0
                              and inv.credited_amount >= Decimal(str(inv.total_amount or 0)))
