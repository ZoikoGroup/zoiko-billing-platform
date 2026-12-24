"""Super Admin "Email templates" page (24 Dec 2026): list every ZB-* template with recipient, branding and on/off state;
switch one on or off with a reason (audited EMAIL_TEMPLATE_ENABLED / EMAIL_TEMPLATE_DISABLED); security templates are always
on; only a Platform Administrator may switch; ZB-INV-013 is off by default; a switched-off template is skipped and logged."""
import pyotp
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.core import auth_cache
from app.modules.auth import mfa_service
from app.modules.auth.models import PlatformRole
from app.modules.notifications.models import CommunicationLog, CommunicationLogStatus, NotificationTemplateState
from app.modules.notifications.template_state_service import AlwaysOnTemplateError, NotificationTemplateStateService
from app.modules.super_admin import email_template_service as svc
from app.modules.super_admin.models import PlatformAuditLog
from app.services import email_service as es
from tests.conftest import make_organization
from tests.privacy.conftest import client_for, make_super_admin  # noqa: F401

URL = "/api/super-admin/email-templates"
R = PlatformRole
REASON = "Copy reviewed by the billing team"


@pytest.fixture(autouse=True)
def _no_user_cache(monkeypatch):
    monkeypatch.setattr(auth_cache, "user_cache_ttl", lambda: 0)
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", False, raising=False)    # default; the step-up tests turn it on
    monkeypatch.setattr(settings, "MFA_STEP_UP_BYPASS", False, raising=False)
    monkeypatch.setattr(settings, "MFA_ENCRYPTION_KEY", Fernet.generate_key().decode(), raising=False)


@pytest.fixture()
def admin(db_session):
    return make_super_admin(db_session, "admin@zoikogroup.com", R.PLATFORM_ADMINISTRATOR)


@pytest.fixture()
def operator(db_session):
    return make_super_admin(db_session, "ops@zoikogroup.com", R.RELIABILITY_OPERATOR)


def _events(db):
    """The template switch events (a "step-up skipped" row is written too while staff MFA is off; see the step-up tests)."""
    return [((a.metadata_ or {}).get("event"), (a.metadata_ or {}).get("template_id"), a.reason, a.actor_id)
            for a in db.query(PlatformAuditLog).order_by(PlatformAuditLog.id).all() if a.entity_type == "EmailTemplate"]


def _row(items, tid):
    return next(i for i in items if i["template_id"] == tid)


# ── list ───────────────────────────────────────────────────────────────────────────────────────────
def test_list_shows_every_template_with_recipient_branding_and_state(db_session, admin, client_for):
    res = client_for(admin).get(URL)
    assert res.status_code == 200
    body = res.json()
    assert body["can_manage"] is True and body["total"] == len(body["items"]) > 200
    ids = {i["template_id"] for i in body["items"]}
    assert "ZB-GEN-000" not in ids and {"ZB-SEC-003", "ZB-INV-013", "ZB-COM-003", "ZB-GAP-006", "ZB-TAX-001"} <= ids
    sec = _row(body["items"], "ZB-SEC-003")
    assert sec["family"] == "SEC" and sec["always_on"] and sec["enabled"] and sec["branding_label"] == "Zoiko Billing"
    assert sec["note"] == "Security emails are always on"
    inv = _row(body["items"], "ZB-INV-006")
    assert inv["recipient_type"] == "tenant_customers" and inv["branding"] == "organisation"
    for tid in ("ZB-COM-003", "ZB-COM-004", "ZB-GAP-004", "ZB-GAP-006", "ZB-ORG-001"):         # Zoiko writing about the Zoiko account
        assert _row(body["items"], tid)["branding_label"] == "Zoiko Billing", tid
    assert _row(body["items"], "ZB-OPS-001")["recipient_type"] == "staff"
    assert _row(body["items"], "ZB-ACQ-001")["branding_label"] == "Zoiko Billing"          # prospects: no organisation
    assert {"SEC", "INV", "PAY", "COM"} <= set(body["families"])


