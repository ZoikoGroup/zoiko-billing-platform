"""Scheduler entry for the ZoikoSuite outbox delivery worker. Billing side only; nothing is ever sent while the
transport refuses (the only transport outside tests)."""
from __future__ import annotations

import logging

from app.config import settings

logger = logging.getLogger(__name__)


def recording_is_on_anywhere(db) -> bool:
    """True when the environment flag is on, a global database mode is on, or any tenant override is on.
    When the switches can't be read this run is skipped: the rows wait in the outbox for the next one."""
    from app.core import rollout

    if settings.ZOIKOSUITE_OUTBOX_RECORDING:
        return True
    return any(mode == "on" for (key, _org), mode in (rollout._rows() or {}).items() if key == "zoikosuite.outbox_recording")


def run_outbox_delivery_job() -> dict:
    from app.database import SessionLocal
    from app.modules.zoikosuite.outbox import OutboxWorker

    db = SessionLocal()
    try:
        if not recording_is_on_anywhere(db):
            return {"skipped": "recording is off"}
        stats = OutboxWorker(db).run_once()
        if stats.get("claimed"):
            logger.info("ZoikoSuite outbox worker: %s", stats)
        return stats
    finally:
        db.close()
