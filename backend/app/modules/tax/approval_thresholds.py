"""Optional approval limit (16 Dec 2026, Part 6).

Per organization and currency, an amount below which credit notes, refunds, write-offs and debit notes need no approval.
The default is no limit: everything needs approval, exactly as today. An Org Admin proposes a limit (or a new value, or
0 to remove it); the Finance Approver decides it, never the proposer; every step is audited. An organization without a
Finance Approver cannot set one (its approvals do not run through the tenant checker in the first place).

Behind APPROVAL_THRESHOLD_MODE (off | audit | enforce, default off): off = no limit is ever applied; audit = none applied,
but a count of documents that would have skipped approval goes to the Super Admin role-alignment report; enforce = approved
limits apply. A limit applies to documents created after it was approved.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import current_mode, record_would_refuse, tenant_has_finance_approver
from app.database import Base
from app.modules.billing.models import BillingAuditAction
from app.modules.billing.services.audit_service import BillingAuditService

ACTION = "approval_threshold.apply"
PROPOSED, APPROVED, REJECTED, SUPERSEDED = "proposed", "approved", "rejected", "superseded"


class ApprovalLimit(Base):
    __tablename__ = "approval_limits"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    currency = Column(String(3), nullable=False)
    amount = Column(Numeric(18, 4), nullable=False)
    state = Column(String(12), nullable=False, index=True)
    proposed_by = Column(Integer, nullable=False)
    proposed_at = Column(DateTime(timezone=True), nullable=False)
    reason = Column(Text, nullable=True)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def view(row: ApprovalLimit) -> dict:
    return {"id": row.id, "currency": row.currency, "amount": str(row.amount), "state": row.state,
            "proposed_by": row.proposed_by, "proposed_at": row.proposed_at, "reason": row.reason,
            "decided_by": row.decided_by, "decided_at": row.decided_at, "decision_reason": row.decision_reason}


def propose(db: Session, organization_id: int, actor_id: int, currency: str, amount, reason: Optional[str]) -> ApprovalLimit:
    cur = (currency or "").strip().upper()
    if len(cur) != 3 or not cur.isalpha():
        raise BadRequestException("Give the currency as a 3-letter code.")
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise BadRequestException("The limit must be a number.")
    if value < 0:
        raise BadRequestException("The limit cannot be negative. Use 0 to require approval for everything.")
    if not tenant_has_finance_approver(db, organization_id):
        raise ConflictException("Add a Finance Approver first: a limit is approved by your Finance Approver.")
    if db.query(ApprovalLimit.id).filter(ApprovalLimit.organization_id == organization_id, ApprovalLimit.currency == cur,
                                         ApprovalLimit.state == PROPOSED).first():
        raise ConflictException(f"A change to the {cur} limit is already waiting for approval.")
    row = ApprovalLimit(organization_id=organization_id, currency=cur, amount=value, state=PROPOSED, proposed_by=actor_id,
                        proposed_at=_now(), reason=(reason or "").strip() or None)
    db.add(row)
    db.flush()
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, "ApprovalLimit", row.id,
                                          new_values={"currency": cur, "amount": str(value)})
    from app.modules.tax.approval_notices import approval_requested

    approval_requested(db, organization_id, actor_id, f"Approval limit {cur} {value}", entity_type="ApprovalLimit", entity_id=row.id)
    db.commit()
    return row


def decide(db: Session, organization_id: int, approver_id: int, limit_id: int, *, approve: bool, reason: Optional[str]) -> ApprovalLimit:
    row = db.query(ApprovalLimit).filter(ApprovalLimit.id == limit_id, ApprovalLimit.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Approval limit", limit_id)
    if row.state != PROPOSED:
        raise ConflictException("This change has already been decided.")
    if row.proposed_by == approver_id:
        raise ForbiddenException("You proposed this; a different Finance Approver must approve or reject it.")
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    if approve:                                                # the newest approved value per currency wins
        for old in db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == organization_id,
                                                  ApprovalLimit.currency == row.currency, ApprovalLimit.state == APPROVED):
            old.state = SUPERSEDED
    row.state, row.decided_by, row.decided_at, row.decision_reason = (APPROVED if approve else REJECTED), approver_id, _now(), (reason or None)
    BillingAuditService(db).log_no_commit(organization_id, approver_id,
                                          BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT, "ApprovalLimit",
                                          row.id, new_values={"currency": row.currency, "amount": str(row.amount), "state": row.state})
    from app.modules.tax.approval_notices import approval_decided

    approval_decided(db, organization_id, row.proposed_by, f"Approval limit {row.currency} {row.amount}", approve, reason=reason,
                     entity_type="ApprovalLimit", entity_id=row.id)
    db.commit()
    return row


def list_limits(db: Session, organization_id: int) -> dict:
    rows = db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == organization_id).order_by(ApprovalLimit.id.desc()).all()
    return {"mode": current_mode(ACTION, organization_id), "limits": [view(r) for r in rows],
            "effective": {r.currency: str(r.amount) for r in rows if r.state == APPROVED}}


def below_limit(db: Session, organization_id: int, currency: Optional[str], amount) -> bool:
    """True when this document needs no approval because it is below the organization's approved limit for its currency.
    off: never. audit: never, but counts what would have skipped approval. enforce: yes when an approved limit exists."""
    m = current_mode(ACTION, organization_id)
    if m == "off" or not currency or amount is None:
        return False
    row = (db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == organization_id,
                                          ApprovalLimit.currency == currency.upper(), ApprovalLimit.state == APPROVED)
           .order_by(ApprovalLimit.id.desc()).first())
    if row is None or Decimal(str(amount)) >= Decimal(str(row.amount)):
        return False
    if m == "audit":
        record_would_refuse(organization_id, ACTION, "skip")
        return False
    return True


def inbox_items(db: Session, organization_id: int, make_item) -> list[dict]:
    if current_mode(ACTION, organization_id) == "off":
        return []
    out = []
    approved: dict = {}                      # the newest approved limit per currency, read once (was one query per proposal)
    for a in db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == organization_id, ApprovalLimit.state == APPROVED).order_by(ApprovalLimit.id):
        approved[a.currency] = a
    for r in db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == organization_id, ApprovalLimit.state == PROPOSED):
        current = approved.get(r.currency)
        out.append(make_item(
            "approval_threshold", r.id, f"Approval limit for {r.currency}", r.reason or "", r.proposed_by, r.proposed_at,
            "/billing/finance/period-close", amount=r.amount, currency=r.currency,
            diff=[{"field": f"Limit ({r.currency})", "old": str(current.amount) if current else "No limit (everything needs approval)",
                   "new": str(r.amount) if r.amount else "No limit (everything needs approval)"}],
            consequence=("Approving lets credit notes, refunds, write-offs and debit notes below this amount go ahead without "
                         "approval. Rejecting keeps the current rule.")))
    return out