def test_past_due_notice_is_off_by_default_with_its_note(db_session, admin, client_for):
    row = _row(client_for(admin).get(URL).json()["items"], "ZB-INV-013")
    assert row["enabled"] is False and row["default_off"] is True and row["recipient_type"] == "tenant_customers"
    assert row["note"] == "Sent to your tenants' customers. Turn on only after tenants agree."
    assert row["changed_by"] is None and row["changed_at"] is None


def test_a_non_admin_can_read_but_cannot_manage(db_session, operator, client_for):
    body = client_for(operator).get(URL).json()
    assert body["can_manage"] is False and body["items"]


# ── switching ──────────────────────────────────────────────────────────────────────────────────────
def test_switch_off_and_on_with_a_reason_is_saved_and_audited(db_session, admin, client_for):
    c = client_for(admin)
    off = c.post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON})
    assert off.status_code == 200, off.text
    assert off.json()["enabled"] is False and off.json()["changed_by"] == "S A" and off.json()["changed_at"]
    state = db_session.query(NotificationTemplateState).filter_by(template_id="ZB-COM-003").one()
    assert state.enabled is False and state.reason == REASON and state.changed_by_user_id == admin.id
    on = c.post(f"{URL}/ZB-COM-003/toggle", json={"enabled": True, "reason": "Tenants agreed to receive it"})
    assert on.status_code == 200 and on.json()["enabled"] is True
    assert _events(db_session) == [
        ("EMAIL_TEMPLATE_DISABLED", "ZB-COM-003", REASON, admin.id),
        ("EMAIL_TEMPLATE_ENABLED", "ZB-COM-003", "Tenants agreed to receive it", admin.id),
    ]
    audit = db_session.query(PlatformAuditLog).filter_by(entity_type="EmailTemplate").order_by(PlatformAuditLog.id).first()
    assert audit.entity_type == "EmailTemplate" and audit.metadata_["at"]


def test_switching_on_the_past_due_notice_is_audited(db_session, admin, client_for):
    res = client_for(admin).post(f"{URL}/ZB-INV-013/toggle", json={"enabled": True, "reason": "All tenants agreed in writing"})
    assert res.status_code == 200 and res.json()["enabled"] is True
    assert _events(db_session)[-1][0] == "EMAIL_TEMPLATE_ENABLED"


@pytest.mark.parametrize("reason", ["", "too short", "         x"])
def test_a_reason_of_at_least_10_characters_is_required(db_session, admin, client_for, reason):
    res = client_for(admin).post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": reason})
    assert res.status_code in (400, 422)
    assert db_session.query(NotificationTemplateState).count() == 0 and _events(db_session) == []


@pytest.mark.parametrize("tid", ["ZB-SEC-003", "ZB-SEC-010", "ZB-SEC-017"])
def test_security_templates_cannot_be_switched_off(db_session, admin, client_for, tid):
    res = client_for(admin).post(f"{URL}/{tid}/toggle", json={"enabled": False, "reason": REASON})
    assert res.status_code == 403 and "Security emails are always on" in res.text
    assert db_session.query(NotificationTemplateState).count() == 0 and _events(db_session) == []


def test_the_service_and_the_switch_never_turn_a_security_template_off(db_session):
    with pytest.raises(AlwaysOnTemplateError):
        NotificationTemplateStateService(db_session).set_enabled("ZB-SEC-003", False, reason="x")
    db_session.add(NotificationTemplateState(template_id="ZB-SEC-010", enabled=False, reason="stray row"))
    db_session.commit()
    assert NotificationTemplateStateService(db_session).is_enabled("ZB-SEC-010") is True       # a stray row is ignored


def test_a_non_admin_cannot_switch(db_session, operator, client_for):
    res = client_for(operator).post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON})
    assert res.status_code == 403
    assert db_session.query(NotificationTemplateState).count() == 0


