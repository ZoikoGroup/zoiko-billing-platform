"""
app/modules/tax/provider_call_samples.py
----------------------------------------
Timing of provider calls for the operations-health latency metric. A timing problem must never affect a quote or an
issue, so every function here swallows its own errors. Aggregate only: no tenant, document or amount is stored.
"""
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger("zoiko_billing.tax.provider_call_samples")

RETENTION_DAYS = 14


def start() -> float:
    return time.monotonic()


def record(db: Session, provider: str, kind: str, started: float, ok: bool) -> None:
    """Add a sample to the caller's session; the caller's own commit persists it."""
    try:
        from app.modules.tax.provider_models import TaxProviderCallSample

        db.add(TaxProviderCallSample(
            provider_name=str(provider)[:100], call_kind=kind, ok=bool(ok),
            duration_ms=max(0, int((time.monotonic() - started) * 1000)), created_at=datetime.now(timezone.utc)))
    except Exception:                                         # never let metrics break a tax decision
        logger.warning("could not record a provider call sample", exc_info=True)


def prune(db: Session, days: int = RETENTION_DAYS) -> int:
    from app.modules.tax.provider_models import TaxProviderCallSample

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    n = db.query(TaxProviderCallSample).filter(TaxProviderCallSample.created_at < cutoff).delete(
        synchronize_session=False)
    db.commit()
    return int(n or 0)
