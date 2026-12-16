"""Gunicorn settings that must hold however gunicorn is started.

Gunicorn loads this file by itself from its working directory (backend/), so it also covers a systemd unit that does
not go through scripts/start_server.sh. Command-line flags still win over it.
"""
import os

# Seconds a worker may go without a heartbeat. Gunicorn's own default (30) killed workers that were still starting:
# every worker imports the app and builds its routes at the same time (app/core/warmup.py), which takes longer than
# that on a small server.
timeout = int(os.environ.get("GUNICORN_TIMEOUT") or 120)
