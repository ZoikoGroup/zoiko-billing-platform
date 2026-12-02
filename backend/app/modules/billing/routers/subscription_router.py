"""
modules/billing/routers/subscription_router.py
------------------------------------------------
"""

from typing import Optional
from datetime import date

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.core.aggregate_cache import cached_aggregate
from app.database import get_db
from app.core.exceptions import BadRequestException
from app.core.dependencies import (
    get_current_user,
    get_current_billing_admin,
    get_organization_id,
    require_new_revenue_generation_allowed,
)
from app.modules.billing.services import SubscriptionService
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.billing.models import BillingSubscriptionStatus
from app.modules.billing.models import SubscriptionPlan
from app.modules.commercial.entitlement_enforcement import assert_trial_resource_limit
from app.modules.billing.schemas import (
    SubscriptionPlanCreate,
    SubscriptionPlanUpdate,
    SubscriptionPlanResponse,
    SubscriptionCreate,
    SubscriptionUpdate,
    SubscriptionResponse,
    SubscriptionListResponse,
    SubscriptionEventResponse,
    SuccessResponse,
)

router = APIRouter(prefix="/subscriptions", tags=["🧾 Subscriptions"])


# ── Plans ─────────────────────────────────────────────────────────────────────

@router.post("/plans", status_code=status.HTTP_201_CREATED, response_model=SubscriptionPlanResponse)
def create_plan(
    body: SubscriptionPlanCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    assert_trial_resource_limit(
        db, organization_id=current_user.organization_id, entity="subscription plan", model=SubscriptionPlan,
    )
    EntitlementEnforcementService(db).assert_pricing_model_allowed(
        organization_id=current_user.organization_id, pricing_model=body.pricing_model,
    )
    svc = SubscriptionService(db)
    return svc.create_plan(
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        **{**body.model_dump(), **({} if "trial_days" in body.model_fields_set else {"trial_days": None})},
    )


@router.get("/plans")
def list_plans(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=500),
    search_term: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    active_only: Optional[bool] = Query(True, description="Filter to active plans only. The Plan Management view passes False to include inactive plans."),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.list_plans(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        search_term=search_term,
        category=category,
        active_only=active_only,
    )


@router.get("/plans/public", response_model=list[SubscriptionPlanResponse])
def list_public_plans(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.list_public_plans(organization_id=current_user.organization_id)


@router.get("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.get_plan(plan_id=plan_id, organization_id=current_user.organization_id)


@router.put("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
def update_plan(
    plan_id: int,
    body: SubscriptionPlanUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    if body.pricing_model is not None:
        # Only a change of model is gated: plans already on a model keep
        # working after a downgrade.
        from app.modules.billing.models import SubscriptionPlan

        current = (
            db.query(SubscriptionPlan.pricing_model)
            .filter(SubscriptionPlan.id == plan_id, SubscriptionPlan.organization_id == current_user.organization_id)
            .scalar()
        )
        if current is None or str(getattr(current, "value", current)) != str(getattr(body.pricing_model, "value", body.pricing_model)):
            EntitlementEnforcementService(db).assert_pricing_model_allowed(
                organization_id=current_user.organization_id, pricing_model=body.pricing_model,
            )
    svc = SubscriptionService(db)
    return svc.update_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **body.model_dump(exclude_unset=True),
    )


@router.post("/plans/{plan_id}/activate", response_model=SubscriptionPlanResponse)
def activate_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.activate_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/plans/{plan_id}/deactivate", response_model=SubscriptionPlanResponse)
def deactivate_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.deactivate_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


# ── Subscriptions ─────────────────────────────────────────────────────────────

@router.post("", status_code=status.HTTP_201_CREATED, response_model=SubscriptionResponse)
def create_subscription(
    body: SubscriptionCreate,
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

    # Starting a new recurring subscription needs recurring billing on the
    # plan. Existing subscriptions keep running and can still be managed.
    EntitlementEnforcementService(db).assert_boolean(
        organization_id=current_user.organization_id,
        key="billing.recurring.manage",
        actor_id=current_user.id,
    )

    svc = SubscriptionService(db)
    return svc.create_subscription(
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        customer_id=body.customer_id,
        plan_id=body.plan_id,
        subscription_number=body.subscription_number,
        idempotency_key=header_key or body_key,
        **body.model_dump(
            exclude={"customer_id", "plan_id", "subscription_number", "idempotency_key"}
        ),
    )


@router.get("", response_model=SubscriptionListResponse)
def list_subscriptions(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=500),
    search_term: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    plan_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    contract_id: Optional[int] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    expiring_within_days: Optional[int] = Query(
        None, ge=1, le=365,
        description="Only active subscriptions whose current term ends within this many days from today (inclusive)",
    ),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.list_subscriptions(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        search_term=search_term,
        customer_id=customer_id,
        plan_id=plan_id,
        status=status,
        contract_id=contract_id,
        date_from=date_from,
        date_to=date_to,
        expiring_within_days=expiring_within_days,
    )


@router.get("/active", response_model=list[SubscriptionResponse])
def list_active(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.list_active(organization_id=current_user.organization_id)


@router.get(
    "/summary",
    summary="Get subscription summary and aggregate KPIs over full dataset",
)
def get_subscription_summary(
    search_term: Optional[str] = Query(None),
    customer_id: Optional[int] = Query(None),
    plan_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    contract_id: Optional[int] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.get_subscription_summary(
        organization_id=current_user.organization_id,
        search_term=search_term,
        customer_id=customer_id,
        plan_id=plan_id,
        status=status,
        contract_id=contract_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.get(
    "/invoice-schedules/summary",
    summary="Get invoice schedule summary and aggregate KPIs over full dataset",
)
def get_invoice_schedule_summary(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return cached_aggregate(
        "subscription.get_invoice_schedule_summary", current_user.organization_id, {},
        lambda: svc.get_invoice_schedule_summary(
        organization_id=current_user.organization_id,
    ),
    )


@router.get("/reporting", response_model=dict)
def get_subscription_reporting(
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Return authoritatively computed MRR, ARR and per-currency breakdown
    for the organisation's active subscriptions.

    All amounts are expressed in the organisation's reporting/base currency.
    Subscriptions whose currency cannot be converted are excluded from
    aggregates but listed separately for transparency.
    """
    svc = SubscriptionService(db)
    org_id = current_user.organization_id
    params = {"date_from": str(date_from or ""), "date_to": str(date_to or "")}
    # MRR / ARR (active now) plus the full-dataset status counts, plan mix,
    # churn, renewals, MRR trend and LTV the dashboard and reports show.
    return cached_aggregate(
        "subscription.get_subscription_reporting", org_id, params,
        lambda: {
            **svc.get_subscription_analytics(org_id, date_from=date_from, date_to=date_to),
            **svc.get_subscription_reporting(organization_id=org_id),
        },
    )


@router.post("/process-billing", response_model=dict)
def process_billing(
    billing_date: str,
    organization_id: Optional[int] = Query(None, alias="organization_id"),
    current_user=Depends(get_current_billing_admin),
    db: Session = Depends(get_db),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    """Process all subscriptions due for billing on a given date."""
    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    if role_val == "super_admin":
        if organization_id is None:
            from app.core.exceptions import ForbiddenException
            raise ForbiddenException(
                "Super Admin must provide organization_id query parameter."
            )
        resolved_org = organization_id
    else:
        resolved_org = current_user.organization_id
    from app.modules.billing.services.subscription_service import SubscriptionService
    service = SubscriptionService(db)
    return service.process_due_subscriptions(resolved_org, billing_date, current_user.id)


@router.get("/{subscription_id}", response_model=SubscriptionResponse)
def get_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.get_subscription(sub_id=subscription_id, organization_id=current_user.organization_id)


@router.put("/{subscription_id}", response_model=SubscriptionResponse)
def update_subscription(
    subscription_id: int,
    body: SubscriptionUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.update_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **body.model_dump(exclude_unset=True),
    )


@router.post("/{subscription_id}/activate", response_model=SubscriptionResponse)
def activate_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.activate_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{subscription_id}/pause", response_model=SubscriptionResponse)
def pause_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.pause_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{subscription_id}/resume", response_model=SubscriptionResponse)
def resume_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.resume_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{subscription_id}/cancel", response_model=SubscriptionResponse)
def cancel_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.cancel_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.put("/{subscription_id}/change-plan", response_model=SubscriptionResponse)
def change_plan(
    subscription_id: int,
    new_plan_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
):
    svc = SubscriptionService(db)
    return svc.change_plan(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        new_plan_id=new_plan_id,
        updated_by=current_user.id,
    )


@router.get("/{subscription_id}/events", response_model=list[SubscriptionEventResponse])
def list_events(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = SubscriptionService(db)
    return svc.list_events(
        subscription_id=subscription_id,
        organization_id=current_user.organization_id,
    )


@router.post("/{subscription_id}/renew", response_model=SubscriptionResponse)
def renew_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _admin=Depends(get_current_billing_admin),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    svc = SubscriptionService(db)
    return svc.renew_subscription(
        sub_id=subscription_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )


@router.post("/{sub_id}/generate-invoice", response_model=dict)
def generate_subscription_invoice(
    sub_id: int,
    organization_id: Optional[int] = Query(None, alias="organization_id"),
    current_user=Depends(get_current_billing_admin),
    db: Session = Depends(get_db),
    _revenue_gate=Depends(require_new_revenue_generation_allowed("billing")),
):
    """Generate an invoice for a specific subscription (manual generation)."""
    role_val = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    if role_val == "super_admin":
        if organization_id is None:
            from app.core.exceptions import ForbiddenException
            raise ForbiddenException(
                "Super Admin must provide organization_id query parameter."
            )
        resolved_org = organization_id
    else:
        resolved_org = current_user.organization_id

    from app.modules.billing.services.subscription_service import SubscriptionService
    service = SubscriptionService(db)

    # Due-date guard for manual generation: only allow if subscription is currently due
    sub = service.repo.get_by_id(sub_id, resolved_org)
    if not sub:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("Subscription", sub_id)

    if sub.status != BillingSubscriptionStatus.ACTIVE:
        from app.core.exceptions import BadRequestException
        raise BadRequestException(f"Cannot generate invoice for {sub.status.value} subscription")

    today = date.today()
    if sub.next_billing_at and sub.next_billing_at > today:
        # Subscription is not yet due for billing
        return {
            "skipped": True,
            "reason": f"Subscription is not due for billing until {sub.next_billing_at}",
            "next_billing_at": sub.next_billing_at.isoformat()
        }

    return service.generate_invoice(sub_id, resolved_org, current_user.id)
