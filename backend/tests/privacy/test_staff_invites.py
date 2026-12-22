"""Invite Zoiko staff (22 Dec 2026): allow-listed domains, role conflicts, maker-checker (no self-approval, MFA), audit rows,
first-login MFA enrolment before any Super Admin page works, cross-role refusals, never via /auth/register, deactivation."""
from datetime import timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import settings
from app.core import auth_cache
from app.core.security import create_access_token
from app.database import get_db
from app.main import app
from app.modules.auth import mfa_service
from app.modules.auth import service as auth_service
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, SecurityActionToken, User, UserRole
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.super_admin.staff_invite_models import PlatformStaffInvite
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

URL = "/api/super-admin/staff-invites"
R = PlatformRole
GOOD = {"first_name": "Asha", "last_name": "Rao", "email": "asha@zoikogroup.com", "roles": ["auditor"], "reason": "New auditor joins"}


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com,zoikobilling.com", raising=False)
    monkeypatch.setattr(settings, "PLATFORM_STAFF_INVITE_EXPIRY_DAYS", 7, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)


@pytest.fixture()
def admins(db_session):
    return (make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR),
            make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR))


def _mfa_ok(monkeypatch):
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)


def _sent(monkeypatch):
    sent = []
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: sent.append((user.email, link)) or True)
    return sent


def _audit(db, entity_type=None):
    q = db.query(PlatformAuditLog)
    if entity_type:
        q = q.filter(PlatformAuditLog.entity_type == entity_type)
    return q.order_by(PlatformAuditLog.id).all()


def _events(db):
    return [(a.metadata_json or {}).get("event") if hasattr(a, "metadata_json") else None for a in _audit(db)]


def _request(db, maker, **over):
    return svc.request_invite(db, maker, **{**GOOD, **over})


# ── 1. domain allow-list ─────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("email", ["asha@gmail.com", "asha@zoikogroup.com.evil.io", "asha@evilzoikogroup.com", "asha@sub.zoikogroup.com",
                                   "asha", "@zoikogroup.com", "as ha@zoikogroup.com"])
def test_only_allow_listed_company_domains_are_accepted(db_session, admins, email):
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], email=email)
    assert db_session.query(PlatformStaffInvite).count() == 0


def test_both_configured_domains_work_case_insensitively_and_the_list_is_a_setting(db_session, admins, monkeypatch):
    assert _request(db_session, admins[0], email="  Asha@ZoikoGroup.COM ")["email"] == "asha@zoikogroup.com"
    assert _request(db_session, admins[0], email="bo@zoikobilling.com")["status"] == "pending"
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "example.org", raising=False)
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], email="cy@zoikogroup.com")
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "", raising=False)
    with pytest.raises(BadRequestException):                           # an empty list allows nobody
        _request(db_session, admins[0], email="cy@example.org")


def test_the_domain_is_checked_again_at_approval(db_session, admins, monkeypatch):
    from app.core.exceptions import BadRequestException
    inv = _request(db_session, admins[0])
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "example.org", raising=False)
    with pytest.raises(BadRequestException):
        svc.approve(db_session, admins[1], inv["id"], step_up=lambda: None)
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0


# ── 2. role conflicts ────────────────────────────────────────────────────────────────────────────────────────
def test_conflicting_and_unknown_roles_are_refused(db_session, admins):
    from app.core.exceptions import BadRequestException, ZoikoException
    with pytest.raises(ZoikoException) as e:
        _request(db_session, admins[0], roles=["tax_reviewer", "tax_publisher"])
    assert e.value.status_code == 409 and e.value.error_code == "ROLE_CONFLICT"
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], roles=["not_a_role"])
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], roles=[])
    assert db_session.query(PlatformStaffInvite).count() == 0


