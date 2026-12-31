"""Item 350: on a contract plan a blank feature is included; an explicit No still blocks; other plans are unchanged.

Zoiko can see each contract's features and set one to No, with a reason, an audit row and a second Super Admin.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_current_user
from app.database import Base, get_db
from app.main import app
from app.modules.auth.models import User, UserRole
from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService, PlanFeatureUnavailableException
from app.modules.commercial.entitlement_resolver import resolve_entitlement
from app.modules.commercial.enums import EntitlementValueType
from app.modules.commercial.models import EntitlementSnapshot, PlanEntitlement
from app.modules.commercial.service import CommercialAccountService, CommercialSubscriptionService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from tests.conftest import make_customer, make_organization, make_subscription_plan
from tests.test_commercial_entitlements import (
    _catalog_definition,
    _org_with_active_subscription,
    _plan,
    _published_version,
)

FEATURES = ("billing.recurring.manage", "collections.dunning", "billing.usage_metering", "security.custom_roles")


def _org(db, code, *, value=None, contracted=True, limit=None):
    """An organization on a plan where every feature has `value` and the customer limit is `limit`."""
    plan = _plan(db, code)
    version = _published_version(db, plan)
    for key in FEATURES:
        db.add(PlanEntitlement(plan_version_id=version.id, entitlement_definition_id=_definition_id(db, key), value=value, is_contracted=contracted))
    limit_id = _definition_id(db, "billing.customer.max", EntitlementValueType.INTEGER)
    db.add(PlanEntitlement(plan_version_id=version.id, entitlement_definition_id=limit_id, value=limit, is_contracted=contracted))
    db.flush()
    org, _, _ = _org_with_active_subscription(db, f"{code}O", plan)
    db.commit()
    return org


def _definition_id(db, key, value_type=EntitlementValueType.BOOLEAN):
    from app.modules.commercial.models import EntitlementDefinition

    row = db.query(EntitlementDefinition).filter(EntitlementDefinition.key == key).first()
    return (row or _catalog_definition(db, key, value_type)).id


def _person(db, email, role, org_id=None):
    user = User(email=email, hashed_password="x", role=role, organization_id=org_id, first_name="Test", last_name="Person", is_active=True, is_verified=True)
    db.add(user)
    db.commit()
    return user


@pytest.fixture()
def db_session():
    """One shared in-memory database, so the HTTP client's worker threads see the same tables."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def call(db_session):
    """call(person) -> an HTTP client signed in as that person."""
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    def as_(person):
        app.dependency_overrides[get_current_user] = lambda: person
        return client

    yield as_
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def _allowed(db, org, key):
    try:
        EntitlementEnforcementService(db).assert_boolean(organization_id=org.id, key=key)
        return True
    except PlanFeatureUnavailableException:
        return False


@pytest.mark.parametrize("drop_snapshot", [False, True])
def test_contract_with_blank_features_is_allowed(db_session, drop_snapshot):
    org = _org(db_session, "BLANKC")
    if drop_snapshot:                       # the live plan row answers when there is no snapshot
        db_session.query(EntitlementSnapshot).delete()
        db_session.commit()
    assert all(_allowed(db_session, org, key) for key in FEATURES)
    assert resolve_entitlement(db_session, org.id, "billing.customer.max").value is None     # still no cap


@pytest.mark.parametrize("drop_snapshot", [False, True])
def test_contract_with_an_explicit_no_is_blocked(db_session, drop_snapshot):
    org = _org(db_session, "NOC", value=False, limit=0)
    if drop_snapshot:
        db_session.query(EntitlementSnapshot).delete()
        db_session.commit()
    assert not any(_allowed(db_session, org, key) for key in FEATURES)
    assert resolve_entitlement(db_session, org.id, "billing.customer.max").value == 0


def test_a_normal_plan_is_unchanged(db_session):
    for code, value, expected in (("NORMBLANK", None, False), ("NORMNO", False, False), ("NORMYES", True, True)):
        org = _org(db_session, code, value=value, contracted=False)
        assert [_allowed(db_session, org, key) for key in FEATURES] == [expected] * len(FEATURES), code


