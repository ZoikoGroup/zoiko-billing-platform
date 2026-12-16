"""
modules/billing/routers/dispute_router.py
-----------------------------------------
Tenant read-only disputes (card chargebacks raised on the tenant's own payments): a list and one detail, nothing else.
Org Admin and Finance Approver view; Billing Admin reads. No route here writes, and nothing in the Stripe code is touched:
the rows are the ones the Stripe webhook already stores in ``disputes``.

Tenant scope is applied in the query. Another tenant's dispute id answers 404, never 403.
"""
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import _role_value, get_current_user
from app.core.exceptions import ForbiddenException, NotFoundException
from app.database import get_db
from app.modules.billing.models import Dispute, DisputeStatus, Invoice, Payment, PaymentAllocation

router = APIRouter(prefix="/disputes", tags=["🧾 Disputes (read only)"])

OUTCOMES = {DisputeStatus.WON: "won", DisputeStatus.LOST: "lost", DisputeStatus.WARNING_CLOSED: "closed"}


def get_current_disputes_viewer(current_user=Depends(get_current_user)):
    """Org Admin, Finance Approver and Billing Admin (read-only for all three)."""
    if _role_value(current_user) not in ("org_admin", "finance_approver", "billing_admin"):
        raise ForbiddenException("Only an Org Admin, a Finance Approver or a Billing Admin can see disputes.")
    return current_user


def _iso(v) -> Optional[str]:
    return v.isoformat() if v is not None else None


def _money(v) -> str:
    return str(Decimal(str(v)).quantize(Decimal("0.001")))


def _status(d: Dispute) -> str:
    return getattr(d.status, "value", str(d.status))


def _row(d: Dispute, payment: Optional[Payment], invoices: list) -> dict:
    return {
        "id": d.id, "provider_dispute_id": d.gateway_dispute_id, "status": _status(d), "reason": d.reason,
        "amount": _money(d.amount), "currency": d.currency, "evidence_due_by": _iso(d.evidence_due_by),
        "outcome": OUTCOMES.get(d.status), "closed_at": _iso(d.closed_at), "opened_at": _iso(d.created_at),
        "fee": None, "fee_recorded": False,          # the dispute fee is not stored by the webhook; shown as "not recorded"
        "payment": ({"id": payment.id, "payment_number": payment.payment_number} if payment else None),
        "invoices": [{"id": i.id, "invoice_number": i.invoice_number} for i in invoices],
    }


def _links(db: Session, organization_id: int, rows: list) -> list:
    """Payments and invoices for a page of disputes in two queries (no per-row lookups)."""
    pay_ids = {d.payment_id for d in rows if d.payment_id}
    pays = {p.id: p for p in db.query(Payment).filter(Payment.organization_id == organization_id, Payment.id.in_(pay_ids)).all()} if pay_ids else {}
    by_payment: dict = {}
    if pay_ids:
        for a, inv in (db.query(PaymentAllocation, Invoice).join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
                       .filter(PaymentAllocation.organization_id == organization_id, PaymentAllocation.payment_id.in_(pay_ids),
                               Invoice.organization_id == organization_id).all()):
            by_payment.setdefault(a.payment_id, []).append(inv)
    return [_row(d, pays.get(d.payment_id), by_payment.get(d.payment_id, [])) for d in rows]


@router.get("")
def list_disputes(page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100), status: Optional[str] = Query(None),
                  db: Session = Depends(get_db), current_user=Depends(get_current_disputes_viewer)):
    org = current_user.organization_id
    q = db.query(Dispute).filter(Dispute.organization_id == org)
    if status:
        try:
            q = q.filter(Dispute.status == DisputeStatus(status))
        except ValueError:
            return {"items": [], "total": 0, "page": page, "per_page": per_page}
    total = q.count()
    rows = q.order_by(Dispute.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    return {"items": _links(db, org, rows), "total": total, "page": page, "per_page": per_page}


@router.get("/{dispute_id}")
def get_dispute(dispute_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_disputes_viewer)):
    d = db.query(Dispute).filter(Dispute.id == dispute_id, Dispute.organization_id == current_user.organization_id).first()
    if d is None:
        raise NotFoundException("Dispute", dispute_id)
    return _links(db, current_user.organization_id, [d])[0]
