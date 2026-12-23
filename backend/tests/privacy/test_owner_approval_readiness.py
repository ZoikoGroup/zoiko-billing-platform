"""Owner approval (24 Dec 2026): why the owner could not approve, and how the app now says so.

Root cause found while diagnosing: a Super Admin with NO platform role is a full Platform Administrator everywhere else (NULL = full
access), but the owner-bootstrap count only looked for an explicit platform_administrator role. A legacy owner was therefore never
"the only Platform Administrator", and a legacy second admin was never counted. Both are fixed and pinned here.

Also here: each of the five rules refuses with its OWN error code, the read-only readiness endpoint, MFA_NOT_ENROLLED, and that the
approver is always the STAFF account (a tenant account with the same email changes nothing)."""
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.core import auth_cache
from app.core.exceptions import ZoikoException
from app.modules.auth.models import PlatformRole as R, User, UserRole
from app.modules.super_admin import owner_bootstrap as ob
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

OWNER = "owner@zoikogroup.com"
URL = "/api/super-admin/staff-invites"
READY = "/api/super-admin/approvals/readiness"
INVITE = {"first_name": "Asha", "last_name": "Rao", "email": "asha@zoikogroup.com", "roles": ["auditor"], "reason": "New auditor joins"}


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", OWNER, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    from app.modules.auth import service as auth_service
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: True)


def _mfa_ok(monkeypatch):
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)


def _own_invite(db, actor):
    return svc.request_invite(db, actor, **INVITE)["id"]


def _code(resp):
    return resp.json().get("code") or resp.json().get("error_code")


# ── the bug: a legacy account with no platform role ─────────────────────────────────────────────────────────────
def test_legacy_owner_with_no_platform_role_is_the_sole_administrator(db_session):
    owner = make_super_admin(db_session, OWNER, None)
    assert ob.applies(db_session, owner) is True
    out = svc.approve(db_session, owner, _own_invite(db_session, owner), step_up=lambda: None, reason="Bootstrapping the first colleague",
                      owner_self_approve=True)
    assert out["status"] == "approved"


def test_a_legacy_second_admin_with_no_platform_role_counts_and_turns_the_bootstrap_off(db_session):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    other = make_super_admin(db_session, "info@zoikogroup.com", None)                  # legacy: full access, no explicit role
    assert ob.applies(db_session, owner) is False
    with pytest.raises(ZoikoException) as e:
        svc.approve(db_session, owner, _own_invite(db_session, owner), step_up=lambda: None, owner_self_approve=True)
    assert e.value.error_code == "OWNER_BOOTSTRAP_OTHER_ADMIN_ACTIVE" and e.value.status_code == 403
    other.is_active = False                                                            # deactivate it: the bootstrap is back on
    db_session.commit()
    assert ob.applies(db_session, owner) is True


# ── (a)-(e): each refusal has its own code and says what to do ───────────────────────────────────────────────────
def test_a_owner_setting_not_configured(db_session, client_for, monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "", raising=False)
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    c = client_for(owner)
    inv = c.post(URL, json=INVITE).json()
    r = c.post(f"{URL}/{inv['id']}/approve", json={"owner_self_approve": True, "reason": "bootstrap please"})
    assert r.status_code == 403 and _code(r) == "OWNER_BOOTSTRAP_NOT_CONFIGURED"
    assert "PLATFORM_OWNER_EMAIL" in r.json()["message"]


