"""Item 384 (c): a queue in front of the database connections.

A request holds one connection from start to finish and needs a thread for each step. Without a limit, requests that wait for a
connection fill all 40 server threads, and the requests that hold the connections find no thread to finish on: everybody waits
until the pool gives up. So a process handles only as many requests at once as it has connections for. The rest wait here, on the
event loop, holding neither a thread nor a connection, and get the usual "busy" 503 after DB_REQUEST_QUEUE_SECONDS.

The connections not given to requests (at least 4) are for the scheduler (its lock and two jobs), the switch refresher and code that
opens a second session. SQLite has no pool, so there is no queue there.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Optional

import anyio
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.requests import Request

from app.config import settings

logger = logging.getLogger("zoiko_billing")

#: Answered without the queue: the liveness check. (/ready opens its own short connection from the ones kept back.)
NOT_QUEUED = {"/health", "/ready"}


def request_slots(dialect: str, cfg=None) -> int:
    """How many requests one process handles at once. 0 = no queue."""
    if dialect != "postgresql":
        return 0
    cfg = cfg or settings
    fixed = int(getattr(cfg, "DB_REQUEST_SLOTS", 0) or 0)
    total = max(1, int(cfg.DB_POOL_SIZE)) + max(0, int(cfg.DB_MAX_OVERFLOW))
    auto = max(1, total - max(4, total // 3))
    return min(fixed, total) if fixed > 0 else auto


class Slots:
    def __init__(self, limit: int, wait_seconds: float):
        self.limit, self.wait_seconds = limit, wait_seconds
        self._sem: Optional[anyio.Semaphore] = None
        self._loop = None

    def _semaphore(self) -> anyio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:                         # one server process has one loop; a test client makes its own
            self._loop, self._sem = loop, anyio.Semaphore(self.limit)
        return self._sem

    async def take(self):
        """Waits for a slot and returns the function that gives it back (safe to call twice)."""
        if not self.limit:
            return lambda: None
        sem = self._semaphore()
        got = False
        with anyio.move_on_after(self.wait_seconds):
            await sem.acquire()
            got = True
        if not got:
            logger.warning("Request queue: no free place after %.0f s (%d at once). See docs/PERFORMANCE_DEPLOYMENT.md.",
                           self.wait_seconds, self.limit)
            raise PoolTimeout("no free place in the request queue")
        held = [sem]

        def give_back() -> None:
            if held:
                held.pop().release()

        return give_back

    @contextlib.asynccontextmanager
    async def slot(self):
        give_back = await self.take()
        try:
            yield
        finally:
            give_back()


_slots: Optional[Slots] = None


def slots() -> Slots:
    global _slots
    if _slots is None:
        from app.database import engine

        _slots = Slots(request_slots(engine.dialect.name), float(settings.DB_REQUEST_QUEUE_SECONDS))
        if _slots.limit:
            logger.info("Request queue: %d at once per process, waits up to %.0f s.", _slots.limit, _slots.wait_seconds)
    return _slots


class DbSlotMiddleware:
    """The innermost middleware, so CORS, the security headers and the request timing also cover a queued or refused request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in NOT_QUEUED:
            await self.app(scope, receive, send)
            return
        try:
            give_back = await slots().take()
        except PoolTimeout as exc:
            from app.core.exceptions import pool_timeout_handler

            response = await pool_timeout_handler(Request(scope), exc)
            await response(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start" and any(
                    k.lower() == b"content-type" and v.startswith(b"text/event-stream") for k, v in message.get("headers", ())):
                give_back()                                # a live stream stays open for minutes and takes a place only for each read
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            give_back()
