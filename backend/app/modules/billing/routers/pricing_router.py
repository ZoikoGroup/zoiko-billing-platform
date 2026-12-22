"""
modules/billing/routers/pricing_router.py
-----------------------------------------
"""

import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.exceptions import ZoikoException
from app.database import get_db
from app.core.dependencies import get_current_user, get_current_billing_admin
from app.modules.billing.services import PricingService
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService
from app.modules.billing.schemas import (
    PricingPlanCreate,
    PricingPlanUpdate,
    PricingPlanResponse,
    PricingPlanListResponse,
    PriceResolveRequest,
    PriceResolveResponse,
    PlanTierCreate,
    PlanTierResponse,
    SuccessResponse,
)
from app.modules.billing.services.price_resolver import PriceResolver
from app.modules.billing.models import Product, PricingPlan

logger = logging.getLogger("zoiko_billing")

router = APIRouter(prefix="/pricing-plans", tags=["🧾 Pricing"])


def _plan_with_currency(plan, db: Session) -> dict:
    """Inject product currency into a pricing plan response."""
    product = (
        db.query(Product)
        .filter(
            Product.id == plan.product_id,
            Product.organization_id == plan.organization_id,
        )
        .first()
    )
    return {
        "id": plan.id,
        "organization_id": plan.organization_id,
        "product_id": plan.product_id,
        "name": plan.name,
        "billing_period": plan.billing_period,
        # NULL is possible in rows written outside the ORM; use the column defaults.
        "billing_cycle_count": plan.billing_cycle_count or 0,
        "pricing_model": plan.pricing_model,
        "unit_price": plan.unit_price,
        "flat_fee": plan.flat_fee if plan.flat_fee is not None else Decimal("0"),
        "setup_fee": plan.setup_fee if plan.setup_fee is not None else Decimal("0"),
        "min_quantity": plan.min_quantity if plan.min_quantity is not None else 1,
        "max_quantity": plan.max_quantity,
        "trial_days": plan.trial_days or 0,
        "is_active": plan.is_active,
        "effective_from": plan.effective_from,
        "effective_to": plan.effective_to,
        "deleted_at": getattr(plan, "deleted_at", None),
        "created_by": plan.created_by,
        "updated_by": plan.updated_by,
        "created_at": plan.created_at,
        "updated_at": plan.updated_at,
        "currency": plan.currency or (product.currency if product else None),
    }


def _plan_payload(data) -> dict:
    """The request as a dict; a trial length the client did not send is left None so the organization's
    default trial days (Pricing Settings) apply."""
    payload = data.model_dump()
    if "trial_days" not in data.model_fields_set:
        payload["trial_days"] = None
    return payload


@router.post(
    "",
    response_model=PricingPlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a pricing plan",
    dependencies=[Depends(get_current_billing_admin)],
)
def create_plan(
    data: PricingPlanCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    EntitlementEnforcementService(db).assert_pricing_model_allowed(
        organization_id=current_user.organization_id, pricing_model=data.pricing_model,
    )
    svc = PricingService(db)
    plan = svc.create_plan(
        organization_id=current_user.organization_id,
        created_by=current_user.id,
        **_plan_payload(data),
    )
    return _plan_with_currency(plan, db)



@router.get(
    "",
    response_model=PricingPlanListResponse,
    summary="List pricing plans",
)
def list_plans(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=500),
    product_id: Optional[int] = Query(None),
    billing_period: Optional[str] = Query(None),
    search_term: Optional[str] = Query(None),
    pricing_model: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    sort_by: Optional[str] = Query("name"),
    sort_order: str = Query("asc"),
):
    svc = PricingService(db)
    return svc.list_plans(
        organization_id=current_user.organization_id,
        page=page,
        per_page=per_page,
        product_id=product_id,
        billing_period=billing_period,
        search_term=search_term,
        pricing_model=pricing_model,
        status=status,
        sort_by=sort_by or "name",
        sort_order=sort_order,
    )


