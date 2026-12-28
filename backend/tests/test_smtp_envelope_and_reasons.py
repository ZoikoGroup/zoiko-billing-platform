"""What actually goes over SMTP (24 Dec 2026). Production: a staff password reset failed with a 550 that the delivery page
called "Recipient address doesn't exist", while the SMTP test to the same address worked. Covered here, with only the SMTP
socket faked (it records MAIL FROM, RCPT TO and the headers, or refuses like a real server):
  - platform-branded mail (the staff reset) uses smtp_from_email as BOTH the envelope sender and the From address; only the
    display name is "Zoiko Billing"; Reply-To is the platform support address;
  - tenant mail uses the same envelope and From address with the tenant's display name;
  - the recipient is sent trimmed and lower-cased;
  - the delivery page shows the reset as ZB-SEC-003 (not the ZB-GEN-000 carrier) and the server's reply (stage, code,
    short message, addresses masked), so "sender refused" and "recipient refused" can be told apart."""
import email as email_lib
import smtplib
from email import policy
from email.utils import parseaddr

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.security import hash_password
from app.database import get_db
from app.main import app
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.notifications.models import CommunicationLog
from app.services import email_service
from app.services.email_foundation.models import CommunicationAuditLog
from tests.conftest import make_organization

FROM = "info@zoikoone.test"
PLATFORM_REPLY = "support@zoikobilling.test"
ORG_NAME = "Acme Tenant Ltd"
SENT = []                       # (mail_from, rcpt_to, message)
REFUSE = {}                     # {"stage": "sender" | "recipient" | "limit" | "busy", "limit_reply": (code, text)}
ATTEMPTS = []                   # every sendmail call, refused or not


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
        ATTEMPTS.append(to)
        stage = REFUSE.get("stage")
        if stage == "busy" and len(ATTEMPTS) < 3:          # an ordinary temporary refusal, gone by the third attempt
            raise smtplib.SMTPDataError(421, b"4.3.2 Service not available, closing transmission channel")
        if stage == "limit":
            code, text = REFUSE["limit_reply"]
            raise smtplib.SMTPDataError(code, text.encode())
        if stage == "sender":
            raise smtplib.SMTPSenderRefused(550, b"5.7.60 SMTP; Client does not have permissions to send as this sender", frm)
        if stage == "recipient":
            raise smtplib.SMTPRecipientsRefused({to: (550, f"5.1.10 RESOLVER.ADR.RecipientNotFound; {to} not found".encode())})
        SENT.append((frm, to, email_lib.message_from_string(raw, policy=policy.default)))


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
def _smtp(monkeypatch):
    SENT.clear()
    REFUSE.clear()
    ATTEMPTS.clear()
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(email_service, "_RETRY_BACKOFF_SECONDS", (0, 0))
    for key, value in dict(SMTP_HOST="smtp.test", SMTP_PORT="587", SMTP_USERNAME="u", SMTP_PASSWORD="p", SMTP_FROM_EMAIL=FROM,
                           SMTP_USE_TLS="true", PLATFORM_SUPPORT_EMAIL=PLATFORM_REPLY,
                           PLATFORM_STAFF_EMAIL_DOMAINS="zoikogroup.com").items():
        monkeypatch.setattr(settings, key, value, raising=False)
    monkeypatch.setattr(email_service, "_get_org_branding", lambda organization_id=None, db=None: (
        dict(email_service._BRANDING_DEFAULTS) if not organization_id else
        {**email_service._BRANDING_DEFAULTS, "company_name": ORG_NAME, "support_email": "help@acme.example"}))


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


def _reset(client, address):
    assert client.post("/api/auth/staff/forgot-password", json={"email": address}).status_code == 200


def test_the_staff_reset_uses_smtp_from_email_as_envelope_and_from_with_the_zoiko_billing_name(db_session, client):
    staff = _staff(db_session)
    _reset(client, staff.email)
    assert len(SENT) == 1
    mail_from, rcpt, msg = SENT[0]
    assert mail_from == FROM                                         # envelope sender = the SMTP settings' from address
    name, address = parseaddr(msg["From"])
    assert (name, address) == ("Zoiko Billing", FROM)                # same address, only the display name changes
    assert msg["Reply-To"] == PLATFORM_REPLY
    assert rcpt == "staff.one@zoikogroup.com" and msg["To"] == rcpt


