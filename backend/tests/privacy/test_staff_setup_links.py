"""Copy a setup link instead of relying on email (24 Dec 2026): an existing staff account gets a normal single-use RESET link
(24 h, bound to that account), an approved invitation gets a fresh INVITE link. Shown once, audited without the token, refused
for your own account, a deactivated one, a non-staff one and for anyone who is not a Platform Administrator."""
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.core import auth_cache
from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.core.security import hash_password
from app.modules.auth import service as auth_service
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, SecurityActionToken, User, UserRole
from app.modules.super_admin import staff_invite_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.super_admin.staff_invite_models import PlatformStaffInvite
from app.core.time_utils import utc_now_naive
from tests.conftest import make_organization
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

URL = "/api/super-admin/staff-invites"
R = PlatformRole
RESET, INVITE = SecurityActionPurpose.RESET, SecurityActionPurpose.INVITE


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)
    monkeypatch.setattr(settings, "PLATFORM_STAFF_INVITE_EXPIRY_DAYS", 7, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)


@pytest.fixture()
def emailed(monkeypatch):
    sent = []
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda db, user, link, background_tasks=None, **kw: sent.append((user.id, link, kw.get("token_id"))))
    monkeypatch.setattr(auth_service, "_send_invite_email", lambda db, user, actor, link: True)
    return sent


