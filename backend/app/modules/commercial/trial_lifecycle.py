"""
commercial/trial_lifecycle.py
-----------------------------
Plane 1 — on-request enforcement of the free-trial lifecycle for ONE org.

The scheduled sweeps (tasks/trial_expiry.py, tasks/recovery_window_expiry.py)
only run when the APScheduler is enabled (ENABLE_RECURRING_BILLING_SCHEDULER,
default False) and only once an hour. Without them an org whose trial has
ended keeps working indefinitely. This module applies the SAME transitions,
audit rows and emails lazily, the moment the org's subscription is read
(the Zoiko Subscription payload and the /billing access gate), so expiry is
enforced regardless of the scheduler:

  PENDING/TRIALING with trial_ends_at passed  -> TRIAL_RECOVERY (read/export
                                                 only, 14-day recovery window)
  TRIAL_RECOVERY with recovery_ends_at passed -> SUSPENDED (blocked until paid)

An org is never suspended on first contact: whenever an org enters
TRIAL_RECOVERY its recovery window is guaranteed to end no earlier than
COMMERCIAL_RECOVERY_WINDOW_DAYS from that moment (see _recovery_deadline).
A trial that ended long before enforcement first saw it (e.g. an org that
predates enforcement going live) therefore gets the trial-expired email and
a full read/export window to pay, instead of being locked out mid-session.
The same ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT switch
and the same unimplemented-policy skips as the sweeps apply. Never raises:
a failure is logged and rolled back so the calling request still proceeds.
"""

from app.core.time_utils import utc_now_naive
import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko_billing.commercial.trial_lifecycle")


def _recovery_deadline(current, now: datetime) -> datetime:
    """The recovery_ends_at to store when a subscription enters TRIAL_RECOVERY.

    Keeps a deadline still in the future (normally trial_ends_at + window, set
    at grant time); a missing or already-passed one is reset to a full window
    from now, so the org always gets the warning period the trial-expired
    email promises before anything is suspended."""
    from app.config import settings

    if current is not None and current > now:
        return current
    return now + timedelta(days=getattr(settings, "COMMERCIAL_RECOVERY_WINDOW_DAYS", 14))


def _org_admin_recipient(db: Session, organization_id: int):
    from app.modules.auth.models import User, UserRole

    q = db.query(User).filter(User.organization_id == organization_id, User.is_active == True)  # noqa: E712
    return q.filter(User.role == UserRole.ORG_ADMIN).order_by(User.created_at.asc()).first() or q.first()


def _org_name(db: Session, organization_id: int) -> str:
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return getattr(org, "organization_name", None) or "Your Organization"


def _notify(db: Session, organization_id: int, sender) -> None:
    try:
        admin = _org_admin_recipient(db, organization_id)
        if admin and admin.email:
            sender(
                email=admin.email,
                recipient_first_name=admin.first_name or "there",
                organization_name=_org_name(db, organization_id),
                organization_id=organization_id,
                db=db,
            )
    except Exception as exc:  # noqa: BLE001 - email must never undo the transition
        logger.warning("Trial lifecycle email for org %s failed: %s", organization_id, exc)


def _recover_lapsed_trial_without_subscription(db, sub_svc, audit, account, organization_id, now) -> bool:
    """Open a TRIAL_RECOVERY subscription for an org whose (never-paid) trial
    subscription was closed without a replacement. Only when its most recent
    subscription was a trial that never activated -- an org that once paid and
    then cancelled is a deliberate cancellation, left alone. The org gets the
    normal read/export recovery window (and can pay from it); Step 2 suspends
    it only once that window has passed."""
    from app.modules.commercial.enums import CommercialPlanStatus
    from app.modules.commercial.enums import CommercialSubscriptionStatus as S
    from app.modules.commercial.models import CommercialPlan, CommercialSubscription
    from app.modules.super_admin.models import PlatformAuditAction

    last = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.commercial_account_id == account.id)
        .order_by(CommercialSubscription.id.desc())
        .first()
    )
    if last is None or last.trial_ends_at is None:
        return False
    if last.current_period_start is not None or last.converted_at is not None:
        return False  # it was a paid subscription once: a real cancellation

    plan = last.plan
    if plan is None or plan.status == CommercialPlanStatus.ARCHIVED:
        # The trial's plan can no longer take subscriptions (archived): use the
        # cheapest ACTIVE self-serve plan with a real price, so the org can
        # still pay to reactivate.
        from app.modules.commercial.org_self_service_router import _resolve_target_plan_price

        candidates = []
        for p in (
            db.query(CommercialPlan)
            .filter(CommercialPlan.status == CommercialPlanStatus.ACTIVE, CommercialPlan.is_quote_only.is_(False))
            .all()
        ):
            price = _resolve_target_plan_price(db, p)[0]
            if price is not None:
                candidates.append((price, p.id, p))
        plan = min(candidates)[2] if candidates else None
    if plan is None:
        logger.warning("Org %s: lapsed trial has no plan to move onto; left as is.", organization_id)
        return False

    replacement = sub_svc.create_subscription(account.id, plan, status=S.PENDING)
    replacement.trial_ends_at = last.trial_ends_at
    replacement.recovery_ends_at = _recovery_deadline(last.recovery_ends_at, now)
    for field in ("evaluation_payment_requirement", "evaluation_conversion_policy", "evaluation_expiry_action"):
        if hasattr(last, field):
            setattr(replacement, field, getattr(last, field))
    sub_svc.transition(replacement, S.TRIAL_RECOVERY)
    audit.log_no_commit(
        actor_id=None,
        action=PlatformAuditAction.UPDATE,
        entity_type="commercial_subscription",
        entity_id=replacement.id,
        new_values={
            "status": "trial_recovery",
            "reason": "trial_used_no_open_subscription",
            "previous_subscription_id": last.id,
            "previous_status": last.status.value,
            "recovery_ends_at": replacement.recovery_ends_at.isoformat(),
            "enforced": "on_request",
        },
        reason="Free trial already used and no paid subscription; entering the §5 recovery window.",
    )
    db.commit()
    logger.info(
        "Org %s: trial used, last subscription %s %s and never paid -> TRIAL_RECOVERY subscription %s "
        "until %s (on request).",
        organization_id, last.id, last.status.value, replacement.id, replacement.recovery_ends_at,
    )
    from app.services.email_service import send_trial_expired_email

    _notify(db, organization_id, send_trial_expired_email)
    return True