def test_a_feature_missing_from_the_contract_stays_blocked(db_session):
    org = _org(db_session, "MISSC")
    _definition_id(db_session, "security.sso")
    db_session.commit()
    assert not _allowed(db_session, org, "security.sso")


def test_the_subscription_page_gives_the_same_answer_as_the_access_check(db_session, call):
    org = _org(db_session, "PAGEC")
    admin = _person(db_session, "oa@page.example", UserRole.ORG_ADMIN, org.id)
    r = call(admin).get("/billing/workspace/plan-limits")
    assert r.status_code == 200, r.text
    values = {e["key"]: e["value"] for e in r.json()["entitlements"]}
    assert [values[key] for key in FEATURES] == [True] * len(FEATURES)
    assert values["billing.customer.max"] is None


def _start_subscription(client, db, org):
    customer = make_customer(db, org.id, code=f"C{org.id}", email=f"c{org.id}@example.com")
    plan = make_subscription_plan(db, org.id)
    db.commit()
    today = date.today()
    return client.post("/billing/subscriptions", json={
        "customer_id": customer.id, "plan_id": plan.id, "currency": "USD", "unit_price": "10.00",
        "start_date": str(today), "current_term_start": str(today), "current_term_end": str(today + timedelta(days=30)),
    })


LEVEL = {"level_number": 1, "name": "First reminder", "min_days_overdue": 1, "action_type": "email_reminder"}


def test_a_contract_customer_can_start_a_recurring_subscription_and_use_dunning(db_session, call):
    org = _org(db_session, "CONTRACT")
    client = call(_person(db_session, "ba@contract.example", UserRole.BILLING_ADMIN, org.id))
    made = _start_subscription(client, db_session, org)
    assert made.status_code == 201, made.text
    assert client.get("/billing/dunning/levels").status_code == 200
    level = client.post("/billing/dunning/levels", json=LEVEL)
    assert level.status_code == 201, level.text


def test_a_contract_that_says_no_still_stops_both(db_session, call):
    org = _org(db_session, "CONTRACTNO", value=False)
    client = call(_person(db_session, "ba@contractno.example", UserRole.BILLING_ADMIN, org.id))
    assert _start_subscription(client, db_session, org).status_code == 403
    assert client.post("/billing/dunning/levels", json=LEVEL).status_code == 403


def test_a_plan_change_check_treats_a_contract_as_including_blank_features(db_session):
    from app.modules.commercial.plan_change_compatibility import _resolve_target_plan_value

    for contracted, expected in ((True, True), (False, None)):
        org = _org(db_session, f"TGT{int(contracted)}", contracted=contracted)
        plan_id = CommercialSubscriptionService(db_session).get_active_subscription(
            CommercialAccountService(db_session).ensure_commercial_account(org.id).id).commercial_plan_id
        assert _resolve_target_plan_value(db_session, org.id, plan_id, "collections.dunning") is expected


def test_a_trial_of_a_contract_plan_includes_blank_features(db_session):
    plan = _plan(db_session, "TRIALC")
    version = _published_version(db_session, plan)
    db_session.add(PlanEntitlement(plan_version_id=version.id, entitlement_definition_id=_definition_id(db_session, "collections.dunning"), value=None, is_contracted=True))
    db_session.commit()
    grants = CommercialSubscriptionService(db_session)._snapshot_entitlements_for_plan(plan.id)
    assert [g["value"] for g in grants] == [True]


CONTRACT_MESSAGE = "Your plan is agreed in a contract. Contact your Zoiko representative to change it."


def _standard_plan(db, code):
    from tests.test_plan_change_orchestration import _plan_with_published_version

    plan, _version = _plan_with_published_version(db, code, price_amount=49)
    db.commit()
    return plan


