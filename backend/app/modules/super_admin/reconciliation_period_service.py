"""
Closing a tenant's reconciliation period (Task 12, spec 05): unresolved financial discrepancies block the close.
Only a SECOND authorised user can close over them, with a documented reason and a fresh MFA factor, and every step is
audited. Default is blocked. Tenant-scoped: a period is found by (organization, id) and only that organization's
exceptions count.

The unit is the organization's reconciliation exceptions (ReconciliationException) raised by runs that started inside
the period. Exceptions with no organization (platform-wide) are not part of any tenant period.
"""
from app.core.time_utils import utc_now_naive
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, NotFoundException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import (
    PlatformAuditAction,
    ReconciliationException,
    ReconciliationExceptionStatus,
    ReconciliationPeriodClose,
    ReconciliationRun,
)

BLOCKED, CLOSED, CLOSED_WITH_OVERRIDE = "blocked", "closed", "closed_with_override"
MIN_REASON_LENGTH = 20


def unresolved_in_period(db: Session, organization_id: int, start: date, end: date) -> list:
    lo, hi = datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)
    return (db.query(ReconciliationException).join(ReconciliationRun, ReconciliationRun.id == ReconciliationException.run_id)
            .filter(ReconciliationException.organization_id == organization_id,
                    ReconciliationException.status != ReconciliationExceptionStatus.RESOLVED,
                    ReconciliationRun.started_at >= lo, ReconciliationRun.started_at < hi).all())


def _get(db: Session, organization_id: int, period_id: int) -> ReconciliationPeriodClose:
    row = db.query(ReconciliationPeriodClose).filter(
        ReconciliationPeriodClose.id == period_id, ReconciliationPeriodClose.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("ReconciliationPeriod", period_id)
    return row


def view(row: ReconciliationPeriodClose) -> dict:
    return {"id": row.id, "organization_id": row.organization_id, "period_start": row.period_start.isoformat(),
            "period_end": row.period_end.isoformat(), "status": row.status, "unresolved_count": row.unresolved_count,
            "unresolved_summary": row.unresolved_summary or {}, "requested_by": row.requested_by,
            "closed_by": row.closed_by, "closed_at": row.closed_at.isoformat() if row.closed_at else None,
            "override_by": row.override_by, "override_reason": row.override_reason,
            "override_at": row.override_at.isoformat() if row.override_at else None}


def request_close(db: Session, organization_id: int, actor_id: int, start: date, end: date) -> dict:
    """Close the period if nothing is unresolved; otherwise record it as blocked. Safe to repeat after resolving."""
    if end < start:
        raise BadRequestException("The period end is before its start.")
    row = db.query(ReconciliationPeriodClose).filter(
        ReconciliationPeriodClose.organization_id == organization_id,
        ReconciliationPeriodClose.period_start == start, ReconciliationPeriodClose.period_end == end).first()
    if row is not None and row.status in (CLOSED, CLOSED_WITH_OVERRIDE):
        raise ConflictException("This period is already closed.")
    open_items = unresolved_in_period(db, organization_id, start, end)
    now = utc_now_naive()
    if row is None:
        row = ReconciliationPeriodClose(organization_id=organization_id, period_start=start, period_end=end,
                                        status=BLOCKED, requested_by=actor_id, requested_at=now)
        db.add(row)
    row.unresolved_count = len(open_items)
    row.unresolved_summary = dict(Counter(e.kind for e in open_items))
    if not open_items:
        row.status, row.closed_by, row.closed_at = CLOSED, actor_id, now
        PlatformAuditService(db).log_no_commit(
            actor_id=actor_id, action=PlatformAuditAction.RECON_PERIOD_CLOSED, entity_type="recon_period",
            organization_id=organization_id, metadata={"period": f"{start}..{end}", "unresolved": 0})
    db.commit()
    db.refresh(row)
    return view(row)


def override_close(db: Session, organization_id: int, actor_id: int, period_id: int, reason: str, verify_mfa) -> dict:
    """A second authorised user closes a blocked period over its unresolved items. `verify_mfa` is called last, so a
    refused request never reaches the factor check and a failed factor changes nothing."""
    row = _get(db, organization_id, period_id)
    if row.status != BLOCKED:
        raise ConflictException("Only a blocked period can be closed by override.")
    if actor_id == row.requested_by:
        raise BadRequestException("A second user must record the override: the person who asked to close the period "
                                  "cannot approve closing it over unresolved items.")
    reason = (reason or "").strip()
    if len(reason) < MIN_REASON_LENGTH:
        raise BadRequestException(f"A documented reason of at least {MIN_REASON_LENGTH} characters is required.")
    verify_mfa()
    open_items = unresolved_in_period(db, organization_id, row.period_start, row.period_end)
    now = utc_now_naive()
    row.unresolved_count = len(open_items)                    # what was actually open when it was overridden
    row.unresolved_summary = dict(Counter(e.kind for e in open_items))
    row.status, row.override_by, row.override_reason, row.override_at = CLOSED_WITH_OVERRIDE, actor_id, reason[:500], now
    row.closed_by, row.closed_at = actor_id, now
    PlatformAuditService(db).log_no_commit(
        actor_id=actor_id, action=PlatformAuditAction.RECON_PERIOD_OVERRIDE, entity_type="recon_period",
        entity_id=row.id, organization_id=organization_id, reason=reason[:500],
        metadata={"period": f"{row.period_start}..{row.period_end}", "unresolved": len(open_items),
                  "requested_by": row.requested_by})
    db.commit()
    db.refresh(row)
    return view(row)


def list_periods(db: Session, organization_id: int, limit: int = 100) -> list:
    return [view(r) for r in db.query(ReconciliationPeriodClose).filter(
        ReconciliationPeriodClose.organization_id == organization_id).order_by(
        ReconciliationPeriodClose.period_start.desc()).limit(limit).all()]
