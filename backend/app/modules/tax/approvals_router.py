"""Approvals inbox, tenant period close and approval limits (16 Dec 2026, Parts 3, 5 and 6).

GET  /api/v1/approvals                       the organization's pending items (Org Admin and Finance Approver)
GET  /api/v1/approvals?mine=true             only requests the viewer made (server-side filter)
GET  /api/v1/approvals/history               decided items (approved / rejected / expired) with who, when and why
GET  /api/v1/approvals/counts                counts per tab, for the sidebar badge
GET  /api/v1/approvals/my-work               the Finance Approver's home page: waiting, with others, decided, this month
POST /api/v1/approvals/approve-together      Finance Approver: several unflagged requests of one kind, each approved on its own
POST /api/v1/approvals/{type}/{id}/approve   Finance Approver; runs the owning service's own approval
POST /api/v1/approvals/{type}/{id}/reject    Finance Approver; a reason is required
GET  /api/v1/finance/period-close            periods, mode and history (Org Admin, Finance Approver)
GET  /api/v1/finance/period-close/preview    what would block closing a month
POST /api/v1/finance/period-close            Org Admin asks to close a month
POST /api/v1/finance/period-close/{id}/reopen   Org Admin asks to reopen a closed month
GET/POST /api/v1/finance/approval-limits     limits per currency; an Org Admin proposes one
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import _role_value, get_current_approver_or_fallback, get_current_finance_approver, get_current_org_admin, get_current_user, get_organization_id
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.database import get_db
from app.modules.tax import approval_advice, approval_fallback, approval_thresholds, finance_approvals_inbox as approvals_inbox, tenant_period_close
from app.modules.tax.approval_thresholds import ApprovalLimit  # noqa: F401  (registers the table for create_all)
from app.modules.tax.tenant_period_close import PeriodDateRedirect, TenantPeriodClose  # noqa: F401

router = APIRouter(tags=["Approvals"])


def get_approvals_viewer(current_user=Depends(get_current_user)):
    """The inbox is for the organization's Org Admin (view only) and Finance Approver (decides)."""
    if _role_value(current_user) not in ("org_admin", "finance_approver"):
        raise ForbiddenException("Approvals are available to organization admins and finance approvers.")
    return current_user


class DecisionBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=2000)
    override_reason: Optional[str] = Field(None, max_length=1000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)
    version: Optional[str] = Field(None, max_length=40)           # the version of the item the approver reviewed
    lines: Optional[list[int]] = Field(None, min_length=1, max_length=200)   # only these products of a tax code request (item 389)
    confirm_self_approval: bool = False                            # single-user rule: "You are the only admin. Approve your own entry?"


@router.get("/api/v1/approvals", summary="Everything waiting for the Finance Approver")
def list_approvals(tab: Optional[str] = Query(None), mine: bool = Query(False, description="Only requests I made"),
                   db: Session = Depends(get_db),
                   organization_id: int = Depends(get_organization_id), viewer=Depends(get_approvals_viewer)):
    items = approvals_inbox.collect(db, organization_id)
    shown = [i for i in items if (tab in (None, "", "all") or i["tab"] == tab) and (not mine or i["created_by_id"] == viewer.id)]
    decided = approvals_inbox.history(db, organization_id)                      # item 277: the Decided tab has a count, as long as its list
    counts = {**approvals_inbox.counts(items), "mine": sum(1 for i in items if i["created_by_id"] == viewer.id), "decided": len(decided)}
    last = decided[0] if decided else None
    approval_advice.advise(db, organization_id, shown)                          # item 298: routine, or what to check
    return {"items": approvals_inbox.view_for(shown, viewer, db, organization_id), "counts": counts,
            "last_decided": last and {k: last[k] for k in ("title", "status", "decided_by", "decided_at", "link")},
            "waiting_for_zoiko": approvals_inbox.waiting_for_zoiko(db, organization_id),
            "fallback_banner": approval_fallback.banner_for(db, organization_id, viewer, items),
            "approver_situation": approval_fallback.situation_for(db, organization_id, viewer),
            "tabs": [{"key": t, "label": approvals_inbox.TAB_LABELS[t]} for t in approvals_inbox.TABS]}


@router.get("/api/v1/approvals/my-work", summary="My work: what waits for me, what others have, what I decided")
def approvals_my_work(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id), viewer=Depends(get_approvals_viewer)):
    from app.modules.tax import my_work

    return my_work.view(db, organization_id, viewer)


class TogetherItem(BaseModel):
    type: str = Field(..., max_length=40)
    id: int
    version: str = Field(..., min_length=1, max_length=40)         # the version the approver ticked: a changed request is refused


class TogetherBody(BaseModel):
    items: list[TogetherItem] = Field(..., min_length=1, max_length=approval_advice.TOGETHER_MAX)
    reason: str = Field(..., max_length=2000)


@router.post("/api/v1/approvals/approve-together", summary="Approve several unflagged requests of one kind, each on its own record",
             responses={403: {"description": "Only a Finance Approver"}})
def approve_together(body: TogetherBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                     approver=Depends(get_current_finance_approver)):
    return approval_advice.approve_together(db, organization_id, approver, [i.model_dump() for i in body.items], body.reason)


@router.get("/api/v1/approvals/history", summary="Decided approvals: approved / rejected / expired, with who, when and why")
def approvals_history(tab: Optional[str] = Query(None), mine: bool = Query(False, description="Only requests I made"),
                      limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db),
                      organization_id: int = Depends(get_organization_id), viewer=Depends(get_approvals_viewer)):
    items = approvals_inbox.history(db, organization_id, requested_by=viewer.id if mine else None,
                                    tab=tab if tab in approvals_inbox.TABS else None, limit=limit)
    return {"items": items, "statuses": list(approvals_inbox.DECIDED_STATUSES)}


