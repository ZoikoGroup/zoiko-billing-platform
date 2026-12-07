"""
On-request trial lifecycle enforcement (commercial/trial_lifecycle.py).

The scheduled sweeps only run when the APScheduler is enabled; these tests
prove an org's overdue trial is expired the moment its subscription is read
or its access gate is evaluated, with the same transitions and emails:

  1. trial ended, recovery window still open -> TRIAL_RECOVERY + trial-expired email
  2. trial ended long ago (stored recovery window over too) -> TRIAL_RECOVERY
     with a FULL window from now, never suspended on first contact
  3. a live trial is left untouched
  4. the ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT switch is respected
  5. the /billing access gate keeps an org whose trial ended long ago working
     (read/export) and blocks it once its recovery window is over, without
     any scheduler run
  6. the Zoiko Subscription payload reports the enforced status
"""
import asyncio
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from app.core.dependencies import invalidate_org_gate, require_active_subscription
from app.core.exceptions import ForbiddenException
from app.modules.auth.models import User, UserRole
from app.modules.commercial.enums import CommercialSubscriptionStatus as S
from app.modules.commercial.models import CommercialAccount, CommercialSubscription
from app.modules.commercial.trial_lifecycle import enforce_trial_lifecycle_for_org
from tests.conftest import make_organization


def _setup(db, *, code, trial_ends_at, recovery_ends_at=None, status=S.TRIALING):
    org = make_organization(db, code=code, name=f"{code} Co")
    user = User(
        email=f"owner@{code.lower()}.co", hashed_password="x", role=UserRole.ORG_ADMIN,
        organization_id=org.id, first_name="Ada", last_name="Admin", phone="",
        is_active=True, is_verified=True,
    )
    db.add(user)
    acct = CommercialAccount(organization_id=org.id)
    db.add(acct)
    db.flush()
    sub = CommercialSubscription(
        commercial_account_id=acct.id, commercial_plan_id=1, status=status,
        trial_ends_at=trial_ends_at, recovery_ends_at=recovery_ends_at,
    )
    db.add(sub)
    db.commit()
    invalidate_org_gate(org.id)
    return org, user, sub


@pytest.fixture
def mails():
    with patch("app.services.email_service.send_trial_expired_email") as expired, \
         patch("app.services.email_service.send_recovery_window_expired_email") as recovery, \
         patch("app.config.settings.ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT", True):
        expired.return_value = True
        recovery.return_value = True
        yield expired, recovery


def test_ended_trial_enters_recovery_window(db_session, mails):
    expired, recovery = mails
    org, _, sub = _setup(db_session, code="LZR1", trial_ends_at=datetime.utcnow() - timedelta(hours=1))

    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True

    db_session.refresh(sub)
    assert sub.status == S.TRIAL_RECOVERY
    assert sub.recovery_ends_at is not None and sub.recovery_ends_at > datetime.utcnow()
    assert expired.call_count == 1 and expired.call_args[1]["email"] == "owner@lzr1.co"
    assert recovery.call_count == 0


def _expire_recovery_window(db, sub):
    sub.recovery_ends_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()


def test_long_ended_trial_gets_a_full_recovery_window_not_suspension(db_session, mails):
    expired, recovery = mails
    org, _, sub = _setup(
        db_session, code="LZR2",
        trial_ends_at=datetime.utcnow() - timedelta(days=40),
        recovery_ends_at=datetime.utcnow() - timedelta(days=26),   # stale grant-time deadline
    )

    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True

    db_session.refresh(sub)
    assert sub.status == S.TRIAL_RECOVERY
    assert sub.recovery_ends_at >= datetime.utcnow() + timedelta(days=13, hours=23)
    assert expired.call_count == 1 and recovery.call_count == 0
    # Idempotent: nothing further to do on the next read.
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is False

    # Suspended only once that new window has passed.
    _expire_recovery_window(db_session, sub)
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True
    db_session.refresh(sub)
    assert sub.status == S.SUSPENDED and recovery.call_count == 1


def test_recent_trial_end_keeps_its_original_deadline(db_session, mails):
    original = datetime.utcnow() + timedelta(days=10)
    org, _, sub = _setup(
        db_session, code="LZR2B",
        trial_ends_at=datetime.utcnow() - timedelta(days=4), recovery_ends_at=original,
    )
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True
    db_session.refresh(sub)
    assert sub.status == S.TRIAL_RECOVERY and abs((sub.recovery_ends_at - original).total_seconds()) < 1


def test_overdue_recovery_window_is_suspended(db_session, mails):
    _, recovery = mails
    org, _, sub = _setup(
        db_session, code="LZR3", status=S.TRIAL_RECOVERY,
        trial_ends_at=datetime.utcnow() - timedelta(days=20),
        recovery_ends_at=datetime.utcnow() - timedelta(days=6),
    )
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True
    db_session.refresh(sub)
    assert sub.status == S.SUSPENDED
    assert recovery.call_count == 1


