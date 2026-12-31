"""31 Dec 2026: the deploy of #272 failed its smoke test because the first login after the restart waited DB_POOL_TIMEOUT (10 s) for a
database connection and answered 500. A full pool is a busy moment, not a bug: it answers 503 and may be tried again."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database
from app.core.security import hash_password
from app.main import app
from app.modules.auth.models import User, UserRole

SMOKE = {"email": "deploy-smoke@invalid.example", "password": "not-a-real-password"}      # the deploy's own call


@pytest.fixture()
def small_pool(tmp_path, monkeypatch):
    """The real pool class and get_db, with one connection and a short wait."""
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.sqlite3'}", poolclass=database.TimedQueuePool, pool_size=1, max_overflow=0,
                           pool_timeout=0.2, connect_args={"check_same_thread": False})
    database.Base.metadata.create_all(engine, tables=[database.Base.metadata.tables[t] for t in ("organizations", "users")])
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine, autoflush=False))
    monkeypatch.setitem(app.dependency_overrides, database.get_db, database.get_db)
    yield engine
    engine.dispose()


def _smoke(email=SMOKE["email"]):
    return TestClient(app, raise_server_exceptions=False).post("/api/auth/login", json={**SMOKE, "email": email})


def test_the_smoke_login_is_refused_with_401(small_pool):
    assert _smoke().status_code == 401


def test_a_full_pool_answers_503_and_the_next_try_works(small_pool):
    with small_pool.connect():                                          # another request holds the only connection
        r = _smoke()
        assert r.status_code == 503, r.text
        assert r.headers["Retry-After"] and "pool" not in r.text.lower()       # nothing internal is said
    assert _smoke().status_code == 401


def _what_is_said(r):
    return r.status_code, {k: v for k, v in r.json().items() if k not in ("request_id", "correlation_id")}, r.headers.get("Retry-After")


def test_an_unknown_email_and_a_wrong_password_get_the_same_answer_free_or_busy(small_pool, monkeypatch):
    """Item 383: neither the status, the message nor the password work says whether the email has an account."""
    from app.modules.auth import service

    with database.SessionLocal() as db:
        db.add(User(email="known383@example.com", first_name="K", last_name="N", hashed_password=hash_password("Right-pass-1!"),
                    role=UserRole.ORG_ADMIN, is_active=True))
        db.commit()
    checks, real = [], service.verify_password
    monkeypatch.setattr(service, "verify_password", lambda *a: checks.append(1) or real(*a))
    work, answers = [], []
    for email in (SMOKE["email"], "known383@example.com"):
        checks.clear()
        answers.append(_what_is_said(_smoke(email)))
        work.append(len(checks))
    assert answers[0] == answers[1] and answers[0][0] == 401
    assert work == [service.ACCOUNT_SLOTS] * 2
    with small_pool.connect():
        unknown, known = _what_is_said(_smoke()), _what_is_said(_smoke("known383@example.com"))
    assert unknown == known and unknown[0] == 503
