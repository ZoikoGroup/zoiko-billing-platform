"""
Super Admin — Plan Management.

One screen for the platform operator to see EVERY organization next to its
current Zoiko plan, and to change any organization's plan:

  GET  /super-admin/plan-management/organizations
       one row per organization (also those with no commercial account or no
       open subscription), with its open subscription, plan, price, lifecycle
       dates and user count; plus the plan catalogue and per-plan counts.

  POST /super-admin/plan-management/organizations/{organization_id}/plan
       set the organization's plan. With an open subscription this is the
       audited CommercialSubscriptionService.change_plan (history preserved,
       trial / suspension state carried across, ACTIVE stays ACTIVE with every
       charging guard re-run). With none, a subscription is created on the plan
       (PENDING, or ACTIVE — billed or complimentary). A reason is mandatory
       and lands in both audit trails.

Thin composition over existing services; no new state.
"""

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_super_admin
from app.core.exceptions import BadRequestException, NotFoundException
from app.database import get_db

router = APIRouter(prefix="/super-admin/plan-management", tags=["Super Admin — Plan Management"])


class PlanAssignRequest(BaseModel):
    plan_id: int
    reason: str = Field(..., min_length=3, max_length=1000)
    # Only used when the organization has NO open subscription (with one, the
    # current lifecycle state is kept): start it PENDING (awaiting payment),
    # ACTIVE (billed: first platform invoice raised) or ACTIVE complimentary.
    activation: Literal["pending", "active", "complimentary"] = "pending"


def _plan_row(plan, price):
    amount, currency, interval = price if price else (None, None, None)
    return {
        "id": plan.id,
        "plan_code": plan.plan_code,
        "plan_name": plan.plan_name,
        "status": plan.status.value if hasattr(plan.status, "value") else str(plan.status),
        "is_quote_only": bool(getattr(plan, "is_quote_only", False)),
        "price_amount": str(amount) if amount is not None else None,
        "currency": currency,
        "billing_interval": getattr(interval, "value", interval),
        "max_users": plan.max_users,
    }


def _iso(dt: Optional[datetime]):
    return dt.isoformat() if dt else None


