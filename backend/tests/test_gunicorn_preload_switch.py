"""GUNICORN_PRELOAD (decided 18 Dec 2026): load the app and build the routes once in the gunicorn master, before the
workers fork. Default OFF: with the switch unset gunicorn.conf.py defines exactly what it defined before (only the
timeout). With it on, the master builds the routes in `on_starting` and every worker resets what the import created
(`post_fork` -> app.core.fork_safety.reset_after_fork)."""
import json
import os
import runpy
from pathlib import Path

import pytest

from app.core import fork_safety

CONF = Path(__file__).resolve().parents[1] / "gunicorn.conf.py"


def _conf(monkeypatch, preload=None, timeout=None):
    for name, value in (("GUNICORN_PRELOAD", preload), ("GUNICORN_TIMEOUT", timeout)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    return runpy.run_path(str(CONF))


def _public(ns):
    return {k for k, v in ns.items() if not k.startswith("_") and k != "os"}


@pytest.mark.parametrize("value", [None, "", "0", "false", "no", "off", "anything else"])
def test_switch_off_leaves_the_config_as_it_was(monkeypatch, value):
    ns = _conf(monkeypatch, preload=value)
    assert _public(ns) == {"timeout"} and ns["timeout"] == 120            # the same single setting as before the switch


def test_the_timeout_setting_still_comes_from_its_own_variable(monkeypatch):
    assert _conf(monkeypatch, timeout="45")["timeout"] == 45
    assert _conf(monkeypatch, preload="1", timeout="45")["timeout"] == 45


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " On "])
def test_switch_on_preloads_and_adds_exactly_two_hooks(monkeypatch, value):
    ns = _conf(monkeypatch, preload=value)
    assert _public(ns) == {"timeout", "preload_app", "on_starting", "post_fork"}
    assert ns["preload_app"] is True and ns["timeout"] == 120


def test_on_starting_builds_the_routes_once_in_the_master(monkeypatch):
    import app.core.warmup as warmup

    built = []
    monkeypatch.setattr(warmup, "warm_up_routes", lambda app: built.append(app))
    monkeypatch.setattr(fork_safety, "prepare_for_fork", lambda: built.append("pool closed"))
    sentinel = object()

    class Server:                                                       # what gunicorn's Arbiter gives the hook
        class app:
            @staticmethod
            def wsgi():
                return sentinel

    _conf(monkeypatch, preload="1")["on_starting"](Server)
    assert built == [sentinel, "pool closed"]                          # routes first, then the pool is emptied


def test_post_fork_resets_what_the_import_created(monkeypatch):
    calls = []
    monkeypatch.setattr(fork_safety, "reset_after_fork", lambda: calls.append("reset") or [])
    _conf(monkeypatch, preload="1")["post_fork"](object(), object())
    assert calls == ["reset"]


def test_the_hook_names_are_real_gunicorn_settings(monkeypatch):
    config = pytest.importorskip("gunicorn.config")                    # gunicorn needs Linux (CI); skipped on Windows
    known = {s.name for s in config.KNOWN_SETTINGS}
    assert {"preload_app", "on_starting", "post_fork", "timeout"} <= known


# ── reset_after_fork: the engine and the other import-time objects ─────────────────────────────────────────────────

def test_reset_after_fork_replaces_the_pool_and_leaves_the_parents_connection_open():
    from app import database

    engine = database.engine
    with engine.connect() as conn:
        conn.exec_driver_sql("select 1")
    old_pool = engine.pool
    raw = engine.raw_connection()                                      # a connection the "master" opened and still owns
    parent_dbapi = raw.dbapi_connection
    try:
        done = fork_safety.reset_after_fork()
        assert "sqlalchemy engine" in done
        assert engine.pool is not old_pool and engine.pool.checkedin() == 0     # the new pool holds nothing
        parent_dbapi.cursor().execute("select 1")                      # close=False: the master's connection is untouched
        with engine.connect() as conn:                                  # and the engine works again, on a new connection
            assert conn.exec_driver_sql("select 1").scalar() == 1
    finally:
        parent_dbapi.close()


def test_reset_after_fork_resets_the_redis_probe_and_the_email_executor():
    import app.core.cache_service as cache
    import app.services.email_foundation.async_dispatcher as dispatcher

    old_executor = dispatcher._email_executor
    cache._redis, cache._redis_ok = object(), True
    done = fork_safety.reset_after_fork()
    assert {"redis client", "email executor"} <= set(done)
    assert cache._redis is None and cache._redis_ok is None
    assert dispatcher._email_executor is not old_executor


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork (Linux CI)")
def test_a_forked_worker_does_not_reuse_a_connection_the_master_opened():
    """A real fork. The master opens a connection and leaves it in the pool; before forking it closes it
    (prepare_for_fork); the child resets (post_fork) and must get a new pool and a new connection; the master's own
    engine keeps working afterwards."""
    from app import database

    engine = database.engine
    raw = engine.raw_connection()
    master_dbapi = raw.dbapi_connection                                # kept referenced so its id cannot be reused
    raw.close()                                                        # back into the pool: the master's idle connection
    assert engine.pool.checkedin() >= 1
    fork_safety.prepare_for_fork()                                     # what on_starting does before the workers fork
    assert engine.pool.checkedin() == 0
    master_pool_id, master_conn_id = id(engine.pool), id(master_dbapi)
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:                                                       # the worker
        code = 1
        try:
            os.close(read_fd)
            fork_safety.reset_after_fork()
            report = {"new_pool": id(engine.pool) != master_pool_id, "pool_empty": engine.pool.checkedin() == 0}
            child_raw = engine.raw_connection()
            report["new_connection"] = id(child_raw.dbapi_connection) != master_conn_id
            child_raw.dbapi_connection.cursor().execute("select 1")
            child_raw.close()
            os.write(write_fd, json.dumps(report).encode())
            code = 0
        finally:
            os._exit(code)
    os.close(write_fd)
    with os.fdopen(read_fd) as pipe:
        report = json.loads(pipe.read() or "{}")
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, status
    assert report == {"new_pool": True, "pool_empty": True, "new_connection": True}
    with engine.connect() as conn:                                      # the master can still use its engine
        assert conn.exec_driver_sql("select 1").scalar() == 1
