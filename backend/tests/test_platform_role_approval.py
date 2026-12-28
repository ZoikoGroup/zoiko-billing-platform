"""Two-person approval of sensitive platform-role grants (24 Dec 2026).

Granting platform_administrator, tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory (or changing a signatory's
gates) or security_operator is held for a DIFFERENT active Platform Administrator; other grants and every removal apply at once. A
mixed save applies the non-sensitive part now and holds the rest. The proposer and the person who gets the roles cannot approve;
rejecting needs a reason; only the proposer withdraws; every step is audited; approvers are emailed through background tasks.

Runs on PostgreSQL when BILLING_DATABASE_URL points at one (one connection, savepoints, rolled back after each test), otherwise on
an in-memory SQLite database."""
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.core.dependencies import get_current_user
from app.core.mfa_crypto import encrypt_secret
from app.database import Base, get_db
from app.main import app
from app.modules.auth.models import PlatformRole as R, SuperAdminMFA, User, UserRole
from app.modules.super_admin import role_change_service as rcs
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.super_admin.role_change_models import PlatformRoleChangeRequest
from app.modules.tax import certification_service as cs

ROLES_URL = "/api/super-admin/users/{}/platform-roles"
ONE_ROLE_URL = "/api/super-admin/users/{}/platform-role"
CHANGES = "/api/super-admin/platform-role-changes"


@pytest.fixture()
def db():
    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, expire_on_commit=False, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


@pytest.fixture(autouse=True)
def _no_code_needed(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setattr(settings, "MFA_STEP_UP_BYPASS", False)


@pytest.fixture(autouse=True)
def mails(monkeypatch):    # never a real send: record what would be queued
    sent = []
    monkeypatch.setattr("app.modules.notifications.service.dispatch_email",
                        lambda **k: sent.append((k["template_id"], k["recipient_email"], k["background_tasks"] is not None)))
    return sent


def _sa(db, email, *roles):
    u = User(email=email, hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None, first_name=email.split("@")[0].title(),
             last_name="Staff", is_active=True, is_verified=True, platform_role=roles[0] if roles else None)
    db.add(u)
    db.commit()
    if len(roles) > 1:
        from app.modules.auth.models import UserPlatformRole

        for r in roles:
            db.add(UserPlatformRole(user_id=u.id, platform_role=r))
        db.commit()
        db.expire(u, ["platform_role_links"])
    return u


@pytest.fixture()
def people(db):
    return {"a": _sa(db, "ada@approve.example", R.PLATFORM_ADMINISTRATOR), "b": _sa(db, "ben@approve.example", R.PLATFORM_ADMINISTRATOR),
            "c": _sa(db, "cy@approve.example", R.PLATFORM_ADMINISTRATOR), "t": _sa(db, "tess@approve.example", R.AUDITOR)}


@pytest.fixture()
def as_user(db):
    def _make(user):
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app, raise_server_exceptions=False)
    yield _make
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def roles_of(db, user):
    db.expire_all()
    return {r.value for r in db.query(User).filter(User.id == user.id).one().platform_roles}


def events(db, kind):
    return [r for r in db.query(PlatformAuditLog).all() if (r.metadata_ or {}).get("kind") == kind]


# ── what pends and what applies ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("role", ["platform_administrator", "tax_reviewer", "tax_publisher", "tenant_tax_approver",
                                  "release_signatory", "security_operator"])
def test_each_sensitive_grant_is_held_and_nothing_changes(db, people, as_user, mails, role):
    r = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", role], "reason": "covering"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] is False and body["pending"]["grant_roles"] == [role]
    assert body["message"].startswith("Change sent for approval: ") and "Ben Staff" in body["message"] and "Cy Staff" in body["message"]
    assert roles_of(db, people["t"]) == {"auditor"}
    req = db.query(PlatformRoleChangeRequest).one()
    assert (req.status, req.requested_by, req.target_user_id, req.reason) == ("pending", people["a"].id, people["t"].id, "covering")
    [ev] = events(db, "platform_role_change_requested")
    assert ev.entity_type == "PlatformRoleChangeRequest" and ev.entity_id == req.id and ev.actor_id == people["a"].id
    assert events(db, "platform_role_change") == []                                   # no role was changed
    assert sorted(m[1] for m in mails) == ["ben@approve.example", "cy@approve.example"]   # approvers only, never proposer/target
    assert all(m[0] == "ZB-SEC-020" and m[2] for m in mails)                            # queued on the background tasks


