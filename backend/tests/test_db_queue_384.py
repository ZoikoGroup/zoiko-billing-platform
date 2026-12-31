"""Item 384 (b) and (c): requests read the rollout switches from memory, wait in a queue instead of on a thread, and the recurring
jobs start later and spread out."""
import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import anyio
import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.core import db_slots, rollout
from app.core.db_slots import DbSlotMiddleware, Slots, request_slots
from app.core.scheduler import first_run, get_job_definitions


# ── (b) the switches ──

@pytest.fixture()
def reads(monkeypatch):
    """Counts the reads; `rows` is what the database holds; `down` makes a read fail."""
    db = SimpleNamespace(rows=[], count=0, down=False, threads=set())

    class Session:
        def query(self, _model):
            db.count += 1
            db.threads.add(threading.current_thread().name)
            if db.down:
                raise PoolTimeout("full")
            return SimpleNamespace(all=lambda: list(db.rows))

        def close(self):
            pass

    monkeypatch.setattr(rollout, "session_factory", Session)
    monkeypatch.setattr(rollout, "_cache", {"at": float("-inf"), "rows": None, "loaded_at": 0.0})
    monkeypatch.setattr(rollout, "_refresher", None)
    yield db
    rollout.stop_refresher()


def _row(key, mode, org=None):
    return SimpleNamespace(flag_key=key, organization_id=org, mode=mode)


def _until(check, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_a_request_never_reads_the_switches_from_the_database(reads):
    reads.rows = [_row("customer.hard_delete", "enforce")]
    rollout.start_refresher("postgresql")
    assert reads.count == 1                                                  # before the first request
    rollout._cache["at"] = float("-inf")                                     # an expired cache used to mean a read by every request
    assert all(rollout.stored_mode("customer.hard_delete", 7) == "enforce" for _ in range(50)) and reads.count == 1


def test_a_change_is_read_at_once_by_the_background_thread(reads):
    rollout.start_refresher("postgresql")
    reads.rows = [_row("customer.hard_delete", "enforce")]
    rollout.invalidate()
    assert _until(lambda: rollout.stored_mode("customer.hard_delete") == "enforce")
    assert "rollout-refresher" in reads.threads


def test_the_background_thread_keeps_reading_and_recovers(reads, monkeypatch):
    monkeypatch.setattr(rollout, "CACHE_TTL_SECONDS", 0.02)
    monkeypatch.setattr(rollout, "RETRY_SECONDS", 0.02)
    reads.down = True
    rollout.start_refresher("postgresql")
    assert rollout.stored_mode("customer.hard_delete") == "enforce"          # the strict side (384 a)
    reads.down = False
    assert _until(lambda: rollout.stored_mode("customer.hard_delete") is None)
    before = reads.count
    assert _until(lambda: reads.count > before + 2)


def test_a_thread_that_cannot_read_does_not_keep_old_values_for_ever(reads):
    rollout.start_refresher("postgresql")
    assert rollout.stored_mode("customer.hard_delete") is None
    rollout._cache["loaded_at"] -= rollout.LAST_KNOWN_SECONDS + 1
    assert rollout.stored_mode("customer.hard_delete") == "enforce"


def test_it_starts_once_stops_and_leaves_sqlite_alone(reads):
    rollout.start_refresher("sqlite")
    assert rollout._refresher is None and reads.count == 0
    rollout.start_refresher("postgresql")
    first = rollout._refresher
    rollout.start_refresher("postgresql")
    assert rollout._refresher is first
    rollout.stop_refresher()
    first.join(2)
    assert not first.is_alive()


# ── (c) the queue ──

def _cfg(size=5, overflow=5, slots=0):
    return SimpleNamespace(DB_POOL_SIZE=size, DB_MAX_OVERFLOW=overflow, DB_REQUEST_SLOTS=slots)


@pytest.mark.parametrize("cfg, places", [(_cfg(), 6), (_cfg(10, 5), 10), (_cfg(20, 10), 20), (_cfg(1, 0), 1), (_cfg(slots=8), 8), (_cfg(slots=99), 10)])
def test_the_queue_is_always_smaller_than_the_pool_unless_set(cfg, places):
    assert request_slots("postgresql", cfg) == places and request_slots("sqlite", cfg) == 0


def _app(monkeypatch, limit, wait=5.0):
    monkeypatch.setattr(db_slots, "_slots", Slots(limit, wait))
    app = FastAPI()
    app.add_middleware(DbSlotMiddleware)
    return app


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def test_a_burst_larger_than_the_threads_is_answered(monkeypatch):
    """The jam itself: a pool of 4 and more requests than threads. Each request takes a connection in one thread and needs a second
    thread to finish. Without the queue the waiting ones fill every thread."""
    pool = threading.Semaphore(4)

    def connection():
        if not pool.acquire(timeout=1.0):
            raise PoolTimeout("full")
        try:
            yield
        finally:
            pool.release()

    async def burst(app):
        anyio.to_thread.current_default_thread_limiter().total_tokens = 10
        async with _client(app) as c:
            return await asyncio.gather(*[c.get("/page") for _ in range(60)], return_exceptions=True)

    def build(limit):
        app = _app(monkeypatch, limit)

        @app.get("/page")
        def page(_=Depends(connection)):
            time.sleep(0.005)
            return {"ok": True}

        return app

    stuck = asyncio.run(burst(build(0)))
    assert any(isinstance(r, PoolTimeout) for r in stuck)
    assert [r.status_code for r in asyncio.run(burst(build(3)))] == [200] * 60


def test_a_full_queue_answers_busy_and_gives_the_place_back(monkeypatch):
    app = _app(monkeypatch, 1, wait=0.1)

    @app.get("/slow")
    async def slow():
        await asyncio.sleep(0.4)
        return {}

    @app.get("/health")
    async def health():
        return {}

    async def go():
        async with _client(app) as c:
            first = asyncio.create_task(c.get("/slow"))
            await asyncio.sleep(0.05)
            refused, healthy = await asyncio.gather(c.get("/slow"), c.get("/health"))
            return await first, refused, healthy, await c.get("/slow")

    first, refused, healthy, again = asyncio.run(go())
    assert (first.status_code, refused.status_code, healthy.status_code, again.status_code) == (200, 503, 200, 200)
    assert refused.headers["retry-after"] == "5" and "busy" in refused.text


def test_an_error_gives_the_place_back(monkeypatch):
    app = _app(monkeypatch, 1, wait=0.2)

    @app.get("/boom")
    async def boom():
        raise RuntimeError("no")

    async def go():
        async with _client(app) as c:
            for _ in range(3):
                with pytest.raises(RuntimeError):
                    await c.get("/boom")

    asyncio.run(go())


def test_an_open_live_stream_holds_no_place(monkeypatch):
    app = _app(monkeypatch, 1, wait=0.3)
    seen = []

    @app.get("/stream")
    async def stream():
        async def events():
            yield "retry: 1\n\n"
            async with _client(app) as c:                                    # the stream is open: another request is answered
                seen.append((await c.get("/page")).status_code)
            async with db_slots.slots().slot():                              # and its own read queues like a request
                seen.append("read")
            yield "data: x\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/page")
    async def page():
        return {}

    async def go():
        async with _client(app) as c:
            assert (await c.get("/stream")).status_code == 200

    asyncio.run(go())
    assert seen == [200, "read"]


