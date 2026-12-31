"""In-app notification and email-delivery-status endpoints for org users.

GET  /notifications                     — the caller's bell notifications (paged by before_id)
GET  /notifications/unread-count        — badge count
GET  /notifications/stream              — live bell updates (Server-Sent Events)
POST /notifications/{id}/read           — mark one read
POST /notifications/read-all            — mark all read
GET  /notifications/email-delivery-status — SMTP configured? last send result
"""

import asyncio
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.db_slots import slots
from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.notifications import in_app
from app.modules.notifications.realtime import broker

logger = logging.getLogger("zoiko_billing")

router = APIRouter(prefix="/notifications", tags=["Notifications"])

# A stream re-reads its state at least this often even without a wake-up,
# which is what carries notifications written by another worker process.
# It doubles as the keep-alive interval (proxies drop idle connections).
# Each check is one indexed aggregate query (in_app.stream_state).
STREAM_CHECK_SECONDS = 15.0
# Streams end after this long and the client reconnects at once, which
# re-runs authentication (an expired token, a disabled user or a role
# change ends live updates within this window).
STREAM_MAX_SECONDS = 270.0


def _org_user(current_user=Depends(get_current_user)):
    if not getattr(current_user, "organization_id", None):
        raise HTTPException(status_code=403, detail="Notifications are available to organization users only.")
    return current_user


@router.get("")
def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(30, ge=1, le=100),
    before_id: Optional[int] = Query(None, ge=1),
    category: Optional[str] = Query(None, pattern="^(invoices|payments|subscriptions|other)$"),
    db: Session = Depends(get_db),
    user=Depends(_org_user),
):
    return in_app.list_for_user(db, user, unread_only=unread_only, limit=limit,
                                before_id=before_id, category=category)


@router.get("/unread-count")
def get_unread_count(db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"unread_count": in_app.unread_count(db, user)}


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _read_state(user_id: int, organization_id: int, after_id: Optional[int]):
    """One short-lived session per check, so an open stream never pins a
    pooled database connection while it waits."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return in_app.stream_state(db, user_id, organization_id, after_id)
    finally:
        db.close()


async def _events(request: Request, user_id: int, organization_id: int, after_id: Optional[int]):
    sub = broker.subscribe(organization_id)
    started = time.monotonic()
    try:
        # retry: how long the browser waits before reconnecting after a drop.
        yield "retry: 3000\n\n"
        async with slots().slot():                          # each read queues like a request; the wait between reads holds nothing
            state = await run_in_threadpool(_read_state, user_id, organization_id, after_id)
        # On a reconnect with after_id, items are only the ones missed meanwhile.
        yield _sse("snapshot", state)
        last_id, last_unread = state["latest_id"], state["unread_count"]
        while time.monotonic() - started < STREAM_MAX_SECONDS:
            woke = await sub.wait(STREAM_CHECK_SECONDS)
            if await request.is_disconnected():
                return
            try:
                async with slots().slot():
                    state = await run_in_threadpool(_read_state, user_id, organization_id, last_id)
            except Exception:  # noqa: BLE001 - a transient DB blip keeps the stream open
                logger.warning("[in_app] stream state read failed user=%s", user_id, exc_info=True)
                yield ": retry\n\n"
                continue
            if state["items"] or state["unread_count"] != last_unread:
                yield _sse("update", state)
                last_id, last_unread = state["latest_id"], state["unread_count"]
            elif not woke:
                yield ": ping\n\n"
        yield _sse("reconnect", {"after_id": last_id})
    except asyncio.CancelledError:  # client went away
        raise
    finally:
        broker.unsubscribe(sub)


@router.get("/stream")
def stream_notifications(
    request: Request,
    after_id: Optional[int] = Query(None, ge=0),
    db: Session = Depends(get_db),
    user=Depends(_org_user),
):
    """Live bell updates as Server-Sent Events.

    Events:
      snapshot  — on connect: {unread_count, latest_id, items}; with after_id,
                  items are only those newer than it (missed while away)
      update    — new notifications and/or a changed unread count (another
                  tab or device marked some read), same shape
      reconnect — the stream is ending on purpose; reconnect with after_id
    Comment lines (": ping") keep idle connections open through proxies.
    """
    user_id, organization_id = user.id, user.organization_id
    # The request's session is only needed for authentication; release its
    # connection now rather than holding it for the life of the stream.
    db.close()
    return StreamingResponse(
        _events(request, user_id, organization_id, after_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"updated": in_app.mark_read(db, user)}


@router.post("/{notification_id}/read")
def mark_one_read(notification_id: int, db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"updated": in_app.mark_read(db, user, notification_id)}


@router.get("/attention")
def get_attention_summary(db: Session = Depends(get_db), user=Depends(_org_user)):
    """Overdue invoices, expiring contracts and 30+ day aging, as exact counts
    plus the top rows -- the notifications page's "Needs attention" panel."""
    from app.modules.notifications.attention import attention_summary

    return attention_summary(db, user.organization_id)


@router.get("/email-delivery-status")
def get_email_delivery_status(db: Session = Depends(get_db), user=Depends(_org_user)):
    return in_app.email_delivery_status(db, user.organization_id)
