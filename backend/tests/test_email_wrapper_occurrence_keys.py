"""Every email_service send_* wrapper passes a natural per-occurrence event id (24 Dec 2026).

Without one the legacy engine's fallback key is sha256(template:recipient): after the first mail of a kind to an address,
every later one (the second dunning step, next month's reminder, the next trial's warning) was dropped as a DUPLICATE.
Now a legitimate repeat (a different step / period) sends, and a retry of the SAME occurrence is still blocked.
Only the SMTP socket is faked."""
import ast
import email as email_lib
import inspect
from email import policy

import pytest

from app.config import settings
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


@pytest.fixture()
def org(db_session):
    return make_organization(db_session, code="OCC")


def _dunning(db, org, days, event_id=None):
    return es.send_dunning_reminder_email(
        email="payer@customer.example", customer_name="Payer", invoice_number="INV-0007", days_overdue=str(days),
        overdue_amount="120.00", currency="USD", late_fee="0", organization_id=org.id, db=db, event_id=event_id)


# ── dunning: two steps of one invoice both send; a retried step sends once ─────────────────────────
def test_two_dunning_reminders_for_one_invoice_on_different_steps_both_send(db_session, org):
    assert _dunning(db_session, org, 7) is True
    assert _dunning(db_session, org, 14) is True
    assert len(MAILS) == 2


def test_the_same_dunning_step_retried_sends_once(db_session, org):
    assert _dunning(db_session, org, 7) is True
    assert _dunning(db_session, org, 7) is False                          # a re-run of the same step: a true duplicate
    assert len(MAILS) == 1


def test_dunning_levels_from_the_caller_are_the_step(db_session, org):
    assert _dunning(db_session, org, 7, event_id=f"dunning:{org.id}:42:level:1")
    assert _dunning(db_session, org, 7, event_id=f"dunning:{org.id}:42:level:2")       # same day count, next level
    assert not _dunning(db_session, org, 7, event_id=f"dunning:{org.id}:42:level:2")   # that level again
    assert len(MAILS) == 2


def test_pre_due_slots_of_one_invoice_each_send_once(db_session, org):
    """Every pre-due reminder passes days_overdue "0": the caller's slot key keeps 7-days-before and 3-days-before apart."""
    for slot in (7, 3, 3):
        _dunning(db_session, org, 0, event_id=f"dunning_pre_due:{org.id}:42:{slot}")
    assert len(MAILS) == 2


def test_the_dunning_service_passes_the_level_and_the_pre_due_slot():
    from app.modules.billing.services import dunning_service
    src = inspect.getsource(dunning_service)
    assert 'event_id=f"dunning:{organization_id}:{inv.id}:level:{applicable_level.level_number}"' in src
    assert 'event_id=f"dunning_pre_due:{organization_id}:{inv.id}:{days_until}"' in src


# ── invoice reminders and trial notices ──────────────────────────────────────────────────────────
def _reminder(db, org, due, days):
    return es.send_invoice_reminder_email(
        email="payer@customer.example", customer_name="Payer", invoice_number="INV-0009", due_date=due, days_until_due=days,
        balance_due="50.00", currency="USD", organization_id=org.id, db=db)


def test_invoice_reminders_per_step_and_retry(db_session, org):
    assert _reminder(db_session, org, "2027-01-31", 7)
    assert _reminder(db_session, org, "2027-01-31", 1)
    assert not _reminder(db_session, org, "2027-01-31", 1)
    assert len(MAILS) == 2


@pytest.fixture()
def legacy_dedupe(monkeypatch):
    """Records what a wrapper hands to send_approval_email and applies the legacy engine's own key rule
    (generate_dedupe_key) to it. Used for the trial warning, whose real send is blocked today by a separate, reported
    variable-contract bug (ZB-COM-003 needs organization_name and days_remaining in its context)."""
    from app.services.email_foundation import IdempotencySupersessionEngine
    seen, sent = set(), []

    def fake(email, template_name, context, **kw):
        key = IdempotencySupersessionEngine.generate_dedupe_key(kw.get("event_id"), context.get("template_id", "ZB-GEN-000"), email)
        if key in seen:
            return False
        seen.add(key)
        sent.append(kw.get("event_id"))
        return True

    monkeypatch.setattr(es, "send_approval_email", fake)
    return sent


