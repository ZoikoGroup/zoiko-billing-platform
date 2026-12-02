"""
Super Admin Plan Management (super_admin/plan_management_router.py) and the
trial/suspension-preserving plan change.

  1. the list has one row per organization, including orgs with no
     commercial account / no subscription, with a per-plan summary
  2. filters: by plan, by status, 'none', search
  3. assigning a plan to an org with no subscription creates one (PENDING)
  4. changing an org's plan supersedes its subscription, reason mandatory
  5. a TRIALING org keeps its trial (status + deadline) across a plan change
  6. a SUSPENDED org stays SUSPENDED across a plan change (no free unsuspend)
  7. unknown org / plan -> 404; missing reason rejected
"""
from datetime import datetime, timedelta

import pytest

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.commercial.enums import CommercialSubscriptionStatus as S
from app.modules.commercial.models import CommercialSubscription
from app.modules.commercial.service import CommercialPlanService, CommercialSubscriptionService
from app.modules.super_admin.plan_management_router import (
    PlanAssignRequest,
    assign_organization_plan,
    list_organizations_with_plans,
)
from tests.conftest import make_organization
from tests.test_commercial_subscription_management import _make_open_org, _org_with_plan, _sa_user


def _list(db, **kw):
    return list_organizations_with_plans(
        search=kw.get("search", ""), plan_id=kw.get("plan_id"), status=kw.get("status"),
        current_user=_sa_user(), db=db,
    )


def _assign(db, org_id, plan_id, reason="Moving to the growth tier", activation="pending"):
    return assign_organization_plan(
        organization_id=org_id,
        data=PlanAssignRequest(plan_id=plan_id, reason=reason, activation=activation),
        current_user=_sa_user(), db=db,
    )


def _open(db, org_id):
    from app.modules.commercial.models import CommercialAccount

    acct = db.query(CommercialAccount).filter(CommercialAccount.organization_id == org_id).first()
    return CommercialSubscriptionService(db).get_active_subscription(acct.id)


def test_lists_every_organization_with_its_plan(db_session):
    org_a, plan_a, _ = _make_open_org(db_session, "PMA", "PMAPLAN")
    bare = make_organization(db_session, code="PMB", name="Bare Org")   # no account, no subscription
    db_session.commit()

    res = _list(db_session)
    by_id = {r["organization_id"]: r for r in res["organizations"]}
    assert org_a.id in by_id and bare.id in by_id
    assert res["total_organizations"] == len(res["organizations"])
    assert by_id[org_a.id]["subscription"]["plan_id"] == plan_a.id
    assert by_id[org_a.id]["subscription"]["status"] == "pending"
    assert by_id[bare.id]["subscription"] is None
    assert by_id[bare.id]["has_commercial_account"] is False
    assert res["summary"]["no_plan"] >= 1
    assert res["summary"]["by_plan"][plan_a.id] == 1
    assert any(p["id"] == plan_a.id for p in res["plans"])


def test_filters(db_session):
    org_a, plan_a, _ = _make_open_org(db_session, "PMF", "PMFPLAN")
    bare = make_organization(db_session, code="PMG", name="Gamma Bare")
    db_session.commit()

    assert [r["organization_id"] for r in _list(db_session, plan_id=plan_a.id)["organizations"]] == [org_a.id]
    none_ids = [r["organization_id"] for r in _list(db_session, status="none")["organizations"]]
    assert bare.id in none_ids and org_a.id not in none_ids
    assert [r["organization_id"] for r in _list(db_session, search="gamma")["organizations"]] == [bare.id]


def test_assigns_a_plan_to_an_org_without_one(db_session):
    org = make_organization(db_session, code="PMC", name="New Org")
    db_session.commit()
    plan = CommercialPlanService(db_session).create_plan(plan_code="PMCPLAN", plan_name="Plan C")
    db_session.commit()

    res = _assign(db_session, org.id, plan.id)
    assert res["action"] == "assigned" and res["status"] == "pending" and res["plan_id"] == plan.id
    assert _open(db_session, org.id).commercial_plan_id == plan.id


def test_changes_an_existing_plan_preserving_history(db_session):
    org, old_plan, _ = _make_open_org(db_session, "PMD", "PMDOLD")
    new_plan = CommercialPlanService(db_session).create_plan(plan_code="PMDNEW", plan_name="New")
    db_session.commit()

    res = _assign(db_session, org.id, new_plan.id)
    assert res["action"] == "changed" and res["previous_plan_id"] == old_plan.id
    assert _open(db_session, org.id).commercial_plan_id == new_plan.id
    statuses = {s.status for s in db_session.query(CommercialSubscription).all() if s.commercial_plan_id == old_plan.id}
    assert S.CANCELLED in statuses


def _put_in(db, org_id, status, trial_ends_at):
    sub = _open(db, org_id)
    sub.trial_ends_at = trial_ends_at
    CommercialSubscriptionService(db).transition(sub, status)
    db.commit()
    return sub


def test_trialing_org_keeps_its_trial_across_a_plan_change(db_session):
    org, _, _ = _make_open_org(db_session, "PME", "PMEOLD")
    ends = datetime.utcnow() + timedelta(days=9)
    _put_in(db_session, org.id, S.TRIALING, ends)
    new_plan = CommercialPlanService(db_session).create_plan(plan_code="PMENEW", plan_name="New")
    db_session.commit()

    res = _assign(db_session, org.id, new_plan.id)
    assert res["status"] == "trialing"
    sub = _open(db_session, org.id)
    assert sub.commercial_plan_id == new_plan.id
    assert abs((sub.trial_ends_at - ends).total_seconds()) < 1


def test_suspended_org_stays_suspended_across_a_plan_change(db_session):
    org, _, _ = _make_open_org(db_session, "PMS", "PMSOLD")
    _put_in(db_session, org.id, S.SUSPENDED, datetime.utcnow() - timedelta(days=40))
    new_plan = CommercialPlanService(db_session).create_plan(plan_code="PMSNEW", plan_name="New")
    db_session.commit()

    res = _assign(db_session, org.id, new_plan.id)
    assert res["status"] == "suspended"
    assert _open(db_session, org.id).commercial_plan_id == new_plan.id


def test_rejects_unknown_org_plan_and_blank_reason(db_session):
    org, plan, _ = _make_open_org(db_session, "PMR", "PMRPLAN")
    with pytest.raises(NotFoundException):
        _assign(db_session, 999999, plan.id)
    with pytest.raises(NotFoundException):
        _assign(db_session, org.id, 999999)
    with pytest.raises(Exception):
        PlanAssignRequest(plan_id=plan.id, reason="")
    with pytest.raises(BadRequestException):
        _assign(db_session, org.id, plan.id, reason="   x  ")