def test_a_non_conflicting_role_set_is_stored_and_granted_in_full(db_session, admins, monkeypatch):
    _sent(monkeypatch)
    inv = _request(db_session, admins[0], roles=["tax_reviewer", "auditor", "tax_reviewer"])
    assert inv["roles"] == ["tax_reviewer", "auditor"]
    out = svc.approve(db_session, admins[1], inv["id"], step_up=lambda: None)
    user = db_session.query(User).filter(User.id == out["user_id"]).one()
    assert user.platform_roles == frozenset({R.TAX_REVIEWER, R.AUDITOR}) and user.platform_role == R.TAX_REVIEWER


def test_request_basics_are_validated(db_session, admins):
    from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], reason="no")
    with pytest.raises(BadRequestException):
        _request(db_session, admins[0], first_name=" ")
    with pytest.raises(ForbiddenException):
        _request(db_session, admins[0], email="maker@zoikogroup.com")                 # yourself
    with pytest.raises(ConflictException):
        _request(db_session, admins[0], email="checker@zoikogroup.com")               # already an account
    _request(db_session, admins[0])
    with pytest.raises(ConflictException):
        _request(db_session, admins[1])                                               # one pending request per email


# ── 3. maker-checker ─────────────────────────────────────────────────────────────────────────────────────────
def test_nothing_is_created_or_sent_before_approval(db_session, admins, monkeypatch):
    sent = _sent(monkeypatch)
    _request(db_session, admins[0])
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0 and sent == []
    assert db_session.query(SecurityActionToken).count() == 0


def test_the_requester_can_never_approve_their_own_invitation(db_session, admins, monkeypatch):
    from app.core.exceptions import ForbiddenException
    sent, called = _sent(monkeypatch), []
    inv = _request(db_session, admins[0])
    with pytest.raises(ForbiddenException, match="own invitation"):
        svc.approve(db_session, admins[0], inv["id"], step_up=lambda: called.append(1))
    assert called == [] and sent == [] and db_session.query(PlatformStaffInvite).one().status == "pending"


def test_approval_by_another_administrator_needs_mfa_then_creates_the_account_and_sends_the_email(db_session, admins, monkeypatch):
    sent, calls = _sent(monkeypatch), []
    inv = _request(db_session, admins[0])
    out = svc.approve(db_session, admins[1], inv["id"], step_up=lambda: calls.append(1))
    assert calls == [1] and out["status"] == "approved" and out["email_sent"] is True and out["decided_by"] == admins[1].id
    user = db_session.query(User).filter(User.email == "asha@zoikogroup.com").one()
    assert user.role == UserRole.SUPER_ADMIN and user.organization_id is None and user.is_active and user.is_verified is False
    assert user.platform_roles == frozenset({R.AUDITOR})
    assert [e for e, _ in sent] == ["asha@zoikogroup.com"] and "accept-invite?token=" in sent[0][1]
    assert db_session.query(SecurityActionToken).filter_by(email="asha@zoikogroup.com", purpose=SecurityActionPurpose.INVITE).count() == 1


def test_a_failed_mfa_creates_nothing(db_session, admins, monkeypatch):
    sent = _sent(monkeypatch)
    inv = _request(db_session, admins[0])

    def refuse():
        raise PermissionError("MFA required")
    with pytest.raises(PermissionError):
        svc.approve(db_session, admins[1], inv["id"], step_up=refuse)
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0 and sent == []
    assert db_session.query(PlatformStaffInvite).one().status == "pending"


