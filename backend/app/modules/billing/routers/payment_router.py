"""
modules/billing/routers/payment_router.py
------------------------------------------
"""

from typing import Optional
from datetime import date

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy.orm import Session

from app.core.aggregate_cache import cached_aggregate
from app.database import get_db
from app.core.dependencies import get_current_user, get_current_billing_admin
from app.core.rate_limiter import limit_route
from app.modules.billing.models import PaymentStatus
from app.modules.billing.services import PaymentService
from app.modules.billing.schemas import (
    PaymentMethodCreate,
    PaymentMethodUpdate,
    PaymentMethodResponse,
    PaymentCreate,
    PaymentUpdate,
    PaymentResponse,
    PaymentListResponse,
    PaymentAllocationCreate,
    PaymentAllocationResponse,
    PaymentAttemptResponse,
    UnallocatedPaymentListResponse,
    DeallocationResponse,
    SuccessResponse,
)

router = APIRouter(prefix="/payments", tags=["🧾 Payments"])


# ── Payment Methods ───────────────────────────────────────────────────────────

@router.post("/methods", status_code=status.HTTP_201_CREATED, response_model=PaymentMethodResponse)
@limit_route("20/minute")
def add_payment_method(
    body: PaymentMethodCreate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.add_payment_method(
        organization_id=current_user.organization_id,
        customer_id=body.customer_id,
        created_by=current_user.id,
        **body.model_dump(exclude={"customer_id"}),
    )


@router.get("/methods/customer/{customer_id}", response_model=list[PaymentMethodResponse])
def list_payment_methods(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.list_payment_methods(
        organization_id=current_user.organization_id,
        customer_id=customer_id,
    )


@router.put("/methods/{method_id}", response_model=PaymentMethodResponse)
@limit_route("30/minute")
def update_payment_method(
    method_id: int,
    body: PaymentMethodUpdate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.update_payment_method(
        method_id=method_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **body.model_dump(exclude_unset=True),
    )


@router.delete("/methods/{method_id}", response_model=SuccessResponse)
@limit_route("20/minute")
def remove_payment_method(
    method_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    svc.remove_payment_method(
        method_id=method_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )
    return SuccessResponse(message="Payment method removed successfully")


@router.put("/methods/{method_id}/default", response_model=PaymentMethodResponse)
@limit_route("20/minute")
def set_default_payment_method(
    method_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.set_default_payment_method(
        organization_id=current_user.organization_id,
        method_id=method_id,
        updated_by=current_user.id,
    )


# ── Payments ──────────────────────────────────────────────────────────────────

@router.post("", status_code=status.HTTP_201_CREATED, response_model=PaymentResponse)
@limit_route("30/minute")
def record_payment(
    body: PaymentCreate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    from app.modules.billing.services import request_keys

    svc = PaymentService(db)
    org, user_id = current_user.organization_id, current_user.id
    return request_keys.run(
        db, org, user_id, request_keys.RECORD_PAYMENT, idempotency_key, body.model_dump(),
        lambda: svc.record_payment(
            organization_id=org,
            customer_id=body.customer_id,
            payment_number=body.payment_number,
            amount=body.amount,
            payment_date=body.payment_date,
            created_by=user_id,
            **body.model_dump(exclude={"customer_id", "payment_number", "amount", "payment_date"}),
        ), reload=lambda payment_id: svc.get_payment(payment_id, org))


@router.get("", response_model=PaymentListResponse)
def list_payments(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1),
    search_term: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    subscription_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    payment_type: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.list_payments(
        subscription_id=subscription_id,
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        search_term=search_term,
        customer_id=customer_id,
        status=status,
        payment_type=payment_type,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/total-collected", response_model=dict)
def get_total_collected(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # Canonical collected revenue (services/metrics.py): active cleared
    # payments converted to the base currency -- the same number as the
    # dashboard's Collections and the Payment Trend.
    from app.modules.billing.services.metrics import BillingMetrics
    return {"total_collected": BillingMetrics(db, current_user.organization_id).collected_revenue()}


@router.get("/dashboard-stats", response_model=dict)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return cached_aggregate(
        "payment.get_dashboard_stats", current_user.organization_id, {},
        lambda: svc.get_dashboard_stats(current_user.organization_id),
    )


@router.get("/unallocated", response_model=UnallocatedPaymentListResponse)
def list_unallocated_payments(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.list_unallocated_payments(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
    )


@router.get("/{payment_id}", response_model=PaymentResponse)
def get_payment(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.get_payment(payment_id=payment_id, organization_id=current_user.organization_id)


@router.put("/{payment_id}/status", response_model=PaymentResponse)
@limit_route("30/minute")
def update_payment_status(
    payment_id: int,
    status: PaymentStatus = Query(...),
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.update_payment_status(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
        status=status,
        updated_by=current_user.id,
    )


@router.post("/{payment_id}/allocate", status_code=status.HTTP_201_CREATED, response_model=PaymentAllocationResponse)
@limit_route("30/minute")
def allocate_payment(
    payment_id: int,
    body: PaymentAllocationCreate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.allocate_payment(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
        invoice_id=body.invoice_id,
        amount=body.amount,
        created_by=current_user.id,
    )


@router.get("/{payment_id}/allocations", response_model=list[PaymentAllocationResponse])
def list_allocations_by_payment(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.list_allocations_by_payment(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
    )


@router.get("/{payment_id}/attempts", response_model=list[PaymentAttemptResponse])
def list_attempts(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    return svc.list_attempts(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
    )


@router.post("/{payment_id}/reconcile", response_model=PaymentResponse)
@limit_route("10/minute")
def reconcile_payment(
    payment_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    return svc.reconcile_payment(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.get("/{payment_id}/unallocated-amount", response_model=dict)
def get_unallocated_amount(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PaymentService(db)
    amount = svc.get_unallocated_amount(
        payment_id=payment_id,
        organization_id=current_user.organization_id,
    )
    return {"payment_id": payment_id, "unallocated_amount": float(amount)}


@router.delete("/allocations/{allocation_id}", response_model=DeallocationResponse)
@limit_route("30/minute")
def deallocate_payment(
    allocation_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = PaymentService(db)
    result = svc.deallocate_payment(
        allocation_id=allocation_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )
    return DeallocationResponse(**result)