@pytest.mark.parametrize("role", ["support_operator", "reliability_operator", "finance_readonly"])
def test_a_non_sensitive_grant_applies_at_once(db, people, as_user, mails, role):
    r = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", role]})
    assert r.status_code == 200 and r.json()["applied"] is True and r.json()["pending"] is None
    assert r.json()["message"] == "Roles saved for tess@approve.example."
    assert roles_of(db, people["t"]) == {"auditor", role}
    assert db.query(PlatformRoleChangeRequest).count() == 0 and mails == []
    assert len(events(db, "platform_role_change")) == 1


def test_granting_auditor_applies_at_once(db, people, as_user):
    t = _sa(db, "sam@approve.example", R.SUPPORT_OPERATOR)
    assert as_user(people["a"]).put(ROLES_URL.format(t.id), json={"roles": ["support_operator", "auditor"]}).json()["applied"] is True
    assert roles_of(db, t) == {"support_operator", "auditor"}


@pytest.mark.parametrize("held", [R.TAX_PUBLISHER, R.SECURITY_OPERATOR, R.PLATFORM_ADMINISTRATOR, R.RELEASE_SIGNATORY])
def test_every_removal_applies_at_once(db, people, as_user, held):
    t = _sa(db, "rita@approve.example", R.AUDITOR, held)
    r = as_user(people["a"]).put(ROLES_URL.format(t.id), json={"roles": ["auditor"]})
    assert r.status_code == 200 and r.json()["applied"] is True and r.json()["pending"] is None
    assert roles_of(db, t) == {"auditor"}


def test_a_mixed_change_applies_the_plain_part_and_holds_the_sensitive_part(db, people, as_user, mails):
    t = _sa(db, "max@approve.example", R.AUDITOR, R.SUPPORT_OPERATOR)
    r = as_user(people["a"]).put(ROLES_URL.format(t.id),
                                 json={"roles": ["auditor", "finance_readonly", "tax_publisher"], "reason": "month end"})
    body = r.json()
    assert r.status_code == 200 and body["applied"] is True and body["held_roles"] == ["tax_publisher"]
    assert body["message"].startswith("Roles saved for max@approve.example. Adding tax_publisher needs approval: sent for approval,")
    assert roles_of(db, t) == {"auditor", "finance_readonly"}                       # support removed, finance added, now
    assert body["pending"]["grant_roles"] == ["tax_publisher"] and body["pending"]["remove_on_approval"] == []
    [applied] = events(db, "platform_role_change")
    assert applied.metadata_["added"] == ["finance_readonly"] and applied.metadata_["removed"] == ["support_operator"]
    [held] = events(db, "platform_role_change_requested")
    assert held.metadata_["request_id"] == body["pending"]["id"]


def test_a_grant_that_replaces_every_role_keeps_the_old_ones_until_approval(db, people, as_user):
    t = _sa(db, "sue@approve.example", R.SUPPORT_OPERATOR)
    r = as_user(people["a"]).put(ONE_ROLE_URL.format(t.id), params={"platform_role": "tenant_tax_approver"})
    assert r.status_code == 200 and r.json()["applied"] is False
    assert roles_of(db, t) == {"support_operator"}                                   # never left with no role (= full admin)
    req = db.query(PlatformRoleChangeRequest).one()
    assert req.grant_roles == ["tenant_tax_approver"] and req.remove_on_approval == ["support_operator"]
    assert as_user(people["b"]).post(f"{CHANGES}/{req.id}/approve").status_code == 200
    assert roles_of(db, t) == {"tenant_tax_approver"}


def test_a_gate_change_is_held_and_the_approval_sets_the_gates(db, people, as_user):
    t = _sa(db, "gil@approve.example", R.RELEASE_SIGNATORY)
    cs.set_signatory_gates(db, people["a"], t, ["G1"])
    r = as_user(people["a"]).put(ROLES_URL.format(t.id), json={"roles": ["release_signatory"], "gates": ["G1", "G3"]})
    assert r.status_code == 200 and r.json()["applied"] is False and r.json()["pending"]["gates"] == ["G1", "G3"]
    assert cs.assigned_gates(db, t.id) == ["G1"]
    assert as_user(people["b"]).post(f"{CHANGES}/{r.json()['pending']['id']}/approve").status_code == 200
    assert cs.assigned_gates(db, t.id) == ["G1", "G3"]


