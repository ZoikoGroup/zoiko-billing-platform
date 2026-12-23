"""A repeat password reset (and any other legitimately repeated mail) must be sent again, a retry of the SAME occurrence must
not, and a message that is not sent must always leave a visible row (23 Dec 2026)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import BackgroundTasks
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password
from app.modules.auth import service as auth_service
from app.modules.auth.models import SecurityActionToken, SecurityActionPurpose, User, UserRole
from app.modules.notifications import service as notif
from app.modules.notifications.models import (
    CommunicationLog, CommunicationLogStatus, CommunicationSend, CommunicationSendStatus, SuppressionReason,
)
from app.modules.notifications.service import dispatch_email, reserve_send
from app.modules.notifications.suppression_service import record_suppression
from tests.conftest import make_organization


@pytest.fixture()
def outbox(db_session, monkeypatch):
    """Capture every SMTP send; _execute_send gets the test's own database."""
    sent = []
    monkeypatch.setattr("app.services.email_service.send_approval_email",
                        lambda *a, **k: sent.append({"to": a[0] if a else k.get("email"), **{"body": k.get("template_body")}}) or True)
    monkeypatch.setattr("app.database.SessionLocal", sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False))
    return sent


def _user(db, email, role=UserRole.ORG_ADMIN, org_id=None):
    u = User(email=email, hashed_password=hash_password("Sup3rSecret!"), role=role, organization_id=org_id,
             first_name="Alex", last_name="T", is_active=True, is_verified=True)
    db.add(u)
    db.flush()
    return u


def _keys(db):
    return [r.dedupe_key for r in db.query(CommunicationSend).order_by(CommunicationSend.id)]


# ── forgot password ────────────────────────────────────────────────────────────
def test_second_reset_for_the_same_staff_account_is_sent(db_session, outbox):
    _user(db_session, "staff@zoikotest.com", role=UserRole.SUPER_ADMIN)
    db_session.commit()
    first = auth_service.request_password_reset(db_session, "staff@zoikotest.com", account_type="staff")
    second = auth_service.request_password_reset(db_session, "staff@zoikotest.com", account_type="staff")
    assert first == second                                                    # same reply (no enumeration change)
    assert len(outbox) == 2
    keys = _keys(db_session)
    assert len(keys) == 2 and len(set(keys)) == 2
    assert all(k.startswith("identity.password_reset_requested:SecurityActionToken:") for k in keys)


def test_second_reset_for_a_tenant_account_is_sent(db_session, outbox):
    org = make_organization(db_session)
    _user(db_session, "tenant@acme.example.com", org_id=org.id)
    db_session.commit()
    auth_service.request_password_reset(db_session, "tenant@acme.example.com")
    auth_service.request_password_reset(db_session, "tenant@acme.example.com")
    assert len(outbox) == 2 and len(set(_keys(db_session))) == 2


def test_one_email_with_staff_and_tenant_accounts_sends_one_mail_per_account(db_session, outbox):
    org = make_organization(db_session)
    _user(db_session, "both@zoikotest.com", role=UserRole.SUPER_ADMIN)
    _user(db_session, "both@zoikotest.com", org_id=org.id)
    db_session.commit()
    auth_service.request_password_reset(db_session, "both@zoikotest.com", account_type=None)
    auth_service.request_password_reset(db_session, "both@zoikotest.com", account_type=None)
    assert len(outbox) == 4                                                   # 2 accounts x 2 requests
    assert len(set(_keys(db_session))) == 4


def test_unknown_email_sends_nothing_and_gives_the_same_reply(db_session, outbox):
    _user(db_session, "real@zoikotest.com", role=UserRole.SUPER_ADMIN)
    db_session.commit()
    known = auth_service.request_password_reset(db_session, "real@zoikotest.com", account_type="staff")
    outbox.clear()
    unknown = auth_service.request_password_reset(db_session, "nobody@zoikotest.com", account_type="staff")
    assert known == unknown and outbox == []