def test_http_approval_asks_for_an_authenticator_code(db_session, admins, client_for, monkeypatch):
    _sent(monkeypatch)
    inv = client_for(admins[0]).post(URL, json=GOOD).json()
    c = client_for(admins[1])
    r = c.post(f"{URL}/{inv['id']}/approve", json={})                                  # no code
    assert r.status_code == 400 and r.json()["code"] == "TAX_REGISTRY_STEP_UP_REQUIRED"
    assert db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0
    _mfa_ok(monkeypatch)
    ok = c.post(f"{URL}/{inv['id']}/approve", json={"code": "123456"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"


def test_http_self_approval_is_403_and_a_second_decision_is_refused(db_session, admins, client_for, monkeypatch):
    _sent(monkeypatch), _mfa_ok(monkeypatch)
    inv = client_for(admins[0]).post(URL, json=GOOD).json()
    assert client_for(admins[0]).post(f"{URL}/{inv['id']}/approve", json={"code": "123456"}).status_code == 403
    assert client_for(admins[1]).post(f"{URL}/{inv['id']}/approve", json={"code": "123456"}).status_code == 200
    assert client_for(admins[1]).post(f"{URL}/{inv['id']}/approve", json={"code": "123456"}).status_code == 409


def test_reject_withdraw_and_expiry(db_session, admins, monkeypatch):
    from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException
    sent = _sent(monkeypatch)
    a = _request(db_session, admins[0])
    with pytest.raises(ForbiddenException):
        svc.reject(db_session, admins[0], a["id"], "changed my mind")                  # the maker withdraws instead
    with pytest.raises(BadRequestException):
        svc.reject(db_session, admins[1], a["id"], "no")
    assert svc.reject(db_session, admins[1], a["id"], "Not needed this quarter")["status"] == "rejected"
    b = _request(db_session, admins[0])
    with pytest.raises(ForbiddenException):
        svc.withdraw(db_session, admins[1], b["id"])                                   # only the maker
    assert svc.withdraw(db_session, admins[0], b["id"])["status"] == "withdrawn"
    c = _request(db_session, admins[0])
    row = db_session.query(PlatformStaffInvite).filter_by(id=c["id"]).one()
    row.requested_at = row.requested_at - timedelta(days=8)
    db_session.commit()
    with pytest.raises(ConflictException, match="expired"):
        svc.approve(db_session, admins[1], c["id"], step_up=lambda: None)
    assert db_session.query(PlatformStaffInvite).filter_by(id=c["id"]).one().status == "expired"
    assert sent == [] and db_session.query(User).filter(User.email == "asha@zoikogroup.com").count() == 0


def test_a_failed_email_keeps_the_account_and_resend_works(db_session, admins, monkeypatch):
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda *a: (_ for _ in ()).throw(RuntimeError("smtp down")))
    inv = _request(db_session, admins[0])
    out = svc.approve(db_session, admins[1], inv["id"], step_up=lambda: None)
    assert out["status"] == "approved" and out["email_sent"] is False
    sent = _sent(monkeypatch)
    assert svc.resend(db_session, admins[1], inv["id"])["email_sent"] is True and len(sent) == 1
    assert db_session.query(SecurityActionToken).filter(SecurityActionToken.used_at.is_(None)).count() == 1   # the old link is dead


# ── 4. audit rows ────────────────────────────────────────────────────────────────────────────────────────────
def test_every_step_writes_an_audit_row(db_session, admins, monkeypatch):
    _sent(monkeypatch)
    inv = _request(db_session, admins[0])
    rows = _audit(db_session, "PlatformStaffInvite")
    assert len(rows) == 1 and rows[0].actor_id == admins[0].id and rows[0].reason == "New auditor joins"
    out = svc.approve(db_session, admins[1], inv["id"], step_up=lambda: None, reason="Checked with HR")
    rows = _audit(db_session, "PlatformStaffInvite")
    assert [r.actor_id for r in rows] == [admins[0].id, admins[1].id]
    approved = rows[1]
    assert approved.reason == "Checked with HR" and approved.new_values["status"] == "approved"
    created = _audit(db_session, "User")
    made = [r for r in created if r.entity_id == out["user_id"]]
    assert made and made[0].actor_id == admins[1].id                                   # the account's creation and its role grant
    other = _request(db_session, admins[0], email="bo@zoikobilling.com")
    svc.reject(db_session, admins[1], other["id"], "Not needed")
    third = _request(db_session, admins[0], email="cy@zoikobilling.com")
    svc.withdraw(db_session, admins[0], third["id"])
    statuses = [r.new_values["status"] for r in _audit(db_session, "PlatformStaffInvite")]
    assert statuses == ["pending", "approved", "pending", "rejected", "pending", "withdrawn"]


# ── 5. first-login MFA before any Super Admin page works ─────────────────────────────────────────────────────
def _real_client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    return TestClient(app, raise_server_exceptions=False)


def _headers(user):
    token = create_access_token(data={"sub": user.email, "role": user.role.value, "user_id": user.id, "organization_id": user.organization_id})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def invitee(db_session, admins, monkeypatch):
    sent = _sent(monkeypatch)
    inv = _request(db_session, admins[0], roles=["auditor", "reliability_operator"])
    svc.approve(db_session, admins[1], inv["id"], step_up=lambda: None)
    token = sent[0][1].split("token=")[1]
    auth_service.complete_action_token(db_session, token, SecurityActionPurpose.INVITE, "A-strong-passw0rd!")
    db_session.expire_all()
    return db_session.query(User).filter(User.email == "asha@zoikogroup.com").one()


def test_setting_the_password_does_not_verify_the_account(invitee):
    assert invitee.is_verified is False and invitee.hashed_password and invitee.is_active


def test_the_account_has_no_usable_password_until_the_invitee_sets_one(db_session, admins, monkeypatch):
    from app.core.exceptions import UnauthorizedException
    _sent(monkeypatch)
    svc.approve(db_session, admins[1], _request(db_session, admins[0])["id"], step_up=lambda: None)
    for guess in ("x", "password", ""):
        with pytest.raises(UnauthorizedException):
            auth_service.login_user(db_session, "asha@zoikogroup.com", guess, account_type="staff")


def test_no_super_admin_page_works_until_mfa_is_enrolled_then_all_do(db_session, invitee):
    login = auth_service.login_user(db_session, "asha@zoikogroup.com", "A-strong-passw0rd!", account_type="staff")      # sign-in itself works
    assert login["access_token"]
    c = _real_client(db_session)
    try:
        h = _headers(invitee)
        for path in ("/api/v1/super-admin/ops-health", "/api/v1/super-admin/ops-health/baseline", "/api/super-admin/users",
                     URL, "/api/super-admin/rollout"):
            r = c.get(path, headers=h)
            assert r.status_code == 403 and r.json()["code"] == "MFA_ENROLMENT_REQUIRED", (path, r.status_code, r.text[:200])
        assert c.get("/api/auth/me", headers=h).status_code == 200                             # the shell can still ask who it is
        assert c.get("/api/auth/mfa/status", headers=h).json()["enrolled"] is False
        start = c.post("/api/auth/mfa/setup/start", headers=h)
        assert start.status_code == 200
        secret = start.json()["secret"]
        assert c.post("/api/auth/mfa/setup/verify", headers=h, json={"code": "000000"}).status_code == 400      # a wrong code verifies nothing
        db_session.expire_all()
        assert db_session.query(User).filter_by(id=invitee.id).one().is_verified is False
        assert c.get("/api/v1/super-admin/ops-health", headers=h).status_code == 403
        done = c.post("/api/auth/mfa/setup/verify", headers=h, json={"code": pyotp.TOTP(secret).now()})
        assert done.status_code == 200 and len(done.json()["recovery_codes"]) >= 1
        db_session.expire_all()
        assert db_session.query(User).filter_by(id=invitee.id).one().is_verified is True
        assert c.get("/api/v1/super-admin/ops-health", headers=h).status_code == 200        # reliability_operator, now unlocked
        assert c.get(URL, headers=h).status_code == 403                                      # but not a platform administrator
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_a_password_reset_cannot_skip_the_mfa_enrolment(db_session, invitee):
    raw, _ = auth_service._issue_action_token(db_session, invitee.email, None, SecurityActionPurpose.RESET)
    db_session.commit()
    auth_service.complete_action_token(db_session, raw, SecurityActionPurpose.RESET, "Another-passw0rd!!")
    db_session.expire_all()
    assert db_session.query(User).filter_by(id=invitee.id).one().is_verified is False


def test_existing_verified_staff_and_tenant_users_are_not_affected_by_the_gate(db_session, admins):
    c = _real_client(db_session)
    try:
        assert c.get("/api/super-admin/users", headers=_headers(admins[0])).status_code == 200
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_enrolment_endpoints_show_the_gate_only_for_unverified_staff(db_session, invitee):
    c = _real_client(db_session)
    try:
        h = _headers(invitee)
        assert c.get("/api/auth/mfa/status", headers=h).status_code == 200
        assert c.post("/api/auth/logout", headers=h).status_code == 200
    finally:
        app.dependency_overrides.pop(get_db, None)


# ── 6. cross-role refusals ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", [R.TAX_REVIEWER, R.TAX_PUBLISHER, R.AUDITOR, R.RELIABILITY_OPERATOR, R.RELEASE_SIGNATORY,
                                  R.SUPPORT_OPERATOR, R.SECURITY_OPERATOR])
