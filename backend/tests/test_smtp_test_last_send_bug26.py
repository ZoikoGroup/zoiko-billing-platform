"""BUG-26: the test email's time did not match "Last send" on the organization page."""
import smtplib
from datetime import datetime

import pytest

from app.modules.billing.schemas import SmtpTestRequest
from app.modules.billing.services.admin_service import BillingAdminService
from app.modules.notifications import in_app
from app.modules.notifications.models import InAppNotification
from app.services.email_foundation import CommunicationAuditLogger, SendStatus, TemplateTier
from app.services.email_foundation.models import CommunicationAuditLog
from tests.conftest import make_org_admin, make_organization


class FakeSMTP:
    sent = []
    login_error = None

    def __init__(self, *a, **k): pass
    def starttls(self, **k): pass
    def quit(self): pass

    def login(self, *a):
        if self.login_error:
            raise self.login_error

    def sendmail(self, sender, to, message):
        import email
        FakeSMTP.sent.append(email.message_from_string(message).get_payload(decode=True).decode())
        return {}


@pytest.fixture
def org(db_session, monkeypatch):
    from app.config import settings
    for key, value in {"SMTP_HOST": "mail.test", "SMTP_PORT": 587, "SMTP_USERNAME": "u",
                       "SMTP_PASSWORD": "p", "SMTP_FROM_EMAIL": "from@test.com", "SMTP_USE_TLS": True}.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(FakeSMTP, "login_error", None)
    FakeSMTP.sent = []
    org = make_organization(db_session, code="BUG26")
    org.timezone = "Asia/Kolkata"
    make_org_admin(db_session, org.id)
    db_session.commit()
    return org


def _log(db, org, status, at):
    CommunicationAuditLogger.log_attempt(
        db=db, dedupe_key=None, recipient="x@example.com", organization_id=org.id, template_id="T",
        event_name="e", tier=TemplateTier.T1, status=status, sent_at=at)


def _run(db, org):
    return BillingAdminService(db).test_smtp_connection(org.id, SmtpTestRequest(recipient_email="me@example.com"))


def test_last_send_is_the_test_email_and_shows_the_same_time(db_session, org):
    _log(db_session, org, SendStatus.SENT, datetime(2026, 12, 4, 6, 53))
    assert _run(db_session, org).success
    last = in_app.email_delivery_status(db_session, org.id)["last_attempt"]
    assert last["event_name"] == "billing.smtp_test" and last["status"] == "SENT"
    at = datetime.fromisoformat(last["at"].replace("Z", "+00:00"))
    assert last["at"].endswith("Z")
    utc_text = f"{at:%b} {at.day}, {at.year}, {int(at.strftime('%I'))}:{at:%M %p} UTC"
    assert utc_text in FakeSMTP.sent[0]
    assert "(Asia/Kolkata)" in FakeSMTP.sent[0]


def test_email_shows_the_organizations_local_time(db_session, org):
    text = BillingAdminService(db_session)._sent_at_text(org.id, datetime(2026, 12, 7, 10, 28, 58))
    assert text == "Dec 7, 2026, 3:58 PM (Asia/Kolkata) / Dec 7, 2026, 10:28 AM UTC"


def test_failed_test_is_recorded_without_a_bell_notice(db_session, org, monkeypatch):
    monkeypatch.setattr(FakeSMTP, "login_error", smtplib.SMTPAuthenticationError(535, b"no"))
    assert not _run(db_session, org).success
    last = in_app.email_delivery_status(db_session, org.id)["last_attempt"]
    assert last["status"] == "FAILED" and "authentication failed" in last["reason"]
    assert db_session.query(InAppNotification).filter_by(organization_id=org.id).count() == 0


def test_nothing_is_recorded_when_smtp_is_not_set_up(db_session, org, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    assert not _run(db_session, org).success
    assert db_session.query(CommunicationAuditLog).filter_by(organization_id=org.id).count() == 0


def test_a_logging_problem_does_not_fail_the_test(db_session, org, monkeypatch):
    def boom(**k):
        raise RuntimeError("log down")
    monkeypatch.setattr(CommunicationAuditLogger, "log_attempt", boom)
    assert _run(db_session, org).success


def test_a_blocked_duplicate_is_not_the_last_send(db_session, org):
    _log(db_session, org, SendStatus.SENT, datetime(2026, 12, 4, 6, 53))
    _log(db_session, org, SendStatus.DUPLICATE, datetime(2026, 12, 5, 6, 53))
    last = in_app.email_delivery_status(db_session, org.id)["last_attempt"]
    assert (last["status"], last["at"]) == ("SENT", "2026-12-04T06:53:00Z")
