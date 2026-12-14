"""Task 12 / spec 05: unresolved financial discrepancies block closing a reconciliation period; only a second,
authorised user can close over them, with a documented reason and MFA; tenant-scoped; audited."""
from datetime import date, datetime

import pytest

from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import (
    PlatformAuditLog, ReconciliationException, ReconciliationExceptionStatus, ReconciliationPeriodClose,
    ReconciliationRun, ReconciliationRunState,
)
from tests.conftest import make_organization
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

BASE = "/api/super-admin/reconciliation-periods"
PERIOD = {"period_start": "2026-11-01", "period_end": "2026-11-30"}
REASON = "Finance accepted the known rounding difference, see ticket FIN-123"


def _exception(db, org_id, kind="invoice_balance", when=datetime(2026, 11, 15), status=ReconciliationExceptionStatus.OPEN):
    run = ReconciliationRun(state=ReconciliationRunState.PARTIAL, started_at=when)
    db.add(run)
    db.flush()
    e = ReconciliationException(run_id=run.id, kind=kind, organization_id=org_id, entity_type="invoice", entity_id=1,
                                status=status)
    db.add(e)
    db.commit()
    return e


@pytest.fixture()
def world(db_session, client_for, monkeypatch):
    from app.modules.auth import mfa_service

    calls = []
    monkeypatch.setattr(mfa_service, "verify_step_up",
                        lambda db, user, code=None, recovery_code=None, enforce_when_retired=False:
                        calls.append((user.id, code, enforce_when_retired)))
    org_a, org_b = make_organization(db_session, code="PA", name="A"), make_organization(db_session, code="PB", name="B")
    maker = make_super_admin(db_session, "maker@rp.example", PlatformRole.SECURITY_OPERATOR)
    checker = make_super_admin(db_session, "checker@rp.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    return {"db": db_session, "a": org_a.id, "b": org_b.id, "maker": maker, "checker": checker, "mfa": calls,
            "as_": client_for}


def _close(w, user, org=None):
    return w["as_"](user).post(f"{BASE}/{org or w['a']}/close", json=PERIOD)


def test_a_period_with_nothing_unresolved_closes_and_is_audited(world):
    r = _close(world, world["maker"])
    assert r.status_code == 200 and r.json()["status"] == "closed" and r.json()["unresolved_count"] == 0
    assert world["db"].query(PlatformAuditLog).filter_by(entity_type="recon_period").count() == 1


def test_unresolved_items_block_the_close_and_it_stays_blocked_by_default(world):
    _exception(world["db"], world["a"])
    _exception(world["db"], world["a"], kind="payment_allocation")
    r = _close(world, world["maker"])
    body = r.json()
    assert r.status_code == 200 and body["status"] == "blocked" and body["unresolved_count"] == 2
    assert body["unresolved_summary"] == {"invoice_balance": 1, "payment_allocation": 1}
    assert world["db"].query(PlatformAuditLog).filter_by(entity_type="recon_period").count() == 0
    again = _close(world, world["maker"]).json()                 # still blocked, not silently closed
    assert again["status"] == "blocked" and again["id"] == body["id"]


def test_resolving_the_items_lets_the_same_period_close_without_an_override(world):
    e = _exception(world["db"], world["a"])
    assert _close(world, world["maker"]).json()["status"] == "blocked"
    e.status = ReconciliationExceptionStatus.RESOLVED
    world["db"].commit()
    done = _close(world, world["maker"]).json()
    assert done["status"] == "closed" and done["override_by"] is None


def test_items_outside_the_period_or_resolved_do_not_block(world):
    db = world["db"]
    _exception(db, world["a"], when=datetime(2026, 10, 31, 23, 59))      # before the period
    _exception(db, world["a"], when=datetime(2026, 12, 1, 0, 0))         # after the period
    _exception(db, world["a"], status=ReconciliationExceptionStatus.RESOLVED)
    assert _close(world, world["maker"]).json()["status"] == "closed"


def test_override_by_a_second_user_with_reason_and_mfa_closes_and_is_audited(world):
    _exception(world["db"], world["a"])
    pid = _close(world, world["maker"]).json()["id"]
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['a']}/{pid}/override", json={"reason": REASON, "code": "123456"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "closed_with_override"
    assert body["override_by"] == world["checker"].id and body["override_reason"] == REASON
    assert body["requested_by"] == world["maker"].id and body["unresolved_count"] == 1
    assert world["mfa"] == [(world["checker"].id, "123456", True)]
    log = world["db"].query(PlatformAuditLog).filter_by(entity_type="recon_period", actor_id=world["checker"].id).one()
    assert log.reason == REASON


