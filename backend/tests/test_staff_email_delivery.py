"""Mail to Zoiko staff (organization_id None) and security mail in general (24 Dec 2026).

Production symptom: password-reset mail reached customers but never Zoiko staff, and a customer's reset mail carried the
customer organisation's name and reply-to. Root causes, both covered here:
  1. the notification layer called the legacy sender without an event id, whose fallback de-duplication key is
     (template, recipient) and the template is always the generic one: after the FIRST mail to an address, every later mail
     to it was dropped as a DUPLICATE (and logged FAILED "SMTP send returned False");
  2. every mail took the recipient organisation's name and reply-to; security mail and staff mail must be Zoiko Billing's.
The SMTP socket is the only thing faked; the whole path above it is the real one."""
import email as email_lib
from email import policy

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.security import hash_password
from app.database import get_db
from app.main import app
from app.modules.auth import mfa_service
from app.modules.auth import service as auth_service
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.notifications import service as notif
from app.modules.notifications.models import CommunicationLog, CommunicationLogStatus, CommunicationSend
from app.services import email_service
from tests.conftest import make_organization

PLATFORM_REPLY = "support@zoikobilling.test"
ORG_NAME, ORG_REPLY = "sampath", "sam@mail.example"
MAILS = []


class FakeSMTP:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **k):
        pass

    def login(self, *a):
        pass

    def sendmail(self, frm, to, raw):
        MAILS.append(email_lib.message_from_string(raw, policy=policy.default))


