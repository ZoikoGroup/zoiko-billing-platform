"""Super Admin notification feed + unread count (bell badge).

Bug: the Super Admin bell never showed how many notifications had arrived.
Its badge counted only attention items opened since the last visit to
Notifications (and that visit zeroed it at once); the platform audit events
the page lists were never counted, and nothing had a read state. The feed in
super_admin/notification_feed.py gives each Super Admin a real unread count,
per-item read and "Mark all as read".

24 Dec 2026: the bell counts only real attention items and approvals waiting
for the viewer; routine audit rows (bulk staging, source registration, role
saves) stay on the Audit page only.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.capabilities import require_capability
from app.core.exceptions import ForbiddenException, NotFoundException
from app.main import app
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin.models import (
    AttentionItem,
    AttentionSeverity,
    AttentionStatus,
    PlatformAuditAction,
    PlatformAuditLog,
    PlatformNotificationRead,
)
from app.modules.super_admin.notification_feed import FEED_WINDOW_DAYS
from app.modules.super_admin.notification_router import (
    get_platform_notification_unread_count,
    list_platform_notifications,
    mark_all_platform_notifications_read,
    mark_platform_notification_read,
)


@pytest.fixture()
def db_session():
    """PostgreSQL when BILLING_DATABASE_URL points at one (one outer transaction,
    rolled back), otherwise in-memory SQLite like the shared fixture."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.config import settings
    from app.database import Base

    url = settings.BILLING_DATABASE_URL or ""
    if url.startswith("postgresql"):
        engine = create_engine(url)
        conn = engine.connect()
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
            conn.close()
            engine.dispose()
    else:
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        session = Session(bind=engine, autoflush=False)
        try:
            yield session
        finally:
            session.close()
            engine.dispose()


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _admin(db, email, role=PlatformRole.SUPPORT_OPERATOR):
    user = User(
        email=email, hashed_password="x", role=UserRole.SUPER_ADMIN, organization_id=None,
        first_name="S", last_name="A", is_active=True, is_verified=True, platform_role=role,
    )
    db.add(user)
    db.flush()
    return user


def _attention(db, title, status=AttentionStatus.OPEN, opened_ago=timedelta(minutes=5)):
    item = AttentionItem(
        source="job_failure", source_key=f"k:{title}", title=title, description=f"{title} details",
        severity=AttentionSeverity.P1, status=status, correlation_id=f"c:{title}",
        opened_at=_now() - opened_ago, last_seen_at=_now(),
    )
    db.add(item)
    db.flush()
    return item


def _audit(db, actor_id, ago=timedelta(minutes=1), action=PlatformAuditAction.UPDATE):
    event = PlatformAuditLog(
        actor_id=actor_id, action=action, entity_type="commercial_plan", entity_id=7,
        reason="price change", created_at=datetime.now(timezone.utc) - ago,
    )
    db.add(event)
    db.flush()
    return event


def _count(db, user):
    return get_platform_notification_unread_count(current_user=user, db=db)["unread_count"]


def _role_change(db, proposer, target, ago=timedelta(minutes=2), status="pending"):
    from app.modules.super_admin.role_change_models import PlatformRoleChangeRequest

    req = PlatformRoleChangeRequest(target_user_id=target.id, requested_by=proposer.id, grant_roles=["tax_publisher"],
                                    status=status, reason="needs publishing", requested_at=datetime.now(timezone.utc) - ago)
    db.add(req)
    db.flush()
    return req


def _invite(db, requested_by, email="new@zoikogroup.com", ago=timedelta(minutes=3)):
    from app.modules.super_admin.staff_invite_models import PlatformStaffInvite

    inv = PlatformStaffInvite(email=email, first_name="New", last_name="Person", roles=["support_operator"], reason="hire",
                              status="pending", requested_by=requested_by.id, requested_at=datetime.now(timezone.utc) - ago)
    db.add(inv)
    db.flush()
    return inv