@router.get(
    "/by-product/{product_id}",
    response_model=list[PricingPlanResponse],
    summary="List pricing plans by product",
)
def list_plans_by_product(
    product_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    plans = svc.list_plans_by_product(
        organization_id=current_user.organization_id,
        product_id=product_id,
    )
    return [_plan_with_currency(plan, db) for plan in plans]


@router.post(
    "/resolve",
    response_model=PriceResolveResponse,
    summary="Resolve price for a product with optional pricing plan",
)
def resolve_price(
    data: PriceResolveRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # The same pricing engine the saved invoice / quote / subscription line
    # uses, so the form's live preview shows the price the line will get.
    from app.modules.billing.services.pricing_engine import PricingEngine

    try:
        result = PricingEngine(db).price_line(
            current_user.organization_id, data.product_id, data.quantity or 1, data.currency,
            data.customer_id, pricing_plan_id=data.pricing_plan_id, discount_codes=data.discount_codes,
        )
    except ZoikoException:
        raise  # product / plan not found etc. already explain themselves
    except Exception as exc:
        # The form can carry on with a typed price, so say that instead of a bare 500.
        db.rollback()
        logger.error("Price lookup failed for product %s, org %s", data.product_id,
                     current_user.organization_id, exc_info=True)
        raise ZoikoException(
            422, "PRICE_UNAVAILABLE",
            "We couldn't work out this product's price. Please enter the unit price yourself.",
            extra={"product_id": data.product_id},
        ) from exc
    product = (
        db.query(Product)
        .filter(
            Product.id == data.product_id,
            Product.organization_id == current_user.organization_id,
        )
        .first()
    )
    plan = None
    if data.pricing_plan_id is not None:
        plan = (
            db.query(PricingPlan)
            .filter(
                PricingPlan.id == data.pricing_plan_id,
                PricingPlan.organization_id == current_user.organization_id,
            )
            .first()
        )
    return PriceResolveResponse(
        product_id=data.product_id,
        product_name=product.name if product else "",
        base_price=result.base_price,
        resolved_price=result.unit_price,
        pricing_plan_id=result.pricing_plan_id,
        pricing_plan_name=plan.name if plan else None,
        price_source=result.price_source,
        currency=result.currency,
        pricing_model=result.pricing_model,
        tier_info=result.tier_info,
        resolved_price_type=result.resolved_price_type,
        list_price=result.list_price,
        pricing_details=result.details,
    )


@router.get(
    "/applied-summary",
    response_model=dict,
    summary="What the pricing engine actually applied on issued invoices",
)
def applied_summary(
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Revenue by price source, discounts given and pricing-rule usage on
    billed invoices (not configuration counts)."""
    from app.modules.billing.services.pricing_engine import PricingEngine

    return PricingEngine(db).applied_summary(current_user.organization_id, date_from, date_to)


@router.get(
    "/applicable",
    response_model=list,
    summary="Every active pricing plan of a product priced for a quantity, cheapest first",
)
def applicable_plans(
    product_id: int = Query(...),
    quantity: Decimal = Query(Decimal("1"), gt=0, decimal_places=4),
    currency: Optional[str] = Query(None, max_length=3),
    customer_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Flat, tiered, volume and graduated plans alike; the invoice wizard
    preselects the first (cheapest line total) and lets the user pick."""
    from app.modules.billing.services.pricing_engine import PricingEngine

    return PricingEngine(db).applicable_plans(
        current_user.organization_id, product_id, quantity, currency, customer_id,
    )


@router.get(
    "/{plan_id}",
    response_model=PricingPlanResponse,
    summary="Get a pricing plan",
)
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    plan = svc.get_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
    )
    return _plan_with_currency(plan, db)


@router.put(
    "/{plan_id}",
    response_model=PricingPlanResponse,
    summary="Update a pricing plan",
    dependencies=[Depends(get_current_billing_admin)],
)
def update_plan(
    plan_id: int,
    data: PricingPlanUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if data.pricing_model is not None:
        # Only a change of model is gated: plans already on a model keep
        # working after a downgrade.
        current = (
            db.query(PricingPlan.pricing_model)
            .filter(PricingPlan.id == plan_id, PricingPlan.organization_id == current_user.organization_id)
            .scalar()
        )
        if current is None or str(getattr(current, "value", current)) != str(getattr(data.pricing_model, "value", data.pricing_model)):
            EntitlementEnforcementService(db).assert_pricing_model_allowed(
                organization_id=current_user.organization_id, pricing_model=data.pricing_model,
            )
    svc = PricingService(db)
    plan = svc.update_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
        **data.model_dump(exclude_unset=True),
    )
    return _plan_with_currency(plan, db)


@router.delete(
    "/{plan_id}",
    response_model=SuccessResponse,
    summary="Deactivate a pricing plan",
    dependencies=[Depends(get_current_billing_admin)],
)
def deactivate_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    svc.deactivate_plan(
        plan_id=plan_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )
    return SuccessResponse(message="Pricing plan deactivated successfully")


@router.post(
    "/{plan_id}/tiers",
    response_model=PlanTierResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a tier to a pricing plan",
    dependencies=[Depends(get_current_billing_admin)],
)
def add_tier(
    plan_id: int,
    data: PlanTierCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    payload = data.model_dump(exclude_unset=True)
    payload.pop("pricing_plan_id", None)
    return svc.add_tier(
        organization_id=current_user.organization_id,
        pricing_plan_id=plan_id,
        created_by=current_user.id,
        **payload,
    )


@router.get(
    "/{plan_id}/tiers",
    response_model=list[PlanTierResponse],
    summary="List tiers for a pricing plan",
)
def list_tiers(
    plan_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    return svc.list_tiers(
        pricing_plan_id=plan_id,
        organization_id=current_user.organization_id,
    )


@router.delete(
    "/{plan_id}/tiers/{tier_id}",
    response_model=SuccessResponse,
    summary="Remove a tier from a pricing plan",
    dependencies=[Depends(get_current_billing_admin)],
)
def remove_tier(
    plan_id: int,
    tier_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    svc = PricingService(db)
    svc.remove_tier(
        pricing_plan_id=plan_id,
        tier_id=tier_id,
        organization_id=current_user.organization_id,
        updated_by=current_user.id,
    )
    return SuccessResponse(message="Tier removed successfully")