@pytest.fixture()
def db_session():
    """One SQLite connection shared by every thread: the HTTP tests run the endpoint in the TestClient's worker thread."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.database import Base
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def _smtp_and_branding(monkeypatch):
    MAILS.clear()
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTP)
    for key, value in dict(SMTP_HOST="smtp.test", SMTP_PORT="587", SMTP_USERNAME="u", SMTP_PASSWORD="p",
                           SMTP_FROM_EMAIL="no-reply@zoikobilling.test", SMTP_USE_TLS="true",
                           PLATFORM_SUPPORT_EMAIL=PLATFORM_REPLY, PLATFORM_STAFF_EMAIL_DOMAINS="zoikogroup.com").items():
        monkeypatch.setattr(settings, key, value, raising=False)
    # A tenant's own branding, as BillingConfiguration would give it.
    monkeypatch.setattr(email_service, "_get_org_branding", lambda organization_id=None, db=None: (
        dict(email_service._BRANDING_DEFAULTS) if not organization_id else
        {**email_service._BRANDING_DEFAULTS, "company_name": ORG_NAME, "support_email": ORG_REPLY}))


@pytest.fixture()
def client(db_session):
    from app.core.rate_limiter import limiter
    limiter.enabled = False
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)
    limiter.enabled = True


def _staff(db, address="staff.one@zoikogroup.com"):
    u = User(email=address, hashed_password=hash_password("Staff-pass-456!"), role=UserRole.SUPER_ADMIN, organization_id=None,
             first_name="Sam", last_name="Staff", is_active=True, is_verified=True, platform_role=PlatformRole.PLATFORM_ADMINISTRATOR)
    db.add(u)
    db.commit()
    return u


def _customer(db, address="owner@customer.example"):
    org = make_organization(db, code="SAMP")
    u = User(email=address, hashed_password=hash_password("Tenant-pass-123!"), role=UserRole.ORG_ADMIN, organization_id=org.id,
             first_name="Cu", last_name="Stomer", is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    return u


def _logs(db, template_id=None):
    q = db.query(CommunicationLog)
    return q.filter(CommunicationLog.template_id == template_id).all() if template_id else q.all()


def _sender_name(msg):
    return msg["From"].addresses[0].display_name


# ── password reset: staff ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path", ["/api/auth/forgot-password", "/api/auth/staff/forgot-password"])
def test_staff_forgot_password_sends_one_platform_branded_email(db_session, client, path):
    staff = _staff(db_session)
    assert client.post(path, json={"email": staff.email}).status_code == 200
    assert len(MAILS) == 1
    msg = MAILS[0]
    assert msg["To"] == staff.email and _sender_name(msg) == "Zoiko Billing" and msg["Reply-To"] == PLATFORM_REPLY
    assert ORG_NAME not in msg.as_string() and ORG_REPLY not in msg.as_string()
    rows = _logs(db_session, "ZB-SEC-003")
    assert [(r.status, r.organization_id) for r in rows] == [(CommunicationLogStatus.SENT, None)]


def test_a_second_and_third_staff_reset_are_also_sent(db_session, client):
    """The bug: only the first mail to an address ever left; the rest were silently dropped."""
    staff = _staff(db_session)
    for _ in range(3):
        client.post("/api/auth/staff/forgot-password", json={"email": staff.email})
    assert len(MAILS) == 3
    assert {r.status for r in _logs(db_session, "ZB-SEC-003")} == {CommunicationLogStatus.SENT}


def test_a_staff_reset_after_an_earlier_mail_to_the_same_address_is_sent(db_session, client):
    staff = _staff(db_session)
    notif.dispatch_email(template_id="ZB-SEC-004", recipient_email=staff.email, context={"recipient_first_name": "Sam"},
                         event_name="identity.password_changed", entity_type="User", entity_id=staff.id,
                         organization_id=None, db=db_session, idempotency_key="earlier:1")
    client.post("/api/auth/staff/forgot-password", json={"email": staff.email})
    assert len(MAILS) == 2


# ── password reset: customer is platform branded too; business mail keeps the organisation ─────────────────────
def test_customer_reset_mail_is_platform_branded_not_the_organisations(db_session, client):
    customer = _customer(db_session)
    client.post("/api/auth/forgot-password", json={"email": customer.email})
    assert len(MAILS) == 1
    msg = MAILS[0]
    assert _sender_name(msg) == "Zoiko Billing" and msg["Reply-To"] == PLATFORM_REPLY
    assert ORG_NAME not in msg.as_string() and ORG_REPLY not in msg.as_string()
    assert _logs(db_session, "ZB-SEC-003")[0].organization_id == customer.organization_id     # still logged against the org


def test_business_mail_keeps_the_organisation_branding(db_session):
    customer = _customer(db_session)
    assert email_service.send_approval_email(
        customer.email, None, {"subject": "Invoice", "template_id": "ZB-INV-006", "invoice_number": "INV-1", "total_amount": "10.00"}, db=db_session,
        organization_id=customer.organization_id, template_body="<p>Hello from {{company_name}}</p>", event_id="inv-1")
    msg = MAILS[0]
    assert _sender_name(msg) == ORG_NAME and msg["Reply-To"] == ORG_REPLY


def test_every_security_template_uses_platform_branding_and_invoices_do_not():
    """Platform branding for everything except mail a tenant sends to its own customers (branding rule, 24 Dec 2026)."""
    from app.services.email_foundation.audience import tenant_branded
    from app.services.email_foundation.registries import TEMPLATE_REGISTRY
    for template_id, definition in TEMPLATE_REGISTRY.items():
        expected = not tenant_branded(template_id)          # ZB-GEN-000 / untagged: Zoiko writing to the tenant
        if definition.family in ("SEC", "OPS"):
            assert expected is True, template_id
        assert email_service.uses_platform_branding(template_id, 7) is expected, template_id
        assert email_service.uses_platform_branding(template_id, None) is True            # no organisation: always platform
    assert email_service.uses_platform_branding("ZB-INV-006", 7) is False


# ── the other mail a staff account can receive ────────────────────────────────────────────────────
def test_account_locked_mfa_reset_and_invite_each_send_once_to_staff(db_session, monkeypatch):
    staff = _staff(db_session)
    actor = _staff(db_session, "staff.admin@zoikogroup.com")
    auth_service._dispatch_account_locked_email(db_session, staff)
    assert len(MAILS) == 1
    monkeypatch.setattr(mfa_service, "_change_context", lambda ip=None: {"change_time": "now", "ip_address": "redacted", "device": "x"}, raising=False)
    notif.dispatch_email(template_id="ZB-SEC-017", recipient_email=staff.email,
                         context={"recipient_first_name": "Sam", "settings_url": "https://x.test/settings", "change_time": "now",
                                  "ip_address": "redacted", "device": "x"},
                         event_name="identity.mfa_reset_by_admin", entity_type="User", entity_id=staff.id, organization_id=None,
                         db=db_session, idempotency_key=f"identity.mfa_reset_by_admin:User:{staff.id}:t1")
    assert len(MAILS) == 2
    assert auth_service._send_invite_email(db_session, staff, actor, "https://x.test/accept-invite?token=t") is True
    assert len(MAILS) == 3
    assert all(_sender_name(m) == "Zoiko Billing" and m["Reply-To"] == PLATFORM_REPLY for m in MAILS)
    assert all(ORG_NAME not in m.as_string() for m in MAILS)
    invite_log = _logs(db_session, "ZB-ORG-002")
    assert [(r.status, r.organization_id) for r in invite_log] == [(CommunicationLogStatus.SENT, None)]


def test_repeated_privileged_access_notices_to_one_staff_address_are_sent(db_session):
    staff = _staff(db_session)
    for n in (1, 2):
        assert email_service.send_approval_email(
            staff.email, "account_notification.html",
            {"subject": "Notice", "template_id": "ZB-SEC-DECISION", "recipient_first_name": "Sam", "notification_title": "t",
             "notification_body": "b", "primary_action_url": "#", "primary_action_label": "Open"},
            db=db_session, event_name="privileged_access.approved", event_id=f"privileged_access.approved:{n}:{staff.id}")
    assert len(MAILS) == 2 and _sender_name(MAILS[0]) == "Zoiko Billing"


# ── nothing silent ────────────────────────────────────────────────────────────────────────────────
def test_a_forced_exception_is_logged_failed_with_the_error_class_only(db_session, monkeypatch):
    staff = _staff(db_session)

    def boom(meta, context):
        raise RuntimeError("secret-looking message that must never be logged")

    monkeypatch.setattr(notif, "render_notification", boom)
    auth_service._send_reset_email(db_session, staff, "https://x.test/reset?token=t", token_id=1)
    assert MAILS == []
    row = _logs(db_session, "ZB-SEC-003")[0]
    assert row.status == CommunicationLogStatus.FAILED and row.reason == "send raised RuntimeError"
    assert "secret-looking" not in (row.reason or "")
    db_session.expire_all()                                      # the send ran in its own session
    assert db_session.query(CommunicationSend).one().status.value == "failed"


def test_a_smtp_failure_is_logged_failed(db_session, monkeypatch):
    staff = _staff(db_session)

    def refuse(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(email_service, "_send_with_retry", refuse)
    auth_service._send_reset_email(db_session, staff, "https://x.test/reset?token=t", token_id=2)
    row = _logs(db_session, "ZB-SEC-003")[0]
    assert row.status == CommunicationLogStatus.FAILED and row.reason


def test_a_skip_is_logged_with_its_reason(db_session):
    from app.modules.notifications import suppression_service
    from app.modules.notifications.models import SuppressionReason
    staff = _staff(db_session)
    suppression_service.record_suppression(db_session, staff.email, organization_id=None, reason=SuppressionReason.HARD_BOUNCE)
    db_session.commit()
    auth_service._send_reset_email(db_session, staff, "https://x.test/reset?token=t", token_id=3)
    assert MAILS == []
    row = _logs(db_session, "ZB-SEC-003")[0]
    assert row.status == CommunicationLogStatus.SUPPRESSED and row.reason.startswith("suppressed:")


def test_a_direct_invite_failure_is_logged_failed(db_session, monkeypatch):
    staff, actor = _staff(db_session), _staff(db_session, "staff.admin@zoikogroup.com")
    monkeypatch.setattr(email_service, "_send_with_retry", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert auth_service._send_invite_email(db_session, staff, actor, "https://x.test/i?token=t") is False
    row = _logs(db_session, "ZB-ORG-002")[0]
    assert row.status == CommunicationLogStatus.FAILED and row.organization_id is None
