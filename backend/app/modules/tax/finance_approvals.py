"""
app/modules/tax/finance_approvals.py
------------------------------------
Held actions waiting for the tenant's Finance Approver (decisions of 15 Dec 2026, C3/C4/export setup).

When a checker rule is enforced and the tenant has a Finance Approver, a debit note, a debit adjustment or an
accounting-export setup change is not carried out: its request is stored here, with no document number and no tax or
ledger effect. A Finance Approver other than the requester approves (the action then runs as the requester, with the
approver on record) or rejects it. Tenant-scoped; every decision is audited.
"""
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.database import Base
from app.modules.billing.models import BillingAuditAction
from app.modules.billing.services.audit_service import BillingAuditService

KINDS = ("debit_note", "tax_adjustment", "export_setup")
KIND_LABEL = {"debit_note": "Debit note", "tax_adjustment": "Tax adjustment", "export_setup": "Accounting export setup change"}


class FinanceApprovalRequest(Base):
    __tablename__ = "finance_approval_requests"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(40), nullable=False, index=True)
    subject_ref = Column(String(120), nullable=True)
    payload = Column(JSON, nullable=False)
    reason = Column(Text, nullable=True)
    state = Column(String(12), nullable=False, default="pending", index=True)
    proposed_by = Column(Integer, nullable=True)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)
    result_ref = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def view_request(row: FinanceApprovalRequest) -> dict:
    return {"id": row.id, "kind": row.kind, "subject_ref": row.subject_ref, "payload": row.payload,
            "reason": row.reason, "state": row.state, "proposed_by": row.proposed_by, "decided_by": row.decided_by,
            "decided_at": row.decided_at, "decision_reason": row.decision_reason, "result_ref": row.result_ref,
            "created_at": row.created_at}


def held_response(row: FinanceApprovalRequest) -> dict:
    return {"status": "pending_approval", "request_id": row.id, "kind": row.kind,
            "message": "Waiting for your organization's Finance Approver. Nothing has been issued or changed yet."}


class FinanceApprovalService:
    def __init__(self, db: Session):
        self.db = db
        self.audit = BillingAuditService(db)

    def hold(self, organization_id: int, actor_id: int, kind: str, *, subject_ref: Optional[str], payload: dict,
             reason: Optional[str]) -> FinanceApprovalRequest:
        if kind not in KINDS:
            raise BadRequestException(f"Unknown approval kind {kind}.")
        row = FinanceApprovalRequest(organization_id=organization_id, kind=kind, subject_ref=subject_ref, payload=payload,
                                     reason=reason, state="pending", proposed_by=actor_id, created_at=_now())
        self.db.add(row)
        self.db.flush()
        self.audit.log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, "FinanceApprovalRequest", row.id,
                                 new_values={"kind": kind, "subject": subject_ref, "state": "pending"})
        from app.modules.tax.approval_notices import approval_requested

        approval_requested(self.db, organization_id, actor_id, KIND_LABEL.get(kind, kind),
                           entity_type="FinanceApprovalRequest", entity_id=row.id)
        self.db.commit()
        return row

    def list(self, organization_id: int, state: Optional[str] = None, kind: Optional[str] = None):
        q = self.db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.organization_id == organization_id)
        if state:
            q = q.filter(FinanceApprovalRequest.state == state)
        if kind:
            q = q.filter(FinanceApprovalRequest.kind == kind)
        return q.order_by(FinanceApprovalRequest.id.desc()).all()

    def decide(self, organization_id: int, approver_id: int, request_id: int, *, approve: bool, reason: Optional[str],
               executors: dict[str, Callable[[FinanceApprovalRequest], Optional[str]]],
               confirm_self: bool = False) -> FinanceApprovalRequest:
        row = (self.db.query(FinanceApprovalRequest)
               .filter(FinanceApprovalRequest.id == request_id, FinanceApprovalRequest.organization_id == organization_id).first())
        if row is None:
            raise NotFoundException("Approval request", request_id)
        if row.state != "pending":
            raise BadRequestException("This request has already been decided.")
        if row.proposed_by is not None and row.proposed_by == approver_id:
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, approver_id, confirm=confirm_self, approve=approve,
                      entity_type="FinanceApprovalRequest", entity_id=row.id,
                      refusal="You requested this; a different Finance Approver must approve or reject it.")
        if row.kind in ("debit_note", "tax_adjustment"):
            from app.modules.tax.decision_reason import require_decision_reason

            reason = require_decision_reason(reason, approve)
        elif not approve and len((reason or "").strip()) < 3:
            raise BadRequestException("Say why you are rejecting it.")
        if approve:
            row.result_ref = executors[row.kind](row)     # runs the held action as the requester; may raise
        row.state = "approved" if approve else "rejected"
        row.decided_by, row.decided_at, row.decision_reason = approver_id, _now(), (reason or None)
        self.db.flush()
        self.audit.log_no_commit(organization_id, approver_id,
                                 BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                                 "FinanceApprovalRequest", row.id, new_values={"kind": row.kind, "state": row.state,
                                                                                "result": row.result_ref})
        from app.modules.tax.approval_notices import approval_decided

        approval_decided(self.db, organization_id, row.proposed_by, KIND_LABEL.get(row.kind, row.kind), approve,
                         reason=reason, entity_type="FinanceApprovalRequest", entity_id=row.id)
        self.db.commit()
        return row