def enforce_trial_lifecycle_for_org(db: Session, organization_id: int) -> bool:
    """Apply any overdue trial-expiry / recovery-expiry transition for the
    org's open subscription. Returns True when a transition was committed."""
    from app.config import settings

    if not organization_id or not getattr(settings, "ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT", False):
        return False

    try:
        from app.modules.commercial.enums import (
            CommercialEvaluationConversionPolicy,
            CommercialEvaluationExpiryAction,
            CommercialSubscriptionStatus as S,
        )
        from app.modules.commercial.models import CommercialAccount, CommercialSubscription
        from app.modules.commercial.service import CommercialSubscriptionService
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        now = utc_now_naive()
        account = db.query(CommercialAccount).filter(CommercialAccount.organization_id == organization_id).first()
        if account is None:
            return False

        sub_svc = CommercialSubscriptionService(db)
        audit = PlatformAuditService(db)
        changed = False

        # Step 0 — the trial is over but the org has NO open subscription at
        # all (its trial subscription was cancelled/expired before it ever
        # paid). Without this the org is neither blocked nor able to pay: the
        # access gate only blocks a SUSPENDED subscription, and start-trial
        # refuses a second trial. Put it in the same state as any lapsed
        # trial: a TRIAL_RECOVERY subscription on its last plan, which a
        # payment activates (trial_conversion_service) and which Step 2
        # suspends once its recovery window is over.
        if sub_svc.get_active_subscription(account.id) is None and not sub_svc.is_trial_eligible(account.id):
            if _recover_lapsed_trial_without_subscription(db, sub_svc, audit, account, organization_id, now):
                changed = True

        sub = (
            db.query(CommercialSubscription)
            .filter(
                CommercialSubscription.commercial_account_id == account.id,
                CommercialSubscription.status.in_([S.PENDING, S.TRIALING, S.TRIAL_RECOVERY]),
            )
            .order_by(CommercialSubscription.id.desc())
            .first()
        )
        if sub is None:
            return changed

        # Step 1 — trial ended unpaid: enter the read/export-only recovery window.
        if sub.status in (S.PENDING, S.TRIALING) and sub.trial_ends_at is not None and sub.trial_ends_at <= now:
            if sub.evaluation_conversion_policy == CommercialEvaluationConversionPolicy.AUTO_CHARGE_ON_EXPIRY:
                return False  # not implemented by the sweep either; never silently suspend
            if (sub.evaluation_expiry_action or CommercialEvaluationExpiryAction.SUSPEND) == CommercialEvaluationExpiryAction.DOWNGRADE:
                return False
            # Never straight to SUSPENDED: the org gets a full recovery window
            # from the moment it is told, even if the trial ended long ago.
            sub.recovery_ends_at = _recovery_deadline(sub.recovery_ends_at, now)
            sub_svc.transition(sub, S.TRIAL_RECOVERY)
            audit.log_no_commit(
                actor_id=None,
                action=PlatformAuditAction.UPDATE,
                entity_type="commercial_subscription",
                entity_id=sub.id,
                new_values={
                    "status": "trial_recovery",
                    "reason": "trial_expired",
                    "recovery_ends_at": sub.recovery_ends_at.isoformat() if sub.recovery_ends_at else None,
                    "enforced": "on_request",
                },
                reason="Free-trial period ended with no payment; entering 14-day §5 recovery window.",
            )
            db.commit()
            changed = True
            logger.info("Org %s: subscription %s trial expired -> TRIAL_RECOVERY (on request).", organization_id, sub.id)
            from app.services.email_service import send_trial_expired_email

            _notify(db, organization_id, send_trial_expired_email)

        # Step 2 — recovery window over with no conversion: suspend. Never in
        # the same call as Step 1 (its deadline is always in the future).
        if sub.status == S.TRIAL_RECOVERY and sub.recovery_ends_at is not None and sub.recovery_ends_at <= now:
            sub_svc.transition(sub, S.SUSPENDED)
            audit.log_no_commit(
                actor_id=None,
                action=PlatformAuditAction.UPDATE,
                entity_type="commercial_subscription",
                entity_id=sub.id,
                new_values={"status": "suspended", "reason": "recovery_window_expired", "enforced": "on_request"},
                reason="§5 recovery window ended with no conversion; workspace suspended from active use.",
            )
            db.commit()
            changed = True
            logger.info("Org %s: subscription %s recovery window over -> SUSPENDED (on request).", organization_id, sub.id)
            from app.services.email_service import send_recovery_window_expired_email

            _notify(db, organization_id, send_recovery_window_expired_email)

        return changed
    except Exception as exc:  # noqa: BLE001 - enforcement must never break the request
        db.rollback()
        logger.error("Trial lifecycle enforcement failed for org %s: %s", organization_id, exc, exc_info=True)
        return False