def test_the_same_gates_are_not_a_change(db, people, as_user):
    t = _sa(db, "hal@approve.example", R.RELEASE_SIGNATORY)
    cs.set_signatory_gates(db, people["a"], t, ["G2"])
    r = as_user(people["a"]).put(ROLES_URL.format(t.id), json={"roles": ["release_signatory", "auditor"], "gates": ["G2"]})
    assert r.json()["applied"] is True and r.json()["pending"] is None


# ── who may decide ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_proposer_cannot_approve_and_a_different_administrator_can(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tax_reviewer"]}).json()["pending"]
    r = as_user(people["a"]).post(f"{CHANGES}/{pending['id']}/approve")
    assert r.status_code == 403 and "You proposed this change" in r.text
    assert roles_of(db, people["t"]) == {"auditor"}
    r = as_user(people["c"]).post(f"{CHANGES}/{pending['id']}/approve", json={"reason": "agreed"})
    assert r.status_code == 200, r.text
    assert roles_of(db, people["t"]) == {"auditor", "tax_reviewer"}
    req = db.query(PlatformRoleChangeRequest).one()
    assert (req.status, req.decided_by, req.decision_reason) == ("approved", people["c"].id, "agreed")
    [ok] = events(db, "platform_role_change_approved")
    assert ok.actor_id == people["c"].id and ok.metadata_["approved_by"] == people["c"].id
    [applied] = events(db, "platform_role_change")
    assert applied.actor_id == people["c"].id and applied.metadata_["added"] == ["tax_reviewer"] and applied.metadata_["step_up"] is True


def test_the_person_who_gets_the_roles_cannot_approve_their_own_change(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["b"].id),
                                       json={"roles": ["platform_administrator", "security_operator"]}).json()["pending"]
    assert [a["email"] for a in pending["approvers"]] == ["cy@approve.example"]       # not Ada (proposer), not Ben (target)
    r = as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/approve")
    assert r.status_code == 403 and "gives roles to you" in r.text
    assert as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/reject", json={"reason": "not me"}).status_code == 403
    assert roles_of(db, people["b"]) == {"platform_administrator"}


def test_a_non_administrator_cannot_decide(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tax_reviewer"]}).json()["pending"]
    sec = _sa(db, "sec@approve.example", R.SECURITY_OPERATOR)
    assert as_user(sec).post(f"{CHANGES}/{pending['id']}/approve").status_code == 403
    assert as_user(people["t"]).post(f"{CHANGES}/{pending['id']}/approve").status_code == 403


def test_reject_needs_a_reason_and_changes_nothing(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tax_publisher"]}).json()["pending"]
    url = f"{CHANGES}/{pending['id']}/reject"
    assert as_user(people["b"]).post(url, json={}).status_code == 422
    r = as_user(people["b"]).post(url, json={"reason": " no "})
    assert r.status_code == 400 and "at least 5 characters" in r.text
    assert as_user(people["a"]).post(url, json={"reason": "my own request"}).status_code == 403      # the proposer withdraws instead
    r = as_user(people["b"]).post(url, json={"reason": "Not agreed with finance"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert roles_of(db, people["t"]) == {"auditor"}
    [ev] = events(db, "platform_role_change_rejected")
    assert ev.reason == "Not agreed with finance" and ev.actor_id == people["b"].id
    assert as_user(people["c"]).post(f"{CHANGES}/{pending['id']}/approve").status_code == 409        # decided


def test_only_the_proposer_withdraws_and_a_withdrawn_change_cannot_be_approved(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "security_operator"]}).json()["pending"]
    assert as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/withdraw").status_code == 403
    r = as_user(people["a"]).post(f"{CHANGES}/{pending['id']}/withdraw")
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    assert len(events(db, "platform_role_change_withdrawn")) == 1
    assert as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/approve").status_code == 409
    assert roles_of(db, people["t"]) == {"auditor"}
    # after a withdraw a new proposal may be made
    assert as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "security_operator"]}).status_code == 200