def test_same_token_dispatched_twice_sends_once_and_logs_the_duplicate(db_session, outbox):
    user = _user(db_session, "dup@zoikotest.com", role=UserRole.SUPER_ADMIN)
    db_session.commit()
    row = SecurityActionToken(email=user.email, user_id=user.id, purpose=SecurityActionPurpose.RESET,
                              token_hash="x" * 64, expires_at=datetime.utcnow() + timedelta(hours=1))
    db_session.add(row)
    db_session.commit()
    for _ in range(2):
        auth_service._send_reset_email(db_session, user, "https://example.test/reset?token=abc", token_id=row.id)
    assert len(outbox) == 1
    dup = db_session.query(CommunicationLog).filter(CommunicationLog.status == CommunicationLogStatus.DEDUPLICATED).all()
    assert len(dup) == 1 and "already" in dup[0].reason and dup[0].template_id == "ZB-SEC-003"


# ── stale PENDING, template off, suppressed ───────────────────────────────────
def _send_row(db, key, status, age_minutes):
    ts = datetime.now(timezone.utc) - timedelta(minutes=age_minutes)
    row = CommunicationSend(dedupe_key=key, event_name="e", entity_type="User", entity_id=1, template_id="ZB-SEC-003",
                            recipient_email="a@b.example", status=status)
    db.add(row)
    db.flush()
    row.created_at = ts
    row.updated_at = ts
    db.commit()
    return row


def test_pending_older_than_the_grace_period_is_retried(db_session):
    _send_row(db_session, "k-old", CommunicationSendStatus.PENDING, 60)
    row, proceed = reserve_send(db_session, dedupe_key="k-old", event_name="e", entity_type="User", entity_id=1,
                                template_id="ZB-SEC-003", organization_id=None, recipient_email="a@b.example")
    assert proceed is True and row.status == CommunicationSendStatus.PENDING


def test_fresh_pending_is_skipped_and_logged_as_deduplicated(db_session, outbox):
    _send_row(db_session, "k-fresh", CommunicationSendStatus.PENDING, 1)
    dispatch_email(template_id="ZB-SEC-003", recipient_email="a@b.example", context={"recipient_first_name": "A", "reset_url": "https://x.test/r"},
                   event_name="e", entity_type="User", entity_id=1, db=db_session, idempotency_key="k-fresh")
    assert outbox == []
    log = db_session.query(CommunicationLog).filter(CommunicationLog.status == CommunicationLogStatus.DEDUPLICATED).one()
    assert "pending" in log.reason


def test_template_off_and_suppressed_are_still_logged(db_session, outbox, monkeypatch):
    ctx = {"recipient_first_name": "A", "reset_url": "https://x.test/r"}
    record_suppression(db_session, email="blocked@b.example", reason=SuppressionReason.MANUAL, detail="test")
    db_session.commit()
    dispatch_email(template_id="ZB-SEC-003", recipient_email="blocked@b.example", context=ctx, event_name="e",
                   entity_type="User", entity_id=2, db=db_session, idempotency_key="k-sup")
    monkeypatch.setattr("app.modules.notifications.service.NotificationTemplateStateService.is_enabled", lambda self, t: False)
    dispatch_email(template_id="ZB-SEC-003", recipient_email="ok@b.example", context=ctx, event_name="e",
                   entity_type="User", entity_id=3, db=db_session, idempotency_key="k-off")
    statuses = {r.status for r in db_session.query(CommunicationLog).all()}
    assert CommunicationLogStatus.SUPPRESSED in statuses and CommunicationLogStatus.SKIPPED_INACTIVE in statuses
    assert outbox == []


# ── other callers: a second legitimate occurrence is sent ────────────────────
def test_second_admin_mfa_reset_for_the_same_user_is_sent(db_session, outbox):
    org = make_organization(db_session)
    target = _user(db_session, "mfa@acme.example.com", org_id=org.id)
    db_session.commit()
    for _ in range(2):
        notif.dispatch_email(
            template_id="ZB-SEC-017", recipient_email=target.email,
            context={"recipient_first_name": "A", "settings_url": "https://x.test/settings"},
            event_name="identity.mfa_reset_by_admin", entity_type="User", entity_id=target.id, organization_id=org.id,
            db=db_session, idempotency_key=f"identity.mfa_reset_by_admin:User:{target.id}:{datetime.utcnow().isoformat()}{_}")
    assert len(outbox) == 2


def test_mfa_admin_reset_source_passes_a_per_occurrence_key():
    import inspect
    from app.modules.auth import mfa_service
    src = inspect.getsource(mfa_service)
    seg = src[src.index('event_name="identity.mfa_reset_by_admin"'):][:600]
    assert "idempotency_key=" in seg