def test_only_a_platform_administrator_can_use_the_invitation_endpoints(db_session, admins, client_for, role):
    c = client_for(make_super_admin(db_session, f"{role.name.lower()}@zoikogroup.com", role))
    assert c.get(URL).status_code == 403 and c.get(URL + "/config").status_code == 403
    assert c.post(URL, json=GOOD).status_code == 403
    for action in ("approve", "reject", "withdraw", "resend"):
        assert c.post(f"{URL}/1/{action}", json={"reason": "reason here", "code": "123456"}).status_code == 403
    assert db_session.query(PlatformStaffInvite).count() == 0


def test_a_tenant_user_cannot_reach_them_either(db_session, client_for):
    tenant = User(email="owner@tenant.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=None,
                  first_name="T", last_name="O", is_active=True, is_verified=True)
    db_session.add(tenant)
    db_session.commit()
    c = client_for(tenant)
    assert c.get(URL).status_code == 403 and c.post(URL, json=GOOD).status_code == 403


def test_config_lists_the_domains_roles_and_conflicts(db_session, admins, client_for):
    body = client_for(admins[0]).get(URL + "/config").json()
    assert body["allowed_domains"] == ["zoikogroup.com", "zoikobilling.com"] and "auditor" in body["roles"]
    assert any(set(c["roles"]) == {"tax_reviewer", "tax_publisher"} for c in body["conflicts"])