def test_an_unknown_template_is_404(db_session, admin, client_for):
    assert client_for(admin).post(f"{URL}/ZB-XXX-999/toggle", json={"enabled": False, "reason": REASON}).status_code == 404
    assert client_for(admin).get(f"{URL}/ZB-XXX-999/preview").status_code == 404


# ── preview ────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tid,source", [("ZB-INV-013", "template_file"), ("ZB-COM-003", "catalogue"), ("ZB-SEC-010", "catalogue")])
def test_preview_renders_without_leftover_placeholders(db_session, operator, client_for, tid, source):
    res = client_for(operator).get(f"{URL}/{tid}/preview")
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == source and body["subject"] and "{{" not in body["rendered_html"] and "{{" not in body["subject"]
    assert "{organization.name}" not in body["rendered_html"]


# ── a switched-off template is skipped and logged ───────────────────────────────────────────────────
def test_a_switched_off_template_is_skipped_and_logged(db_session, admin, monkeypatch):
    sent = []
    monkeypatch.setattr(es, "_deliver_smtp_standalone", lambda *a, **k: sent.append(a) or True, raising=False)
    org = make_organization(db_session, code="TSO")
    svc.set_template_enabled(db_session, admin, "ZB-COM-004", False, REASON)
    ok = es.send_trial_expired_email(email="owner@customer.example", recipient_first_name="Ow", organization_name="Acme",
                                     organization_id=org.id, db=db_session)
    assert ok is False and sent == []
    row = db_session.query(CommunicationLog).filter(CommunicationLog.template_id == "ZB-COM-004").one()
    assert row.status == CommunicationLogStatus.SKIPPED_INACTIVE and row.reason == "template switched off"


# ── MFA step-up on the switch ────────────────────────────────────────────────────────────────────────
def _enrol(db, user):
    secret = mfa_service.start_enrollment(db, user)["secret"]
    row = db.query(mfa_service.SuperAdminMFA).filter_by(user_id=user.id).one()
    row.is_enabled = True
    db.commit()
    return pyotp.TOTP(secret)


def test_step_up_is_required_when_staff_mfa_is_on(db_session, admin, client_for, monkeypatch):
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", True, raising=False)
    totp = _enrol(db_session, admin)
    c = client_for(admin)
    res = c.post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON})
    assert res.status_code == 400 and "TAX_REGISTRY_STEP_UP_REQUIRED" in res.text           # the page answers with its code prompt
    assert db_session.query(NotificationTemplateState).count() == 0
    wrong = c.post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON, "code": "000000"})
    assert wrong.status_code in (400, 401) and db_session.query(NotificationTemplateState).count() == 0
    ok = c.post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON, "code": totp.now()})
    assert ok.status_code == 200, ok.text
    assert ok.json()["enabled"] is False and _events(db_session)[-1][0] == "EMAIL_TEMPLATE_DISABLED"


def test_step_up_is_skipped_and_audited_when_staff_mfa_is_off(db_session, admin, client_for):
    res = client_for(admin).post(f"{URL}/ZB-COM-003/toggle", json={"enabled": False, "reason": REASON})
    assert res.status_code == 200
    events = [(a.metadata_ or {}).get("event") for a in db_session.query(PlatformAuditLog).order_by(PlatformAuditLog.id)]
    skips = [a for a in db_session.query(PlatformAuditLog).all() if a.entity_type == "mfa_step_up"]
    assert skips and skips[0].metadata_["step_up_action"] == "email_template_switch"
    assert events[-1] == "EMAIL_TEMPLATE_DISABLED"


def test_a_security_template_is_refused_before_any_code_is_asked(db_session, admin, client_for, monkeypatch):
    monkeypatch.setattr(settings, "SUPER_ADMIN_MFA_REQUIRED", True, raising=False)
    res = client_for(admin).post(f"{URL}/ZB-SEC-003/toggle", json={"enabled": False, "reason": REASON})
    assert res.status_code == 403 and "Security emails are always on" in res.text