def test_the_smtp_test_and_the_staff_reset_use_the_same_sender(db_session, client):
    from app.modules.super_admin.email_delivery_service import EmailDeliveryService

    staff = _staff(db_session)
    assert EmailDeliveryService(db_session).send_test_email(staff.email)["success"]
    _reset(client, staff.email)
    (test_from, test_rcpt, test_msg), (reset_from, reset_rcpt, reset_msg) = SENT
    assert test_from == reset_from == FROM and test_rcpt == reset_rcpt
    assert parseaddr(test_msg["From"]) == parseaddr(reset_msg["From"])
    assert test_msg["Reply-To"] == reset_msg["Reply-To"]


def test_tenant_mail_keeps_its_display_name_with_the_same_envelope_and_from_address(db_session):
    org = make_organization(db_session, code="ENV")
    assert email_service.send_approval_email(
        "Customer@Example.com", None, {"subject": "Invoice", "template_id": "ZB-INV-006", "invoice_number": "INV-1",
                                       "total_amount": "10.00"},
        db=db_session, organization_id=org.id, template_body="<p>Invoice from {{company_name}}</p>", event_id="inv-env-1")
    mail_from, rcpt, msg = SENT[0]
    assert mail_from == FROM and parseaddr(msg["From"]) == (ORG_NAME, FROM)
    assert rcpt == "customer@example.com"


def test_a_stored_address_with_spaces_and_capitals_is_sent_trimmed_and_lower_cased(db_session):
    org = make_organization(db_session, code="TRM")
    assert email_service.send_approval_email(
        "  Staff.Two@ZoikoGroup.COM \t", None, {"subject": "Hello", "template_id": "ZB-SEC-004", "recipient_first_name": "Sam"},
        db=db_session, organization_id=org.id, template_body="<p>Hello</p>", event_id="trim-1")
    assert SENT[0][1] == "staff.two@zoikogroup.com" and SENT[0][2]["To"] == "staff.two@zoikogroup.com"


def test_the_delivery_page_shows_the_reset_as_zb_sec_003(db_session, client):
    staff = _staff(db_session)
    _reset(client, staff.email)
    audit = db_session.query(CommunicationAuditLog).order_by(CommunicationAuditLog.id.desc()).first()
    assert audit.template_id == "ZB-SEC-003" and audit.status == "SENT"


@pytest.mark.parametrize("stage,prefix", [("sender", "sender refused: SMTP 550 5.7.60"),
                                          ("recipient", "recipient refused: SMTP 550 5.1.10")])
def test_the_failure_reason_names_the_stage_and_the_server_reply(db_session, client, stage, prefix):
    REFUSE["stage"] = stage
    staff = _staff(db_session)
    _reset(client, staff.email)
    audit = db_session.query(CommunicationAuditLog).order_by(CommunicationAuditLog.id.desc()).first()
    assert audit.status == "FAILED" and audit.template_id == "ZB-SEC-003"
    assert audit.error_message.startswith(prefix)
    assert "@" not in audit.error_message and "p" != audit.error_message            # addresses masked; never the password
    log = db_session.query(CommunicationLog).order_by(CommunicationLog.id.desc()).first()
    assert log.template_id == "ZB-SEC-003" and log.reason.startswith(prefix)


# -- Provider sending limit ---------------------------------------------------------------------------------------------

GMAIL_LIMIT = (550, "5.4.5 Daily user sending limit exceeded. For more information on Gmail sending limits go to "
                    "https://support.google.com/a/answer/166852")
LIMIT_24H = (421, "4.7.0 Account info@zoikoone.test exceeded its 24-hour sending limit")


def _last_audit(db):
    return db.query(CommunicationAuditLog).order_by(CommunicationAuditLog.id.desc()).first()


