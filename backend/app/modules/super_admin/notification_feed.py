"""
Super Admin platform notification feed with per-user read state.

A Super Admin belongs to no organization, so the org bell
(modules/notifications, in_app.py) does not apply. Their notifications are the
platform's real signals:

  - attention items that are still open (OPEN / ACKNOWLEDGED / ASSIGNED /
    MITIGATING / MONITORING), dated by when they opened or last reopened;
  - platform audit events from the last FEED_WINDOW_DAYS days, except the
    viewer's own actions (nobody needs to be notified of what they just did).

Read state lives in platform_notification_reads (models.PlatformNotificationRead):
a row per item read plus one "all" row for the last "Mark all as read".
An item is unread when it arrived after the "all" row and has no read row of
its own; a reopened attention item is unread again if it reopened after it
was read. Audit payloads are never exposed: events carry action, entity,
actor and reason only, like the triage summary.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.auth.models import User
from app.modules.super_admin.models import (
    AttentionItem,
    AttentionStatus,
    PlatformAuditLog,
    PlatformNotificationRead,
)

FEED_WINDOW_DAYS = 30
ATTENTION = "attention"
AUDIT = "audit"
ALL = "all"
SOURCES = (ATTENTION, AUDIT)

ATTENTION_LINK = "/super-admin/triage"
AUDIT_LINK = "/super-admin/audit-logs"

OPEN_LIKE_STATUSES = (
    AttentionStatus.OPEN,
    AttentionStatus.ACKNOWLEDGED,
    AttentionStatus.ASSIGNED,
    AttentionStatus.MITIGATING,
    AttentionStatus.MONITORING,
)


def _utcnow() -> datetime:
    """Naive UTC, the form attention_items and the read table hold."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    value = _aware(value)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def _humanize(value) -> str:
    text = str(getattr(value, "value", value) or "").replace("_", " ").strip().lower()
    return text[:1].upper() + text[1:] if text else "Platform event"


