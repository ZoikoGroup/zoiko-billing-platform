"""One sign-in page, two separate accounts (24 Dec 2026). The backend behaves exactly as before for both endpoints, the error text is
identical for an unknown email and a wrong password on both, and the new public read-only login-options endpoint tells nothing
about any account (only the staff email DOMAIN list)."""
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import auth_cache
from app.core.security import hash_password
from app.database import get_db
from app.main import app
from app.modules.auth.models import PlatformRole as R, User, UserRole
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin

STAFF, TENANT = "staffer@zoikogroup.com", "buyer@acme.example"
MSG = "Invalid email or password."


@pytest.fixture()
def client(db_session, monkeypatch):
    monkeypatch.setattr(settings, "PLATFORM_STAFF_EMAIL_DOMAINS", "zoikogroup.com,zoikobilling.com", raising=False)
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    make_super_admin(db_session, STAFF, R.AUDITOR)
    org = make_organization(db_session, code="LSW")
    db_session.add(User(email=TENANT, hashed_password=hash_password("Tenant-pass-1!"), role=UserRole.ORG_ADMIN, organization_id=org.id,
                        first_name="a", last_name="b", is_verified=True))
    db_session.query(User).filter(User.email == STAFF).update({User.hashed_password: hash_password("Staff-pass-1!")})
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)


def _msg(r):
    return r.json().get("message") or r.json().get("detail")


def test_one_form_opens_either_account_and_the_staff_endpoint_stays_staff_only(client):
    assert client.post("/api/auth/login", json={"email": TENANT, "password": "Tenant-pass-1!"}).status_code == 200
    assert client.post("/api/auth/staff/login", json={"email": STAFF, "password": "Staff-pass-1!"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": STAFF, "password": "Staff-pass-1!"}).status_code == 200      # 23 Dec 2026: one form
    assert client.post("/api/auth/staff/login", json={"email": TENANT, "password": "Tenant-pass-1!"}).status_code == 401


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/auth/staff/login"])
def test_unknown_email_and_wrong_password_give_the_same_text_on_both_endpoints(client, path):
    known = TENANT if path == "/api/auth/login" else STAFF
    unknown = client.post(path, json={"email": "nobody@zoikogroup.com", "password": "whatever-1234"})
    wrong = client.post(path, json={"email": known, "password": "not-the-password"})
    assert unknown.status_code == wrong.status_code == 401
    assert _msg(unknown) == _msg(wrong) == MSG
    # a staff-domain email on the CUSTOMER endpoint gets the same text: the server adds no hint (the page does, from the domain only)
    assert _msg(client.post("/api/auth/login", json={"email": "ghost@zoikogroup.com", "password": "x1234567"})) == MSG


def test_login_options_is_public_read_only_and_lists_only_domains(client, db_session):
    users_before = db_session.query(User).count()
    r = client.get("/api/auth/login-options")                              # no token
    assert r.status_code == 200 and r.json() == {"staff_email_domains": ["zoikogroup.com", "zoikobilling.com"]}
    assert client.post("/api/auth/login-options").status_code == 405
    assert db_session.query(User).count() == users_before
    assert STAFF not in r.text and TENANT not in r.text
