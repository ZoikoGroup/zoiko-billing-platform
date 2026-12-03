"""Super Admin webhook inbox (P0-6, decision D6).

Counts and metadata only: payload bodies, tenant ids, connected-account ids and
error text are never returned. Reading needs webhook_inbox.read, replaying a
failed / dead-letter event needs webhook_inbox.replay (reliability_operator).
The replay is audited on the platform audit trail.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.core.exceptions import NotFoundException
from app.database import get_db
from app.modules.billing.models import StripeEvent
from app.modules.billing.services.stripe_service import StripeService

router = APIRouter(prefix="/super-admin/webhook-inbox", tags=["Super Admin"])

STATES = ("received", "processing", "processed", "failed", "dead_letter")


def _metadata(row: StripeEvent) -> dict:
    return {
        "id": row.id,
        "provider": row.provider,
        "event_id": row.event_id,
        "event_type": row.event_type,
        "environment": row.environment.value if row.environment else None,
        "livemode": row.livemode,
        "status": row.status,
        "attempts": row.processing_attempts,
        "received_at": row.received_at.isoformat() if row.received_at else None,
        "next_attempt_at": row.next_attempt_at.isoformat() if row.next_attempt_at else None,
        "dead_lettered_at": row.dead_lettered_at.isoformat() if row.dead_lettered_at else None,
        "has_error": bool(row.error),
        "replayed_at": row.replayed_at.isoformat() if row.replayed_at else None,
    }


@router.get("/summary")
def inbox_summary(
    db: Session = Depends(get_db),
    _user=Depends(require_capability("webhook_inbox.read")),
):
    counts = {s: 0 for s in STATES}
    for status, n in db.query(StripeEvent.status, func.count(StripeEvent.id)).group_by(StripeEvent.status).all():
        counts[status] = n
    return {"counts": counts}


@router.get("/events")
def inbox_events(
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user=Depends(require_capability("webhook_inbox.read")),
):
    q = db.query(StripeEvent)
    if status:
        q = q.filter(StripeEvent.status == status)
    rows = q.order_by(StripeEvent.id.desc()).limit(limit).all()
    return {"items": [_metadata(r) for r in rows]}


@router.post("/events/{inbox_id}/replay")
def replay_event(
    inbox_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_capability("webhook_inbox.replay")),
):
    if db.query(StripeEvent.id).filter(StripeEvent.id == inbox_id).first() is None:
        raise NotFoundException("WebhookInboxEvent", inbox_id)
    outcome = StripeService(db).replay_inbox_event(inbox_id, user.id)
    return {"status": outcome.get("status")}