def test_live_trial_is_untouched(db_session, mails):
    expired, recovery = mails
    org, _, sub = _setup(db_session, code="LZR4", trial_ends_at=datetime.utcnow() + timedelta(days=5))
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is False
    db_session.refresh(sub)
    assert sub.status == S.TRIALING
    assert expired.call_count == 0 and recovery.call_count == 0


def test_enforcement_switch_is_respected(db_session):
    org, _, sub = _setup(db_session, code="LZR5", trial_ends_at=datetime.utcnow() - timedelta(days=40))
    with patch("app.config.settings.ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT", False):
        assert enforce_trial_lifecycle_for_org(db_session, org.id) is False
    db_session.refresh(sub)
    assert sub.status == S.TRIALING


def test_access_gate_keeps_long_expired_trial_working_then_blocks(db_session, mails):
    org, user, sub = _setup(db_session, code="LZR6", trial_ends_at=datetime.utcnow() - timedelta(days=40))
    gate = require_active_subscription("billing")
    assert asyncio.run(gate(current_user=user, db=db_session)) is user   # first contact: never locked out

    db_session.refresh(sub)
    _expire_recovery_window(db_session, sub)
    invalidate_org_gate(org.id)
    with pytest.raises(ForbiddenException) as exc:
        asyncio.run(gate(current_user=user, db=db_session))
    assert "suspended" in str(exc.value.detail if hasattr(exc.value, "detail") else exc.value).lower()


def test_access_gate_keeps_read_access_during_recovery_window(db_session, mails):
    org, user, sub = _setup(db_session, code="LZR7", trial_ends_at=datetime.utcnow() - timedelta(hours=3))
    gate = require_active_subscription("billing")
    assert asyncio.run(gate(current_user=user, db=db_session)) is user
    db_session.refresh(sub)
    assert sub.status == S.TRIAL_RECOVERY


def test_zoiko_subscription_payload_reports_enforced_status(db_session, mails):
    from app.core import cache_service
    from app.modules.commercial.org_self_service_router import get_zoiko_subscription

    org, user, _ = _setup(db_session, code="LZR8", trial_ends_at=datetime.utcnow() - timedelta(days=40))
    cache_service.cache_delete(f"org:zoiko_sub:{org.id}")
    payload = get_zoiko_subscription(db=db_session, current_user=user)
    assert payload["subscription"]["status"] == "trial_recovery"


# ── Paying after the trial: a lapsed trial can still convert ────────────────

def test_lapsed_trial_suspended_can_be_converted(db_session, mails):
    from app.modules.commercial.trial_conversion_service import TrialConversionService, is_never_activated

    org, _, sub = _setup(
        db_session, code="LZR9", status=S.TRIAL_RECOVERY,
        trial_ends_at=datetime.utcnow() - timedelta(days=40),
        recovery_ends_at=datetime.utcnow() - timedelta(days=1),
    )
    enforce_trial_lifecycle_for_org(db_session, org.id)
    db_session.refresh(sub)
    assert sub.status == S.SUSPENDED and is_never_activated(sub)

    account, convertible = TrialConversionService(db_session).resolve_org_subscription(organization_id=org.id)
    assert account is not None and convertible is not None and convertible.id == sub.id


def test_dunning_suspended_subscription_is_not_reconverted(db_session):
    from app.modules.commercial.trial_conversion_service import TrialConversionService, is_never_activated

    org, _, sub = _setup(db_session, code="LZR10", status=S.SUSPENDED, trial_ends_at=None)
    sub.current_period_start = datetime.utcnow() - timedelta(days=60)   # it was ACTIVE once
    db_session.commit()
    assert not is_never_activated(sub)
    _, convertible = TrialConversionService(db_session).resolve_org_subscription(organization_id=org.id)
    assert convertible is None


# ── Trial used, but its subscription was closed with no replacement ─────────

def _close(db, sub, status):
    """Point the trial at a real plan (the shared fixture uses a placeholder
    plan id), then close it."""
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanService, CommercialSubscriptionService

    plan = db.query(CommercialPlan).filter(CommercialPlan.plan_code == "essentials").first()         or CommercialPlanService(db).create_plan(plan_code="essentials", plan_name="Essentials")
    sub.commercial_plan_id = plan.id
    db.commit()
    CommercialSubscriptionService(db).transition(sub, status)
    db.commit()


