"""What a money approval is about (28 Dec 2026, item 98): the invoice it is against, net, tax and total, and whether the tax
was worked out from the invoice or typed by the person who asked. Read-only."""
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session


def _facts(db, invoice, *, net, tax, total, currency, tax_name, basis: Optional[str]) -> dict:
    from app.modules.billing.services.credit_note_progress import seller_countries

    seller = getattr(invoice, "seller_entity_id", None)
    return {"invoice_id": invoice.id if invoice is not None else None,
            "invoice_number": invoice.invoice_number if invoice is not None else None,
            "net": None if net is None else str(net), "tax": None if tax is None else str(tax), "total": str(total),
            "currency": currency, "tax_name": tax_name, "tax_basis": basis,
            "seller_country": seller_countries(db, invoice.organization_id, [seller]).get(seller) if seller else None}


def _invoice(db: Session, organization_id: int, invoice_id):
    from app.modules.billing.models import Invoice

    return db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first() if invoice_id else None


def _tax_name(db, organization_id, invoice) -> str:
    from app.modules.billing.services.credit_note_flow import tax_name_of

    return tax_name_of(db, organization_id, getattr(invoice, "seller_entity_id", None))


def credit_note(db: Session, organization_id: int, note) -> dict:
    inv = _invoice(db, organization_id, note.invoice_id)
    tax, total = Decimal(str(note.tax_amount or 0)), Decimal(str(note.total_amount))
    governed = inv is not None and inv.tax_quote_id is not None
    facts = _facts(db, inv, net=total - tax, tax=tax, total=total, currency=note.currency, tax_name=_tax_name(db, organization_id, inv),
                   basis="from_invoice" if governed else "typed")
    # The approver sees what the customer will read; only then does it become part of what they approve (item 135)
    return {**facts, "customer_note": note.customer_note} if note.customer_note else facts


def lump_sum(db: Session, organization_id: int, record) -> Optional[dict]:
    """A refund or write-off: one amount, no tax of its own. Shown only when it is about one invoice."""
    inv = _invoice(db, organization_id, getattr(record, "invoice_id", None))
    return None if inv is None else _facts(db, inv, net=None, tax=None, total=record.amount, currency=record.currency,
                                           tax_name=None, basis=None)


def held_debit(db: Session, organization_id: int, payload: dict) -> Optional[dict]:
    """The debit note that approving would issue. None when it can no longer be worked out: approving then says why."""
    from app.modules.tax.governed_debit_service import GovernedDebitService

    try:
        p = GovernedDebitService(db).preview(organization_id, payload["invoice_id"], lines=payload.get("lines") or [])
    except Exception:  # noqa: BLE001 - the inbox must still list the request
        return None
    inv = _invoice(db, organization_id, payload["invoice_id"])
    return _facts(db, inv, net=p["subtotal"], tax=p["tax_amount"], total=p["total_amount"], currency=p["currency"],
                  tax_name=_tax_name(db, organization_id, inv), basis="from_invoice")
