"""An unreachable database must fail in seconds, not minutes.

Without connect_timeout libpq waits on the OS TCP timeout (~130 s per attempt
on Windows): the backend took 8+ minutes to start and every request hung for
2+ minutes before its 503."""
import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.database import pg_connect_args


def test_connect_timeout_is_set_by_default():
    args = pg_connect_args("postgresql+psycopg://u:p@db.example:5432/x", SimpleNamespace(DB_CONNECT_TIMEOUT=10))
    assert args == {"sslmode": "require", "connect_timeout": 10}


def test_url_values_win_and_zero_disables():
    url = "postgresql+psycopg://u:p@db.example:5432/x?sslmode=disable&connect_timeout=3"
    assert pg_connect_args(url, SimpleNamespace(DB_CONNECT_TIMEOUT=10)) == {"sslmode": "disable"}
    assert pg_connect_args("postgresql+psycopg://u:p@h/x", SimpleNamespace(DB_CONNECT_TIMEOUT=0)) == {"sslmode": "require"}


def test_unreachable_host_fails_within_the_timeout():
    pytest.importorskip("psycopg")
    # 10.255.255.1 is unroutable: the SYN is never answered, like a down server.
    engine = sa.create_engine("postgresql+psycopg://u:p@10.255.255.1:5432/x",
                              connect_args=pg_connect_args("postgresql+psycopg://u:p@10.255.255.1/x",
                                                           SimpleNamespace(DB_CONNECT_TIMEOUT=2)))
    start = time.monotonic()
    with pytest.raises(sa.exc.OperationalError):
        with engine.connect():
            pass
    assert time.monotonic() - start < 10


def test_reconciliation_job_logs_one_line_when_the_database_is_down(monkeypatch, caplog):
    from app.modules.tax import reconciliation_runner

    def down():
        raise sa.exc.OperationalError("SELECT 1", {}, Exception("connection timeout expired"))
    monkeypatch.setattr(reconciliation_runner, "run_once", down)
    with caplog.at_level("WARNING", logger="zoiko_billing.tax.provider"):
        assert reconciliation_runner._scheduled_run() is None
    msgs = [r.getMessage() for r in caplog.records if r.name == "zoiko_billing.tax.provider"]
    assert len(msgs) == 1 and "database unreachable" in msgs[0] and "connection timeout expired" in msgs[0]
    assert not any(r.exc_info for r in caplog.records)


def test_get_db_does_not_retry_a_connect_timeout(monkeypatch):
    import app.database as database
    from app.core.exceptions import ServiceUnavailableException

    calls = {"n": 0}

    class _Session:
        def execute(self, *a, **k):
            calls["n"] += 1
            raise sa.exc.OperationalError("SELECT 1", {}, Exception("connection timeout expired"))
        connection = execute

        def close(self):
            pass
    monkeypatch.setattr(database, "SessionLocal", _Session)
    with pytest.raises(ServiceUnavailableException):
        next(database.get_db())
    assert calls["n"] == 1


def test_get_db_still_retries_a_quick_failure(monkeypatch):
    import app.database as database

    calls = {"n": 0}

    class _Session:
        def execute(self, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise sa.exc.OperationalError("SELECT 1", {}, Exception("could not translate host name"))
        connection = execute

        def close(self):
            pass
    monkeypatch.setattr(database, "SessionLocal", _Session)
    monkeypatch.setattr(database.time, "sleep", lambda s: None) if hasattr(database, "time") else None
    gen = database.get_db()
    assert next(gen) is not None
    assert calls["n"] == 2


def test_a_failed_connect_is_not_reported_as_pool_saturation(monkeypatch, caplog):
    import app.database as database

    pool = database.TimedQueuePool(lambda: (_ for _ in ()).throw(sa.exc.OperationalError("x", {}, Exception("down"))),
                                   pool_size=1, max_overflow=0, timeout=1)
    monkeypatch.setattr(database.settings, "DB_POOL_WAIT_WARN_SECONDS", -1)
    database.TimedQueuePool._last_warn = 0.0
    with caplog.at_level("WARNING", logger="zoiko_billing"):
        with pytest.raises(Exception):
            pool.connect()
    assert not any("pool saturated" in r.getMessage() for r in caplog.records)
