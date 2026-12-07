"""modules/billing/routers/webhook_router.py

Stripe webhook receiver. Deliberately registered OUTSIDE the billing router so
it is never guarded by auth/subscription dependencies — Stripe cannot send a
JWT. The service verifies the Stripe-Signature header itself and returns 400
on a bad signature or a livemode/environment mismatch.

Durable inbox (P0-6): a verified event is PERSISTED first and acknowledged with
2xx; handlers run afterwards in a worker (a background kick right after the
response, plus the scheduled inbox worker for retries with backoff and the
dead-letter queue). A handler failure therefore never turns into a 5xx to
Stripe: the row stays in the inbox as failed/dead_letter and is visible to and
replayable by the platform reliability operator.
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.billing.services.stripe_service import StripeService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/stripe", tags=["Stripe Webhooks"])


def _process_in_background(inbox_id: int) -> None:
    """Own session: the request session is closed once the response is sent."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        StripeService(db).process_inbox_row(inbox_id)
    except Exception:  # the scheduled worker retries; never raise into the server
        logger.exception("[stripe] background processing of inbox row %s failed", inbox_id)
    finally:
        db.close()


@router.post("", status_code=status.HTTP_200_OK)
async def stripe_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    stripe_signature: str = Header(..., alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    svc = StripeService(db)
    result = svc.receive_webhook(await request.body(), stripe_signature)
    if not result.get("duplicate") and result.get("status") == "received":
        background_tasks.add_task(_process_in_background, result["inbox_id"])
    # Only non-sensitive receipt facts go back to Stripe.
    return {"received": True, "duplicate": result.get("duplicate"), "event_id": result.get("event_id")}
