"""Real-time wake-ups for in-app notification streams.

Every open bell stream (GET /api/notifications/stream) subscribes here for
its organization. When a transaction that wrote or read-marked notifications
commits, the organization's subscribers are woken and re-read their own
state from the database, so a stream only ever reports committed rows.

The broker is per process. Streams also re-check the database on a short
timer (see router.STREAM_CHECK_SECONDS), so a notification written by
another worker process or by the scheduler leader still arrives within
seconds; same-process writes arrive immediately.

Publishing is thread-safe: sync endpoints and scheduler jobs commit on
worker threads, while the streams wait on the event loop.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Dict, Optional, Set

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko_billing")

_PENDING_KEY = "in_app_notify_orgs"


class Subscription:
    """One stream's wake-up signal. wait() returns True when woken, False on timeout."""

    def __init__(self, organization_id: int, loop: asyncio.AbstractEventLoop):
        self.organization_id = organization_id
        self._loop = loop
        self._event = asyncio.Event()

    def _wake(self) -> None:
        self._event.set()

    def wake_threadsafe(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self._wake)
        except RuntimeError:  # loop closed: the stream is gone
            pass

    async def wait(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            return False
        self._event.clear()
        return True


class Broker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: Dict[int, Set[Subscription]] = {}

    def subscribe(self, organization_id: int, loop: Optional[asyncio.AbstractEventLoop] = None) -> Subscription:
        sub = Subscription(organization_id, loop or asyncio.get_running_loop())
        with self._lock:
            self._subs.setdefault(organization_id, set()).add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.organization_id)
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    self._subs.pop(sub.organization_id, None)

    def publish(self, organization_id: int) -> int:
        with self._lock:
            subs = list(self._subs.get(organization_id, ()))
        for sub in subs:
            sub.wake_threadsafe()
        return len(subs)

    def subscriber_count(self, organization_id: Optional[int] = None) -> int:
        with self._lock:
            if organization_id is None:
                return sum(len(s) for s in self._subs.values())
            return len(self._subs.get(organization_id, ()))


broker = Broker()


def publish_on_commit(db: Session, organization_id: Optional[int]) -> None:
    """Wake the organization's streams once db's current transaction commits
    (never for a rolled-back write)."""
    if not organization_id:
        return
    db.info.setdefault(_PENDING_KEY, set()).add(int(organization_id))


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    orgs = session.info.pop(_PENDING_KEY, None)
    if not orgs:
        return
    for org_id in orgs:
        try:
            broker.publish(org_id)
        except Exception:  # noqa: BLE001 - a wake-up never breaks a commit
            logger.exception("[in_app] realtime publish failed org=%s", org_id)


@event.listens_for(Session, "after_rollback")
def _drop_on_rollback(session: Session) -> None:
    # A full rollback discards the writes, so nothing to announce. (A
    # savepoint rollback does not fire this; a spurious wake-up is harmless.)
    session.info.pop(_PENDING_KEY, None)