def test_every_dispatch_caller_for_a_repeatable_event_passes_a_key():
    """Guard: a dispatch_email() call without idempotency_key uses ONE key per (event, entity, template) forever."""
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    bare = []
    for p in root.rglob("*.py"):
        if p.name == "service.py" and p.parent.name == "notifications":
            continue
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"dispatch_email\(", text):
            call = text[m.start(): m.start() + 1400]
            end = call.find("\n    )\n")
            call = call if end < 0 else call[:end]
            if "def dispatch_email" in call:
                continue
            if "idempotency_key" not in call:
                bare.append(f"{p.relative_to(root)}:{text[:m.start()].count(chr(10)) + 1}")
    assert bare == [], f"dispatch_email without an idempotency_key (one email per entity, ever): {bare}"


# ── background errors ─────────────────────────────────────────────────────────
def test_exception_in_the_send_marks_the_row_failed_with_the_error_class_only(db_session, monkeypatch):
    monkeypatch.setattr("app.database.SessionLocal", sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False))

    def boom(*a, **k):
        raise RuntimeError("smtp password hunter2 rejected")
    monkeypatch.setattr("app.services.email_service.send_approval_email", boom)
    dispatch_email(template_id="ZB-SEC-003", recipient_email="a@b.example", context={"recipient_first_name": "A", "reset_url": "https://x.test/r"},
                   event_name="e", entity_type="User", entity_id=9, db=db_session, idempotency_key="k-boom")
    db_session.expire_all()
    row = db_session.query(CommunicationSend).filter_by(dedupe_key="k-boom").one()
    assert row.status == CommunicationSendStatus.FAILED
    log = db_session.query(CommunicationLog).filter(CommunicationLog.status == CommunicationLogStatus.FAILED).one()
    assert log.reason == "send raised RuntimeError" and "hunter2" not in log.reason
    # and a later request can retry it
    sent = []
    monkeypatch.setattr("app.services.email_service.send_approval_email", lambda *a, **k: sent.append(1) or True)
    dispatch_email(template_id="ZB-SEC-003", recipient_email="a@b.example", context={"recipient_first_name": "A", "reset_url": "https://x.test/r"},
                   event_name="e", entity_type="User", entity_id=9, db=db_session, idempotency_key="k-boom")
    assert sent == [1]


# ── the Email delivery page's recent list (read-only) ─────────────────────────
def test_recent_list_shows_template_name_status_reason_and_filters(db_session, outbox, monkeypatch):
    from app.modules.super_admin.email_delivery_service import EmailDeliveryService
    from app.modules.super_admin.schemas import EmailRecentListResponse

    ctx = {"recipient_first_name": "A", "reset_url": "https://x.test/r"}
    dispatch_email(template_id="ZB-SEC-003", recipient_email="a@b.example", context=ctx, event_name="identity.password_reset_requested",
                   entity_type="User", entity_id=1, db=db_session, idempotency_key="r1")
    dispatch_email(template_id="ZB-SEC-003", recipient_email="a@b.example", context=ctx, event_name="identity.password_reset_requested",
                   entity_type="User", entity_id=1, db=db_session, idempotency_key="r1")        # duplicate
    dispatch_email(template_id="ZB-SEC-005", recipient_email="a@b.example", context={"recipient_first_name": "A"},
                   event_name="identity.password_changed", entity_type="User", entity_id=1, db=db_session, idempotency_key="c1")
    svc = EmailDeliveryService(db_session)
    everything = EmailRecentListResponse(**svc.list_recent())
    assert everything.total == 3
    top = everything.items[0]
    assert top.template_id and top.template_name and top.status and top.recipient == "a@b.example"
    dup = EmailRecentListResponse(**svc.list_recent(status="deduplicated"))
    assert dup.total == 1 and "already" in dup.items[0].reason
    by_tpl = EmailRecentListResponse(**svc.list_recent(template_id="ZB-SEC-005"))
    assert by_tpl.total == 1 and by_tpl.items[0].event_name == "identity.password_changed"
    grp = EmailRecentListResponse(**svc.list_recent(group="reset_invites"))
    assert grp.total == 3                                                        # both templates are reset/invite family
    assert {t.template_id for t in everything.templates} == {"ZB-SEC-003", "ZB-SEC-005"}
    assert svc.list_recent(status="nonsense")["total"] == 0