def test_the_same_user_cannot_override_their_own_close_request(world):
    _exception(world["db"], world["a"])
    pid = _close(world, world["checker"]).json()["id"]                  # an administrator is also allowed to ask
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['a']}/{pid}/override", json={"reason": REASON, "code": "123456"})
    assert r.status_code == 400 and "second user" in r.text
    assert world["mfa"] == []                                           # refused before any factor is checked
    assert world["db"].query(ReconciliationPeriodClose).one().status == "blocked"


@pytest.mark.parametrize("payload,fragment", [
    ({"reason": "too short", "code": "123456"}, "at least"),
    ({"reason": REASON}, "MFA step-up is required"),
])
def test_override_needs_a_documented_reason_and_a_code(world, payload, fragment):
    _exception(world["db"], world["a"])
    pid = _close(world, world["maker"]).json()["id"]
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['a']}/{pid}/override", json=payload)
    assert r.status_code == 400 and fragment in r.text
    assert world["db"].query(ReconciliationPeriodClose).one().status == "blocked"


def test_a_failed_mfa_check_changes_nothing(world, monkeypatch):
    from app.core.exceptions import UnauthorizedException
    from app.modules.auth import mfa_service

    def bad(*a, **k):
        raise UnauthorizedException("Invalid authenticator code")

    monkeypatch.setattr(mfa_service, "verify_step_up", bad)
    _exception(world["db"], world["a"])
    pid = _close(world, world["maker"]).json()["id"]
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['a']}/{pid}/override", json={"reason": REASON, "code": "000000"})
    assert r.status_code in (400, 401)
    row = world["db"].query(ReconciliationPeriodClose).one()
    assert row.status == "blocked" and row.override_by is None


def test_cross_tenant_items_do_not_block_and_a_period_cannot_be_reached_through_another_tenant(world):
    db = world["db"]
    _exception(db, world["b"])                                           # tenant B has an unresolved item
    assert _close(world, world["maker"], org=world["a"]).json()["status"] == "closed"      # A is unaffected
    _exception(db, world["a"], when=datetime(2026, 11, 20))
    r = _close(world, world["maker"], org=world["b"])
    blocked_b = r.json()
    assert blocked_b["status"] == "blocked" and blocked_b["organization_id"] == world["b"]
    # tenant A's period id, addressed through tenant B, does not exist
    a_id = db.query(ReconciliationPeriodClose).filter_by(organization_id=world["a"]).one().id
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['b']}/{a_id}/override", json={"reason": REASON, "code": "123456"})
    assert r.status_code == 404
    assert world["mfa"] == []
    items = world["as_"](world["checker"]).get(f"{BASE}/{world['b']}").json()["items"]
    assert [i["organization_id"] for i in items] == [world["b"]]


def test_a_closed_period_cannot_be_closed_or_overridden_again(world):
    pid = _close(world, world["maker"]).json()["id"]
    assert _close(world, world["maker"]).status_code == 409
    r = world["as_"](world["checker"]).post(f"{BASE}/{world['a']}/{pid}/override", json={"reason": REASON, "code": "123456"})
    assert r.status_code == 409


def test_roles_and_unknown_tenant(world, db_session, client_for):
    auditor = make_super_admin(db_session, "aud@rp.example", PlatformRole.AUDITOR)
    reliability = make_super_admin(db_session, "rel@rp.example", PlatformRole.RELIABILITY_OPERATOR)
    for u in (auditor, reliability):
        assert _close(world, u).status_code == 403
    assert client_for(auditor).get(f"{BASE}/{world['a']}").status_code == 200          # read-only is allowed
    maker_override = client_for(world["maker"]).post(f"{BASE}/{world['a']}/1/override", json={"reason": REASON, "code": "123456"})
    assert maker_override.status_code == 403                             # the maker role cannot also be the checker
    assert _close(world, world["maker"], org=999999).status_code == 404


def test_end_before_start_is_refused(world):
    r = world["as_"](world["maker"]).post(f"{BASE}/{world['a']}/close", json={"period_start": "2026-11-30", "period_end": "2026-11-01"})
    assert r.status_code == 400