def test_b_not_the_owner(db_session, client_for):
    make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    someone = make_super_admin(db_session, "someone@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    other = make_super_admin(db_session, "x@zoikogroup.com", R.AUDITOR)                  # keeps "someone" from being alone: irrelevant to (b)
    c = client_for(someone)
    inv = c.post(URL, json=INVITE).json()
    r = c.post(f"{URL}/{inv['id']}/approve", json={"owner_self_approve": True, "reason": "bootstrap please"})
    assert r.status_code == 403 and _code(r) == "OWNER_BOOTSTRAP_NOT_OWNER"
    assert other is not None


def test_c_another_administrator_is_active(db_session, client_for):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    make_super_admin(db_session, "info@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    c = client_for(owner)
    inv = c.post(URL, json=INVITE).json()
    r = c.post(f"{URL}/{inv['id']}/approve", json={"owner_self_approve": True, "reason": "bootstrap please"})
    assert r.status_code == 403 and _code(r) == "OWNER_BOOTSTRAP_OTHER_ADMIN_ACTIVE"


def test_d_a_tax_role_is_never_self_granted_even_by_the_owner(db_session):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    with pytest.raises(ZoikoException) as e:
        prs.assign_roles(db_session, owner, owner, [R.PLATFORM_ADMINISTRATOR, R.TAX_REVIEWER], reason="please", step_up=lambda: None,
                         owner_self_approve=True)
    assert e.value.error_code == "OWNER_BOOTSTRAP_TAX_ROLE" and e.value.status_code == 403


def test_e_mfa_not_set_up_has_its_own_code(db_session, client_for, monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    c = client_for(owner)
    inv = c.post(URL, json=INVITE).json()
    r = c.post(f"{URL}/{inv['id']}/approve", json={"owner_self_approve": True, "reason": "bootstrap please", "code": "123456"})
    assert r.status_code == 400 and _code(r) == "MFA_NOT_ENROLLED" and "Set up MFA first" in r.json()["message"]
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0       # nothing was created


def test_the_owner_approves_over_http_when_everything_passes_and_it_is_audited(db_session, client_for, monkeypatch):
    _mfa_ok(monkeypatch)
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    c = client_for(owner)
    inv = c.post(URL, json=INVITE).json()
    first = c.post(f"{URL}/{inv['id']}/approve", json={"code": "123456"})                    # no confirmation yet
    assert first.status_code == 409 and _code(first) == "OWNER_SELF_APPROVAL_CONFIRMATION_REQUIRED"
    ok = c.post(f"{URL}/{inv['id']}/approve", json={"code": "123456", "owner_self_approve": True, "reason": "bootstrap please"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    events = [(a.metadata_ or {}).get("event") for a in db_session.query(PlatformAuditLog).all()]
    assert ob.EVENT in events


# ── staff / tenant split: the approver is the STAFF account ──────────────────────────────────────────────────────
def test_a_tenant_account_with_the_owners_email_changes_nothing(db_session):
    from app.core.security import hash_password
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    db_session.add(User(email=OWNER.upper(), hashed_password=hash_password("x" * 20), role=UserRole.ORG_ADMIN, organization_id=None,
                        first_name="T", last_name="A", is_active=True, is_verified=True))
    db_session.commit()
    tenant = db_session.query(User).filter(User.role == UserRole.ORG_ADMIN).one()
    assert ob.is_owner(tenant) is False and ob.is_owner(owner) is True              # only the staff account is the owner
    assert [u.id for u in ob.active_platform_administrators(db_session)] == [owner.id]


def test_the_invite_and_the_approval_are_bound_to_the_staff_ids(db_session):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    inv_id = _own_invite(db_session, owner)
    out = svc.approve(db_session, owner, inv_id, step_up=lambda: None, reason="Bootstrapping the first colleague", owner_self_approve=True)
    created = db_session.query(User).filter(User.email == "asha@zoikogroup.com").one()
    assert created.role == UserRole.SUPER_ADMIN and out["user_id"] == created.id
    assert out["requested_by"] == owner.id and out["decided_by"] == owner.id


# ── the read-only readiness endpoint ─────────────────────────────────────────────────────────────────────────────
def test_readiness_needs_a_staff_session(db_session, client_for):
    from app.core.security import hash_password
    tenant = User(email="t@acme.example", hashed_password=hash_password("x" * 20), role=UserRole.ORG_ADMIN, organization_id=None,
                  first_name="T", last_name="A", is_active=True, is_verified=True)
    db_session.add(tenant)
    db_session.commit()
    assert client_for(tenant).get(READY).status_code == 403


def test_readiness_all_green_and_it_never_returns_the_owner_email(db_session, client_for, monkeypatch):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    monkeypatch.setattr("app.modules.auth.mfa_service.is_mfa_enabled", lambda db, uid: True)
    r = client_for(owner).get(READY)
    body = r.json()
    assert r.status_code == 200
    assert body["owner_email_configured"] is True and body["you_are_owner"] is True and body["mfa_enrolled"] is True
    assert body["bootstrap_applies"] is True and body["active_platform_admins_count"] == 1 and body["other_active_platform_admins"] == []
    assert OWNER not in r.text
    assert all(c["ok"] for c in body["checks"])


def test_readiness_names_the_other_administrators_and_the_missing_mfa_and_lists_waiting_invites(db_session, client_for, monkeypatch):
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    info = make_super_admin(db_session, "info@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    svc.request_invite(db_session, owner, **{**INVITE, "roles": ["platform_administrator"]})
    body = client_for(owner).get(READY).json()
    assert body["bootstrap_applies"] is False and body["active_platform_admins_count"] == 2
    assert [a["email"] for a in body["other_active_platform_admins"]] == [info.email]
    by = {c["key"]: c for c in body["checks"]}
    assert by["only_platform_administrator"]["ok"] is False and info.email in by["only_platform_administrator"]["message"]
    assert by["mfa_enrolled"]["ok"] is False and "Set up MFA first" in by["mfa_enrolled"]["message"]
    inv = body["pending_invites"][0]
    assert inv["requested_by_you"] is True and inv["gives_platform_administrator"] is True and inv["you_can_approve"] is False


def test_readiness_when_the_setting_is_off_says_so_and_changes_no_data(db_session, client_for, monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_OWNER_EMAIL", "", raising=False)
    owner = make_super_admin(db_session, OWNER, R.PLATFORM_ADMINISTRATOR)
    before = (db_session.query(User).count(), db_session.query(PlatformAuditLog).count())
    body = client_for(owner).get(READY).json()
    assert body["owner_email_configured"] is False and body["you_are_owner"] is False and body["bootstrap_applies"] is False
    assert "PLATFORM_OWNER_EMAIL" in body["checks"][0]["message"]
    assert (db_session.query(User).count(), db_session.query(PlatformAuditLog).count()) == before