@pytest.fixture()
def pair(db_session):
    admin = make_super_admin(db_session, "admin@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    target = make_super_admin(db_session, "colleague@zoikogroup.com", R.AUDITOR)
    target.hashed_password = hash_password("Original-pass-1!")
    db_session.commit()
    return admin, target


def _token(link):
    return link.split("token=", 1)[1]


def _audit_rows(db):
    return db.query(PlatformAuditLog).order_by(PlatformAuditLog.id).all()


def _events(db):
    return [(a.metadata_ or {}).get("event") for a in _audit_rows(db)]


# ── password setup link for an existing staff account ────────────────────────────────────────────
def test_creates_a_single_use_24h_reset_token_bound_to_the_target_and_emails_it(db_session, pair, emailed):
    admin, target = pair
    out = svc.issue_setup_link(db_session, admin, target.id)
    raw = _token(out["link"])
    assert "reset-password?token=" in out["link"] and out["expires_in_hours"] == 24
    row = db_session.query(SecurityActionToken).filter_by(user_id=target.id, purpose=RESET).one()
    assert row.organization_id is None and row.email == target.email
    ttl = row.expires_at - utc_now_naive()
    assert timedelta(hours=23, minutes=55) < ttl <= timedelta(hours=24, minutes=1)
    assert emailed == [(target.id, out["link"], row.id)]                       # the same link goes out by email as usual
    ctx = auth_service.validate_action_token(db_session, raw, RESET)
    assert ctx and ctx["user_id"] == target.id
    auth_service.complete_action_token(db_session, raw, RESET, "Brand-new-pass-9!")
    assert auth_service.validate_action_token(db_session, raw, RESET) is None   # single use


def test_it_never_shows_or_sets_a_password(db_session, pair, emailed):
    admin, target = pair
    before = target.hashed_password
    out = svc.issue_setup_link(db_session, admin, target.id)
    db_session.refresh(target)
    assert target.hashed_password == before
    assert set(out) == {"link", "expires_at", "expires_in_hours", "email_sent", "user_id", "email"}


def test_a_new_link_invalidates_the_previous_unused_one(db_session, pair, emailed):
    admin, target = pair
    first = _token(svc.issue_setup_link(db_session, admin, target.id)["link"])
    second = _token(svc.issue_setup_link(db_session, admin, target.id)["link"])
    assert auth_service.validate_action_token(db_session, first, RESET) is None
    assert auth_service.validate_action_token(db_session, second, RESET) is not None


def test_it_does_not_touch_the_targets_other_account_with_the_same_email(db_session, pair, emailed):
    admin, target = pair
    org = make_organization(db_session, code="TWIN")
    twin = User(email=target.email, hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id, first_name="T", last_name="W", is_active=True)
    db_session.add(twin)
    db_session.commit()
    tenant_raw, _ = auth_service._issue_action_token(db_session, twin.email, org.id, RESET, user_id=twin.id)
    db_session.commit()
    svc.issue_setup_link(db_session, admin, target.id)
    assert auth_service.validate_action_token(db_session, tenant_raw, RESET) is not None


def test_it_is_audited_without_the_token(db_session, pair, emailed):
    admin, target = pair
    out = svc.issue_setup_link(db_session, admin, target.id)
    assert "STAFF_SETUP_LINK_ISSUED" in _events(db_session)
    row = [a for a in _audit_rows(db_session) if (a.metadata_ or {}).get("event") == "STAFF_SETUP_LINK_ISSUED"][0]
    assert row.actor_id == admin.id and row.entity_id == target.id
    dump = " ".join(str(getattr(row, c.key)) for c in row.__table__.columns) + str(row.metadata_)
    assert _token(out["link"]) not in dump and "reset-password" not in dump


def test_refused_for_your_own_account_a_deactivated_one_and_a_non_staff_one(db_session, pair, emailed):
    admin, target = pair
    with pytest.raises(ForbiddenException):
        svc.issue_setup_link(db_session, admin, admin.id)
    target.is_active = False
    db_session.commit()
    with pytest.raises(ConflictException):
        svc.issue_setup_link(db_session, admin, target.id)
    org = make_organization(db_session, code="TEN")
    tenant = User(email="owner@customer.example", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id, first_name="a", last_name="b", is_active=True)
    db_session.add(tenant)
    db_session.commit()
    with pytest.raises(NotFoundException):
        svc.issue_setup_link(db_session, admin, tenant.id)
    assert db_session.query(SecurityActionToken).count() == 0 and emailed == []


def test_http_only_a_platform_administrator_may_create_a_setup_link(db_session, pair, emailed, client_for):
    admin, target = pair
    auditor = make_super_admin(db_session, "auditor@zoikogroup.com", R.AUDITOR)
    assert client_for(auditor).post(f"{URL}/staff/{target.id}/setup-link").status_code == 403
    assert client_for(admin).post(f"{URL}/staff/{admin.id}/setup-link").status_code == 403
    ok = client_for(admin).post(f"{URL}/staff/{target.id}/setup-link")
    assert ok.status_code == 200 and "token=" in ok.json()["link"]
    assert client_for(admin).post(f"{URL}/staff/99999/setup-link").status_code == 404


# ── invite link for an approved invitation ───────────────────────────────────────────────────────
def _invite(db, maker, checker, approve=True):
    inv = svc.request_invite(db, maker, email="newbie@zoikogroup.com", first_name="Ne", last_name="Wbie", roles=["auditor"], reason="New auditor joins")
    if approve:
        svc.approve(db, checker, inv["id"], step_up=lambda: None)
    return inv["id"]


def test_the_invite_link_appears_only_after_approval(db_session, emailed):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    invite_id = _invite(db_session, maker, checker, approve=False)
    with pytest.raises(ConflictException):
        svc.copy_invite_link(db_session, maker, invite_id)                      # still waiting for approval: no account, no link
    assert db_session.query(SecurityActionToken).count() == 0
    svc.approve(db_session, checker, invite_id, step_up=lambda: None)
    out = svc.copy_invite_link(db_session, maker, invite_id)
    assert "accept-invite?token=" in out["link"]


def test_the_invite_link_is_fresh_single_use_audited_and_supersedes_the_old_one(db_session, emailed):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    invite_id = _invite(db_session, maker, checker)
    user = db_session.query(User).filter(User.email == "newbie@zoikogroup.com").one()
    approval_raw = None
    rows = db_session.query(SecurityActionToken).filter_by(user_id=user.id, purpose=INVITE).all()
    assert len(rows) == 1
    out = svc.copy_invite_link(db_session, maker, invite_id)
    raw = _token(out["link"])
    live = db_session.query(SecurityActionToken).filter_by(user_id=user.id, purpose=INVITE, used_at=None).all()
    assert len(live) == 1 and live[0].user_id == user.id                        # the approval-time link was superseded
    assert auth_service.validate_action_token(db_session, raw, INVITE) is not None
    assert "STAFF_INVITE_LINK_COPIED" in _events(db_session)
    row = [a for a in _audit_rows(db_session) if (a.metadata_ or {}).get("event") == "STAFF_INVITE_LINK_COPIED"][0]
    assert raw not in " ".join(str(getattr(row, c.key)) for c in row.__table__.columns) + str(row.metadata_)


def test_the_invite_link_is_refused_once_the_person_has_finished_setup_or_the_invitation_was_rejected(db_session, emailed):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    invite_id = _invite(db_session, maker, checker)
    user = db_session.query(User).filter(User.email == "newbie@zoikogroup.com").one()
    user.is_verified = True
    db_session.commit()
    with pytest.raises(ConflictException):
        svc.copy_invite_link(db_session, maker, invite_id)
    rejected = svc.request_invite(db_session, maker, email="other@zoikogroup.com", first_name="O", last_name="T", roles=["auditor"], reason="Another auditor")
    svc.reject(db_session, checker, rejected["id"], "Not needed right now")
    with pytest.raises(ConflictException):
        svc.copy_invite_link(db_session, maker, rejected["id"])


def test_http_invite_link_needs_a_platform_administrator(db_session, emailed, client_for):
    maker = make_super_admin(db_session, "maker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    checker = make_super_admin(db_session, "checker@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)
    auditor = make_super_admin(db_session, "auditor@zoikogroup.com", R.AUDITOR)
    invite_id = _invite(db_session, maker, checker)
    assert client_for(auditor).post(f"{URL}/{invite_id}/copy-link").status_code == 403
    assert client_for(maker).post(f"{URL}/{invite_id}/copy-link").status_code == 200


def test_email_sent_reports_the_real_outcome_of_the_reset_mail(db_session, pair, monkeypatch):
    """Through the real pipeline: SMTP refused -> email_sent False (the copy still works); SMTP fine -> True."""
    from app.services import email_service
    admin, target = pair
    monkeypatch.setattr(email_service, "_send_with_retry", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert svc.issue_setup_link(db_session, admin, target.id)["email_sent"] is False
    monkeypatch.setattr(email_service, "_send_with_retry", lambda *a, **k: None)
    assert svc.issue_setup_link(db_session, admin, target.id)["email_sent"] is True
