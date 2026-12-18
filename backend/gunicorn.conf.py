"""Gunicorn settings that must hold however gunicorn is started.

Gunicorn loads this file by itself from its working directory (backend/), so it also covers a systemd unit that does
not go through scripts/start_server.sh. Command-line flags still win over it.
"""
import os

# Seconds a worker may go without a heartbeat. Gunicorn's own default (30) killed workers that were still starting:
# every worker imports the app and builds its routes at the same time (app/core/warmup.py), which takes longer than
# that on a small server.
timeout = int(os.environ.get("GUNICORN_TIMEOUT") or 120)

# ── Optional: load the app and build the routes ONCE, in the master, before the workers fork ────────────────────────
# GUNICORN_PRELOAD=1 (also true / yes / on). Default OFF: with it unset this file defines only `timeout` above and
# gunicorn behaves exactly as before. See docs/tax-implementation/STARTUP_PERFORMANCE.md (how to try it on staging).
if (os.environ.get("GUNICORN_PRELOAD") or "").strip().lower() in ("1", "true", "yes", "on"):
    preload_app = True

    def on_starting(server):
        """The master has imported app.main (preload) and not yet forked: build the routes now, once. Workers inherit
        them, so their own warm-up (app/core/warmup.py, in the lifespan) finds them built."""
        from app.core.fork_safety import prepare_for_fork
        from app.core.warmup import warm_up_routes

        warm_up_routes(server.app.wsgi())
        prepare_for_fork()                                  # no pooled database connection is shared with a child

    def post_fork(server, worker):
        """In each new worker: forget what the master's import created (database connections, clients, executors)."""
        from app.core.fork_safety import reset_after_fork

        reset_after_fork()