def test_routine_audit_rows_are_not_notifications(db_session):
    me = _admin(db_session, "me@sa.example")
    other = _admin(db_session, "other@sa.example")
    _attention(db_session, "Payment job failing")
    _attention(db_session, "Old resolved", status=AttentionStatus.RESOLVED)
    _audit(db_session, other.id)                                           # e.g. a role save or bulk staging
    _audit(db_session, None, action=PlatformAuditAction.CREATE)          # system event
    counts = get_platform_notification_unread_count(current_user=me, db=db_session)
    assert counts == {"unread_count": 1, "attention_unread": 1, "approval_unread": 0, "audit_unread": 0}
    feed = list_platform_notifications(unread_only=False, limit=50, current_user=me, db=db_session)
    assert [i["source"] for i in feed["items"]] == ["attention"]
    assert feed["total"] == 1


def test_approvals_waiting_for_a_platform_administrator_are_counted_and_listed(db_session):
    me = _admin(db_session, "me@sa.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    other = _admin(db_session, "other@sa.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    target = _admin(db_session, "target@sa.example")
    item = _attention(db_session, "Payment job failing", opened_ago=timedelta(minutes=10))
    change = _role_change(db_session, other, target)
    invite = _invite(db_session, other)
    _role_change(db_session, me, target, status="approved")              # decided: not waiting
    _invite(db_session, me, email="mine@zoikogroup.com")                 # my own request: not for me to approve

    feed = list_platform_notifications(unread_only=False, limit=50, current_user=me, db=db_session)
    assert [i["key"] for i in feed["items"]] == [f"role_change:{change.id}", f"staff_invite:{invite.id}", f"attention:{item.id}"]
    rc = feed["items"][0]
    assert rc["category"] == "approval" and rc["status"] == "pending"
    assert rc["title"] == "Role change waiting for your approval: target@sa.example"
    assert rc["body"] == "Grant Tax publisher" and rc["actor_email"] == "other@sa.example"
    assert rc["link"] == "/super-admin/platform-roles" and rc["created_at"].endswith("Z")
    assert feed["items"][1]["link"] == "/super-admin/zoiko-staff"
    assert feed["unread_count"] == 3 and feed["approval_unread"] == 2 and feed["total"] == 3

    counts = mark_platform_notification_read(source="role_change", item_id=change.id, current_user=me, db=db_session)
    assert counts["unread_count"] == 2 and counts["approval_unread"] == 1
    unread = list_platform_notifications(unread_only=True, limit=50, current_user=me, db=db_session)
    assert [i["key"] for i in unread["items"]] == [f"staff_invite:{invite.id}", f"attention:{item.id}"]
    with pytest.raises(NotFoundException):            # an approval that isn't waiting for me
        mark_platform_notification_read(source="role_change", item_id=change.id + 99, current_user=me, db=db_session)


def test_the_proposer_and_the_target_get_no_approval_notification(db_session):
    proposer = _admin(db_session, "p@sa.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    target = _admin(db_session, "t@sa.example", PlatformRole.PLATFORM_ADMINISTRATOR)
    support = _admin(db_session, "s@sa.example")                          # not an administrator: can't approve
    _role_change(db_session, proposer, target)
    _invite(db_session, proposer)
    assert _count(db_session, proposer) == 0
    assert get_platform_notification_unread_count(current_user=target, db=db_session)["approval_unread"] == 1   # the invite only
    assert _count(db_session, support) == 0


def test_tax_changes_the_viewer_can_approve_are_approvals(db_session, monkeypatch):
    publisher = _admin(db_session, "pub@sa.example", PlatformRole.TAX_PUBLISHER)
    reviewer = _admin(db_session, "rev@sa.example", PlatformRole.TAX_REVIEWER)
    items = [
        {"kind": "rule_pack", "id": 4, "title": "GB-VAT pack v2", "submitted_by": reviewer.id,
         "submitted_at": "2026-12-24T09:00:00Z", "can_approve": True, "reason_if_not": None},
        {"kind": "staged_rate", "id": 5, "title": "GB-VAT 21%", "submitted_by": publisher.id,
         "submitted_at": "2026-12-24T09:05:00Z", "can_approve": False, "reason_if_not": "You prepared it"},
    ]
    monkeypatch.setattr("app.modules.tax.approvals_inbox.approvals_inbox", lambda db, user, kind=None: items)
    feed = list_platform_notifications(unread_only=False, limit=50, current_user=publisher, db=db_session)
    assert [i["key"] for i in feed["items"]] == ["tx_pack:4"]                # the one they prepared is not theirs to approve
    assert feed["items"][0]["link"] == "/super-admin/tax/inbox"
    assert feed["items"][0]["actor_email"] == "rev@sa.example"


def test_mark_one_read_returns_new_count_and_is_per_user(db_session):
    me = _admin(db_session, "me@sa.example")
    other = _admin(db_session, "other@sa.example")
    item = _attention(db_session, "Payment job failing")

    counts = mark_platform_notification_read(source="attention", item_id=item.id, current_user=me, db=db_session)
    assert counts["unread_count"] == 0
    assert _count(db_session, other) == 1

    with pytest.raises(NotFoundException):
        mark_platform_notification_read(source="attention", item_id=999999, current_user=me, db=db_session)


def test_reopened_attention_item_is_unread_again(db_session):
    me = _admin(db_session, "me@sa.example")
    item = _attention(db_session, "Payment job failing", opened_ago=timedelta(hours=2))
    db_session.add(PlatformNotificationRead(
        user_id=me.id, source="attention", source_id=item.id, read_at=_now() - timedelta(hours=1),
    ))
    db_session.flush()
    assert _count(db_session, me) == 0

    item.reopened_at = _now() - timedelta(minutes=1)
    db_session.flush()
    assert _count(db_session, me) == 1


def test_mark_all_read_clears_badge_and_new_items_count_again(db_session):
    me = _admin(db_session, "me@sa.example")
    other = _admin(db_session, "other@sa.example")
    first = _attention(db_session, "First")
    _attention(db_session, "Second")
    mark_platform_notification_read(source="attention", item_id=first.id, current_user=me, db=db_session)

    counts = mark_all_platform_notifications_read(current_user=me, db=db_session)
    assert counts["unread_count"] == 0
    # Per-item rows are folded into the one "all" row.
    rows = db_session.query(PlatformNotificationRead).filter_by(user_id=me.id).all()
    assert [(r.source, r.source_id) for r in rows] == [("all", 0)]

    # Arrivals after "Mark all as read" count.
    later = rows[0].read_at + timedelta(seconds=5)
    db_session.add(AttentionItem(
        source="job_failure", source_key="k:new", title="New failure", severity=AttentionSeverity.P0,
        status=AttentionStatus.OPEN, correlation_id="c:new", opened_at=later, last_seen_at=later,
    ))
    _audit(db_session, other.id, ago=timedelta(seconds=-5))              # routine: never counted
    db_session.flush()
    assert _count(db_session, me) == 1


def test_feed_is_gated_by_triage_read():
    finance = User(email="fin@sa.example", role=UserRole.SUPER_ADMIN, platform_role=PlatformRole.FINANCE_READONLY)
    with pytest.raises(ForbiddenException):
        require_capability("triage.read")(current_user=finance)


def test_http_endpoints_end_to_end():
    """Over HTTP: badge count, feed, mark one read, mark all read, role gate."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.core.dependencies import get_current_user
    from app.database import Base, get_db

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)()
    try:
        me = _admin(db, "me@http.example")
        other = _admin(db, "other@http.example")
        finance = _admin(db, "fin@http.example", PlatformRole.FINANCE_READONLY)
        item = _attention(db, "Payment job failing")
        _audit(db, other.id)
        db.commit()

        current = {"user": me}
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: current["user"]
        client = TestClient(app, raise_server_exceptions=False)
        base = "/api/super-admin/notifications"

        r = client.get(f"{base}/unread-count")
        assert r.status_code == 200, r.text
        assert r.json() == {"unread_count": 1, "attention_unread": 1, "approval_unread": 0, "audit_unread": 0}

        r = client.get(base, params={"unread_only": "true"})
        assert r.status_code == 200, r.text
        assert r.json()["unread_count"] == 1 and len(r.json()["items"]) == 1

        r = client.post(f"{base}/attention/{item.id}/read")
        assert r.status_code == 200 and r.json()["unread_count"] == 0
        assert client.post(f"{base}/bogus/{item.id}/read").status_code == 422

        r = client.post(f"{base}/read-all")
        assert r.status_code == 200 and r.json()["unread_count"] == 0
        assert client.get(f"{base}/unread-count").json()["unread_count"] == 0

        current["user"] = finance
        assert client.get(f"{base}/unread-count").status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        db.close()
        engine.dispose()
