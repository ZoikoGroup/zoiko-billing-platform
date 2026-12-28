"""
Super Admin platform notification feed with per-user read state.

A Super Admin belongs to no organization, so the org bell
(modules/notifications, in_app.py) does not apply. Their notifications are the
platform's real signals:

  - attention items that are still open (OPEN / ACKNOWLEDGED / ASSIGNED /
    MITIGATING / MONITORING), dated by when they opened or last reopened;
  - approvals waiting for the viewer: held platform-role changes and staff
    invitations another administrator asked for (Platform Administrators,
    never their own request or a change to their own roles), and tax changes
    in the approvals inbox the viewer can approve (maker != checker).

Routine audit rows (bulk staging, source registration, role saves, ...) are
NOT notifications: they stay on the Audit page only (24 Dec 2026).

Read state lives in platform_notification_reads (models.PlatformNotificationRead):
a row per item read plus one "all" row for the last "Mark all as read".
An item is unread when it arrived after the "all" row and has no read row of
its own; a reopened attention item is unread again if it reopened after it
was read. Audit payloads are never exposed: events carry action, entity,
actor and reason only, like the triage summary.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import and_, exists, func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.people import person_label
from app.modules.auth.models import User
from app.modules.super_admin.models import (
    AttentionItem,
    AttentionStatus,
    PlatformAuditLog,
    PlatformNotificationRead,
)

FEED_WINDOW_DAYS = 30
ATTENTION = "attention"
AUDIT = "audit"            # legacy: no longer listed; mark-read still accepted from old clients
ALL = "all"
ROLE_CHANGE = "role_change"
STAFF_INVITE = "staff_invite"
# Tax approvals inbox kinds -> read-state source (the column holds 20 characters).
TAX_SOURCES = {
    "staged_rate": "tx_rate", "tax_code_set": "tx_codes", "rule_pack": "tx_pack",
    "market_availability": "tx_market", "activation_cancel": "tx_cancel", "rollback": "tx_rollback",
}
# Generic maker-checker requests (ApprovalRequest.request_type -> read-state source). Keyed by the ApprovalRequest id.
REQUEST_SOURCES = {
    "catalog_version_publish": "catalog_publish",
    "circuit_breaker_change": "breaker_change",
    "entitlement_override": "entitle_override",
}
APPROVAL_SOURCES = (ROLE_CHANGE, STAFF_INVITE, *TAX_SOURCES.values(), *REQUEST_SOURCES.values())
SOURCES = (ATTENTION, AUDIT, *APPROVAL_SOURCES)

ATTENTION_LINK = "/super-admin/triage"
AUDIT_LINK = "/super-admin/audit-logs"
ROLE_CHANGE_LINK = "/super-admin/platform-roles"
STAFF_INVITE_LINK = "/super-admin/zoiko-staff"
TAX_INBOX_LINK = "/super-admin/tax/inbox"
CATALOG_LINK = "/super-admin/commercial/plans"
BREAKER_LINK = "/super-admin/kill-switch"
OVERRIDE_LINK = "/super-admin/commercial/overrides"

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

    # ── approvals waiting for this user ───────────────────────────────

    def _user(self):
        return self.db.query(User).filter(User.id == self.user_id).first()

    def _approvals(self) -> list:
        """Live approvals the viewer can decide, newest first. Each is
        {source, id, title, body, link, at (aware datetime), requested_by}."""
        user = self._user()
        if user is None:
            return []
        out = []
        from app.modules.super_admin import owner_bootstrap as ob

        if ob.is_platform_administrator(user):
            from app.modules.super_admin.role_change_models import PENDING as RC_PENDING, PlatformRoleChangeRequest
            from app.modules.super_admin.staff_invite_models import PlatformStaffInvite
            from app.modules.super_admin.staff_invite_service import PENDING as INV_PENDING, _expired

            changes = (self.db.query(PlatformRoleChangeRequest)
                       .filter(PlatformRoleChangeRequest.status == RC_PENDING,
                               PlatformRoleChangeRequest.requested_by != self.user_id,
                               PlatformRoleChangeRequest.target_user_id != self.user_id).all())
            people = {u.id: u for u in self.db.query(User).filter(
                User.id.in_({c.target_user_id for c in changes} | {c.requested_by for c in changes})).all()} if changes else {}
            for c in changes:
                target = people.get(c.target_user_id)
                roles = ", ".join(_humanize(r) for r in (c.grant_roles or [])) or "a role change"
                out.append({"source": ROLE_CHANGE, "id": c.id, "link": ROLE_CHANGE_LINK, "at": _aware(c.requested_at),
                            "title": f"Role change waiting for your approval: {target.email if target else 'a staff member'}",
                            "body": f"Grant {roles}", "requested_by": people.get(c.requested_by)})
            invites = (self.db.query(PlatformStaffInvite)
                       .filter(PlatformStaffInvite.status == INV_PENDING, PlatformStaffInvite.requested_by != self.user_id).all())
            askers = {u.id: u for u in self.db.query(User).filter(User.id.in_({i.requested_by for i in invites})).all()} if invites else {}
            for i in invites:
                if _expired(i):
                    continue
                roles = ", ".join(_humanize(r) for r in (i.roles or []))
                out.append({"source": STAFF_INVITE, "id": i.id, "link": STAFF_INVITE_LINK, "at": _aware(i.requested_at),
                            "title": f"Staff invitation waiting for your approval: {i.email}",
                            "body": roles or None, "requested_by": askers.get(i.requested_by)})

        from app.core.capabilities import has_capability

        if has_capability(user, "tax_registry.read"):
            from app.modules.tax.approvals_inbox import approvals_inbox

            items = [i for i in approvals_inbox(self.db, user, None) if i.get("can_approve") and i.get("kind") in TAX_SOURCES]
            askers = {u.id: u for u in self.db.query(User).filter(
                User.id.in_({i["submitted_by"] for i in items if i.get("submitted_by")})).all()} if items else {}
            for i in items:
                at = None
                if i.get("submitted_at"):
                    try:
                        at = _aware(datetime.fromisoformat(str(i["submitted_at"]).replace("Z", "+00:00")))
                    except ValueError:
                        at = None
                out.append({"source": TAX_SOURCES[i["kind"]], "id": i["id"], "link": TAX_INBOX_LINK, "at": at,
                            "title": f"Tax change waiting for your approval: {i.get('title') or _humanize(i['kind'])}",
                            "body": _humanize(i["kind"]), "requested_by": askers.get(i.get("submitted_by"))})
        out.extend(self._requests(user))
        return out

    def _requests(self, user) -> list:
        """Pending catalog-publish, circuit-breaker and entitlement-override requests the viewer may decide: never their own
        (the decision routes refuse self-approval), a circuit-breaker change only with circuit_breaker.manage (the decision
        route's gate); catalog publishes and overrides are decided by any Zoiko staff Super Admin (their routes' gate)."""
        from app.core.capabilities import has_capability
        from app.modules.commercial.enums import ApprovalStatus
        from app.modules.super_admin.models import ApprovalRequest

        kinds = ["catalog_version_publish", "entitlement_override"]
        if has_capability(user, "circuit_breaker.manage"):
            kinds.append("circuit_breaker_change")
        rows = (self.db.query(ApprovalRequest)
                .filter(ApprovalRequest.status == ApprovalStatus.PENDING, ApprovalRequest.request_type.in_(kinds),
                        (ApprovalRequest.requested_by_user_id.is_(None)) | (ApprovalRequest.requested_by_user_id != self.user_id))
                .all())
        if not rows:
            return []
        askers = {u.id: u for u in self.db.query(User).filter(
            User.id.in_({r.requested_by_user_id for r in rows if r.requested_by_user_id})).all()}
        plan_of = {}
        catalog_ids = [r.id for r in rows if r.request_type == "catalog_version_publish"]
        if catalog_ids:
            from app.modules.commercial.models import CommercialPlanVersion

            plan_of = dict(self.db.query(CommercialPlanVersion.approval_request_id, CommercialPlanVersion.plan_id)
                           .filter(CommercialPlanVersion.approval_request_id.in_(catalog_ids)).all())
        out = []
        for r in rows:
            scope = r.scope or {}
            if r.request_type == "catalog_version_publish":
                plan_id = plan_of.get(r.id)
                link = f"{CATALOG_LINK}/{plan_id}/versions" if plan_id else CATALOG_LINK
                title = "Catalog publish waiting for your approval"
            elif r.request_type == "circuit_breaker_change":
                link = BREAKER_LINK
                enabled = (r.proposed_state or {}).get("enabled")
                what = "pause" if enabled else "resume" if enabled is not None else "change"
                title = f"Circuit breaker {what} waiting for your approval: {_humanize(scope.get('breaker_scope') or 'breaker')}"
            else:
                link = OVERRIDE_LINK
                title = "Entitlement override waiting for your approval"
            out.append({"source": REQUEST_SOURCES[r.request_type], "id": r.id, "link": link, "at": _aware(r.requested_at),
                        "title": title, "body": (r.reason or "")[:200] or None,
                        "requested_by": askers.get(r.requested_by_user_id)})
        return out

    def _read_keys(self) -> set:
        rows = (self.db.query(PlatformNotificationRead.source, PlatformNotificationRead.source_id)
                .filter(PlatformNotificationRead.user_id == self.user_id,
                        PlatformNotificationRead.source.in_(APPROVAL_SOURCES)).all())
        return {(s, i) for s, i in rows}

    @staticmethod
    def _approval_unread(item: dict, read_keys: set, read_all_at: Optional[datetime]) -> bool:
        if (item["source"], item["id"]) in read_keys:
            return False
        if read_all_at is not None and item["at"] is not None and item["at"] <= _aware(read_all_at):
            return False
        return True

    def _count(self, query) -> int:
        return query.order_by(None).with_entities(func.count()).scalar() or 0

    def unread_counts(self) -> dict:
        read_all_at = self._read_all_at()
        attention = self._count(self._attention_query(True, read_all_at))
        read_keys = self._read_keys()
        approvals = sum(1 for a in self._approvals() if self._approval_unread(a, read_keys, read_all_at))
        # audit_unread stays in the response (always 0) for older clients.
        return {"unread_count": attention + approvals, "attention_unread": attention, "approval_unread": approvals,
                "audit_unread": 0}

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
        items = []
        for item, notified_at, unread in attention_rows:
            severity = getattr(item.severity, "value", item.severity)
            status = getattr(item.status, "value", item.status)
            items.append({
                "key": f"{ATTENTION}:{item.id}",
                "source": ATTENTION,
                "category": ATTENTION,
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
        read_keys = self._read_keys()
        approvals = self._approvals()
        for a in approvals:
            unread = self._approval_unread(a, read_keys, read_all_at)
            if unread_only and not unread:
                continue
            asker = a.get("requested_by")
            items.append({
                "key": f"{a['source']}:{a['id']}",
                "source": a["source"],
                "category": "approval",
                "id": a["id"],
                "title": a["title"],
                "body": a.get("body"),
                "severity": None,
                "status": "pending",
                "occurrence_count": None,
                "actor_email": asker.email if asker else None,
                "actor_label": person_label(asker),
                "link": a["link"],
                "created_at": _iso(a["at"]),
                "read": not unread,
                "_sort": a["at"],
            })
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        items.sort(key=lambda i: (i["_sort"] or epoch, i["source"] == ATTENTION, i["id"]), reverse=True)
        for i in items:
            del i["_sort"]

        counts = self.unread_counts()
        total = self._count(self._attention_query(False, read_all_at)) + len(approvals)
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
        if source in (ATTENTION, AUDIT):
            model = AttentionItem if source == ATTENTION else PlatformAuditLog
            if self.db.query(model.id).filter(model.id == item_id).first() is None:
                raise NotFoundException("Notification not found")
        elif not any(a["source"] == source and a["id"] == item_id for a in self._approvals()):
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