@pytest.mark.parametrize("status", ["active", "scheduled_change", "trialing", "suspended"])
def test_a_contract_customer_cannot_change_plan_from_the_page(db_session, call, status):
    from app.modules.commercial.enums import CommercialSubscriptionStatus
    from app.modules.commercial.models import CommercialSubscription, PlatformInvoice, SubscriptionChange

    org = _org(db_session, "LOCKED")
    target = _standard_plan(db_session, "LOCKTARGET")
    subscription = db_session.query(CommercialSubscription).one()
    subscription.status = CommercialSubscriptionStatus(status)
    if status == "trialing":
        subscription.trial_ends_at = subscription.created_at + timedelta(days=3650)
    db_session.commit()
    plan_id = subscription.commercial_plan_id
    client = call(_person(db_session, "oa@locked.example", UserRole.ORG_ADMIN, org.id))
    for path, body in (
        ("plan-change/preview", {"target_plan_id": target.id}),
        ("plan-change", {"target_plan_id": target.id}),
        ("plan-change", {"target_plan_id": target.id, "confirm_immediate": True}),
        ("trial/convert", {"plan_id": target.id}),
    ):
        r = client.post(f"/billing/workspace/{path}", json=body)
        assert r.status_code == 400 and CONTRACT_MESSAGE in r.text, (path, r.text)
    db_session.refresh(subscription)
    assert subscription.commercial_plan_id == plan_id
    assert db_session.query(SubscriptionChange).count() == db_session.query(PlatformInvoice).count() == 0


def test_a_quote_only_plan_counts_as_a_contract_and_a_normal_plan_does_not(db_session, call):
    from app.modules.commercial.models import CommercialPlan

    target = _standard_plan(db_session, "FREETARGET")
    normal, quoted = _org(db_session, "FREE", value=True, contracted=False), _org(db_session, "QUOTED", value=True, contracted=False)
    db_session.query(CommercialPlan).filter(CommercialPlan.plan_code == "QUOTED").one().is_quote_only = True
    db_session.commit()
    seen = {}
    for org in (normal, quoted):
        client = call(_person(db_session, f"oa{org.id}@free.example", UserRole.ORG_ADMIN, org.id))
        page = client.get("/billing/workspace/zoiko-subscription").json()["subscription"]
        r = client.post("/billing/workspace/plan-change/preview", json={"target_plan_id": target.id})
        seen[org.id] = (page["is_contract"], r.status_code, CONTRACT_MESSAGE in r.text)
    assert seen == {normal.id: (False, 200, False), quoted.id: (True, 400, True)}


def test_the_page_and_the_server_use_the_same_sentence():
    from pathlib import Path

    from app.modules.commercial.contract_features import CONTRACT_PLAN_CHANGE_MESSAGE

    page = Path(__file__).parents[2] / "frontend/src/modules/billing-admin/PlanChangePanel.jsx"
    assert CONTRACT_PLAN_CHANGE_MESSAGE == CONTRACT_MESSAGE and CONTRACT_MESSAGE in page.read_text(encoding="utf-8")


def test_the_features_marked_as_checked_are_the_ones_the_code_checks():
    import re
    from pathlib import Path

    from app.modules.commercial.contract_features import CHECKED_FEATURES
    from app.modules.commercial.entitlement_catalog_spec import ENTITLEMENT_CATALOG_SPEC

    source = "".join(p.read_text(encoding="utf-8") for p in (Path(__file__).parents[1] / "app/modules").glob("*/router*/*.py"))
    source += (Path(__file__).parents[1] / "app/modules/auth/router.py").read_text(encoding="utf-8")
    used = set(re.findall(r'(?:require_entitlement\(|key=)"([a-z_.]+)"', source))
    features = {s["key"] for s in ENTITLEMENT_CATALOG_SPEC if s["value_type"] == EntitlementValueType.BOOLEAN}
    assert used & features == CHECKED_FEATURES


# ── Super Admin ─────────────────────────────────────────────────────────────

REASON = "Dunning is not part of the signed order form."


