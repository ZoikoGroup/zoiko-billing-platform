"""What must be reset in a gunicorn worker when the app was loaded in the master first (GUNICORN_PRELOAD=1).

With preload the master imports `app.main`, builds the routes once, and then forks the workers. Anything the import
created that holds an operating-system resource (a database connection, a socket, a thread) must not be used by the
children. This module lists those things in one place and resets them; gunicorn.conf.py calls reset_after_fork() from
its `post_fork` hook, and only when the switch is on. Nothing else imports this module, so with the switch off nothing
here runs.

Created at import time by the app (checked 18 Dec 2026):
  * app.database.engine, the one SQLAlchemy engine and its connection pool. Connections are opened lazily; the master
    closes any it has before forking (prepare_for_fork), and each child starts with a new empty pool
    (reset_after_fork, dispose(close=False)).
  * app.core.cache_service._redis / _redis_ok, the Redis client and its "reachable" probe. Created on first use, never
    at import.                                                                         -> reset, probed again by the worker
  * app.services.email_foundation.async_dispatcher._email_executor, a ThreadPoolExecutor created at import. Its threads
    are started on the first submit, so the master has none, but a copy of an executor that thinks it has threads would
    hang a child.                                                                      -> replaced with a fresh one
  * app.core.rate_limiter.limiter (slowapi): in memory unless REDIS_URL is set; redis-py's connection pool detects a
    fork and opens new connections by itself.                                          -> nothing to do
  * httpx / requests clients: created per call, none at import.                       -> nothing to do
  * Threads: the scheduler and the reconciliation runner start in the app's lifespan, which runs in each worker.
                                                                                       -> nothing to do
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from typing import List


def prepare_for_fork() -> None:
    """In the master, just before the workers are forked: close every pooled database connection. The master opens none
    itself (building the routes never touches the database), so this is a guarantee, not a repair: a connection that
    was pooled at fork time would be shared by every child, and a child that garbage-collects its copy can close the
    master's socket."""
    from app import database

    database.engine.dispose()


def reset_after_fork() -> List[str]:
    """Reset every import-time resource listed above in the current (child) process. Returns what it reset."""
    done: List[str] = []

    from app import database

    # close=False: the parent still owns those connections; this child only forgets them (SQLAlchemy documents this
    # for forked processes). The pool is replaced by a new, empty one.
    database.engine.dispose(close=False)
    done.append("sqlalchemy engine")

    cache_service = sys.modules.get("app.core.cache_service")
    if cache_service is not None:
        cache_service._redis = None
        cache_service._redis_ok = None
        done.append("redis client")

    dispatcher = sys.modules.get("app.services.email_foundation.async_dispatcher")
    if dispatcher is not None:
        # The old executor is not shut down: its (absent) threads belong to the master.
        dispatcher._email_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="email_dispatch_worker")
        done.append("email executor")

    return done