def test_cancelled_trial_with_no_open_subscription_gets_recovery_then_blocked(db_session, mails):
    org, user, sub = _setup(db_session, code="LZC1", trial_ends_at=datetime.utcnow() - timedelta(days=36))
    _close(db_session, sub, S.CANCELLED)
    invalidate_org_gate(org.id)

    gate = require_active_subscription("billing")
    assert asyncio.run(gate(current_user=user, db=db_session)) is user   # recovery window, not a lockout

    open_subs = db_session.query(CommercialSubscription).filter(
        CommercialSubscription.commercial_account_id == sub.commercial_account_id,
        CommercialSubscription.status == S.TRIAL_RECOVERY,
    ).all()
    assert len(open_subs) == 1 and open_subs[0].commercial_plan_id == sub.commercial_plan_id
    assert open_subs[0].recovery_ends_at > datetime.utcnow() + timedelta(days=13)

    from app.modules.commercial.trial_conversion_service import TrialConversionService

    _, convertible = TrialConversionService(db_session).resolve_org_subscription(organization_id=org.id)
    assert convertible is not None and convertible.id == open_subs[0].id     # it can pay to reactivate
    # Idempotent: a second read creates nothing more.
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is False

    _expire_recovery_window(db_session, open_subs[0])
    invalidate_org_gate(org.id)
    with pytest.raises(ForbiddenException):
        asyncio.run(gate(current_user=user, db=db_session))


def test_paid_then_cancelled_org_is_left_alone(db_session, mails):
    org, _, sub = _setup(db_session, code="LZC2", trial_ends_at=datetime.utcnow() - timedelta(days=90))
    sub.current_period_start = datetime.utcnow() - timedelta(days=60)          # it was paid for once
    db_session.commit()
    _close(db_session, sub, S.CANCELLED)
    assert enforce_trial_lifecycle_for_org(db_session, org.id) is False
    assert db_session.query(CommercialSubscription).filter(CommercialSubscription.status == S.SUSPENDED).count() == 0


def test_payload_reports_trial_eligibility_and_suspension(db_session, mails):
    from app.core import cache_service
    from app.modules.commercial.org_self_service_router import get_zoiko_subscription

    org, user, sub = _setup(db_session, code="LZC3", trial_ends_at=datetime.utcnow() - timedelta(days=36))
    _close(db_session, sub, S.CANCELLED)
    cache_service.cache_delete(f"org:zoiko_sub:{org.id}")
    payload = get_zoiko_subscription(db=db_session, current_user=user)
    assert payload["account"]["trial_eligible"] is False
    assert payload["subscription"]["status"] == "trial_recovery"


# ── Pay for any plan with no subscription at all ────────────────────────────

def test_org_without_a_subscription_can_pay_for_any_plan(db_session, monkeypatch):
    from app.modules.commercial.org_self_service_router import TrialConvertRequest, convert_trial_to_paid
    from tests.test_plan_change_orchestration import _fake_billing_admin, _plan_with_published_version, _stub_checkout

    _stub_checkout(monkeypatch)
    pro, _ = _plan_with_published_version(db_session, "professional", price_amount=149)
    org = make_organization(db_session, code="LZP1", name="Pay Direct Co")
    db_session.add(CommercialAccount(organization_id=org.id))
    db_session.commit()

    route = convert_trial_to_paid(TrialConvertRequest(plan_id=pro.id), db=db_session, current_user=_fake_billing_admin(org.id))

    assert route["mode"] in ("checkout", "invoice_due")
    sub = db_session.query(CommercialSubscription).one()
    assert sub.status == S.PENDING and sub.commercial_plan_id == pro.id        # activates when the payment clears


def test_paying_without_choosing_a_plan_still_needs_a_subscription(db_session):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.org_self_service_router import TrialConvertRequest, convert_trial_to_paid
    from tests.test_plan_change_orchestration import _fake_billing_admin

    org = make_organization(db_session, code="LZP2", name="No Plan Co")
    db_session.add(CommercialAccount(organization_id=org.id))
    db_session.commit()
    with pytest.raises(BadRequestException):
        convert_trial_to_paid(TrialConvertRequest(), db=db_session, current_user=_fake_billing_admin(org.id))


def test_lapsed_trial_on_an_archived_plan_moves_onto_the_cheapest_active_plan(db_session, mails):
    from app.modules.commercial.enums import CommercialPlanStatus
    from app.modules.commercial.service import CommercialPlanService
    from tests.test_plan_change_orchestration import _plan_with_published_version

    org, user, sub = _setup(db_session, code="LZA1", trial_ends_at=datetime.utcnow() - timedelta(days=36))
    _close(db_session, sub, S.CANCELLED)                         # trial on "essentials"
    CommercialPlanService(db_session).set_status(sub.plan, CommercialPlanStatus.ARCHIVED)
    pro, _ = _plan_with_published_version(db_session, "professional", price_amount=149)
    biz, _ = _plan_with_published_version(db_session, "business", price_amount=399)
    for p in (pro, biz):
        p.status = CommercialPlanStatus.ACTIVE
    db_session.commit()

    assert enforce_trial_lifecycle_for_org(db_session, org.id) is True
    recovering = db_session.query(CommercialSubscription).filter(CommercialSubscription.status == S.TRIAL_RECOVERY).one()
    assert recovering.commercial_plan_id == pro.id
