"""Server scripts for the separate staff identity (PR #203): seed_super_admin and reset_super_admin_password touch ONLY the staff
account (role SUPER_ADMIN, email compared in lower case), never a tenant account with the same email, and never print the password."""
import pytest

from app.config import settings
from app.core.security import hash_password, verify_password
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin.models import PlatformAuditLog
from scripts import reset_super_admin_password as reset
from scripts import seed_super_admin as seed
from tests.conftest import make_organization

EMAIL, PW, NEW_PW = "Owner@ZoikoGroup.com", "Sup3r-secret-pw", "An0ther-secret-pw"


@pytest.fixture(autouse=True)
def _domains(monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com", raising=False)


def _tenant(db, email="owner@zoikogroup.com", password="Tenant-pw-123"):
    org = make_organization(db, code="SSC", name="Script Org")
    u = User(email=email, hashed_password=hash_password(password), role=UserRole.ORG_ADMIN, organization_id=org.id,
             first_name="T", last_name="T", is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    return u


def _events(db, event):
    return [r for r in db.query(PlatformAuditLog).all() if (r.metadata_ or {}).get("event") == event]


def test_seed_creates_a_lowercase_staff_account_and_leaves_a_tenant_account_untouched(db_session):
    tenant = _tenant(db_session)
    before = (tenant.id, tenant.email, tenant.hashed_password, tenant.role, tenant.organization_id)
    user = seed.create_staff_account(db_session, EMAIL, PW)
    db_session.expire_all()
    assert user.email == "owner@zoikogroup.com" and user.role == UserRole.SUPER_ADMIN
    assert user.platform_role == PlatformRole.PLATFORM_ADMINISTRATOR and user.is_verified and user.is_active
    assert user.organization_id is None and verify_password(PW, user.hashed_password)
    t = db_session.get(User, tenant.id)
    assert (t.id, t.email, t.hashed_password, t.role, t.organization_id) == before
    assert db_session.query(User).filter(User.email == "owner@zoikogroup.com").count() == 2


def test_a_second_run_refuses_and_points_to_the_reset_script(db_session):
    seed.create_staff_account(db_session, EMAIL, PW)
    with pytest.raises(seed.SeedRefused, match="use the reset script"):
        seed.create_staff_account(db_session, EMAIL.upper(), PW)
    assert db_session.query(User).filter(User.role == UserRole.SUPER_ADMIN).count() == 1


@pytest.mark.parametrize("email,password,message", [
    ("someone@example.com", PW, "domain is not in PLATFORM_STAFF_EMAIL_DOMAINS"),
    ("not-an-email", PW, "domain is not in PLATFORM_STAFF_EMAIL_DOMAINS"),
    ("a@zoikogroup.com", "short", "at least 8"),
    ("", PW, "required"),
])
def test_seed_refusals_create_nothing(db_session, email, password, message):
    with pytest.raises(seed.SeedRefused, match=message):
        seed.create_staff_account(db_session, email, password)
    assert db_session.query(User).count() == 0


def test_seed_refuses_every_domain_when_the_setting_is_empty(db_session, monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "", raising=False)
    with pytest.raises(seed.SeedRefused, match="setting is empty"):
        seed.create_staff_account(db_session, EMAIL, PW)


def test_seed_audits_email_and_time_never_the_password(db_session):
    seed.create_staff_account(db_session, EMAIL, PW)
    (row,) = _events(db_session, seed.EVENT)
    assert row.metadata_["email"] == "owner@zoikogroup.com" and row.metadata_["at"]
    assert PW not in repr(row.metadata_) + repr(row.new_values) + repr(row.reason)


def test_reset_changes_only_the_staff_account_and_clears_the_lockout(db_session):
    tenant = _tenant(db_session)
    staff = seed.create_staff_account(db_session, EMAIL, PW)
    from datetime import datetime, timedelta
    staff.failed_login_attempts, staff.login_locked_until = 7, datetime.utcnow() + timedelta(hours=1)
    tenant.failed_login_attempts = 3
    db_session.commit()
    tenant_hash = tenant.hashed_password
    reset.reset_staff_password(db_session, "OWNER@zoikogroup.com", NEW_PW)
    db_session.expire_all()
    s, t = db_session.get(User, staff.id), db_session.get(User, tenant.id)
    assert verify_password(NEW_PW, s.hashed_password) and s.failed_login_attempts == 0 and s.login_locked_until is None
    assert t.hashed_password == tenant_hash and t.failed_login_attempts == 3          # the tenant account is untouched
    (row,) = _events(db_session, reset.EVENT)
    assert row.metadata_["email"] == "owner@zoikogroup.com" and NEW_PW not in repr(row.metadata_) + repr(row.new_values)


def test_reset_refuses_when_only_a_tenant_account_has_that_email(db_session):
    tenant = _tenant(db_session)
    before = tenant.hashed_password
    with pytest.raises(reset.ResetRefused, match="no Zoiko staff account"):
        reset.reset_staff_password(db_session, "owner@zoikogroup.com", NEW_PW)
    db_session.expire_all()
    assert db_session.get(User, tenant.id).hashed_password == before


def test_reset_refuses_a_short_password_and_changes_nothing(db_session):
    staff = seed.create_staff_account(db_session, EMAIL, PW)
    with pytest.raises(reset.ResetRefused, match="at least 8"):
        reset.reset_staff_password(db_session, EMAIL, "short")
    db_session.expire_all()
    assert verify_password(PW, db_session.get(User, staff.id).hashed_password)


def test_the_scripts_never_print_the_password(db_session, monkeypatch, capsys):
    import sys
    from app import database
    monkeypatch.setenv("SETUP_KEY", "k"); monkeypatch.setenv("BILLING_SUPER_ADMIN_EMAIL", EMAIL)
    monkeypatch.setenv("BILLING_SUPER_ADMIN_PASSWORD", PW)
    monkeypatch.setattr(database, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(database, "initialize_database", lambda: None)
    monkeypatch.setattr(db_session, "close", lambda: None)
    seed.main()
    monkeypatch.setenv("BILLING_SUPER_ADMIN_PASSWORD", NEW_PW)
    reset.main()
    out = capsys.readouterr()
    assert PW not in out.out + out.err and NEW_PW not in out.out + out.err and "owner@zoikogroup.com" in out.out
    monkeypatch.setenv("SETUP_KEY", "")
    with pytest.raises(SystemExit, match="SETUP_KEY"):
        seed.main()
