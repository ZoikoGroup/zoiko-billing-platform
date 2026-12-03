"""
billing/tasks/webhook_inbox.py
------------------------------
Scheduled worker for the durable Stripe webhook inbox (P0-6): picks up rows
that are received but unprocessed, failed rows whose backoff has elapsed, and
rows whose processing lease expired (crashed worker). Rows that exhaust their
attempts become dead_letter and wait for an authorised replay.
"""

import logging
from typing import Dict

from app.database import SessionLocal

logger = logging.getLogger("zoiko_billing")


def run_webhook_inbox_job() -> Dict[str, int]:
    from app.modules.billing.services.stripe_service import StripeService

    db = SessionLocal()
    try:
        counts = StripeService(db).run_inbox_worker()
        if counts["claimed"]:
            logger.info("[webhook-inbox] %s", counts)
        return counts
    finally:
        db.close()