@router.get("/organizations")
def list_organizations_with_plans(
    search: str = "",
    plan_id: Optional[int] = None,
    status: Optional[str] = Query(None, description="subscription status, or 'none' for no plan"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.auth.models import User
    from app.modules.commercial.enums import CommercialPlanStatus
    from app.modules.commercial.models import CommercialAccount, CommercialPlan, CommercialSubscription
    from app.modules.commercial.service import CommercialSubscriptionService
    from app.modules.organizations.models import Organization

    svc = CommercialSubscriptionService(db)

    plans = (
        db.query(CommercialPlan)
        .filter(CommercialPlan.status != CommercialPlanStatus.ARCHIVED)
        .order_by(CommercialPlan.id.asc())
        .all()
    )
    plan_by_id = {p.id: p for p in plans}

    def plan_price(plan):
        try:
            from app.modules.commercial.org_self_service_router import _resolve_target_plan_price

            amount, currency, interval, _ = _resolve_target_plan_price(db, plan)
            return (amount, currency, interval) if amount is not None else None
        except Exception:  # noqa: BLE001 - a price lookup must never break the list
            return None

    plan_rows = [_plan_row(p, plan_price(p)) for p in plans]
    plan_rows.sort(key=lambda r: (r["price_amount"] is None, float(r["price_amount"] or 0)))

    orgs = db.query(Organization).order_by(Organization.organization_name.asc()).all()
    accounts = {a.organization_id: a for a in db.query(CommercialAccount).all()}

    # Newest open subscription per account (same rule as get_active_subscription).
    open_subs = {}
    for sub in (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.status.in_(list(svc._OPEN_STATUSES)))
        .order_by(CommercialSubscription.id.desc())
        .all()
    ):
        open_subs.setdefault(sub.commercial_account_id, sub)

    user_counts = dict(
        db.query(User.organization_id, func.count(User.id))
        .filter(User.organization_id.isnot(None))
        .group_by(User.organization_id)
        .all()
    )

    rows = []
    for org in orgs:
        account = accounts.get(org.id)
        sub = open_subs.get(account.id) if account else None
        plan = (plan_by_id.get(sub.commercial_plan_id) or sub.plan) if sub else None
        price = svc.resolve_price(sub) if sub else None
        rows.append({
            "organization_id": org.id,
            "organization_name": org.organization_name,
            "organization_code": org.organization_code,
            "organization_active": bool(org.is_active),
            "user_count": int(user_counts.get(org.id, 0)),
            "created_at": _iso(org.created_at),
            "has_commercial_account": account is not None,
            "subscription": None if sub is None else {
                "id": sub.id,
                "status": sub.status.value,
                "plan_id": sub.commercial_plan_id,
                "plan_code": plan.plan_code if plan else None,
                "plan_name": plan.plan_name if plan else None,
                "price_amount": str(price[0]) if price and price[0] is not None else None,
                "currency": price[1] if price else None,
                "billing_interval": getattr(price[2], "value", price[2]) if price else None,
                "is_complimentary": bool(sub.is_complimentary),
                "trial_ends_at": _iso(sub.trial_ends_at),
                "recovery_ends_at": _iso(sub.recovery_ends_at),
                "current_period_start": _iso(sub.current_period_start),
                "current_period_end": _iso(sub.current_period_end),
            },
        })

    # Summary over ALL organizations (before filters) so the tiles stay stable.
    by_plan = {p["id"]: 0 for p in plan_rows}
    by_status = {}
    no_plan = 0
    for r in rows:
        s = r["subscription"]
        if s is None:
            no_plan += 1
            continue
        by_plan[s["plan_id"]] = by_plan.get(s["plan_id"], 0) + 1
        by_status[s["status"]] = by_status.get(s["status"], 0) + 1

    if search:
        q = search.strip().lower()
        rows = [
            r for r in rows
            if q in (r["organization_name"] or "").lower()
            or q in (r["organization_code"] or "").lower()
            or q in ((r["subscription"] or {}).get("plan_name") or "").lower()
        ]
    if plan_id is not None:
        rows = [r for r in rows if r["subscription"] and r["subscription"]["plan_id"] == plan_id]
    if status:
        rows = [
            r for r in rows
            if (status == "none" and r["subscription"] is None)
            or (r["subscription"] and r["subscription"]["status"] == status)
        ]

    return {
        "organizations": rows,
        "total": len(rows),
        "total_organizations": len(orgs),
        "plans": plan_rows,
        "summary": {"by_plan": by_plan, "by_status": by_status, "no_plan": no_plan},
    }


@router.post("/organizations/{organization_id}/plan")
def assign_organization_plan(
    organization_id: int,
    data: PlanAssignRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.commercial.enums import CommercialSubscriptionStatus as S
    from app.modules.commercial.models import CommercialAccount, CommercialPlan
    from app.modules.commercial.service import CommercialAccountService, CommercialSubscriptionService
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    plan = db.query(CommercialPlan).filter(CommercialPlan.id == data.plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    reason = data.reason.strip()
    if len(reason) < 3:
        raise BadRequestException("Give a reason of at least 3 characters.")

    actor_id = getattr(current_user, "id", None)
    svc = CommercialSubscriptionService(db)
    account = db.query(CommercialAccount).filter(CommercialAccount.organization_id == organization_id).first()
    if account is None:
        account = CommercialAccountService(db).ensure_commercial_account(organization_id)
        db.flush()

    current = svc.get_active_subscription(account.id)
    try:
        if current is not None:
            result = svc.change_plan(current, plan, actor_id=actor_id, reason=reason)
            action = "changed"
        else:
            status = S.ACTIVE if data.activation in ("active", "complimentary") else S.PENDING
            if data.activation == "active":
                svc.assert_invoice_allowed(organization_id)                                   # item 378
            result = svc.create_subscription(account.id, plan, status=status, complimentary=data.activation == "complimentary")
            if result.status == S.ACTIVE:
                svc.activate_billing(
                    result, actor_id=actor_id,
                    complimentary_reason=reason if data.activation == "complimentary" else None,
                )
            BillingAuditService(db).log_no_commit(
                organization_id=organization_id,
                actor_id=actor_id,
                action=BillingAuditAction.CREATE,
                entity_type="CommercialSubscription",
                entity_id=result.id,
                new_values={"plan_id": plan.id, "status": result.status.value},
                changes={"change": "plan_assigned", "reason": reason, "activation": data.activation},
            )
            action = "assigned"
    except ValueError as exc:
        db.rollback()
        raise BadRequestException(str(exc))

    db.commit()
    db.refresh(result)
    CommercialSubscriptionService._invalidate_org_cache(db, result.commercial_account_id)
    return {
        "action": action,
        "organization_id": organization_id,
        "subscription_id": result.id,
        "status": result.status.value,
        "plan_id": plan.id,
        "plan_name": plan.plan_name,
        "previous_plan_id": current.commercial_plan_id if current is not None else None,
    }
