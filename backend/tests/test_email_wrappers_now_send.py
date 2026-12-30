"""Ten email_service wrappers whose context lacked the variables their contract requires, so every call raised
VariableValidationError and nothing was ever sent (fixed 24 Dec 2026). Each now renders and sends exactly once per
occurrence, and each obeys its template switch (NotificationTemplateState). Plus the SEC catalogue realignment: every
ZB-SEC-0xx row describes what the code actually sends. Only the SMTP socket is faked."""
import email as email_lib
from email import policy

import pytest

from app.config import settings
from app.modules.notifications.models import CommunicationLog, CommunicationLogStatus
from app.modules.notifications.template_state_service import DEFAULT_OFF_TEMPLATES, NotificationTemplateStateService
from app.services import email_service as es
from tests.conftest import make_organization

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


@pytest.fixture(autouse=True)
def _smtp(monkeypatch):
    MAILS.clear()
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTP)
    for key, value in dict(SMTP_HOST="smtp.test", SMTP_PORT="587", SMTP_USERNAME="u", SMTP_PASSWORD="p",
                           SMTP_FROM_EMAIL="no-reply@zoikobilling.test", SMTP_USE_TLS="true").items():
        monkeypatch.setattr(settings, key, value, raising=False)


TO = "owner@customer.example"

# (template id, wrapper, kwargs without email/organization_id/db)
CASES = [
    ("ZB-COM-003", "send_trial_ending_warning_email", dict(recipient_first_name="Ow", organization_name="Acme", trial_ends_at="2027-01-14", days_remaining=3)),
    ("ZB-COM-004", "send_trial_expired_email", dict(recipient_first_name="Ow", organization_name="Acme")),
    ("ZB-COM-015", "send_trial_converted_email", dict(recipient_first_name="Ow", organization_name="Acme", plan_name="Growth")),
    ("ZB-COM-014", "send_recovery_window_expired_email", dict(recipient_first_name="Ow", organization_name="Acme")),
    ("ZB-GAP-006", "send_org_lifecycle_changed_email", dict(recipient_first_name="Ow", organization_name="Acme", target_state="suspended", reason="Unpaid")),
    ("ZB-GAP-007", "send_user_role_changed_email", dict(recipient_first_name="Ow", user_email=TO, new_role="Auditor")),
    ("ZB-GAP-008", "send_user_status_changed_email", dict(recipient_first_name="Ow", user_email=TO, status="deactivated", reason="Left")),
    ("ZB-GAP-009", "send_privileged_access_ended_email", dict(recipient_first_name="Ow", organization_name="Acme")),
    ("ZB-INV-013", "send_past_due_notice_email", dict(customer_name="Cu", subscription_number="SUB-0001", plan_name="Growth", days_overdue="5", overdue_amount="49.00", currency="USD")),
    ("ZB-GAP-004", "send_plan_version_published_digest_email", dict(recipient_first_name="Ow", plan_name="Growth", version_number=2)),
]
IDS = [c[0] for c in CASES]
# The role/status/access-ended notices are distinct occurrences on every call (a fresh id each time), by design.
EVERY_CALL_IS_NEW = {"ZB-GAP-007", "ZB-GAP-008", "ZB-GAP-009"}


def _send(db, org, wrapper, kwargs):
    return getattr(es, wrapper)(email=TO, organization_id=org.id, db=db, **kwargs)


def _switch_on(db, template_id):
    """ZB-INV-013 starts switched off; tests of the mail itself switch it on as an operator would."""
    if template_id in DEFAULT_OFF_TEMPLATES:
        NotificationTemplateStateService(db).set_enabled(template_id, True, reason="approved")
        db.commit()


@pytest.mark.parametrize("template_id,wrapper,kwargs", CASES, ids=IDS)
def test_it_renders_and_sends_once(db_session, template_id, wrapper, kwargs):
    org = make_organization(db_session, code="SND")
    _switch_on(db_session, template_id)
    assert _send(db_session, org, wrapper, kwargs) is True
    assert len(MAILS) == 1
    msg = MAILS[0]
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert msg["To"] == TO and msg["Subject"] and "{{" not in msg["Subject"] and "{{" not in html
    second = _send(db_session, org, wrapper, kwargs)
    if template_id in EVERY_CALL_IS_NEW:
        assert second is True and len(MAILS) == 2
    else:
        assert second is False and len(MAILS) == 1          # the same occurrence again is a duplicate


@pytest.mark.parametrize("template_id,wrapper,kwargs", CASES, ids=IDS)
def test_its_template_switch_turns_it_off_and_the_skip_is_logged(db_session, template_id, wrapper, kwargs):
    org = make_organization(db_session, code="OFF")
    NotificationTemplateStateService(db_session).set_enabled(template_id, False, reason="copy review")
    db_session.commit()
    assert _send(db_session, org, wrapper, kwargs) is False and MAILS == []
    row = db_session.query(CommunicationLog).filter(CommunicationLog.template_id == template_id).one()
    assert row.status == CommunicationLogStatus.SKIPPED_INACTIVE and row.reason == "template switched off"
    NotificationTemplateStateService(db_session).set_enabled(template_id, True, reason="approved")
    db_session.commit()
    assert _send(db_session, org, wrapper, kwargs) is True and len(MAILS) == 1


def test_past_due_notice_is_off_by_default_and_the_skip_is_logged(db_session):
    org = make_organization(db_session, code="DOF")
    assert DEFAULT_OFF_TEMPLATES == {"ZB-INV-013"}
    assert NotificationTemplateStateService(db_session).is_enabled("ZB-INV-013") is False
    assert _send(db_session, org, "send_past_due_notice_email", CASES[8][2]) is False and MAILS == []
    row = db_session.query(CommunicationLog).filter(CommunicationLog.template_id == "ZB-INV-013").one()
    assert row.status == CommunicationLogStatus.SKIPPED_INACTIVE and row.reason == "template switched off"


