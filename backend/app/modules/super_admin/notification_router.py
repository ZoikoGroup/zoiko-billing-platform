"""Super Admin notifications: the platform feed behind the top-bar bell and
/super-admin/notifications (see notification_feed.py).

GET  /super-admin/notifications                       — feed + unread counts
GET  /super-admin/notifications/unread-count          — bell badge
POST /super-admin/notifications/read-all              — mark everything read
POST /super-admin/notifications/{source}/{id}/read    — mark one read

Gated by triage.read: the feed shows the same open attention items and
redacted audit events the triage summary does. Read state is per user.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.super_admin.notification_feed import PlatformNotificationFeed

router = APIRouter(prefix="/super-admin/notifications", tags=["Super Admin"])


class PlatformNotificationUnreadCounts(BaseModel):
    unread_count: int
    attention_unread: int
    approval_unread: int = 0
    audit_unread: int = 0          # always 0: audit rows stay on the Audit page


class PlatformNotificationItem(BaseModel):
    key: str
    source: str
    category: str = "attention"    # attention | approval
    id: int
    title: str
    body: Optional[str] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    occurrence_count: Optional[int] = None
    actor_email: Optional[str] = None
    actor_label: Optional[str] = None
    link: str
    created_at: Optional[str] = None
    read: bool


class PlatformNotificationFeedResponse(PlatformNotificationUnreadCounts):
    items: list[PlatformNotificationItem]
    total: int
    window_days: int


@router.get("", response_model=PlatformNotificationFeedResponse)
def list_platform_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability("triage.read")),
    db: Session = Depends(get_db),
):
    return PlatformNotificationFeed(db, current_user).list(unread_only=unread_only, limit=limit)


@router.get("/unread-count", response_model=PlatformNotificationUnreadCounts)
def get_platform_notification_unread_count(
    current_user=Depends(require_capability("triage.read")),
    db: Session = Depends(get_db),
):
    return PlatformNotificationFeed(db, current_user).unread_counts()


@router.post("/read-all", response_model=PlatformNotificationUnreadCounts)
def mark_all_platform_notifications_read(
    current_user=Depends(require_capability("triage.read")),
    db: Session = Depends(get_db),
):
    counts = PlatformNotificationFeed(db, current_user).mark_all_read()
    db.commit()
    return counts


@router.post("/{source}/{item_id}/read", response_model=PlatformNotificationUnreadCounts)
def mark_platform_notification_read(
    source: str = Path(..., pattern="^(attention|audit|role_change|staff_invite|tx_[a-z]{3,10}|catalog_publish|breaker_change|entitle_override)$"),
    item_id: int = Path(..., ge=1),
    current_user=Depends(require_capability("triage.read")),
    db: Session = Depends(get_db),
):
    counts = PlatformNotificationFeed(db, current_user).mark_read(source, item_id)
    db.commit()
    return counts