def test_one_held_change_per_person_but_plain_changes_still_apply(db, people, as_user):
    c = as_user(people["a"])
    assert c.put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tax_reviewer"]}).status_code == 200
    r = c.put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tenant_tax_approver"]})
    assert r.status_code == 409 and "ROLE_CHANGE_PENDING" in r.text
    assert c.put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "finance_readonly"]}).json()["applied"] is True
    assert roles_of(db, people["t"]) == {"auditor", "finance_readonly"}


def test_rules_that_stay(db, people, as_user):
    c = as_user(people["a"])
    r = c.put(ROLES_URL.format(people["t"].id), json={"roles": ["tax_reviewer", "tax_publisher"]})
    assert r.status_code == 409 and "ROLE_CONFLICT" in r.text                  # Reviewer + Publisher
    r = c.put(ROLES_URL.format(people["a"].id), json={"roles": ["platform_administrator", "tax_reviewer"]})
    assert r.status_code == 403 and "yourself" in r.text                                        # never self-granted
    assert db.query(PlatformRoleChangeRequest).count() == 0


def test_approval_needs_a_fresh_code_when_mfa_is_on(db, people, as_user, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    secret = pyotp.random_base32()
    db.add(SuperAdminMFA(user_id=people["b"].id, secret_encrypted=encrypt_secret(secret), is_enabled=True))
    db.add(SuperAdminMFA(user_id=people["a"].id, secret_encrypted=encrypt_secret(pyotp.random_base32()), is_enabled=True))
    db.commit()
    monkeypatch.setattr(rcs.prs, "SENSITIVE_ROLES", frozenset())                       # the proposal itself needs no code here
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "security_operator"]}).json()["pending"]
    r = as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/approve")
    assert r.status_code == 400 and "step-up is required" in r.text
    assert roles_of(db, people["t"]) == {"auditor"}
    r = as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/approve", json={"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200, r.text
    assert roles_of(db, people["t"]) == {"auditor", "security_operator"}


def test_with_mfa_off_the_approval_skips_the_code_and_says_so_in_the_audit(db, people, as_user, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", False)
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "security_operator"]}).json()["pending"]
    assert as_user(people["b"]).post(f"{CHANGES}/{pending['id']}/approve").status_code == 200
    assert any((r.metadata_ or {}).get("step_up_action") == "tax_registry_decision" for r in db.query(PlatformAuditLog).all())


# ── where it shows ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_list_the_role_page_and_who_can_approve_show_the_held_change(db, people, as_user):
    pending = as_user(people["a"]).put(ROLES_URL.format(people["t"].id), json={"roles": ["auditor", "tax_publisher"]}).json()["pending"]
    listed = as_user(people["b"]).get(CHANGES).json()["changes"]
    assert [(c["id"], c["you_can_decide"], c["requested_by_you"]) for c in listed] == [(pending["id"], True, False)]
    mine = as_user(people["a"]).get(CHANGES).json()["changes"][0]
    assert mine["requested_by_you"] is True and mine["you_can_decide"] is False
    one = as_user(people["b"]).get(ONE_ROLE_URL.format(people["t"].id)).json()
    assert one["pending_change"]["grant_roles"] == ["tax_publisher"]
    ready = as_user(people["a"]).get("/api/super-admin/approvals/readiness").json()
    [held] = ready["pending_role_changes"]
    assert held["target_email"] == "tess@approve.example" and held["requested_by_you"] is True
    assert sorted(a["email"] for a in held["approvers"]) == ["ben@approve.example", "cy@approve.example"]
    assert as_user(people["b"]).get(CHANGES, params={"status": "approved"}).json()["changes"] == []


def test_the_new_notice_renders_and_is_in_the_catalogue():
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY
    from app.modules.notifications.templates.zb_sec import RENDERERS

    subject, html = RENDERERS["ZB-SEC-020"]({"recipient_first_name": "Ben", "target_label": "Tess (t@x)", "change_summary": "adds tax_publisher",
                                             "proposer_label": "Ada (a@x)"})
    assert subject == TEMPLATE_REGISTRY["ZB-SEC-020"].subject and "adds tax_publisher" in html and "Review the change" in html