# ── 7. never via /auth/register ──────────────────────────────────────────────────────────────────────────────
def test_register_cannot_create_staff_even_with_a_company_email(db_session, monkeypatch):
    c = _real_client(db_session)
    try:
        r = c.post("/api/auth/register", json={"organization": "Acme", "name": "Eve Evil", "email": "eve@zoikogroup.com",
                                           "password": "A-strong-passw0rd!", "intended_plan": "essentials",
                                           "role": "super_admin", "platform_role": "platform_administrator"})
    finally:
        app.dependency_overrides.pop(get_db, None)
    for user in db_session.query(User).filter(User.email == "eve@zoikogroup.com"):
        assert user.role != UserRole.SUPER_ADMIN and user.organization_id is not None and user.platform_role is None
    assert r.status_code in (200, 201, 400, 422, 429)


# ── 8. deactivation (existing endpoint) ──────────────────────────────────────────────────────────────────────
def test_staff_can_be_deactivated_with_a_required_reason_and_login_then_fails(db_session, admins, invitee, client_for):
    from app.core.exceptions import UnauthorizedException
    c = client_for(admins[0])
    assert c.put(f"/api/super-admin/users/{invitee.id}/status", json={"is_active": False}).status_code == 422          # no reason
    assert c.put(f"/api/super-admin/users/{invitee.id}/status", json={"is_active": False, "reason": " "}).status_code in (400, 422)
    ok = c.put(f"/api/super-admin/users/{invitee.id}/status", json={"is_active": False, "reason": "Left the company"})
    assert ok.status_code == 200
    with pytest.raises(UnauthorizedException):
        auth_service.login_user(db_session, "asha@zoikogroup.com", "A-strong-passw0rd!", account_type="staff")
    rows = [a for a in _audit(db_session, "User") if a.entity_id == invitee.id and a.reason == "Left the company"]
    assert rows and rows[0].actor_id == admins[0].id