def _trial(org_id, ends, days):
    return es.send_trial_ending_warning_email(
        email="owner@customer.example", recipient_first_name="Ow", organization_name="Org", trial_ends_at=ends,
        days_remaining=days, organization_id=org_id, db=None)


def test_trial_warnings_are_per_trial_period_and_lead_time(legacy_dedupe):
    assert _trial(5, "2027-01-14", 3)            # first trial, 3 days before
    assert _trial(5, "2027-01-14", 1)            # same trial, 1 day before
    assert not _trial(5, "2027-01-14", 1)        # the same warning re-run
    assert _trial(5, "2027-03-01", 3)            # a later trial period: the same lead time sends again
    assert legacy_dedupe == ["trial_ending:5:2027-01-14:3", "trial_ending:5:2027-01-14:1", "trial_ending:5:2027-03-01:3"]


def test_a_different_organisation_is_its_own_occurrence(legacy_dedupe):
    assert _trial(5, "2027-01-14", 3) and _trial(6, "2027-01-14", 3)
    assert len(legacy_dedupe) == 2


# ── every wrapper passes an event id (guards new wrappers too) ─────────────────────────────────────
def test_every_send_wrapper_passes_an_event_id():
    tree = ast.parse(inspect.getsource(es))
    missing = []
    for fn in tree.body:
        if not (isinstance(fn, ast.FunctionDef) and fn.name.startswith("send_") and fn.name != "send_approval_email"):
            continue
        for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "send_approval_email"):
            if not any(k.arg == "event_id" for k in call.keywords):
                missing.append(fn.name)
    assert missing == []


# ── ZB-SEC-003 is the password reset email, everywhere ─────────────────────────────────────────────
def test_reset_email_subject_and_catalogue_wording():
    from app.modules.notifications.template_registry import EVENT_REGISTRY, get_template_meta
    from app.modules.notifications.templates.zb_sec import render_zb_sec_003
    from app.services.email_foundation.registries import EVENT_REGISTRY as FOUNDATION_EVENTS
    meta = get_template_meta("ZB-SEC-003")
    assert meta.title == "Password reset requested" and meta.subject == "Reset your Zoiko Billing password"
    assert meta.trigger_event_name == "identity.password_reset_requested" and meta.primary_action_label == "Reset password"
    text = " ".join([meta.subject, meta.preheader, meta.body_template, meta.primary_action_label]).lower()
    assert "sign-in" not in text and "signin" not in text
    # identity.signin_code_issued belongs to ZB-SEC-002 (the sign-in code email), never to the reset email
    assert "ZB-SEC-003" not in EVENT_REGISTRY.get("identity.signin_code_issued", []) + FOUNDATION_EVENTS.get("identity.signin_code_issued", [])
    assert FOUNDATION_EVENTS["identity.password_reset_requested"][0] == "ZB-SEC-003"
    subject, html = render_zb_sec_003({"recipient_first_name": "Sam", "reset_url": "https://x.test/reset?token=t"})
    assert subject == "Reset your Zoiko Billing password" and "sign-in" not in html.lower()


def test_the_reset_email_that_goes_out_has_the_reset_subject(db_session):
    from app.core.security import hash_password
    from app.modules.auth import service as auth_service
    from app.modules.auth.models import User, UserRole
    u = User(email="someone@customer.example", hashed_password=hash_password("x" * 12), role=UserRole.ORG_ADMIN,
             organization_id=make_organization(db_session, code="RST").id, first_name="So", last_name="Me", is_active=True)
    db_session.add(u)
    db_session.commit()
    auth_service.request_password_reset(db_session, u.email)
    assert [m["Subject"] for m in MAILS] == ["Reset your Zoiko Billing password"]
