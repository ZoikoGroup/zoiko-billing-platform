"""One sign-in form for every account (23 Dec 2026). /api/auth/login works out which account the credentials open:
only staff / only customer / both with different passwords / both with the same password (choice token) / none (same error text).
Failures count against every account for the email; a locked account answers like a wrong password; forgot-password reaches each
account; /api/auth/staff/login still works (staff only)."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import auth_cache
from app.core.security import decode_access_token, hash_password
from app.core.time_utils import utc_now_naive
from app.database import get_db
from app.main import app
from app.modules.auth import service as auth_service
from app.modules.auth.models import LoginChoiceToken, PlatformRole as R, User, UserRole
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin

MSG = "Invalid email or password."
SP, TP = "Staff-pass-1!", "Tenant-pass-1!"
LOGIN, CHOOSE, STAFF_LOGIN = "/api/auth/login", "/api/auth/login/choose", "/api/auth/staff/login"


@pytest.fixture()
def env(db_session, monkeypatch):
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    monkeypatch.setattr(auth_service, "_dispatch_account_locked_email", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(auth_service, "_send_reset_email", lambda db, user, link, background_tasks=None, **kwargs: sent.append((user.id, user.account_type, link)))
    from app.core.rate_limiter import limiter
    limiter.enabled = False                       # the per-minute route limit is tested elsewhere; these tests make many attempts
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app, raise_server_exceptions=False)
    org = make_organization(db_session, code="UNL")

    def staff(email, pw=SP):
        u = make_super_admin(db_session, email, R.AUDITOR)
        u.hashed_password = hash_password(pw)
        db_session.commit()
        return u

    def tenant(email, pw=TP):
        u = User(email=email, hashed_password=hash_password(pw), role=UserRole.ORG_ADMIN, organization_id=org.id,
                 first_name="a", last_name="b", is_verified=True)
        db_session.add(u)
        db_session.commit()
        return u

    yield type("E", (), dict(client=client, staff=staff, tenant=tenant, sent=sent, db=db_session))
    app.dependency_overrides.pop(get_db, None)
    limiter.enabled = True


def _msg(r):
    return r.json().get("message") or r.json().get("detail")


def _login(env, email, pw):
    return env.client.post(LOGIN, json={"email": email, "password": pw})


# ── who signs in ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_staff_only_email_signs_in_to_the_staff_account(env):
    env.staff("only.staff@zoikogroup.com")
    r = _login(env, "only.staff@zoikogroup.com", SP)
    assert r.status_code == 200 and r.json()["user"]["role"] == "super_admin"
    assert decode_access_token(r.json()["access_token"])["account_type"] == "staff"


def test_tenant_only_email_signs_in_to_the_customer_account(env):
    env.tenant("only.buyer@acme.example")
    r = _login(env, "only.buyer@acme.example", TP)
    assert r.status_code == 200 and r.json()["user"]["role"] != "super_admin"
    assert decode_access_token(r.json()["access_token"])["account_type"] == "tenant"


def test_both_accounts_different_passwords_each_password_opens_its_own(env):
    env.staff("both@zoikogroup.com"), env.tenant("both@zoikogroup.com")
    s, t = _login(env, "both@zoikogroup.com", SP), _login(env, "both@zoikogroup.com", TP)
    assert s.status_code == t.status_code == 200
    assert decode_access_token(s.json()["access_token"])["account_type"] == "staff"
    assert decode_access_token(t.json()["access_token"])["account_type"] == "tenant"
    assert "choice_required" not in s.json() and "choice_required" not in t.json()


def test_email_is_matched_case_insensitively_and_trimmed(env):
    env.staff("Case.Mix@zoikogroup.com")
    assert _login(env, "  case.mix@ZOIKOGROUP.com ", SP).status_code == 200


# ── same password on both: choice ────────────────────────────────────────────────────────────────────────────────

def _both_same(env, email="same@zoikogroup.com"):
    s, t = env.staff(email, SP), env.tenant(email, SP)
    r = _login(env, email, SP)
    assert r.status_code == 200
    return s, t, r.json()


def test_same_password_returns_a_choice_token_and_no_session(env):
    _, _, body = _both_same(env)
    assert body["choice_required"] is True and body["options"] == ["staff", "tenant"] and body["expires_in"] == 300
    assert "access_token" not in body and "refresh_token" not in body and body["choice_token"]


@pytest.mark.parametrize("pick", ["staff", "tenant"])
def test_choice_finishes_sign_in_for_the_chosen_account(env, pick):
    s, t, body = _both_same(env)
    r = env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": pick})
    assert r.status_code == 200
    claims = decode_access_token(r.json()["access_token"])
    assert claims["account_type"] == pick and claims["user_id"] == (s.id if pick == "staff" else t.id)


def test_choice_token_is_single_use(env):
    _, _, body = _both_same(env)
    ok = env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": "tenant"})
    again = env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": "staff"})
    assert ok.status_code == 200 and again.status_code == 401


def test_choice_token_expires_after_five_minutes(env):
    _, _, body = _both_same(env)
    row = env.db.query(LoginChoiceToken).one()
    assert timedelta(minutes=4, seconds=50) < row.expires_at - utc_now_naive() <= timedelta(minutes=5)
    row.expires_at = utc_now_naive() - timedelta(seconds=1)
    env.db.commit()
    assert env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": "staff"}).status_code == 401


def test_bad_or_unknown_choice_tokens_and_values_are_refused(env):
    _, _, body = _both_same(env)
    assert env.client.post(CHOOSE, json={"choice_token": "nope", "account_type": "staff"}).status_code == 401
    assert env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": "admin"}).status_code == 422
    # the token is not a session: it opens nothing else
    assert env.client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['choice_token']}"}).status_code == 401


def test_only_the_hash_of_the_choice_token_is_stored(env):
    _, _, body = _both_same(env)
    assert body["choice_token"] not in {r.token_hash for r in env.db.query(LoginChoiceToken).all()}


def test_deactivated_account_cannot_finish_the_choice(env):
    s, t, body = _both_same(env)
    s.is_active = False
    env.db.commit()
    assert env.client.post(CHOOSE, json={"choice_token": body["choice_token"], "account_type": "staff"}).status_code == 401


# ── none match: one error text ───────────────────────────────────────────────────────────────────────────────────

def test_unknown_email_wrong_password_and_each_kind_give_the_same_text(env):
    env.staff("k.staff@zoikogroup.com"), env.tenant("k.buyer@acme.example")
    env.staff("k.both@zoikogroup.com"), env.tenant("k.both@zoikogroup.com")
    cases = [("nobody@nowhere.example", "whatever-1234"), ("k.staff@zoikogroup.com", "bad-pass-123"),
             ("k.buyer@acme.example", "bad-pass-123"), ("k.both@zoikogroup.com", "bad-pass-123"),
             ("k.staff@zoikogroup.com", TP), ("k.buyer@acme.example", SP)]
    out = [_login(env, e, p) for e, p in cases]
    assert {r.status_code for r in out} == {401} and {_msg(r) for r in out} == {MSG}


# ── lockout ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_failed_attempt_counts_against_every_account_for_the_email(env):
    s, t = env.staff("lk@zoikogroup.com"), env.tenant("lk@zoikogroup.com")
    for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS):
        assert _msg(_login(env, "lk@zoikogroup.com", "wrong-pass-1")) == MSG
    env.db.refresh(s), env.db.refresh(t)
    assert s.failed_login_attempts == t.failed_login_attempts == settings.LOGIN_MAX_FAILED_ATTEMPTS
    assert s.login_locked_until and t.login_locked_until
    # fifteen minutes (settings)
    assert timedelta(minutes=14) < s.login_locked_until - utc_now_naive() <= timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)


def test_locked_accounts_answer_like_a_wrong_password_even_with_the_right_one(env):
    env.staff("lk2@zoikogroup.com"), env.tenant("lk2@zoikogroup.com", TP)
    for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS):
        _login(env, "lk2@zoikogroup.com", "wrong-pass-1")
    for pw in (SP, TP, "wrong-pass-1"):
        r = _login(env, "lk2@zoikogroup.com", pw)
        assert r.status_code == 401 and _msg(r) == MSG


def test_lockout_of_a_single_account(env):
    s = env.staff("lk3@zoikogroup.com")
    for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS):
        _login(env, "lk3@zoikogroup.com", "wrong-pass-1")
    assert _msg(_login(env, "lk3@zoikogroup.com", SP)) == MSG
    s.login_locked_until = utc_now_naive() - timedelta(seconds=1)     # the lock runs out
    env.db.commit()
    assert _login(env, "lk3@zoikogroup.com", SP).status_code == 200


def test_a_right_password_for_one_account_does_not_count_against_the_other(env):
    s, t = env.staff("ok@zoikogroup.com"), env.tenant("ok@zoikogroup.com")
    for _ in range(3):
        assert _login(env, "ok@zoikogroup.com", SP).status_code == 200
    env.db.refresh(t)
    assert (t.failed_login_attempts or 0) == 0


def test_a_success_clears_the_counter_of_the_account_that_signed_in(env):
    s = env.staff("clr@zoikogroup.com")
    for _ in range(2):
        _login(env, "clr@zoikogroup.com", "wrong-pass-1")
    assert _login(env, "clr@zoikogroup.com", SP).status_code == 200
    env.db.refresh(s)
    assert s.failed_login_attempts == 0


# ── forgot password ──────────────────────────────────────────────────────────────────────────────────────────────

FORGOT = "/api/auth/forgot-password"


def _forgot(env, email):
    return env.client.post(FORGOT, json={"email": email})


def test_forgot_password_staff_only_tenant_only_both_and_unknown(env):
    s = env.staff("f.staff@zoikogroup.com")
    t = env.tenant("f.buyer@acme.example")
    bs, bt = env.staff("f.both@zoikogroup.com"), env.tenant("f.both@zoikogroup.com")
    responses = [_forgot(env, e) for e in ("f.staff@zoikogroup.com", "f.buyer@acme.example", "f.both@zoikogroup.com", "ghost@nowhere.example")]
    assert {r.status_code for r in responses} == {200}
    assert len({r.json()["message"] for r in responses}) == 1                        # same answer whether or not the email exists
    by_user = {}
    for uid, kind, link in env.sent:
        by_user.setdefault(uid, []).append(link)
    assert set(by_user) == {s.id, t.id, bs.id, bt.id} and all(len(v) == 1 for v in by_user.values())
    assert by_user[bs.id] != by_user[bt.id]                                           # each link its own token


def test_each_reset_link_is_bound_to_one_account(env):
    bs, bt = env.staff("g@zoikogroup.com"), env.tenant("g@zoikogroup.com")
    _forgot(env, "g@zoikogroup.com")
    links = {uid: link for uid, _k, link in env.sent}
    token = links[bt.id].split("token=")[1]
    assert auth_service.complete_action_token(env.db, token, auth_service.SecurityActionPurpose.RESET, "New-Pass-123!")
    env.db.refresh(bs), env.db.refresh(bt)
    assert auth_service.verify_password("New-Pass-123!", bt.hashed_password)
    assert not auth_service.verify_password("New-Pass-123!", bs.hashed_password)       # the staff password is untouched


def test_forgot_password_skips_deactivated_accounts(env):
    s, t = env.staff("h@zoikogroup.com"), env.tenant("h@zoikogroup.com")
    s.is_active = False
    env.db.commit()
    _forgot(env, "h@zoikogroup.com")
    assert [uid for uid, _k, _l in env.sent] == [t.id]


def test_staff_forgot_password_endpoint_still_staff_only(env):
    s, t = env.staff("i@zoikogroup.com"), env.tenant("i@zoikogroup.com")
    assert env.client.post("/api/auth/staff/forgot-password", json={"email": "i@zoikogroup.com"}).status_code == 200
    assert [uid for uid, _k, _l in env.sent] == [s.id]


# ── compatibility ────────────────────────────────────────────────────────────────────────────────────────────────

def test_staff_login_endpoint_still_works_and_stays_staff_only(env):
    env.staff("c@zoikogroup.com"), env.tenant("c@zoikogroup.com", TP)
    ok = env.client.post(STAFF_LOGIN, json={"email": "c@zoikogroup.com", "password": SP})
    assert ok.status_code == 200 and decode_access_token(ok.json()["access_token"])["account_type"] == "staff"
    no = env.client.post(STAFF_LOGIN, json={"email": "c@zoikogroup.com", "password": TP})
    assert no.status_code == 401 and _msg(no) == MSG
    both_same = env.client.post(STAFF_LOGIN, json={"email": "c@zoikogroup.com", "password": SP})
    assert "choice_required" not in both_same.json()
