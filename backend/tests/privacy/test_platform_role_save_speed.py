"""Saving platform roles is fast and never waits on email (24 Dec 2026).

PUT /api/super-admin/users/{id}/platform-roles must answer in well under a second even when the mail server is slow or
unreachable: nothing in the save talks to SMTP. Checked with MFA on (a real authenticator code) and off, with and without
release_signatory and its gates. The email engine also reaches a mail server with a short connect timeout."""
import smtplib
import time

import pyotp
import pytest

from app.config import settings
from app.core.mfa_crypto import encrypt_secret
from app.modules.auth.models import PlatformRole as R, SuperAdminMFA
from app.services import email_service
from tests.privacy.conftest import make_super_admin

URL = "/api/super-admin/users/{}/platform-roles"
SMTP_DELAY = 3.0                       # each connect to the fake server takes 3 s, then fails


@pytest.fixture()
def slow_smtp(monkeypatch):
    calls = []

    class SlowSMTP:
        def __init__(self, *a, **k):
            calls.append(k.get("timeout"))
            time.sleep(SMTP_DELAY)
            raise OSError("mail server unreachable (test)")

    monkeypatch.setattr(smtplib, "SMTP", SlowSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SlowSMTP)
    return calls


@pytest.fixture()
def world(db_session):
    admin = make_super_admin(db_session, "admin@speed.example", R.PLATFORM_ADMINISTRATOR)
    target = make_super_admin(db_session, "target@speed.example", R.AUDITOR)
    approver = make_super_admin(db_session, "approver@speed.example", R.PLATFORM_ADMINISTRATOR)
    secret = pyotp.random_base32()
    db_session.add(SuperAdminMFA(user_id=admin.id, secret_encrypted=encrypt_secret(secret), is_enabled=True))
    db_session.add(SuperAdminMFA(user_id=approver.id, secret_encrypted=encrypt_secret(secret), is_enabled=True))
    db_session.commit()
    return admin, target, secret, approver


@pytest.fixture()
def queued(monkeypatch):
    """Background tasks are kept, not run: Starlette's TestClient would otherwise run them before returning, while a real server
    sends the response first. What the request queued is checked separately."""
    from starlette.background import BackgroundTasks

    kept = []

    async def keep(self):
        kept.extend(self.tasks)
    monkeypatch.setattr(BackgroundTasks, "__call__", keep)
    return kept


STEPS = [
    ("no tax role", {"roles": ["auditor", "support_operator"]}, False),
    ("add release_signatory with gates (held for approval)", {"roles": ["auditor", "release_signatory"], "gates": ["G1", "G3"]}, True),
    ("change gates only (held for approval)", {"roles": ["auditor", "release_signatory"], "gates": ["G2"]}, False),
    ("remove release_signatory", {"roles": ["auditor"]}, True),
]


@pytest.mark.parametrize("mfa_on", [True, False], ids=["mfa-on", "mfa-off"])
def test_saving_roles_answers_in_under_a_second_with_a_slow_mail_server(db_session, client_for, world, slow_smtp, queued,
                                                                       monkeypatch, mfa_on):
    admin, target, secret, approver = world
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", mfa_on)
    monkeypatch.setattr(settings, "MFA_STEP_UP_BYPASS", False)
    used = set()
    monkeypatch.setattr("app.modules.auth.mfa_service._totp_code_is_replay", lambda row, code: code in used)

    def timed(label, call):
        t0 = time.perf_counter()
        r = call()
        took = time.perf_counter() - t0
        assert r.status_code == 200, (label, r.text)
        assert took < 1.0, f"{label}: {took:.2f}s"
        return r

    for label, body, tax_change in STEPS:
        if mfa_on and tax_change:
            body = {**body, "code": pyotp.TOTP(secret).now()}
        c = client_for(admin)
        r = timed(label, lambda: c.put(URL.format(target.id), json=body))
        pending = r.json()["pending"]
        if pending:                                                      # a second administrator approves it (also timed)
            a = client_for(approver)
            code = {"code": pyotp.TOTP(secret).now()} if mfa_on else {}
            timed(f"approve: {label}", lambda: a.post(f"/api/super-admin/platform-role-changes/{pending['id']}/approve", json=code))
    assert slow_smtp == []                                               # no request opened a mail connection
    names = [getattr(t.func, "__name__", "") for t in queued]
    assert names and set(names) == {"_execute_send"}                    # the approver notices were queued for after the response
    db_session.refresh(target)
    assert target.platform_roles == frozenset({R.AUDITOR})


def test_a_tax_role_change_with_mfa_on_still_needs_the_code(db_session, client_for, world, slow_smtp, monkeypatch):
    admin, target, _, _ = world
    monkeypatch.setattr(settings, "MFA_STEP_UP_BYPASS", False)
    r = client_for(admin).put(URL.format(target.id), json={"roles": ["auditor", "release_signatory"], "gates": ["G1"]})
    assert r.status_code == 400 and "step-up is required" in r.text
    db_session.refresh(target)
    assert target.platform_roles == frozenset({R.AUDITOR})               # nothing changed
    assert slow_smtp == []


# ── the email engine's short connect timeout ─────────────────────────────────────────────────────────────────────

class _Sock:
    def __init__(self):
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)


@pytest.mark.parametrize("implicit_tls", [False, True], ids=["starttls", "smtps"])
def test_the_mail_server_is_reached_with_a_short_timeout_then_later_steps_keep_30_seconds(monkeypatch, implicit_tls):
    opened = []

    class Fake:
        def __init__(self, host, port, **k):
            opened.append(k)
            self.timeout = k["timeout"]
            self.sock = _Sock()

    monkeypatch.setattr(smtplib, "SMTP", Fake)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Fake)
    server = email_service._open_smtp("mail.test", 465 if implicit_tls else 587,
                                      ssl_context=object() if implicit_tls else None)
    assert opened[0]["timeout"] == email_service.SMTP_CONNECT_TIMEOUT_SECONDS <= 10
    assert ("context" in opened[0]) is implicit_tls
    assert server.timeout == email_service.SMTP_IO_TIMEOUT_SECONDS == 30
    assert server.sock.timeouts == [30]


def test_a_send_to_an_unreachable_server_uses_the_short_timeout(monkeypatch):
    seen = []

    class Unreachable:
        def __init__(self, host, port, **k):
            seen.append(k["timeout"])
            raise OSError("unreachable (test)")

    monkeypatch.setattr(smtplib, "SMTP", Unreachable)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Unreachable)
    monkeypatch.setattr(email_service.time, "sleep", lambda s: None)
    monkeypatch.setattr(email_service, "_get_smtp_settings",
                        lambda db=None: {"host": "mail.test", "port": "587", "use_tls": "true", "username": "", "password": ""})
    with email_service.open_bulk_smtp_connection() as conn:
        assert conn is None
    assert seen and set(seen) == {email_service.SMTP_CONNECT_TIMEOUT_SECONDS}
