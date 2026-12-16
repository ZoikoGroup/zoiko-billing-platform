"""Work that would otherwise fall on the first request a worker serves.

FastAPI builds the included routers lazily, when a request is first matched against them. With this many routes that
takes seconds (25-47 s on the production VM), for any URL including /health and a 404, and it runs on the event loop:
the worker sends no heartbeat meanwhile, so gunicorn killed it and the next one started over (Dec 2026 deploys).
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger("zoiko_billing")


def warm_up_routes(app) -> None:
    """Match one path nobody serves against every route. No endpoint, dependency or middleware runs."""
    started = time.monotonic()
    path = "/__route_warm_up__"
    scope = {"type": "http", "method": "GET", "path": path, "raw_path": path.encode(), "root_path": "",
             "query_string": b"", "headers": [], "app": app}
    try:
        for route in app.router.routes:
            route.matches(dict(scope))
        logger.info("Routes ready in %.1fs.", time.monotonic() - started)
    except Exception:  # the first request then does the work, as before
        logger.warning("Route warm-up failed; the first request will be slow.", exc_info=True)
