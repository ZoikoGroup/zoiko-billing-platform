"""Where a credit note is, who did each step and when, and what it was applied to (29 Dec 2026, items 139 and 140).
Read-only: the values are put on the loaded rows for the response, nothing is stored."""
from typing import Iterable

from sqlalchemy.orm import Session


def seller_countries(db: Session, organization_id: int, entity_ids: Iterable) -> dict:
    """{seller entity id: country}: a date on screen is written the way this company's country writes it (item 136)."""
    from app.modules.tax.models import SellerLegalEntity

    ids = {i for i in entity_ids if i}
    return dict(db.query(SellerLegalEntity.id, SellerLegalEntity.country_code).filter(
        SellerLegalEntity.organization_id == organization_id, SellerLegalEntity.id.in_(ids))) if ids else {}


def attach_progress(db: Session, organization_id: int, notes: Iterable) -> None:
    from app.modules.auth.models import User
    from app.modules.billing.models import CreditNoteApplication, CreditNoteStatusHistory, Invoice

    notes = {n.id: n for n in notes}
    if not notes:
        return
    history = (db.query(CreditNoteStatusHistory).filter(CreditNoteStatusHistory.organization_id == organization_id,
                                                        CreditNoteStatusHistory.credit_note_id.in_(list(notes)))
               .order_by(CreditNoteStatusHistory.id).all())
    applied: dict = {i: [] for i in notes}
    for app, number in (db.query(CreditNoteApplication, Invoice.invoice_number)
                        .join(Invoice, Invoice.id == CreditNoteApplication.invoice_id)
                        .filter(CreditNoteApplication.organization_id == organization_id,
                                CreditNoteApplication.credit_note_id.in_(list(notes))).order_by(CreditNoteApplication.id)):
        applied[app.credit_note_id].append({"invoice_id": app.invoice_id, "invoice_number": number, "amount": str(app.amount),
                                            "at": app.created_at, "by": app.created_by})
    people = {h.changed_by for h in history} | {n.created_by for n in notes.values()} | {n.approved_by for n in notes.values()}
    names = {u.id: f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email
             for u in db.query(User.id, User.first_name, User.last_name, User.email).filter(User.id.in_([p for p in people if p]))}
    invoices = {n.invoice_id for n in notes.values() if n.invoice_id}
    sellers = dict(db.query(Invoice.id, Invoice.seller_entity_id).filter(Invoice.id.in_(invoices))) if invoices else {}
    countries = seller_countries(db, organization_id, [*sellers.values(), *(n.seller_entity_id for n in notes.values())])
    for note in notes.values():
        mine = [h for h in history if h.credit_note_id == note.id]
        last = lambda status: next((h for h in reversed(mine) if str(getattr(h.to_status, "value", h.to_status)) == status), None)  # noqa: E731,B023
        approved, issued = last("approved"), last("issued")
        note.created_by_name = names.get(note.created_by)
        note.approved_by_name = names.get(note.approved_by)
        note.approval_reason = approved.reason if approved else None
        note.issued_at = issued.created_at if issued else None
        note.issued_by_name = names.get(issued.changed_by) if issued else None
        note.applied_to = applied[note.id]
        note.applied_at = applied[note.id][-1]["at"] if applied[note.id] else None
        note.seller_country = countries.get(note.seller_entity_id) or countries.get(sellers.get(note.invoice_id))
