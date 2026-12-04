"""Scheduled maintenance for in-app (bell) notifications."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict

from app.database import SessionLocal
from app.modules.notifications.in_app import purge_expired

logger = logging.getLogger("zoiko_billing")


def run_notification_retention_job() -> Dict[str, Any]:
    """Delete expired bell notifications (see in_app.purge_expired)."""
    started = time.monotonic()
    db = SessionLocal()
    try:
        deleted = purge_expired(db)
    except Exception:
        db.rollback()
        logger.exception("[SCHEDULER] Notification retention job failed")
        raise
    finally:
        db.close()
    elapsed = round(time.monotonic() - started, 3)
    logger.info("[SCHEDULER] Notification retention: deleted=%d in %.3fs", deleted, elapsed)
    return {"deleted": deleted, "duration_seconds": elapsed}