@router.get("/api/v1/approvals/counts", summary="Pending counts per tab")
def approval_counts(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                    viewer=Depends(get_approvals_viewer)):
    items = approvals_inbox.collect(db, organization_id)
    # The badge counts what this person can decide: the same number as the "Waiting for me" tab
    waiting = sum(1 for i in approvals_inbox.view_for(items, viewer, db, organization_id) if i["can_decide"])
    return {**approvals_inbox.counts(items), "waiting_for_me": waiting}


@router.get("/api/v1/finance/date-redirect/{document_type}/{document_id}",
            summary="The date a document was asked for, when its month was closed")
def document_date_redirect(document_type: str, document_id: int, db: Session = Depends(get_db),
                           organization_id: int = Depends(get_organization_id), user=Depends(get_current_user)):
    if document_type not in ("invoice", "credit_note", "debit_note"):
        raise NotFoundException("Document", document_id)
    return {"redirect": tenant_period_close.date_redirect(db, organization_id, document_type, document_id)}


def _decide(approve: bool):
    def handler(item_type: str, item_id: int, body: DecisionBody, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), approver=Depends(get_current_approver_or_fallback)):
        if item_type not in approval_fallback.FALLBACK_TYPES and _role_value(approver) != "finance_approver":
            raise ForbiddenException("This needs a Finance Approver. Add one first.")
        if body.lines is not None and item_type != "product_tax_codes":
            raise BadRequestException("This request can only be decided as a whole.")
        if item_type == "period_close":                       # the close needs the override and MFA details
            approvals_inbox.precheck(db, organization_id, item_type, item_id, body.version)
            tenant_period_close.decide(db, organization_id, approver, item_id, approve=approve, reason=body.reason,
                                       override_reason=body.override_reason, code=body.code, recovery_code=body.recovery_code)
            return {"key": f"period_close:{item_id}", "state": "approved" if approve else "rejected"}
        return approvals_inbox.decide(db, organization_id, approver, item_type, item_id, approve=approve, reason=body.reason,
                                      version=body.version, confirm_self=body.confirm_self_approval, code=body.code,
                                      recovery_code=body.recovery_code, lines=body.lines)
    return handler


router.add_api_route("/api/v1/approvals/{item_type}/{item_id}/approve", _decide(True), methods=["POST"],
                     summary="Finance Approver approves an item")
router.add_api_route("/api/v1/approvals/{item_type}/{item_id}/reject", _decide(False), methods=["POST"],
                     summary="Finance Approver rejects an item (reason required)")


# ── Tenant period close ─────────────────────────────────────────────────────────────────────────────────────────
class CloseBody(BaseModel):
    period: str = Field(..., description="YYYY-MM")
    seller_entity_id: Optional[int] = None
    note: Optional[str] = Field(None, max_length=1000)


class ReopenBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


def _period_viewer(current_user=Depends(get_approvals_viewer)):
    tenant_period_close.require_enabled(getattr(current_user, "organization_id", None))
    return current_user


@router.get("/api/v1/finance/period-close", summary="Tenant periods: open, closed, waiting, history")
def list_period_closes(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                       viewer=Depends(_period_viewer)):
    return {"mode": tenant_period_close.mode(organization_id), "items": tenant_period_close.list_periods(db, organization_id)}


@router.get("/api/v1/finance/period-close/preview", summary="What would block closing this month")
def preview_period_close(period: str = Query(...), db: Session = Depends(get_db),
                         organization_id: int = Depends(get_organization_id), viewer=Depends(_period_viewer)):
    start, end = tenant_period_close.month_bounds(period)
    b = tenant_period_close.blockers(db, organization_id, start, end)
    return {"period": period, "unresolved_count": b["count"], "unresolved_summary": b["summary"], "blocked": bool(b["count"])}


@router.post("/api/v1/finance/period-close", status_code=201, summary="Org Admin asks to close a month")
def request_period_close(body: CloseBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                         admin=Depends(get_current_org_admin)):
    tenant_period_close.require_enabled(organization_id)
    return tenant_period_close.view(tenant_period_close.request_close(db, organization_id, admin.id, body.period,
                                                                      body.seller_entity_id, body.note))


@router.post("/api/v1/finance/period-close/{period_id}/reopen", summary="Org Admin asks to reopen a closed month")
def request_period_reopen(period_id: int, body: ReopenBody, db: Session = Depends(get_db),
                          organization_id: int = Depends(get_organization_id), admin=Depends(get_current_org_admin)):
    return tenant_period_close.view(tenant_period_close.request_reopen(db, organization_id, admin.id, period_id, body.reason))


# ── Approval limits ────────────────────────────────────────────────────────────────────────────────────────────
class LimitBody(BaseModel):
    currency: str = Field(..., min_length=3, max_length=3)
    amount: str = Field(..., max_length=24)
    reason: Optional[str] = Field(None, max_length=1000)


@router.get("/api/v1/finance/approval-limits", summary="Approval limits per currency")
def list_approval_limits(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                         viewer=Depends(get_approvals_viewer)):
    return approval_thresholds.list_limits(db, organization_id)


@router.post("/api/v1/finance/approval-limits", status_code=201, summary="Org Admin proposes a limit (a Finance Approver decides it)")
def propose_approval_limit(body: LimitBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                           admin=Depends(get_current_org_admin)):
    return approval_thresholds.view(approval_thresholds.propose(db, organization_id, admin.id, body.currency, body.amount, body.reason))