def test_the_app_has_the_queue_innermost():
    from app.core.request_middleware import RequestContextMiddleware
    from app.main import app

    names = [m.cls for m in app.user_middleware]                              # outermost first
    assert names[-1] is DbSlotMiddleware and names.index(RequestContextMiddleware) < names.index(DbSlotMiddleware)


# ── the recurring jobs ──

def test_jobs_wait_for_the_users_and_never_start_together():
    now = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
    jobs = get_job_definitions()
    first = [first_run(i, minutes, 120, now) for i, (_f, minutes, _id, _n) in enumerate(jobs)]
    assert min(first) >= now + timedelta(seconds=120)
    for (_f, minutes, _id, _n), at in zip(jobs, first):
        assert at < now + timedelta(minutes=minutes, seconds=120 + 300)
    hourly = [at for (_f, minutes, _id, _n), at in zip(jobs, first) if minutes == 60]
    assert len(hourly) > 3 and len(set(hourly)) == len(hourly)


def test_the_scheduler_registers_the_later_first_run(monkeypatch):
    from apscheduler.schedulers.background import BackgroundScheduler

    from app.config import settings
    from app.core.scheduler import _register_billing_jobs

    monkeypatch.setattr(settings, "SCHEDULER_START_DELAY_SECONDS", 600)
    s = BackgroundScheduler()
    before = datetime.now(timezone.utc)
    _register_billing_jobs(s)
    s.start(paused=True)
    try:
        jobs = s.get_jobs()
        assert len(jobs) == len(get_job_definitions()) and min(j.next_run_time for j in jobs) >= before + timedelta(seconds=600)
    finally:
        s.shutdown(wait=False)