@pytest.mark.parametrize("template_id,wrapper,kwargs", [c for c in CASES if c[0] != "ZB-INV-013"],
                         ids=[i for i in IDS if i != "ZB-INV-013"])
def test_the_other_nine_are_on_by_default(db_session, template_id, wrapper, kwargs):
    org = make_organization(db_session, code="DON")
    assert NotificationTemplateStateService(db_session).is_enabled(template_id) is True
    assert _send(db_session, org, wrapper, kwargs) is True and len(MAILS) == 1


def test_past_due_notice_is_a_subscription_notice():
    from app.services.email_foundation.registries import TEMPLATE_REGISTRY
    assert "invoice_number" not in TEMPLATE_REGISTRY["ZB-INV-013"].required_variables
    assert "subscription_number" in TEMPLATE_REGISTRY["ZB-INV-013"].required_variables


def test_past_due_subject_names_the_subscription(db_session):
    org = make_organization(db_session, code="PDS")
    _switch_on(db_session, "ZB-INV-013")
    _send(db_session, org, "send_past_due_notice_email", CASES[8][2])
    assert MAILS[0]["Subject"].startswith("Subscription SUB-0001 with ") and "Invoice" not in MAILS[0]["Subject"]


def test_role_change_for_a_staff_account_names_zoiko_billing(db_session):
    assert es._organization_display_name(None, db_session) == "Zoiko Billing"
    org = make_organization(db_session, code="NAM")
    assert es._organization_display_name(org.id, db_session) not in ("", "Zoiko Billing")


# ── demo request: one email per request ────────────────────────────────────────────────────────────
def test_demo_request_key_is_the_requests_own_id(monkeypatch):
    from app.services.email_foundation import IdempotencySupersessionEngine
    seen, sent = set(), []

    def fake(email, template_name, context, **kw):
        key = IdempotencySupersessionEngine.generate_dedupe_key(kw.get("event_id"), context["template_id"], email)
        if key in seen:
            return False
        seen.add(key)
        sent.append(kw["event_id"])
        return True

    monkeypatch.setattr(es, "send_approval_email", fake)
    assert es.send_demo_request_received_email("lead@prospect.example", "Le", demo_request_id=11)
    assert not es.send_demo_request_received_email("lead@prospect.example", "Le", demo_request_id=11)   # retry
    assert es.send_demo_request_received_email("lead@prospect.example", "Le", demo_request_id=12)       # a new request
    assert sent == ["demo_request_received:11", "demo_request_received:12"]
    with pytest.raises(TypeError):
        es.send_demo_request_received_email("lead@prospect.example", "Le")                            # the id is required


# ── SEC catalogue = what the code sends ───────────────────────────────────────────────────────────
SENT_BY_CODE = {          # template id -> the event name at its call site (code is the truth)
    "ZB-SEC-003": "identity.password_reset_requested", "ZB-SEC-004": "identity.password_changed",
    "ZB-SEC-005": "identity.mfa_enabled", "ZB-SEC-006": "identity.mfa_disabled", "ZB-SEC-010": "identity.account_locked",
    "ZB-SEC-017": "identity.mfa_reset_by_admin", "ZB-SEC-018": "privileged_access.requested", "ZB-SEC-019": "identity.mfa_changed",
    "ZB-SEC-020": "platform_role.change_requested", "ZB-SEC-001": "identity.email_verification_requested",
    "ZB-SEC-021": "identity.signup_with_known_email",
}
CTX = {"recipient_first_name": "A", "reset_url": "u", "verify_url": "u", "signin_url": "u", "signin_code": "123456", "settings_url": "u",
       "organization_name": "o", "reason": "r", "ticket_reference": "t", "requested_minutes": 30, "access_review_url": "u",
       "account_label": "a", "change_description": "c", "changed_at": "now", "ip_hint": "x",
       "target_label": "t", "change_summary": "adds tax_publisher", "proposer_label": "p"}


def test_every_sec_catalogue_row_matches_its_renderer_and_call_site():
    import re
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY
    from app.modules.notifications.templates.zb_sec import RENDERERS
    from app.services.email_foundation.registries import EVENT_REGISTRY, TEMPLATE_REGISTRY as FOUNDATION
    for tid, render in RENDERERS.items():
        meta = TEMPLATE_REGISTRY[tid]
        subject, html = render(dict(CTX))
        assert meta.subject == subject, tid
        heading_words = re.sub(r"<[^>]+>", " ", html).lower()
        assert meta.primary_action_label.lower() in heading_words, tid           # the catalogue's action is the button
        if tid in SENT_BY_CODE:
            assert meta.trigger_event_name == SENT_BY_CODE[tid], tid
        if tid in FOUNDATION:
            assert FOUNDATION[tid].description == meta.title, tid
            assert tid in EVENT_REGISTRY.get(meta.trigger_event_name, []), tid


def test_the_rows_that_were_shifted_now_say_the_right_thing():
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY as R
    assert R["ZB-SEC-002"].title == "Sign-in verification code"
    assert R["ZB-SEC-004"].title == "Password changed"
    assert R["ZB-SEC-005"].title == "Multi-factor authentication enabled"
    assert R["ZB-SEC-006"].title == "Multi-factor authentication disabled"
    assert R["ZB-SEC-010"].title == "Account temporarily locked"