def _set_no(client, org, key, db, reason=REASON):
    return client.post(f"/api/super-admin/organizations/{org.id}/contract-features/{_definition_id(db, key)}/set-no", json={"reason": reason})


def _feature(body, key):
    return next(f for f in body["features"] if f["key"] == key)


def test_super_admin_sets_a_feature_to_no_and_a_second_one_approves(db_session, call):
    org = _org(db_session, "SETNO")
    asker, checker = (_person(db_session, f"{n}@zoiko.example", UserRole.SUPER_ADMIN) for n in ("asker", "checker"))
    seen = call(asker).get(f"/api/super-admin/organizations/{org.id}/contract-features").json()
    assert seen["is_contract"] and all(f["included"] for f in seen["features"]) and len(seen["features"]) == len(FEATURES)

    r = _set_no(call(asker), org, "collections.dunning", db_session)
    assert r.status_code == 200, r.text
    waiting = _feature(r.json(), "collections.dunning")
    assert waiting["included"] and waiting["change"]["status"] == "pending_approval" and waiting["change"]["requested_by_me"]
    assert _allowed(db_session, org, "collections.dunning")                                  # nothing changes until approval
    asked = db_session.query(PlatformAuditLog).filter(PlatformAuditLog.action == PlatformAuditAction.ENTITLEMENT_OVERRIDE_SUBMITTED).one()
    assert (asked.organization_id, asked.actor_id, asked.reason) == (org.id, asker.id, REASON)
    assert asked.new_values["value"] is False

    assert _set_no(call(asker), org, "collections.dunning", db_session).status_code == 400    # already waiting
    path = f"/api/super-admin/commercial-overrides/{waiting['change']['id']}"
    assert call(asker).post(f"{path}/approve").status_code == 403                             # not their own
    assert call(checker).post(f"{path}/approve").status_code == 200

    now = _feature(call(checker).get(f"/api/super-admin/organizations/{org.id}/contract-features").json(), "collections.dunning")
    assert not now["included"] and now["source"] == "change" and now["change"]["reason"] == REASON
    assert not _allowed(db_session, org, "collections.dunning") and _allowed(db_session, org, "billing.recurring.manage")
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.action == PlatformAuditAction.ENTITLEMENT_OVERRIDE_APPROVED).count() == 1

    assert call(checker).post(f"{path}/revoke", json={"reason": "Added to the contract."}).status_code == 200
    assert _allowed(db_session, org, "collections.dunning")


def test_set_to_no_needs_a_reason_a_contract_and_a_super_admin(db_session, call):
    contract, normal, says_no = _org(db_session, "GUARDC"), _org(db_session, "GUARDN", value=True, contracted=False), _org(db_session, "GUARDF", value=False)
    boss = _person(db_session, "boss@zoiko.example", UserRole.SUPER_ADMIN)
    key = "collections.dunning"
    assert _set_no(call(boss), contract, key, db_session, reason="            ").status_code == 422
    assert _set_no(call(boss), normal, key, db_session).status_code == 400
    assert _set_no(call(boss), says_no, key, db_session).status_code == 400
    assert call(boss).get(f"/api/super-admin/organizations/{normal.id}/contract-features").json()["is_contract"] is False
    assert call(boss).get("/api/super-admin/organizations/999999/contract-features").status_code == 404
    tenant = _person(db_session, "oa@guard.example", UserRole.ORG_ADMIN, contract.id)
    assert _set_no(call(tenant), contract, key, db_session).status_code == 403
    assert call(tenant).get(f"/api/super-admin/organizations/{contract.id}/contract-features").status_code == 403


def test_an_organization_without_a_subscription_has_no_contract(db_session, call):
    org = make_organization(db_session, code="LONE350", name="Lone")
    db_session.commit()
    boss = _person(db_session, "boss2@zoiko.example", UserRole.SUPER_ADMIN)
    body = call(boss).get(f"/api/super-admin/organizations/{org.id}/contract-features").json()
    assert body == {"organization_id": org.id, "is_contract": False, "plan_name": None, "features": []}