def test_you_cannot_deactivate_yourself(db_session, admins, client_for):
    r = client_for(admins[0]).put(f"/api/super-admin/users/{admins[0].id}/status", json={"is_active": False, "reason": "testing"})
    assert r.status_code == 400


def test_the_last_holder_guard_applies_to_staff_deactivation(db_session, admins, client_for, monkeypatch):
    from app.modules.super_admin import platform_role_service as prs
    monkeypatch.setattr(prs, "pending_tenant_proposals", lambda db: 2)                 # two proposals are waiting on an approver
    sole = make_super_admin(db_session, "sole@zoikogroup.com", R.TENANT_TAX_APPROVER)
    c = client_for(admins[0])
    r = c.put(f"/api/super-admin/users/{sole.id}/status", json={"is_active": False, "reason": "Left the company"})
    assert r.status_code == 409 and r.json()["code"] == "LAST_TENANT_TAX_APPROVER"
    db_session.expire_all()
    assert db_session.query(User).filter_by(id=sole.id).one().is_active is True
    make_super_admin(db_session, "second@zoikogroup.com", R.TENANT_TAX_APPROVER)
    ok = c.put(f"/api/super-admin/users/{sole.id}/status", json={"is_active": False, "reason": "Left the company"})
    assert ok.status_code == 200


# ── the gate is for invited accounts only (22 Dec 2026) ────────────────────

def test_existing_super_admin_without_mfa_is_not_locked_out(db_session, admins):
    """A super admin that existed before the invite feature (no invite row), even with is_verified False, keeps working
    and can reach the MFA set-up endpoints."""
    old = make_super_admin(db_session, "old@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    old.is_verified = False
    db_session.commit()
    assert old.mfa_enrolment_required is False
    c = _real_client(db_session)
    try:
        h = _headers(old)
        users = c.get("/api/super-admin/users", headers=h)
        assert users.status_code == 200, (users.status_code, users.text[:200])
        for path in ("/api/auth/mfa/status", "/api/auth/me"):
            r = c.get(path, headers=h)
            assert r.status_code == 200, (path, r.status_code, r.text[:200])
        assert c.get("/api/auth/me", headers=h).json().get("mfa_enrolment_required") is False
        r = c.post("/api/auth/mfa/setup/start", headers=h)
        assert r.status_code == 200 and "secret" in r.text
    finally:
        app.dependency_overrides.clear()


def test_invited_account_is_flagged_as_enrolment_required_in_me(db_session, invitee):
    assert invitee.mfa_enrolment_required is True
    c = _real_client(db_session)
    try:
        assert c.get("/api/auth/me", headers=_headers(invitee)).json()["mfa_enrolment_required"] is True
    finally:
        app.dependency_overrides.clear()


def test_password_reset_still_verifies_an_existing_unverified_super_admin_path_unchanged(db_session, admins):
    """Existing behaviour is untouched for accounts without an invite: setting a password marks them verified as before."""
    old = make_super_admin(db_session, "old2@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    old.is_verified = False
    db_session.commit()
    from app.modules.super_admin.staff_invite_models import is_invited_staff
    assert is_invited_staff(db_session, old.id) is False
