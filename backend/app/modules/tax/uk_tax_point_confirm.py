"""
app/modules/tax/uk_tax_point_confirm.py
---------------------------------------
A person confirms the suggested tax point of a UK subscription draft (uk_tax_point.py). Only that click sets the tax date.

confirm()       records who confirmed what, sets the tax date and has the VAT worked out.
on_quote()      keeps the slices with every new tax quote, while what was confirmed is still true.
before_issue()  refuses the issue when what was confirmed is no longer true.
typed()         for the audit log: the person typed another date than the suggested one. A typed date is always accepted.

With UK_CONTINUOUS_TAX_POINT=off none of this does anything.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, NotFoundException, ZoikoException
from app.core.smart_reason import TYPED, UNCHANGED
from app.modules.billing.models import BillingAuditAction, Invoice, InvoiceStatus, Payment
from app.modules.tax import uk_tax_point as rules
from app.modules.tax.quote_models import TaxQuote, TaxQuoteLine
from app.modules.tax.uk_tax_point_models import UkTaxPointConfirmation, UkTaxPointSlice

CONFIRMED, RECONFIRM = "confirmed", "reconfirm"
AGAIN = ("Held: the tax date was confirmed for other figures. The invoice, its date or a payment changed since. Open the invoice and "
         "confirm the tax date again. Nothing was sent to the customer.")


def _latest(db: Session, invoice) -> Optional[UkTaxPointConfirmation]:
    """The last confirmation, if its date is still the invoice's. A date typed later replaces it."""
    row = (db.query(UkTaxPointConfirmation).filter(UkTaxPointConfirmation.organization_id == invoice.organization_id,
                                                   UkTaxPointConfirmation.invoice_id == invoice.id)
           .order_by(UkTaxPointConfirmation.id.desc()).first())
    return row if row is not None and row.tax_date == invoice.tax_date else None


def _stored(db: Session, organization_id: int, quote_id: Optional[int], confirmation_id: Optional[int] = None) -> list:
    if quote_id is None:
        return []
    q = db.query(UkTaxPointSlice).filter(UkTaxPointSlice.organization_id == organization_id, UkTaxPointSlice.tax_quote_id == quote_id)
    if confirmation_id is not None:
        return q.filter(UkTaxPointSlice.confirmation_id == confirmation_id).order_by(UkTaxPointSlice.id).all()
    rows = q.order_by(UkTaxPointSlice.id).all()
    return [r for r in rows if r.confirmation_id == max(x.confirmation_id for x in rows)]


def _still_true(db: Session, invoice, row: UkTaxPointConfirmation) -> Optional[dict]:
    now = rules.suggest(db, invoice, row.payments)
    return now if now["can_confirm"] and now["basis"] == row.basis_hash else None


def _keep(db: Session, quote: TaxQuote, row: UkTaxPointConfirmation, slices: list) -> bool:
    """Write the slices of `row` for `quote`. Nothing is written unless they add up to the quote's lines."""
    lines = {q.document_line_id: q for q in db.query(TaxQuoteLine).filter(TaxQuoteLine.tax_quote_id == quote.id)}
    for line_id, line in lines.items():
        own = [s for s in slices if s.line_id == line_id]
        if (sum((s.net for s in own), Decimal(0)), sum((s.vat for s in own), Decimal(0))) != (line.taxable_base, line.tax_amount):
            return False
    for s in slices:
        db.add(UkTaxPointSlice(
            organization_id=quote.organization_id, confirmation_id=row.id, tax_quote_id=quote.id, tax_quote_line_id=lines[s.line_id].id,
            line_number=s.line_number, kind=s.kind, payment_id=s.payment_id, tax_point=s.tax_point, rate_percent=s.rate,
            gross_amount=s.gross, net_amount=s.net, vat_amount=s.vat, reason=s.reason))
    db.flush()
    return True


def on_quote(db: Session, quote: TaxQuote, invoice) -> None:
    """Called for every new tax quote of an invoice, before it is committed."""
    if not rules.applies(db, invoice):
        return
    row = _latest(db, invoice)
    now = _still_true(db, invoice, row) if row is not None else None
    if now is not None:
        db.flush()
        _keep(db, quote, row, now["slices"])


def before_issue(db: Session, invoice, quote: TaxQuote) -> Optional[str]:
    """Why the invoice can't be issued, or None. A tax date typed by a person is not checked here."""
    if not rules.applies(db, invoice):
        return None
    row = _latest(db, invoice)
    if row is None or (_stored(db, invoice.organization_id, quote.id, row.id) and _still_true(db, invoice, row)):
        return None
    return AGAIN


