"""Sign-in and forgot-password do the same hash work whatever the email has (24 Dec 2026).

/api/auth/login checks the password exactly twice (one per account slot: staff, customer) for an email with 0, 1 or 2
accounts, a locked account, a wrong or a right password; a missing slot or a locked account is checked against a throwaway
hash. /api/auth/forgot-password computes exactly two token hashes (one per slot) for 0, 1 or 2 accounts, active or not.
So the response time says nothing about which accounts exist. Runs on PostgreSQL when BILLING_DATABASE_URL points at one.
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import auth_cache
from app.core.security import hash_password
from app.core.time_utils import utc_now_naive
from app.database import Base, get_db
from app.main import app
from app.modules.auth import service as auth_service
from app.modules.auth.models import PlatformRole as R, User, UserRole
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin

PW = "Right-pass-1!"
SLOTS = auth_service.ACCOUNT_SLOTS


@pytest.fixture()
def db_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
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
        session = Session(bind=engine, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


@pytest.fixture()
def env(db_session, monkeypatch):
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    monkeypatch.setattr(auth_service, "_dispatch_account_locked_email", lambda *a, **k: None)
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda *a, **k: None)
    counts = {"verify": 0, "token": 0}
    real_verify, real_token = auth_service.verify_password, auth_service._token_hash

    def verify(*a, **k):
        counts["verify"] += 1
        return real_verify(*a, **k)

    def token(*a, **k):
        counts["token"] += 1
        return real_token(*a, **k)

    monkeypatch.setattr(auth_service, "verify_password", verify)
    monkeypatch.setattr(auth_service, "_token_hash", token)
    from app.core.rate_limiter import limiter
    limiter.enabled = False
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app, raise_server_exceptions=False)
    org = make_organization(db_session, code="EQH")

    def staff(email):
        u = make_super_admin(db_session, email, R.AUDITOR)
        u.hashed_password = hash_password(PW)
        db_session.commit()
        return u

    def tenant(email):
        u = User(email=email, hashed_password=hash_password(PW), role=UserRole.ORG_ADMIN, organization_id=org.id,
                 first_name="a", last_name="b", is_verified=True)
        db_session.add(u)
        db_session.commit()
        return u

    def hashes(path, body):
        counts["verify"] = counts["token"] = 0
        r = client.post(path, json=body)
        return r, dict(counts)

    yield type("E", (), dict(staff=staff, tenant=tenant, hashes=hashes, db=db_session))
    app.dependency_overrides.pop(get_db, None)
    limiter.enabled = True


def _setup(env, case):
    email = f"{case}@eqhash.example"
    if case in ("staff", "both", "locked"):
        env.staff(email)
    if case in ("tenant", "both", "locked"):
        u = env.tenant(email)
        if case == "locked":
            u.login_locked_until = utc_now_naive() + timedelta(minutes=10)
            env.db.commit()
    return email


@pytest.mark.parametrize("case", ["none", "staff", "tenant", "both", "locked"])
@pytest.mark.parametrize("password", ["wrong-pass-1!", PW])
def test_login_checks_the_password_the_same_number_of_times(env, case, password):
    email = _setup(env, case)
    r, n = env.hashes("/api/auth/login", {"email": email, "password": password})
    assert n["verify"] == SLOTS, (case, password, n)
    if case == "none" or password != PW:
        assert r.status_code == 401 and "Invalid email or password." in r.text


@pytest.mark.parametrize("case", ["none", "staff", "tenant", "both", "inactive"])
def test_forgot_password_does_the_same_token_hash_work(env, case):
    email = f"{case}@eqhash.example"
    if case in ("staff", "both"):
        env.staff(email)
    if case in ("tenant", "both", "inactive"):
        u = env.tenant(email)
        if case == "inactive":
            u.is_active = False
            env.db.commit()
    r, n = env.hashes("/api/auth/forgot-password", {"email": email})
    assert r.status_code == 200
    assert "If that email is registered, a password reset link has been sent." in r.text      # same reply for every email
    assert n["token"] == SLOTS, (case, n)