@pytest.mark.parametrize("reply", [
    "5.4.5 Daily user sending limit exceeded",
    "Account exceeded its 24-hour sending limit",
    "4.7.0 Temporary rate limit for this account",
    "5.2.0 STOREDRV.Submission.Exception:SubmissionQuotaExceededException",
    "Daily user sending quota exceeded",
])
def test_provider_sending_limit_replies_are_recognised(reply):
    assert email_service.is_sending_limit_error(smtplib.SMTPDataError(550, reply.encode()))
    assert email_service.describe_smtp_error(smtplib.SMTPDataError(550, reply.encode())).startswith("sending limit reached: SMTP 550")


@pytest.mark.parametrize("reply", ["5.2.2 Mailbox quota exceeded", "5.1.1 User unknown", "5.7.1 Message rejected as spam"])
def test_a_full_mailbox_or_bad_recipient_is_not_a_sending_limit(reply):
    assert not email_service.is_sending_limit_error(smtplib.SMTPDataError(552, reply.encode()))


def test_a_sending_limit_is_labelled_on_the_staff_reset(db_session, client):
    REFUSE.update(stage="limit", limit_reply=GMAIL_LIMIT)
    staff = _staff(db_session)
    _reset(client, staff.email)
    audit = _last_audit(db_session)
    assert audit.status == "FAILED" and audit.template_id == "ZB-SEC-003"
    assert audit.error_message.startswith("sending limit reached: SMTP 550 5.4.5 Daily user sending limit exceeded")
    assert "@" not in audit.error_message
    log = db_session.query(CommunicationLog).order_by(CommunicationLog.id.desc()).first()
    assert log.reason.startswith("sending limit reached: SMTP 550 5.4.5")


def test_the_24_hour_limit_reply_is_labelled_with_the_address_masked(db_session):
    REFUSE.update(stage="limit", limit_reply=LIMIT_24H)
    org = make_organization(db_session, code="LIM")
    assert not email_service.send_approval_email(
        "customer@example.com", None, {"subject": "Invoice", "template_id": "ZB-INV-006", "invoice_number": "INV-1",
                                       "total_amount": "10.00"},
        db=db_session, organization_id=org.id, template_body="<p>Invoice</p>", event_id="inv-lim-1")
    message = _last_audit(db_session).error_message
    assert message == "sending limit reached: SMTP 421 4.7.0 Account <address> exceeded its 24-hour sending limit"


def _invoice(db, code, event_id):
    org = make_organization(db, code=code)
    return email_service.send_approval_email(
        "customer@example.com", None, {"subject": "Invoice", "template_id": "ZB-INV-006", "invoice_number": "INV-1",
                                       "total_amount": "10.00"},
        db=db, organization_id=org.id, template_body="<p>Invoice</p>", event_id=event_id)


@pytest.mark.parametrize("reply", [LIMIT_24H, GMAIL_LIMIT, (421, "4.7.0 Temporary rate limit for this account")])
def test_a_sending_limit_reply_is_tried_once_and_logged(db_session, reply):
    REFUSE.update(stage="limit", limit_reply=reply)
    assert not _invoice(db_session, "ONE", "inv-once-1")
    assert len(ATTEMPTS) == 1                      # no quick re-sends, even for a 4xx limit reply
    audit = _last_audit(db_session)
    assert audit.status == "FAILED" and audit.error_message.startswith("sending limit reached: SMTP")


def test_other_temporary_errors_keep_their_retries(db_session):
    REFUSE.update(stage="busy")
    assert _invoice(db_session, "BSY", "inv-busy-1")
    assert len(ATTEMPTS) == 3 and len(SENT) == 1   # two temporary refusals, delivered on the third attempt
    assert _last_audit(db_session).status == "SENT"


def test_a_shared_bulk_connection_also_tries_a_sending_limit_once():
    class Conn:
        calls = 0

        def sendmail(self, *a):
            Conn.calls += 1
            raise smtplib.SMTPDataError(421, b"4.7.0 Account exceeded its 24-hour sending limit")

    with pytest.raises(smtplib.SMTPDataError):
        email_service._send_with_retry({}, email_lib.message_from_string("Subject: x\n\nbody"), FROM, "a@example.com",
                                       smtp_connection=Conn())
    assert Conn.calls == 1
    assert email_service._classify_smtp_exception(smtplib.SMTPDataError(421, b"4.3.2 Service not available")) == "transient"