class PlatformNotificationFeed:
    def __init__(self, db: Session, user):
        self.db = db
        self.user_id = user.id

    # ── read state ─────────────────────────────────────────────────────

    def _read_all_at(self) -> Optional[datetime]:
        row = (
            self.db.query(PlatformNotificationRead.read_at)
            .filter(
                PlatformNotificationRead.user_id == self.user_id,
                PlatformNotificationRead.source == ALL,
                PlatformNotificationRead.source_id == 0,
            )
            .first()
        )
        return row[0] if row else None

    def _item_read(self, source: str, id_column, notified_column=None):
        """EXISTS: this user has a read row for the item (for attention, one
        written at or after the item last (re)opened)."""
        conditions = [
            PlatformNotificationRead.user_id == self.user_id,
            PlatformNotificationRead.source == source,
            PlatformNotificationRead.source_id == id_column,
        ]
        if notified_column is not None:
            conditions.append(PlatformNotificationRead.read_at >= notified_column)
        return exists().where(and_(*conditions))

    # ── queries ────────────────────────────────────────────────────────

    @staticmethod
    def _attention_notified_at():
        return func.coalesce(AttentionItem.reopened_at, AttentionItem.opened_at)

    def _attention_query(self, unread_only: bool, read_all_at: Optional[datetime]):
        q = self.db.query(AttentionItem).filter(AttentionItem.status.in_(OPEN_LIKE_STATUSES))
        if unread_only:
            q = q.filter(self._attention_unread(read_all_at))
        return q

    def _attention_unread(self, read_all_at: Optional[datetime]):
        notified = self._attention_notified_at()
        conditions = [~self._item_read(ATTENTION, AttentionItem.id, notified)]
        if read_all_at is not None:
            conditions.append(notified > read_all_at)
        return and_(*conditions)

    def _audit_query(self, unread_only: bool, read_all_at: Optional[datetime]):
        window_start = datetime.now(timezone.utc) - timedelta(days=FEED_WINDOW_DAYS)
        q = self.db.query(PlatformAuditLog).filter(
            PlatformAuditLog.created_at >= window_start,
            or_(PlatformAuditLog.actor_id.is_(None), PlatformAuditLog.actor_id != self.user_id),
        )
        if unread_only:
            q = q.filter(self._audit_unread(read_all_at))
        return q

    def _audit_unread(self, read_all_at: Optional[datetime]):
        conditions = [~self._item_read(AUDIT, PlatformAuditLog.id)]
        if read_all_at is not None:
            conditions.append(PlatformAuditLog.created_at > _aware(read_all_at))
        return and_(*conditions)

    def _count(self, query) -> int:
        return query.order_by(None).with_entities(func.count()).scalar() or 0

    def unread_counts(self) -> dict:
        read_all_at = self._read_all_at()
        attention = self._count(self._attention_query(True, read_all_at))
        audit = self._count(self._audit_query(True, read_all_at))
        return {"unread_count": attention + audit, "attention_unread": attention, "audit_unread": audit}

    def list(self, unread_only: bool = False, limit: int = 50) -> dict:
        read_all_at = self._read_all_at()
        notified = self._attention_notified_at()
        attention_rows = (
            self._attention_query(unread_only, read_all_at)
            .add_columns(notified.label("notified_at"), self._attention_unread(read_all_at).label("unread"))
            .order_by(notified.desc(), AttentionItem.id.desc())
            .limit(limit)
            .all()
        )
        audit_rows = (
            self._audit_query(unread_only, read_all_at)
            .add_columns(self._audit_unread(read_all_at).label("unread"))
            .order_by(PlatformAuditLog.created_at.desc(), PlatformAuditLog.id.desc())
            .limit(limit)
            .all()
        )
        actor_ids = {row[0].actor_id for row in audit_rows if row[0].actor_id}
        emails = (
            dict(self.db.query(User.id, User.email).filter(User.id.in_(actor_ids)).all()) if actor_ids else {}
        )

        items = []
        for item, notified_at, unread in attention_rows:
            severity = getattr(item.severity, "value", item.severity)
            status = getattr(item.status, "value", item.status)
            items.append({
                "key": f"{ATTENTION}:{item.id}",
                "source": ATTENTION,
                "id": item.id,
                "title": item.title,
                "body": item.description,
                "severity": str(severity).lower() if severity else None,
                "status": str(status).lower() if status else None,
                "occurrence_count": item.occurrence_count,
                "actor_email": None,
                "link": ATTENTION_LINK,
                "created_at": _iso(notified_at),
                "read": not bool(unread),
                "_sort": _aware(notified_at),
            })
        for event, unread in audit_rows:
            subject = f"{event.entity_type} #{event.entity_id}" if event.entity_id is not None else event.entity_type
            items.append({
                "key": f"{AUDIT}:{event.id}",
                "source": AUDIT,
                "id": event.id,
                "title": _humanize(event.action),
                "body": f"{subject} · {event.reason}" if event.reason else subject,
                "severity": None,
                "status": None,
                "occurrence_count": None,
                "actor_email": emails.get(event.actor_id) if event.actor_id else None,
                "link": AUDIT_LINK,
                "created_at": _iso(event.created_at),
                "read": not bool(unread),
                "_sort": _aware(event.created_at),
            })
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        items.sort(key=lambda i: (i["_sort"] or epoch, i["source"] == ATTENTION, i["id"]), reverse=True)
        for i in items:
            del i["_sort"]

        counts = self.unread_counts()
        total = self._count(self._attention_query(False, read_all_at)) + self._count(
            self._audit_query(False, read_all_at)
        )
        return {
            "items": items[:limit],
            "total": total,
            "window_days": FEED_WINDOW_DAYS,
            **counts,
        }

    # ── writes ─────────────────────────────────────────────────────────

    def _upsert(self, source: str, source_id: int, at: datetime) -> None:
        row = (
            self.db.query(PlatformNotificationRead)
            .filter(
                PlatformNotificationRead.user_id == self.user_id,
                PlatformNotificationRead.source == source,
                PlatformNotificationRead.source_id == source_id,
            )
            .first()
        )
        if row is None:
            self.db.add(PlatformNotificationRead(user_id=self.user_id, source=source, source_id=source_id, read_at=at))
        else:
            row.read_at = at
        self.db.flush()

    def mark_read(self, source: str, item_id: int) -> dict:
        if source not in SOURCES:
            raise BadRequestException(f"Unknown notification source: {source}")
        model = AttentionItem if source == ATTENTION else PlatformAuditLog
        if self.db.query(model.id).filter(model.id == item_id).first() is None:
            raise NotFoundException("Notification not found")
        self._upsert(source, item_id, _utcnow())
        return self.unread_counts()

    def mark_all_read(self) -> dict:
        now = _utcnow()
        # The "all" row covers everything before now, so per-item rows are redundant.
        self.db.query(PlatformNotificationRead).filter(
            PlatformNotificationRead.user_id == self.user_id,
            PlatformNotificationRead.source != ALL,
        ).delete(synchronize_session=False)
        self._upsert(ALL, 0, now)
        return self.unread_counts()
