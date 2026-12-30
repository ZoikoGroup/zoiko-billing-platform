"""
modules/billing/routers/credit_note_router.py
----------------------------------------------
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.core.aggregate_cache import cached_aggregate
from app.database import get_db
from app.core.dependencies import get_current_user, get_current_billing_admin, get_current_approver_or_fallback
from app.modules.billing.services import CreditNoteService
from app.modules.billing.services.au_gst_document import prints_reason
from app.modules.billing.schemas import (
    CreditNoteCreate,
    CreditNoteUpdate,
    CreditNoteVoidRequest,
    CreditNoteResponse,
    CreditNoteListResponse,
    CreditNoteApplicationResponse,
    CreditNoteApplyCreate,
    CreditNoteStatusHistoryResponse,
    CreditNoteCommunicationResponse,
    CreditNoteCommunicationCreate,
    CreditNoteTimelineResponse,
    CreditNoteBulkDeleteRequest,
    CreditNoteCustomerBalanceResponse,
    SuccessResponse,
    TimelineEntry,
)

router = APIRouter(prefix="/credit-notes", tags=["🧾 Credit Notes"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=CreditNoteResponse)
def create_credit_note(
    body: CreditNoteCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    from app.modules.billing.services import request_keys

    svc = CreditNoteService(db)
    org, user_id = current_user.organization_id, current_user.id
    return request_keys.run(
        db, org, user_id, request_keys.CREATE_CREDIT_NOTE, idempotency_key, body.model_dump(),
        lambda: svc.create_credit_note(
            organization_id=org,
            created_by=user_id,
            customer_id=body.customer_id,
            credit_note_number=body.credit_note_number or "auto",
            credit_note_type=body.credit_note_type,
            total_amount=body.total_amount,
            issue_date=body.issue_date,
            **body.model_dump(exclude={
                "customer_id", "credit_note_number", "credit_note_type",
                "total_amount", "issue_date",
            }),
        ), reload=lambda note_id: svc.get_credit_note(note_id, org))


@router.get("", response_model=CreditNoteListResponse)
def list_credit_notes(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=500),
    search_term: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    credit_note_type: Optional[str] = Query(None),
    sort_by: str = Query("created_at"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.list_credit_notes(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        search_term=search_term,
        customer_id=customer_id,
        status=status,
        credit_note_type=credit_note_type,
        sort_by=sort_by,
        sort_order=sort_order,
    )


# ── Static paths MUST come before /{cn_id} to avoid FastAPI matching them as int ──

@router.get("/outstanding", response_model=dict)
def get_outstanding_credits(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    total = svc.get_outstanding_credits(organization_id=current_user.organization_id)
    return {"outstanding_credits": total, "by_currency": svc.repo.get_outstanding_by_currency(current_user.organization_id)}


@router.get("/dashboard-stats", response_model=dict)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return cached_aggregate(
        "credit_note.get_dashboard_stats", current_user.organization_id, {},
        lambda: svc.get_dashboard_stats(organization_id=current_user.organization_id),
    )


@router.get("/status-distribution", response_model=list)
def get_status_distribution(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return cached_aggregate(
        "credit_note.get_status_distribution", current_user.organization_id, {},
        lambda: svc.get_status_distribution(organization_id=current_user.organization_id),
    )


@router.get("/type-distribution", response_model=list)
def get_type_distribution(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return cached_aggregate(
        "credit_note.get_type_distribution", current_user.organization_id, {},
        lambda: svc.get_type_distribution(organization_id=current_user.organization_id),
    )


@router.get("/monthly-trend", response_model=list)
def get_monthly_trend(
    months: int = Query(12, ge=1, le=24),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return cached_aggregate(
        "credit_note.get_monthly_trend", current_user.organization_id, {"months": months},
        lambda: svc.get_monthly_trend(organization_id=current_user.organization_id, months=months),
    )


@router.get("/customer-balance/{customer_id}", response_model=CreditNoteCustomerBalanceResponse)
def get_customer_credit_balance(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.get_customer_credit_balance(organization_id=current_user.organization_id, customer_id=customer_id)


@router.post("/bulk-delete", response_model=SuccessResponse)
def bulk_delete_credit_notes(
    body: CreditNoteBulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    if not body.ids:
        raise BadRequestException("No credit note IDs provided")
    svc = CreditNoteService(db)
    count = svc.bulk_delete_credit_notes(
        organization_id=current_user.organization_id,
        ids=body.ids,
        updated_by=current_user.id,
    )
    return SuccessResponse(message=f"Deleted {count} credit note(s)")


@router.get("/flow", response_model=dict)
def credit_note_flow(
    invoice_id: Optional[int] = Query(None),
    customer_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    """How a credit note for this invoice (or this customer, without an invoice) is made. The app decides, not the user."""
    from app.modules.billing.services.credit_note_flow import flow_for

    return flow_for(db, current_user.organization_id, invoice_id=invoice_id, customer_id=customer_id)


@router.get("/{cn_id}", response_model=CreditNoteResponse)
def get_credit_note(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    cn = svc.get_credit_note(cn_id=cn_id, organization_id=current_user.organization_id)
    cn.adjustment_note_warning = svc.adjustment_note_warning(cn)      # plain attribute, not a column: nothing is saved
    cn.reason_is_printed = bool(cn.tax_amount) and prints_reason(db, current_user.organization_id, cn)
    return svc.with_progress(cn)


@router.put("/{cn_id}", response_model=CreditNoteResponse)
def update_credit_note(
    cn_id: int,
    body: CreditNoteUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = CreditNoteService(db)
    return svc.update_credit_note(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **body.model_dump(exclude_unset=True),
    )


@router.post("/{cn_id}/approve", response_model=CreditNoteResponse)
def approve_credit_note(
    cn_id: int,
    reason: Optional[str] = Query(None),
    confirm_self_approval: bool = Query(False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _approver=Depends(get_current_approver_or_fallback),
):
    svc = CreditNoteService(db)
    return svc.approve_credit_note(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        reason=reason,
        confirm_self=confirm_self_approval,
    )


@router.post("/{cn_id}/issue", response_model=CreditNoteResponse)
def issue_credit_note(
    cn_id: int,
    apply: bool = Query(False, description="Also apply it to its own invoice, in the same step"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = CreditNoteService(db)
    if apply:
        return svc.issue_and_apply(cn_id, current_user.organization_id, current_user.id)
    return svc.issue_credit_note(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{cn_id}/send-email")
def send_credit_note_email(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = CreditNoteService(db)
    return svc.send_credit_note_via_email(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        sent_by=current_user.id,
    )


@router.post("/{cn_id}/void", response_model=CreditNoteResponse)
def void_credit_note(
    cn_id: int,
    data: Optional[CreditNoteVoidRequest] = None,
    reason: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    """The reason comes in the body (item 331); the address is still read, for a page loaded before that."""
    reason = data.reason if data is not None and data.reason else reason
    svc = CreditNoteService(db)
    return svc.void_credit_note(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        reason=reason,
        updated_by=current_user.id,
    )


@router.post("/{cn_id}/apply", status_code=status.HTTP_201_CREATED, response_model=CreditNoteApplicationResponse)
def apply_to_invoice(
    cn_id: int,
    body: CreditNoteApplyCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = CreditNoteService(db)
    return svc.apply_to_invoice(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        invoice_id=body.invoice_id,
        amount=body.amount,
        created_by=current_user.id,
    )


@router.get("/{cn_id}/applications", response_model=list[CreditNoteApplicationResponse])
def list_applications(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.list_applications(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
    )


@router.get("/{cn_id}/status-history", response_model=list[CreditNoteStatusHistoryResponse])
def list_status_history(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.list_status_history(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
    )


@router.get("/{cn_id}/communications", response_model=list[CreditNoteCommunicationResponse])
def list_communications(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.list_communications(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
    )


@router.post("/{cn_id}/communications", response_model=CreditNoteCommunicationResponse, dependencies=[Depends(get_current_billing_admin)])
def add_communication_note(
    cn_id: int,
    body: CreditNoteCommunicationCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    return svc.add_communication_note(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        note=body.body_preview or "",
        **body.model_dump(exclude={"body_preview"}),
    )


@router.get("/{cn_id}/timeline", response_model=CreditNoteTimelineResponse)
def get_credit_note_timeline(
    cn_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = CreditNoteService(db)
    entries = svc.get_timeline(
        cn_id=cn_id,
        organization_id=current_user.organization_id,
    )
    return CreditNoteTimelineResponse(credit_note_id=cn_id, entries=[TimelineEntry(**e) for e in entries])