def confirm(db: Session, organization_id: int, actor_id: Optional[int], invoice_id: int, *, basis: str, payments: list) -> dict:
    """`basis` is what the person saw. When it is no longer what the rules say, nothing is saved (409)."""
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.auto_quote import ensure_current_quote

    invoice = (db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
               .with_for_update().populate_existing().first())             # nobody edits or issues it meanwhile
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise BadRequestException("Only a draft's tax date can be confirmed.")
    if not rules.applies(db, invoice):
        raise BadRequestException("No tax date is suggested for this invoice. Type it instead.")
    if payments:                                                           # one payment can't be used by two invoices at once
        db.query(Payment.id).filter(Payment.organization_id == organization_id,
                                    Payment.id.in_({p["payment_id"] for p in payments})).order_by(Payment.id).with_for_update().all()
    now = rules.suggest(db, invoice, payments)
    if not now["can_confirm"]:
        raise ZoikoException(status_code=400, error_code="TAX_POINT_HELD", message=now["reasons"][0]["message"])
    if now["basis"] != basis:
        raise ConflictException("The invoice or a payment changed since you opened this. Check the dates again.", "TAX_POINT_CHANGED")
    before = invoice.tax_date
    row = UkTaxPointConfirmation(
        organization_id=organization_id, invoice_id=invoice.id, tax_date=now["tax_date"], basis_hash=basis,
        payments=[{"payment_id": int(p["payment_id"]), "line_id": p.get("line_id"), "amount": str(p["amount"])} for p in payments],
        source_refs=list(rules.SOURCE_REFS), confirmed_by=actor_id, confirmed_at=datetime.now(timezone.utc))
    db.add(row)
    invoice.tax_date = now["tax_date"]
    db.flush()
    BillingAuditService(db).log_no_commit(
        organization_id, actor_id, BillingAuditAction.UPDATE, "Invoice", invoice.id,
        old_values={"tax_date": before.isoformat() if before else None},
        new_values={"tax_date": row.tax_date.isoformat(), "tax_point_suggestion": {
            "use": UNCHANGED, "suggested": row.tax_date.isoformat(), "source_refs": list(rules.SOURCE_REFS),
            "slices": [{"line": s.line_number, "tax_point": s.tax_point.isoformat(), "gross": str(s.gross), "vat": str(s.vat),
                        "payment_id": s.payment_id} for s in now["slices"]]}})
    db.commit()
    quote = ensure_current_quote(db, organization_id, actor_id, invoice_id)["quote"]
    if quote is not None and not _stored(db, organization_id, quote.id, row.id):     # the quote for this date was there already
        db.refresh(invoice)
        still = _still_true(db, invoice, row)
        if still is not None and _keep(db, quote, row, still["slices"]):
            db.commit()
    return for_screen(db, invoice, quote)


def typed(db: Session, invoice, new_date) -> Optional[dict]:
    """For the audit row, when a person types a date on a draft that had a suggestion. Call before the date is saved."""
    if new_date is None or new_date == invoice.tax_date or not invoice.subscription_id or not rules.applies(db, invoice):
        return None
    suggested = rules.suggest(db, invoice)["tax_date"]
    return {"use": TYPED, "suggested": suggested.isoformat() if suggested else None}


def _view(slices: list) -> list:
    """Worked-out slices and stored ones look the same on the screen."""
    def figures(s):
        return (s.rate_percent, s.gross_amount, s.net_amount, s.vat_amount) if isinstance(s, UkTaxPointSlice) else (s.rate, s.gross, s.net, s.vat)

    return [{"line_number": s.line_number, "kind": s.kind, "payment_id": s.payment_id, "tax_point": s.tax_point, "reason": s.reason,
             **dict(zip(("rate", "gross", "net", "vat"), figures(s)))} for s in slices]


def for_screen(db: Session, invoice, quote: Optional[TaxQuote], answers: Optional[list] = None) -> Optional[dict]:
    """What the invoice page shows, or None. Slices that were confirmed and issued stay visible with the setting off."""
    if invoice.status != InvoiceStatus.DRAFT:
        kept = _stored(db, invoice.organization_id, quote.id if quote is not None else None)
        return {"state": CONFIRMED, "tax_date": invoice.tax_date, "slices": _view(kept)} if kept else None
    if not invoice.subscription_id or not rules.applies(db, invoice):
        return None
    row = _latest(db, invoice)
    if row is None and invoice.tax_date is not None and answers is None:
        return None                                                        # a person typed the date
    if row is not None and answers is None and quote is not None:
        kept = _stored(db, invoice.organization_id, quote.id, row.id)
        if kept and _still_true(db, invoice, row):
            return {"state": CONFIRMED, "tax_date": row.tax_date, "slices": _view(kept)}
    used = answers if answers is not None else (row.payments if row is not None else [])
    now = rules.suggest(db, invoice, used)
    return {**now, "slices": _view(now["slices"]), "again": row is not None, "answers": used, "lines": [
        {"line_id": i.id, "line_number": i.line_number, "description": i.description} for i in sorted(invoice.items, key=lambda i: i.line_number)]}
