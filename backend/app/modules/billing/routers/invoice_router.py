"""
modules/billing/routers/invoice_router.py
-----------------------------------------
"""

from typing import Optional
from datetime import date

from fastapi import APIRouter, Body, Depends, Header, Query, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rate_limiter import limit_route

from app.core.aggregate_cache import cached_aggregate
from app.database import get_db
from app.core.dependencies import (
    get_current_user,
    get_current_billing_admin,
    require_new_revenue_generation_allowed,
)
from app.core.role_alignment import org_admin_only
from app.core.exceptions import BadRequestException
from app.modules.billing.services import InvoiceService
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.billing.schemas import (
    InvoiceCommunicationCreate,
    InvoiceCommunicationResponse,
    InvoiceCreate,
    InvoiceTimelineResponse,
    InvoiceUpdate,
    InvoiceResponse,
    InvoiceListResponse,
    InvoiceItemCreate,
    InvoiceItemBulkCreate,
    InvoiceItemResponse,
    InvoiceStatusHistoryResponse,
    InvoiceBulkDeleteRequest,
    SuccessResponse,
    TimelineEntry,
)

from app.modules.billing.services.invoice_credits import attach_credits

router = APIRouter(prefix="/invoices", tags=["🧾 Invoices"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=InvoiceResponse)
def create_invoice(
    body: InvoiceCreate,
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    body_key = (body.idempotency_key or "").strip() or None
    header_key = (idempotency_key_header or "").strip() or None
    if body_key and header_key and body_key != header_key:
        raise BadRequestException("Body idempotency_key and Idempotency-Key header must match")

    svc = InvoiceService(db)
    request_key = header_key or body_key
    replay = svc.find_idempotent_invoice(
        organization_id=current_user.organization_id,
        customer_id=body.customer_id,
        invoice_number=body.invoice_number,
        idempotency_key=request_key,
        data=body.model_dump(exclude={"customer_id", "invoice_number", "idempotency_key"}),
    )
    if replay is not None:
        return replay

    # AC-01 (ZB-COM-ENT-001 Part 2): billing.invoice.monthly_limit — a limit
    # check via get_limit-style resolution, not a boolean gate. Window is the
    # current UTC calendar month, matching the key's own name.
    from app.modules.commercial.entitlement_enforcement import count_invoices_this_month

    EntitlementEnforcementService(db).assert_within_limit(
        organization_id=current_user.organization_id,
        key="billing.invoice.monthly_limit",
        current_count=count_invoices_this_month(db, current_user.organization_id),
        actor_id=current_user.id,
        entity="invoice",
    )

    return svc.create_invoice(
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        customer_id=body.customer_id,
        invoice_number=body.invoice_number,
        idempotency_key=header_key or body_key,
        **body.model_dump(exclude={"customer_id", "invoice_number", "idempotency_key"}),
    )


@router.get("", response_model=InvoiceListResponse)
def list_invoices(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1),
    search_term: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    invoice_type: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    currency: Optional[str] = Query(None),
    min_amount: Optional[float] = Query(None),
    max_amount: Optional[float] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("desc"),
    contract_id: Optional[int] = Query(None),
    subscription_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_invoices(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        search_term=search_term,
        customer_id=customer_id,
        status=status,
        invoice_type=invoice_type,
        date_from=date_from,
        date_to=date_to,
        currency=currency,
        min_amount=min_amount,
        max_amount=max_amount,
        sort_by=sort_by or "created_at",
        sort_order=sort_order,
        contract_id=contract_id,
        subscription_id=subscription_id,
    )


# ── Static paths MUST come before /{invoice_id} to avoid FastAPI matching them as int ──

@router.get("/numbering-preview", response_model=dict)
def numbering_preview(
    prefix: Optional[str] = Query(None, max_length=20),
    number_format: Optional[str] = Query(None, alias="format"),
    sequence_reset: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """The next invoice number as the backend would render it (not reserved)."""
    return InvoiceService(db).preview_invoice_number(current_user.organization_id, prefix, number_format, sequence_reset)


@router.get("/overdue", response_model=list[InvoiceResponse])
def list_overdue(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_overdue(organization_id=current_user.organization_id)


@router.post(
    "/process-overdue",
    response_model=dict,
    summary="Manually transition this org's due SENT/PARTIALLY_PAID invoices to OVERDUE",
    dependencies=[Depends(get_current_billing_admin)],
)
def process_overdue_invoices(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """On-demand, org-scoped equivalent of the scheduled overdue-invoice job
    (which only runs when ENABLE_RECURRING_BILLING_SCHEDULER is enabled).
    Lets an operator force the OVERDUE transition for their own organization
    without depending on that global scheduler being on."""
    svc = InvoiceService(db)
    return svc.process_overdue_invoices(
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.get("/outstanding-total", response_model=dict)
def get_outstanding_total(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    total = svc.get_outstanding_total(organization_id=current_user.organization_id)
    return {"total_outstanding": total}


@router.get("/dashboard-stats", response_model=dict)
def get_dashboard_stats(
    period: Optional[str] = Query(None, pattern="^(week|month|quarter|year)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_dashboard_stats", current_user.organization_id, {"period": period},
        lambda: svc.get_dashboard_stats(organization_id=current_user.organization_id, period=period),
    )


@router.get("/enterprise-dashboard", response_model=dict)
def get_enterprise_dashboard(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_enterprise_dashboard", current_user.organization_id, {"date_from": date_from, "date_to": date_to},
        lambda: svc.get_enterprise_dashboard_stats(
        organization_id=current_user.organization_id, date_from=date_from, date_to=date_to,
    ),
    )


@router.get("/invoice-trend", response_model=list)
def get_invoice_trend(
    months: int = Query(12, ge=1, le=24),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_invoice_trend", current_user.organization_id, {"months": months},
        lambda: svc.get_invoice_trend(organization_id=current_user.organization_id, months=months),
    )


@router.get("/revenue-trend", response_model=list)
def get_revenue_trend(
    months: int = Query(12, ge=1, le=24),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_revenue_trend", current_user.organization_id, {"months": months},
        lambda: svc.get_revenue_trend(organization_id=current_user.organization_id, months=months),
    )


@router.get("/payment-collection-trend", response_model=list)
def get_payment_collection_trend(
    months: int = Query(12, ge=1, le=24),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_payment_collection_trend", current_user.organization_id, {"months": months},
        lambda: svc.get_payment_collection_trend(organization_id=current_user.organization_id, months=months),
    )


@router.get("/status-distribution", response_model=list)
def get_status_distribution(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return cached_aggregate(
        "invoice.get_status_distribution", current_user.organization_id, {},
        lambda: svc.get_status_distribution(organization_id=current_user.organization_id),
    )


@router.get("/recent-activity", response_model=list)
def get_recent_activity(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.get_recent_activity(organization_id=current_user.organization_id, limit=limit)


@router.get("/top-customers", response_model=list)
def get_top_customers(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    limit: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.get_top_customers(
        organization_id=current_user.organization_id, date_from=date_from, date_to=date_to, limit=limit,
    )


@router.post("/bulk-delete", response_model=SuccessResponse)
def bulk_delete_invoices(
    body: InvoiceBulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(org_admin_only("invoice.bulk_delete_drafts")),
):
    if not body.ids:
        from app.core.exceptions import BadRequestException
        raise BadRequestException("No invoice IDs provided")
    svc = InvoiceService(db)
    count = svc.bulk_delete_invoices(
        organization_id=current_user.organization_id,
        ids=body.ids,
        updated_by=current_user.id,
    )
    return SuccessResponse(message=f"Deleted {count} invoice(s)")


@router.get("/due-between", response_model=list[InvoiceResponse])
def list_due_between(
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_due_between(
        organization_id=current_user.organization_id,
        start_date=start_date.isoformat() if isinstance(start_date, date) else start_date,
        end_date=end_date.isoformat() if isinstance(end_date, date) else end_date,
    )


@router.get("/issue-warnings", summary="What to look at before this company issues or emails an invoice (items 365 to 367). Read only")
def get_issue_warnings(
    seller_entity_id: Optional[int] = Query(None),
    product_id: list[int] = Query([], max_length=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.modules.billing.services import issue_warnings

    return {"items": issue_warnings.before_saving(db, current_user.organization_id, seller_entity_id, product_id)}


@router.get("/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    inv = svc.get_invoice(invoice_id=invoice_id, organization_id=current_user.organization_id)
    inv.tax_invoice_warning = svc.tax_invoice_warning(inv)      # plain attribute, not a column: nothing is saved
    inv.issue_warnings = svc.issue_warnings(inv)
    attach_credits(db, current_user.organization_id, [inv])     # the same
    return inv


@router.get("/{invoice_id}/public-link", response_model=dict)
def get_invoice_public_link(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.get_public_invoice_link(invoice_id=invoice_id, organization_id=current_user.organization_id)


@router.post("/{invoice_id}/public-link/revoke", response_model=dict)
def revoke_invoice_public_link(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = InvoiceService(db)
    return svc.revoke_public_link(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


def _check_edit_revision(db, current_user, invoice_id: int, expected_revision: Optional[int], route: str) -> None:
    """P3: optional expected_revision on the edit routes (query parameter), counted and logged like ARCH-09-API."""
    from app.core.revision_metrics import record_edit

    record_edit(expected_revision, organization_id=current_user.organization_id, invoice_id=invoice_id, route=route)
    if expected_revision is None:
        return
    from app.core.exceptions import ConflictException
    from app.modules.billing.models import Invoice

    InvoiceService(db).repo.get_by_id(invoice_id, current_user.organization_id)       # 404 for another tenant
    stored = db.query(Invoice.revision).filter(Invoice.id == invoice_id).scalar() or 1
    if stored != expected_revision:
        raise ConflictException(
            "The invoice changed since you loaded it. Reload it, check the lines and totals, and save again.",
            error_code="REVISION_CONFLICT",
            extra={"current_revision": stored, "expected_revision": expected_revision, "retryable": False})


@router.put("/{invoice_id}", response_model=InvoiceResponse)
def update_invoice(
    invoice_id: int,
    body: InvoiceUpdate,
    expected_revision: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    _check_edit_revision(db, current_user, invoice_id, expected_revision, "update_invoice")
    svc = InvoiceService(db)
    return svc.update_invoice(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **body.model_dump(exclude_unset=True),
    )


@router.post("/{invoice_id}/duplicate", status_code=status.HTTP_201_CREATED, response_model=InvoiceResponse)
def duplicate_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    """Copy an invoice and its lines into a new draft dated today (BUG-12)."""
    from app.modules.commercial.entitlement_enforcement import count_invoices_this_month

    svc = InvoiceService(db)
    # Ownership first: another tenant's (or a missing) invoice is a 404 before
    # any limit check runs.
    svc.repo.get_by_id(invoice_id, current_user.organization_id)
    EntitlementEnforcementService(db).assert_within_limit(
        organization_id=current_user.organization_id,
        key="billing.invoice.monthly_limit",
        current_count=count_invoices_this_month(db, current_user.organization_id),
        actor_id=current_user.id,
        entity="invoice",
    )
    return svc.duplicate_invoice(invoice_id, current_user.organization_id, current_user.id)


@router.post("/{invoice_id}/complete-save", response_model=InvoiceResponse)
def complete_save(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    """Finish "Save" per Invoicing -> Draft Behaviour (draft, or issue on save)."""
    return InvoiceService(db).complete_save(invoice_id, current_user.organization_id, current_user.id)


class FinalizeRequest(BaseModel):
    """Optional body (R2-4, P3). expected_revision opts in to the operation contract: 409 when the invoice changed
    since it was loaded, and 202 + an operation id when issuing continues asynchronously. quote_id is the tax quote the
    caller saw: 409 QUOTE_CONFLICT when the invoice now carries another one."""
    expected_revision: Optional[int] = Field(None, ge=1)
    quote_id: Optional[int] = Field(None, ge=1)


@router.post(
    "/{invoice_id}/finalize", response_model=InvoiceResponse,
    responses={202: {"description": "Issuing continues asynchronously (provider or tax authority). Body: operation, "
                                    "invoice_id, invoice_status. Follow GET /api/v1/tax/operations/{operation_id}."},
               409: {"description": "expected_revision or quote_id no longer matches (REVISION_CONFLICT, "
                                    "QUOTE_CONFLICT), or the Idempotency-Key was used with a different request "
                                    "(IDEMPOTENCY_KEY_REUSED)."}},
)
def finalize_invoice(
    invoice_id: int,
    data: Optional[FinalizeRequest] = Body(None),
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    return commit_invoice(db, invoice_id, current_user, data.expected_revision if data is not None else None, via="billing",
                          quote_id=data.quote_id if data is not None else None, idempotency_key=idempotency_key_header)


FINALIZE_KEY_ENTITY = "InvoiceFinalizeKey"


def _finalize_request_hash(invoice_id: int, expected_revision, quote_id) -> str:
    import hashlib
    import json

    return hashlib.sha256(json.dumps([invoice_id, expected_revision, quote_id]).encode()).hexdigest()


def _finalize_key_record(db, organization_id: int, invoice_id: int, key: str):
    """The recorded key (an object with .request_hash) or None. The store is the invoice_finalize_keys table (one row
    per key, guaranteed by a UNIQUE constraint). Keys recorded by the earlier code in billing_audit_logs are still
    honoured (read only), so a deploy in between never forgets a key."""
    from types import SimpleNamespace

    from app.modules.billing.models import BillingAuditLog, InvoiceFinalizeKey

    row = db.query(InvoiceFinalizeKey).filter(
        InvoiceFinalizeKey.organization_id == organization_id, InvoiceFinalizeKey.invoice_id == invoice_id,
        InvoiceFinalizeKey.idempotency_key == key).first()
    if row is not None:
        return SimpleNamespace(request_hash=row.request_hash)
    rows = db.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == organization_id, BillingAuditLog.entity_type == FINALIZE_KEY_ENTITY,
        BillingAuditLog.entity_id == invoice_id).all()
    legacy = next((r for r in rows if (r.new_values or {}).get("key") == key), None)
    return SimpleNamespace(request_hash=(legacy.new_values or {}).get("request_hash")) if legacy is not None else None


def _claim_for_finalize(db, organization_id: int, invoice_id: int) -> bool:
    """One atomic claim of a DRAFT invoice. The UPDATE takes the row (or database) write lock, so a second finalize
    waits for the first to commit and then finds the invoice no longer DRAFT (0 rows): at most one finalize runs the
    issuing steps. Changes no column value, so the content revision does not move."""
    from app.modules.billing.models import Invoice, InvoiceStatus

    n = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id,
                                 Invoice.status == InvoiceStatus.DRAFT).update(
        {Invoice.status: Invoice.status}, synchronize_session=False)
    return bool(n)


def _finalize_answer(svc, invoice_id: int, current_user, expected_revision, opted_in: bool):
    """200 with the invoice (and the tax operation id when there is one), or 202 while issuing continues."""
    from app.modules.tax.operation_service import OperationService, view_operation

    org = current_user.organization_id
    if opted_in:
        invoice, operation = svc.finalize_with_operation(invoice_id, org, current_user.id,
                                                         expected_revision=expected_revision)
        if operation is not None:
            return JSONResponse(
                status_code=202, headers={"Location": f"/api/v1/tax/operations/{operation.operation_id}"},
                content=jsonable_encoder({"operation": view_operation(operation), "invoice_id": invoice.id,
                                          "invoice_status": invoice.status.value}))
    else:
        invoice = svc.finalize_invoice(invoice_id=invoice_id, organization_id=org, updated_by=current_user.id)
    return _with_operation_id(svc, invoice, org)


def _with_operation_id(svc, invoice, organization_id: int):
    from app.modules.tax.operation_service import OperationService

    row = OperationService(svc.db).latest_for(organization_id, "invoice", invoice.id)
    invoice.operation_id = row.operation_id if row is not None else None      # not a column: read by InvoiceResponse
    return invoice


def _is_lock_loss(exc) -> bool:
    text = str(exc).lower()
    return "deadlock" in text or "could not serialize" in text


def _wait_until_not_draft(db, organization_id: int, invoice_id: int, seconds: float = 15.0) -> None:
    import time

    from app.modules.billing.models import Invoice, InvoiceStatus

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        db.rollback()                                       # a fresh snapshot each look
        if db.query(Invoice.status).filter(Invoice.id == invoice_id,
                                           Invoice.organization_id == organization_id).scalar() != InvoiceStatus.DRAFT:
            return
        time.sleep(0.2)


def commit_invoice(db, invoice_id: int, current_user, expected_revision: Optional[int], via: str = "billing",
                   quote_id: Optional[int] = None, idempotency_key: Optional[str] = None):
    """The one finalize path, shared by POST /billing/invoices/{id}/finalize and POST /tax/invoices/{id}/commit.
    expected_revision is optional (ARCH-09-API, decided 9 Dec): without it the call still works but is counted and
    logged so it can be made mandatory later.
    P3: quote_id (the tax quote the caller saw) is checked against the invoice. Idempotency-Key: the same key with the
    same request answers the first result again, another request with the same key is a 409; scope is the invoice.
    Two concurrent finalizes issue one document: the second waits at the claim and then replays or is refused."""
    from sqlalchemy.exc import OperationalError

    from app.core.exceptions import ConflictException
    from app.core.revision_metrics import record_finalize
    from app.modules.billing.models import BillingAuditAction, Invoice, InvoiceStatus

    record_finalize(expected_revision, organization_id=current_user.organization_id, invoice_id=invoice_id, via=via)
    org = current_user.organization_id
    svc = InvoiceService(db)
    key = (idempotency_key or "").strip() or None
    if key and len(key) > 255:
        raise BadRequestException("Idempotency-Key must be 255 characters or fewer")
    opted_in = expected_revision is not None or quote_id is not None or key is not None

    if quote_id is not None:
        inv = svc.repo.get_by_id(invoice_id, org)                     # 404 for another tenant
        current_quote_id = inv.tax_quote_id
        if inv.status == InvoiceStatus.DRAFT and svc._is_governed(inv):
            latest = svc._governed_gate()._latest_quote(inv)           # the quote finalize would use
            current_quote_id = latest.id if latest is not None else None
        if current_quote_id != quote_id:
            raise ConflictException(
                "The invoice carries a different tax quote than the one you saw. Reload it and check the tax figures.",
                error_code="QUOTE_CONFLICT", extra={"current_quote_id": current_quote_id, "quote_id": quote_id,
                                                    "retryable": False})
    if key is None:
        try:
            if expected_revision is not None or quote_id is not None:
                return _finalize_answer(svc, invoice_id, current_user, expected_revision, True)
            return _finalize_answer(svc, invoice_id, current_user, None, False)
        except OperationalError as exc:
            if not _is_lock_loss(exc):
                raise
            db.rollback()                                   # deadlock victim of a concurrent finalize: same answer as the loser
            _wait_until_not_draft(db, org, invoice_id)
            raise ConflictException("This invoice was finalized by another request.", error_code="ALREADY_FINALIZED",
                                    extra={"retryable": False})

    request_hash = _finalize_request_hash(invoice_id, expected_revision, quote_id)

    def _seen():
        record = _finalize_key_record(db, org, invoice_id, key)
        if record is not None and record.request_hash != request_hash:
            raise ConflictException("This Idempotency-Key was already used with a different finalize request.",
                                    error_code="IDEMPOTENCY_KEY_REUSED", extra={"retryable": False})
        return record

    claimed = _claim_for_finalize(db, org, invoice_id)
    record = _seen()
    if record is not None and not claimed:
        # The first request finished (or is finishing) this invoice: answer what it answers, issue nothing again.
        inv = svc.repo.get_by_id(invoice_id, org)
        if inv.status == InvoiceStatus.DRAFT:
            raise ConflictException("The first request with this Idempotency-Key is still running.",
                                    error_code="FINALIZE_IN_PROGRESS", extra={"retryable": True})
        return _with_operation_id(svc, inv, org)
    inserted = False
    if claimed and record is None:                 # the first request with this key records it; the UNIQUE constraint decides
        from sqlalchemy.exc import IntegrityError

        from app.modules.billing.models import InvoiceFinalizeKey

        try:
            db.add(InvoiceFinalizeKey(organization_id=org, invoice_id=invoice_id, idempotency_key=key,
                                      request_hash=request_hash, created_by=current_user.id))
            db.flush()
            inserted = True
        except IntegrityError:                     # another request recorded this key first: we are the replay
            db.rollback()
            _seen()                                # a different request body under the same key -> 409 IDEMPOTENCY_KEY_REUSED
            _wait_until_not_draft(db, org, invoice_id)
            if db.query(Invoice.status).filter(Invoice.id == invoice_id).scalar() == InvoiceStatus.DRAFT:
                raise ConflictException("The first request with this Idempotency-Key is still running.",
                                        error_code="FINALIZE_IN_PROGRESS", extra={"retryable": True})
            return _with_operation_id(svc, svc.repo.get_by_id(invoice_id, org), org)
    try:
        return _finalize_answer(svc, invoice_id, current_user, expected_revision, True)
    except (ConflictException, OperationalError) as exc:
        db.rollback()
        # INVOICE_STATE_CHANGED is the same loss seen from the guarded UPDATE (the winner moved the invoice out of DRAFT between our
        # read and our write); with a key in play it is answered like ALREADY_FINALIZED: wait, then replay the key's first result.
        lost = (exc.error_code in ("ALREADY_FINALIZED", "INVOICE_STATE_CHANGED")) if isinstance(exc, ConflictException) else _is_lock_loss(exc)
        if not lost:
            raise
        # Lost the race: PostgreSQL may also pick this request as the deadlock victim while both recalculate the same
        # lines. Wait for the winner to finish, drop our own key record, then answer what the key's first request answers.
        _wait_until_not_draft(db, org, invoice_id)
        if db.query(Invoice.status).filter(Invoice.id == invoice_id).scalar() == InvoiceStatus.DRAFT:
            raise ConflictException("Another finalize of this invoice is still running. Try again shortly.",
                                    error_code="FINALIZE_IN_PROGRESS", extra={"retryable": True})
        from app.modules.billing.models import InvoiceFinalizeKey

        if inserted:
            # Our own record may have been committed on the way (the issuing steps commit before the status changes).
            # Drop it only when ANOTHER key issued the invoice. If it is the only record, another request with this same
            # key may be relying on it (it saw our record, skipped its own insert, and won): keep it, so it answers.
            other_keys = db.query(InvoiceFinalizeKey.id).filter(
                InvoiceFinalizeKey.organization_id == org, InvoiceFinalizeKey.invoice_id == invoice_id,
                InvoiceFinalizeKey.idempotency_key != key).count()
            if other_keys:
                db.query(InvoiceFinalizeKey).filter(
                    InvoiceFinalizeKey.organization_id == org, InvoiceFinalizeKey.invoice_id == invoice_id,
                    InvoiceFinalizeKey.idempotency_key == key).delete(synchronize_session=False)
                db.commit()
        if _seen() is not None:                            # another request with this key issued it: same answer
            return _with_operation_id(svc, svc.repo.get_by_id(invoice_id, org), org)
        if isinstance(exc, ConflictException):
            raise
        raise ConflictException("This invoice was finalized by another request.", error_code="ALREADY_FINALIZED",
                                extra={"retryable": False})
    except Exception:
        db.rollback()          # a refused or failed attempt leaves no key record: the same key can be used again
        raise


@router.post("/{invoice_id}/send", response_model=InvoiceResponse)
def mark_sent(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    svc = InvoiceService(db)
    return svc.mark_sent(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{invoice_id}/send-email")
def send_invoice_email(
    invoice_id: int,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    from app.modules.billing.services import request_keys

    svc = InvoiceService(db)
    org, user_id = current_user.organization_id, current_user.id
    return request_keys.run(
        db, org, user_id, request_keys.SEND_INVOICE, idempotency_key, {"invoice_id": invoice_id},
        lambda: svc.send_invoice_via_email(invoice_id=invoice_id, organization_id=org, sent_by=user_id))


@router.post("/{invoice_id}/cancel", response_model=InvoiceResponse)
def cancel_invoice(
    invoice_id: int,
    reason: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = InvoiceService(db)
    return svc.cancel_invoice(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        reason=reason,
        updated_by=current_user.id,
    )


@router.post("/{invoice_id}/void", response_model=InvoiceResponse)
def void_invoice(
    invoice_id: int,
    reason: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = InvoiceService(db)
    return svc.void_invoice(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        reason=reason,
        updated_by=current_user.id,
    )


@router.post("/{invoice_id}/recalculate", response_model=InvoiceResponse, dependencies=[Depends(get_current_billing_admin)])
def recalculate_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.recalculate_invoice(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
    )


@router.get("/{invoice_id}/items", response_model=list[InvoiceItemResponse])
def list_items(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_items(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
    )


@router.post("/{invoice_id}/items", status_code=status.HTTP_201_CREATED, response_model=InvoiceItemResponse)
def add_item(
    invoice_id: int,
    body: InvoiceItemCreate,
    expected_revision: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    _check_edit_revision(db, current_user, invoice_id, expected_revision, "add_item")
    svc = InvoiceService(db)
    svc.refuse_typed_vat_without_number(invoice_id, current_user.organization_id, [body.tax_percentage])
    return svc.add_item(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        **body.model_dump(),
    )


@router.put("/{invoice_id}/items", response_model=list[InvoiceItemResponse])
def bulk_set_items(
    invoice_id: int,
    body: InvoiceItemBulkCreate,
    expected_revision: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    _check_edit_revision(db, current_user, invoice_id, expected_revision, "bulk_set_items")
    svc = InvoiceService(db)
    svc.refuse_typed_vat_without_number(invoice_id, current_user.organization_id, [i.tax_percentage for i in body.items])
    return svc.bulk_set_items(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        items=[item.model_dump() for item in body.items],
    )


@router.get("/{invoice_id}/status-history", response_model=list[InvoiceStatusHistoryResponse])
def list_status_history(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_status_history(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
    )


@router.get("/{invoice_id}/communications", response_model=list[InvoiceCommunicationResponse])
def list_communications(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.list_communications(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
    )


@router.post("/{invoice_id}/communications", response_model=InvoiceCommunicationResponse, dependencies=[Depends(get_current_billing_admin)])
def add_communication_note(
    invoice_id: int,
    body: InvoiceCommunicationCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    return svc.add_communication_note(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        note=body.body_preview or "",
        **body.model_dump(exclude={"body_preview"}),
    )


@router.get("/{invoice_id}/timeline", response_model=InvoiceTimelineResponse)
def get_invoice_timeline(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = InvoiceService(db)
    entries = svc.get_timeline(
        invoice_id=invoice_id,
        organization_id=current_user.organization_id,
    )
    return InvoiceTimelineResponse(invoice_id=invoice_id, entries=[TimelineEntry(**e) for e in entries])


# ── Public Invoice View / Payment (no auth — token in the emailed link) ────
# Mounted OUTSIDE billing_router (see main.py) because billing_router has a
# router-level subscription gate that would 401 the public link.

public_invoice_router = APIRouter(prefix="/invoices/public", tags=["🧾 Invoices (Public)"])


class PublicCheckoutCreate(BaseModel):
    """Empty request body. Checkout return URLs are generated server-side."""
    pass


@public_invoice_router.get(
    "/{token}",
    summary="Publicly view an invoice and its payment options via signed link token",
)
@limit_route("30/minute")
def get_public_invoice(
    token: str,
    request: Request = None,
    db: Session = Depends(get_db),
):
    svc = InvoiceService(db)
    return svc.get_public_invoice(token)


@public_invoice_router.post(
    "/{token}/checkout",
    summary="Create a checkout session for a public invoice via signed link token",
)
@limit_route("30/minute")
def create_public_checkout(
    token: str,
    _body: PublicCheckoutCreate,
    request: Request = None,
    db: Session = Depends(get_db),
):
    svc = InvoiceService(db)
    return svc.create_public_checkout_session(token=token)
