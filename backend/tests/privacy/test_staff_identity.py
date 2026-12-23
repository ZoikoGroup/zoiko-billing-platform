"""Separate Zoiko staff identity (22 Dec 2026). One email may have ONE tenant account AND ONE staff account.
Each signs in only on its own page with its own password; links and tokens belong to one account; the staff invite no
longer collides with a tenant account but still refuses an existing staff account."""
import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.core import auth_cache
from app.core.dependencies import get_organization_id
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.database import get_db
from app.main import app
from app.modules.auth import mfa_service
from app.modules.auth import service as auth_service
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, SecurityActionToken, User, UserRole
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin  # noqa: F401

pytestmark = pytest.mark.usefixtures("background_session_on_test_db")   # the pipeline's own session must see the test's rows

EMAIL = "dual@zoikogroup.com"
TENANT_PW, STAFF_PW = "Tenant-pass-123!", "Staff-pass-456!"
R = PlatformRole


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)
    monkeypatch.setattr(settings, "PLATFORM_STAFF_INVITE_EXPIRY_DAYS", 7, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    yield
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def both(db_session):
    org = make_organization(db_session, code="DUAL")
    tenant = User(email=EMAIL, hashed_password=hash_password(TENANT_PW), role=UserRole.ORG_ADMIN, organization_id=org.id,
                  first_name="T", last_name="One", is_active=True, is_verified=True)
    staff = User(email=EMAIL, hashed_password=hash_password(STAFF_PW), role=UserRole.SUPER_ADMIN, organization_id=None,
                 first_name="S", last_name="One", is_active=True, is_verified=True, platform_role=R.AUDITOR)
    db_session.add_all([tenant, staff])
    db_session.commit()
    return tenant, staff


# ── data: two case-insensitive uniques ────────────────────────────────────────────────────────────
def test_one_email_may_have_one_staff_and_one_tenant_account(db_session, both):
    assert db_session.query(User).filter(func.lower(User.email) == EMAIL).count() == 2


def test_a_second_account_of_the_same_kind_is_refused_whatever_the_case(db_session, both):
    org = make_organization(db_session, code="DUAL2")
    db_session.add(User(email=EMAIL.upper(), hashed_password="x", role=UserRole.AUDITOR, organization_id=org.id,
                        first_name="X", last_name="Y"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
    db_session.add(User(email="Dual@ZoikoGroup.com", hashed_password="x", role=UserRole.SUPER_ADMIN, first_name="X", last_name="Y"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_emails_are_stored_lower_case(db_session):
    org = make_organization(db_session, code="LC")
    u = User(email="  MiXed@Example.COM ", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id, first_name="a", last_name="b")
    assert u.email == "mixed@example.com"


# ── login: each account only on its own page, with its own password ───────────────────────────────
def test_tenant_login_opens_only_the_tenant_account(db_session, both):
    tenant, staff = both
    out = auth_service.login_user(db_session, EMAIL.upper(), TENANT_PW)
    assert out["user"].id == tenant.id
    claims = decode_access_token(out["access_token"])
    assert claims["account_type"] == "tenant" and claims["role"] == "org_admin"
    with pytest.raises(UnauthorizedException):                       # the staff password does not open the tenant account
        auth_service.login_user(db_session, EMAIL, STAFF_PW)


def test_staff_login_opens_only_the_staff_account(db_session, both):
    tenant, staff = both
    out = auth_service.login_user(db_session, EMAIL, STAFF_PW, account_type="staff")
    assert out["user"].id == staff.id
    claims = decode_access_token(out["access_token"])
    assert claims["account_type"] == "staff" and claims["role"] == "super_admin" and claims["organization_id"] is None
    with pytest.raises(UnauthorizedException):                       # the tenant password does not open the staff account
        auth_service.login_user(db_session, EMAIL, TENANT_PW, account_type="staff")


def test_a_staff_only_email_cannot_sign_in_on_the_tenant_page_and_vice_versa(db_session):
    make_super_admin(db_session, "only-staff@zoikogroup.com", R.AUDITOR)
    db_session.query(User).update({User.hashed_password: hash_password("pw-Staff-1")})
    org = make_organization(db_session, code="ONLYT")
    db_session.add(User(email="only-tenant@x.com", hashed_password=hash_password("pw-Tenant-1"), role=UserRole.ORG_ADMIN,
                        organization_id=org.id, first_name="a", last_name="b", is_verified=True))
    db_session.commit()
    with pytest.raises(UnauthorizedException, match="Invalid email or password"):
        auth_service.login_user(db_session, "only-staff@zoikogroup.com", "pw-Staff-1")
    with pytest.raises(UnauthorizedException, match="Invalid email or password"):
        auth_service.login_user(db_session, "only-tenant@x.com", "pw-Tenant-1", account_type="staff")


def test_http_login_endpoints(db_session, both):
    """/api/auth/login is the one form (the password decides the account, see test_unified_login.py); /api/auth/staff/login stays staff-only."""
    app.dependency_overrides[get_db] = lambda: db_session
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/auth/login", json={"email": EMAIL, "password": TENANT_PW}).status_code == 200
    assert c.post("/api/auth/login", json={"email": EMAIL, "password": STAFF_PW}).json()["user"]["role"] == "super_admin"
    r = c.post("/api/auth/staff/login", json={"email": EMAIL, "password": STAFF_PW})
    assert r.status_code == 200 and r.json()["user"]["role"] == "super_admin"
    assert c.post("/api/auth/staff/login", json={"email": EMAIL, "password": TENANT_PW}).status_code == 401


def test_lockout_is_per_account(db_session, both, monkeypatch):
    tenant, staff = both
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILED_ATTEMPTS", 3, raising=False)
    for _ in range(3):
        with pytest.raises(UnauthorizedException):
            auth_service.login_user(db_session, EMAIL, "wrong")
    db_session.refresh(tenant); db_session.refresh(staff)
    assert tenant.login_locked_until is not None and staff.login_locked_until is None
    assert auth_service.login_user(db_session, EMAIL, STAFF_PW, account_type="staff")["user"].id == staff.id    # staff unaffected
    with pytest.raises(UnauthorizedException):
        auth_service.login_user(db_session, EMAIL, TENANT_PW)                                                   # tenant locked


# ── MFA still required for staff ──────────────────────────────────────────────────────────────────
def test_an_invited_staff_account_still_needs_mfa_enrolment_on_the_new_login(db_session, monkeypatch):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    sent = []
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, u, a, link: sent.append(link) or True)
    org = make_organization(db_session, code="MFA1")
    db_session.add(User(email="new@zoikogroup.com", hashed_password=hash_password("t"), role=UserRole.ORG_ADMIN, organization_id=org.id,
                        first_name="N", last_name="T", is_verified=True))
    db_session.commit()
    inv = svc.request_invite(db_session, maker, email="new@zoikogroup.com", first_name="N", last_name="S", roles=["auditor"], reason="Joins audit")
    svc.approve(db_session, checker, inv["id"], step_up=lambda: None)
    auth_service.complete_action_token(db_session, sent[0].split("token=")[1], SecurityActionPurpose.INVITE, "Staff-new-pass-1!")
    out = auth_service.login_user(db_session, "new@zoikogroup.com", "Staff-new-pass-1!", account_type="staff")
    assert out["user"].is_verified is False and out["user"].mfa_enrolment_required
    app.dependency_overrides[get_db] = lambda: db_session
    r = TestClient(app, raise_server_exceptions=False).get(
        "/api/super-admin/staff-invites/config", headers={"Authorization": f"Bearer {out['access_token']}"})
    assert r.status_code == 403 and r.json().get("error_code", r.json().get("error")) in ("MFA_ENROLMENT_REQUIRED", {"code": "MFA_ENROLMENT_REQUIRED"}) or "MFA" in r.text


# ── links belong to one account ───────────────────────────────────────────────────────────────────
def _token(db, user):
    raw, _ = auth_service._issue_action_token(db, user.email, user.organization_id, SecurityActionPurpose.RESET, user_id=user.id)
    db.commit()
    return raw


def test_a_staff_reset_link_changes_only_the_staff_password(db_session, both):
    tenant, staff = both
    auth_service.complete_action_token(db_session, _token(db_session, staff), SecurityActionPurpose.RESET, "New-staff-pass-9!")
    db_session.refresh(tenant); db_session.refresh(staff)
    assert verify_password("New-staff-pass-9!", staff.hashed_password) and verify_password(TENANT_PW, tenant.hashed_password)


def test_a_tenant_reset_link_changes_only_the_tenant_password(db_session, both):
    tenant, staff = both
    auth_service.complete_action_token(db_session, _token(db_session, tenant), SecurityActionPurpose.RESET, "New-tenant-pass-9!")
    db_session.refresh(tenant); db_session.refresh(staff)
    assert verify_password("New-tenant-pass-9!", tenant.hashed_password) and verify_password(STAFF_PW, staff.hashed_password)


def test_forgot_password_goes_to_the_account_of_that_page(db_session, both, monkeypatch):
    tenant, staff = both
    mailed = []
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda db, user, link, background_tasks=None, **kwargs: mailed.append(user.id))
    auth_service.request_password_reset(db_session, EMAIL.upper(), account_type="staff")
    auth_service.request_password_reset(db_session, EMAIL)
    assert mailed == [staff.id, tenant.id]
    rows = {r.user_id for r in db_session.query(SecurityActionToken).all()}
    assert rows == {staff.id, tenant.id}


def test_forgot_password_for_the_other_side_sends_nothing_and_says_the_same_thing(db_session, monkeypatch):
    make_super_admin(db_session, "solo@zoikogroup.com", R.AUDITOR)
    mailed = []
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda *a, **k: mailed.append(1))
    out = auth_service.request_password_reset(db_session, "solo@zoikogroup.com")          # tenant page, staff-only email
    assert mailed == [] and "If that email is registered" in out["message"]


def test_resending_one_accounts_link_leaves_the_others_pending_link(db_session, both):
    tenant, staff = both
    t_raw, s_raw = _token(db_session, tenant), _token(db_session, staff)
    auth_service._invalidate_pending_action_tokens(db_session, staff.email, SecurityActionPurpose.RESET, user_id=staff.id)
    assert auth_service.validate_action_token(db_session, s_raw, SecurityActionPurpose.RESET) is None
    assert auth_service.validate_action_token(db_session, t_raw, SecurityActionPurpose.RESET)["user_id"] == tenant.id


def test_a_link_without_an_account_id_is_refused_when_the_email_is_ambiguous(db_session, both):
    raw, _ = auth_service._issue_action_token(db_session, EMAIL, None, SecurityActionPurpose.RESET)      # legacy shape
    db_session.commit()
    with pytest.raises(Exception, match="no longer valid"):
        auth_service.complete_action_token(db_session, raw, SecurityActionPurpose.RESET, "Whatever-pass-1!")


def test_a_link_without_an_account_id_still_works_when_the_email_is_unique(db_session):
    staff = make_super_admin(db_session, "legacy@zoikogroup.com", R.AUDITOR)
    raw, _ = auth_service._issue_action_token(db_session, staff.email, None, SecurityActionPurpose.RESET)
    db_session.commit()
    auth_service.complete_action_token(db_session, raw, SecurityActionPurpose.RESET, "Legacy-pass-123!")
    db_session.refresh(staff)
    assert verify_password("Legacy-pass-123!", staff.hashed_password)


# ── tokens belong to one side ─────────────────────────────────────────────────────────────────────
def _hdr(user, account_type=None):
    data = {"sub": user.email, "role": user.role.value, "user_id": user.id, "organization_id": user.organization_id}
    if account_type:
        data["account_type"] = account_type
    return {"Authorization": f"Bearer {create_access_token(data=data)}"}


def test_a_tenant_token_cannot_call_super_admin_apis(db_session, both):
    tenant, staff = both
    app.dependency_overrides[get_db] = lambda: db_session
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/super-admin/staff-invites/config", headers=_hdr(tenant, "tenant")).status_code in (401, 403)
    # and a tenant-side token that names the staff account's id is refused outright
    assert c.get("/api/super-admin/staff-invites/config", headers=_hdr(staff, "tenant")).status_code == 401


def test_a_staff_token_is_refused_for_a_tenant_account_and_on_tenant_only_routes(db_session, both):
    tenant, staff = both
    app.dependency_overrides[get_db] = lambda: db_session
    c = TestClient(app, raise_server_exceptions=False)
    staff.platform_role = R.PLATFORM_ADMINISTRATOR; db_session.commit()
    assert c.get("/api/super-admin/staff-invites/config", headers=_hdr(staff, "staff")).status_code == 200
    assert c.get("/api/auth/me", headers=_hdr(tenant, "staff")).status_code == 401              # staff token naming a tenant account
    with pytest.raises(ForbiddenException):                                                       # a tenant-only dependency
        get_organization_id(current_user=staff)
    assert get_organization_id(current_user=tenant) == tenant.organization_id


def test_a_refresh_token_cannot_cross_sides(db_session, both):
    tenant, staff = both
    out = auth_service.login_user(db_session, EMAIL, TENANT_PW)
    assert decode_access_token(auth_service.refresh_user_token(db_session, out["refresh_token"])["access_token"])["account_type"] == "tenant"
    from app.core.security import create_refresh_token
    forged = create_refresh_token({"user_id": staff.id, "account_type": "tenant", "role": "super_admin"})
    with pytest.raises(UnauthorizedException):
        auth_service.refresh_user_token(db_session, forged)


# ── staff invite and registration ─────────────────────────────────────────────────────────────────
def test_the_staff_invite_allows_an_email_that_has_a_tenant_account(db_session, monkeypatch):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    org = make_organization(db_session, code="TEN")
    tenant = User(email="Person@ZoikoGroup.com", hashed_password=hash_password(TENANT_PW), role=UserRole.ORG_ADMIN,
                  organization_id=org.id, first_name="P", last_name="T", is_verified=True)
    db_session.add(tenant); db_session.commit()
    sent = []
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, u, a, link: sent.append(u.id) or True)
    inv = svc.request_invite(db_session, maker, email="person@zoikogroup.com", first_name="P", last_name="S", roles=["auditor"], reason="Needs staff access")
    out = svc.approve(db_session, checker, inv["id"], step_up=lambda: None)
    staff = db_session.query(User).filter(User.id == out["user_id"]).one()
    assert staff.id != tenant.id and staff.role == UserRole.SUPER_ADMIN and tenant.role == UserRole.ORG_ADMIN
    assert verify_password(TENANT_PW, db_session.query(User).get(tenant.id).hashed_password)        # the tenant account is untouched
    assert db_session.query(SecurityActionToken).one().user_id == staff.id                          # the link names the staff account


def test_the_staff_invite_is_refused_when_the_email_is_already_staff_in_any_case(db_session):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    make_super_admin(db_session, "taken@zoikogroup.com", R.AUDITOR)
    from app.core.exceptions import ZoikoException
    with pytest.raises(ZoikoException) as e:
        svc.request_invite(db_session, maker, email="TAKEN@ZoikoGroup.com", first_name="T", last_name="K", roles=["auditor"], reason="Duplicate check")
    assert e.value.status_code == 409 and e.value.error_code == "STAFF_EMAIL_EXISTS"
    assert e.value.message == "This email already belongs to a Zoiko staff account." and e.value.extra == {"field": "email"}


def test_tenant_registration_is_not_blocked_by_a_staff_account(db_session):
    make_super_admin(db_session, "boss@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    assert auth_service._account_by_email(db_session, "boss@zoikogroup.com", "tenant") is None
    assert auth_service._account_by_email(db_session, "BOSS@zoikogroup.com", "staff") is not None


# ── audit and existing users ──────────────────────────────────────────────────────────────────────
def test_existing_single_account_users_sign_in_exactly_as_before(db_session):
    org = make_organization(db_session, code="SOLO")
    db_session.add(User(email="solo@x.com", hashed_password=hash_password("Solo-pass-1!"), role=UserRole.BILLING_ADMIN,
                        organization_id=org.id, first_name="a", last_name="b", is_verified=True))
    make_super_admin(db_session, "staffsolo@zoikogroup.com", R.AUDITOR).hashed_password = hash_password("Staff-solo-1!")
    db_session.commit()
    assert auth_service.login_user(db_session, "solo@x.com", "Solo-pass-1!")["user"].role == UserRole.BILLING_ADMIN
    assert auth_service.login_user(db_session, "staffsolo@zoikogroup.com", "Staff-solo-1!", account_type="staff")["user"].role == UserRole.SUPER_ADMIN


def test_tokens_without_a_side_issued_before_the_change_keep_working(db_session, both):
    tenant, staff = both
    app.dependency_overrides[get_db] = lambda: db_session
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/auth/me", headers=_hdr(tenant)).status_code == 200
    assert c.get("/api/auth/me", headers=_hdr(staff)).status_code == 200


def test_the_audit_log_shows_the_account_type(db_session, monkeypatch):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    org = make_organization(db_session, code="AUD")
    db_session.add(User(email="aud@zoikogroup.com", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                        first_name="A", last_name="T", is_verified=True))
    db_session.commit()
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda *a: True)
    inv = svc.request_invite(db_session, maker, email="aud@zoikogroup.com", first_name="A", last_name="S", roles=["auditor"], reason="Audit access")
    svc.approve(db_session, checker, inv["id"], step_up=lambda: None)
    rows = db_session.query(PlatformAuditLog).all()
    assert rows and all(r.metadata_["actor_account_type"] == "staff" for r in rows if r.metadata_.get("invite_id"))
    approved = [r for r in rows if r.metadata_.get("event") == "staff_invite_approved"][0]
    assert approved.metadata_["account_type"] == "staff" and approved.metadata_["tenant_account_with_same_email"] is True
    assert approved.metadata_["step_up"] is True
