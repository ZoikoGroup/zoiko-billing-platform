"""P0-6 / D6: Super Admin webhook inbox is reliability_operator only, counts and
metadata only (no payloads, tenant ids or error text), replay is audited."""
from app.modules.auth.models import PlatformRole
from app.modules.billing.models import IntegrationEnvironment, StripeEvent
from tests.privacy.conftest import make_super_admin

BASE = "/api/super-admin/webhook-inbox"
SECRET = "tenant-secret-payload-value"


def _seed(db):
    db.add(StripeEvent(event_id="evt_ok", event_type="invoice.paid", status="processed",
                       environment=IntegrationEnvironment.TEST, payload={"secret": SECRET}))
    db.add(StripeEvent(event_id="evt_dl", event_type="charge.refunded", status="dead_letter",
                       environment=IntegrationEnvironment.TEST, organization_id=None,
                       connected_account_id="acct_secret", account_key="acct_secret",
                       error=SECRET, payload={"id": "evt_dl", "type": "charge.refunded",
                                              "data": {"object": {}}}))
    db.commit()


def test_reliability_operator_sees_counts_and_metadata_only(db_session, client_for):
    _seed(db_session)
    c = client_for(make_super_admin(db_session, "rel@wi.example", PlatformRole.RELIABILITY_OPERATOR))
    s = c.get(f"{BASE}/summary")
    assert s.status_code == 200 and s.json()["counts"]["dead_letter"] == 1
    e = c.get(f"{BASE}/events", params={"status": "dead_letter"})
    assert e.status_code == 200
    assert SECRET not in e.text and "acct_secret" not in e.text
    assert e.json()["items"][0]["event_id"] == "evt_dl"


def _stub_step_up(monkeypatch, fail=False):
    """Replace the MFA check and record how it was called (the check itself is covered by the MFA tests)."""
    from app.core.exceptions import UnauthorizedException
    from app.modules.auth import mfa_service

    calls = []

    def fake(db, user, code=None, recovery_code=None, enforce_when_retired=False):
        calls.append({"user": user.id, "code": code, "recovery_code": recovery_code,
                      "enforce_when_retired": enforce_when_retired})
        if fail:
            raise UnauthorizedException("Invalid authenticator code")

    monkeypatch.setattr(mfa_service, "verify_step_up", fake)
    return calls


def test_other_roles_are_refused(db_session, client_for):
    _seed(db_session)
    for i, role in enumerate((PlatformRole.PLATFORM_ADMINISTRATOR, PlatformRole.AUDITOR,
                              PlatformRole.SUPPORT_OPERATOR, PlatformRole.TAX_PUBLISHER)):
        c = client_for(make_super_admin(db_session, f"x{i}@wi.example", role))
        assert c.get(f"{BASE}/summary").status_code == 403, role
        assert c.post(f"{BASE}/events/1/replay").status_code == 403, role


def test_replay_by_reliability_operator_runs_and_is_audited(db_session, client_for, monkeypatch):
    from app.modules.super_admin.models import PlatformAuditLog
    _seed(db_session)
    dl = db_session.query(StripeEvent).filter_by(event_id="evt_dl").one()
    user = make_super_admin(db_session, "rel2@wi.example", PlatformRole.RELIABILITY_OPERATOR)
    c = client_for(user)
    calls = _stub_step_up(monkeypatch)
    r = c.post(f"{BASE}/events/{dl.id}/replay", json={"code": "123456"})
    assert r.status_code == 200, r.text
    assert calls == [{"user": user.id, "code": "123456", "recovery_code": None, "enforce_when_retired": True}]
    db_session.refresh(dl)
    assert dl.status == "processed" and dl.replayed_by == user.id
    assert db_session.query(PlatformAuditLog).filter_by(entity_type="stripe_event", actor_id=user.id).count() == 1


def test_replay_of_processed_event_is_refused(db_session, client_for):
    _seed(db_session)
    ok = db_session.query(StripeEvent).filter_by(event_id="evt_ok").one()
    c = client_for(make_super_admin(db_session, "rel3@wi.example", PlatformRole.RELIABILITY_OPERATOR))
    assert c.post(f"{BASE}/events/{ok.id}/replay").status_code == 400


def test_replay_without_an_authenticator_code_is_refused_and_does_nothing(db_session, client_for, monkeypatch):
    _seed(db_session)
    dl = db_session.query(StripeEvent).filter_by(event_id="evt_dl").one()
    calls = _stub_step_up(monkeypatch)
    c = client_for(make_super_admin(db_session, "rel4@wi.example", PlatformRole.RELIABILITY_OPERATOR))
    r = c.post(f"{BASE}/events/{dl.id}/replay")
    assert r.status_code == 400 and "MFA step-up is required" in r.text
    assert calls == []
    db_session.refresh(dl)
    assert dl.status == "dead_letter" and dl.replayed_by is None


def test_replay_with_a_wrong_code_does_nothing(db_session, client_for, monkeypatch):
    _seed(db_session)
    dl = db_session.query(StripeEvent).filter_by(event_id="evt_dl").one()
    _stub_step_up(monkeypatch, fail=True)
    c = client_for(make_super_admin(db_session, "rel5@wi.example", PlatformRole.RELIABILITY_OPERATOR))
    r = c.post(f"{BASE}/events/{dl.id}/replay", json={"code": "000000"})
    assert r.status_code in (400, 401)
    db_session.refresh(dl)
    assert dl.status == "dead_letter" and dl.replayed_by is None


def test_the_step_up_requirement_is_a_setting(db_session, client_for, monkeypatch):
    from app.config import settings
    _seed(db_session)
    dl = db_session.query(StripeEvent).filter_by(event_id="evt_dl").one()
    monkeypatch.setattr(settings, "WEBHOOK_REPLAY_STEP_UP_REQUIRED", False)
    c = client_for(make_super_admin(db_session, "rel6@wi.example", PlatformRole.RELIABILITY_OPERATOR))
    assert c.post(f"{BASE}/events/{dl.id}/replay").status_code == 200
