"""Tenant period close (16 Dec 2026, Part 5).

An Org Admin asks to close a month for a seller entity; the organization's Finance Approver approves it. A closed period
takes no new issue, credit or debit dated in it: the document takes the first day of the next open period and its
original date is recorded (period_date_redirects). Reopening needs the same two people. Unresolved financial
discrepancies (the platform's reconciliation exceptions of that month) block the close unless the Finance Approver records
a documented override with a fresh MFA factor; the person who asked can never be the one who approves.

Behind TENANT_PERIOD_CLOSE (off | audit | enforce, default off):
  off      nothing here is reachable and no document is ever refused or redirected.
  audit    requests, approvals and history work, but no document is redirected; the count of documents a closed period
           WOULD have redirected is shown in the Super Admin role-alignment report.
  enforce  closed periods apply to new documents.
Tenant-scoped everywhere; another organization's period answers 404.
"""
import calendar
from collections import Counter
from datetime import date, datetime, timezone
from typing import Callable, Optional

from sqlalchemy import JSON, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.core.role_alignment import current_mode, record_would_refuse
from app.database import Base
from app.modules.billing.models import BillingAuditAction
from app.modules.billing.services.audit_service import BillingAuditService

ACTION = "tenant_period_close"
MIN_OVERRIDE_REASON = 20
CLOSE_PENDING, CLOSED, CLOSED_OVERRIDE, REJECTED, REOPEN_PENDING, REOPENED = (
    "close_pending", "closed", "closed_override", "rejected", "reopen_pending", "reopened")
#: while in one of these the period is closed to new documents (a pending reopen keeps it closed until approved)
CLOSED_STATES = (CLOSED, CLOSED_OVERRIDE, REOPEN_PENDING)


class TenantPeriodClose(Base):
    __tablename__ = "tenant_period_closes"
    __table_args__ = (UniqueConstraint("organization_id", "seller_entity_id", "period_start", name="uq_tenant_period_close"),)

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_entity_id = Column(Integer, nullable=True)          # NULL = every seller entity of the organization
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)
    status = Column(String(20), nullable=False, index=True)
    requested_by = Column(Integer, nullable=False)
    requested_at = Column(DateTime(timezone=True), nullable=False)
    request_note = Column(Text, nullable=True)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)
    override_reason = Column(Text, nullable=True)
    unresolved_count = Column(Integer, nullable=False, default=0)
    unresolved_summary = Column(JSON, nullable=True)           # {kind: count}; no ids, amounts or names
    reopen_requested_by = Column(Integer, nullable=True)
    reopen_requested_at = Column(DateTime(timezone=True), nullable=True)
    reopen_reason = Column(Text, nullable=True)
    history = Column(JSON, nullable=True)


class PeriodDateRedirect(Base):
    __tablename__ = "period_date_redirects"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    document_type = Column(String(30), nullable=False)
    document_id = Column(Integer, nullable=False)
    original_date = Column(Date, nullable=False)
    effective_date = Column(Date, nullable=False)
    period_close_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def mode(organization_id=None) -> str:
    return current_mode(ACTION, organization_id)


def require_enabled(organization_id=None) -> str:
    m = mode(organization_id)
    if m == "off":
        raise NotFoundException("Period close", "feature")
    return m


def month_bounds(month: str) -> tuple[date, date]:
    try:
        year, mon = (int(x) for x in month.split("-"))
        first = date(year, mon, 1)
    except (ValueError, AttributeError):
        raise BadRequestException("The period must be a month written YYYY-MM.")
    return first, date(year, mon, calendar.monthrange(year, mon)[1])


def view(row: TenantPeriodClose, names: Optional[dict] = None) -> dict:
    names = names or {}
    return {"id": row.id, "seller_entity_id": row.seller_entity_id, "period_start": row.period_start.isoformat(),
            "period_end": row.period_end.isoformat(), "period": row.period_start.strftime("%Y-%m"), "status": row.status,
            "is_closed": row.status in CLOSED_STATES, "requested_by": row.requested_by,
            "requested_by_name": names.get(row.requested_by), "requested_at": row.requested_at,
            "request_note": row.request_note, "decided_by": row.decided_by, "decided_by_name": names.get(row.decided_by),
            "decided_at": row.decided_at, "decision_reason": row.decision_reason, "override_reason": row.override_reason,
            "unresolved_count": row.unresolved_count, "unresolved_summary": row.unresolved_summary or {},
            "reopen_requested_by": row.reopen_requested_by, "reopen_reason": row.reopen_reason,
            "history": row.history or []}


def _log(row: TenantPeriodClose, actor_id: int, event: str, note: Optional[str] = None) -> None:
    row.history = [*(row.history or []), {"at": _now().isoformat(), "by": actor_id, "event": event, "note": note}]


def blockers(db: Session, organization_id: int, start: date, end: date) -> dict:
    """The unresolved reconciliation exceptions of the month (counts by kind only): the platform's own check, reused."""
    from app.modules.super_admin.reconciliation_period_service import unresolved_in_period

    open_items = unresolved_in_period(db, organization_id, start, end)
    return {"count": len(open_items), "summary": dict(Counter(e.kind for e in open_items))}


def _get(db: Session, organization_id: int, period_id: int) -> TenantPeriodClose:
    row = db.query(TenantPeriodClose).filter(TenantPeriodClose.id == period_id,
                                             TenantPeriodClose.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Period close", period_id)
    return row


def _entity_ok(db: Session, organization_id: int, entity_id: Optional[int]) -> None:
    if entity_id is None:
        return
    from app.modules.tax.models import SellerLegalEntity

    if db.query(SellerLegalEntity.id).filter(SellerLegalEntity.id == entity_id,
                                             SellerLegalEntity.organization_id == organization_id).first() is None:
        raise NotFoundException("Seller entity", entity_id)


def _need_finance_approver(db: Session, organization_id: int) -> None:
    """A close is approved by the organization's Finance Approver, so without one it would wait for nobody."""
    from app.core.role_alignment import tenant_has_finance_approver

    if not tenant_has_finance_approver(db, organization_id):
        raise ConflictException("Add a Finance Approver first: a period close is approved by your Finance Approver.",
                                error_code="FINANCE_APPROVER_REQUIRED")


def request_close(db: Session, organization_id: int, actor_id: int, month: str, seller_entity_id: Optional[int],
                  note: Optional[str] = None) -> TenantPeriodClose:
    require_enabled(organization_id)
    _need_finance_approver(db, organization_id)
    start, end = month_bounds(month)
    if end >= date.today():
        raise BadRequestException("A period can be closed only after its last day.")
    _entity_ok(db, organization_id, seller_entity_id)
    row = db.query(TenantPeriodClose).filter(
        TenantPeriodClose.organization_id == organization_id, TenantPeriodClose.seller_entity_id == seller_entity_id,
        TenantPeriodClose.period_start == start).first()          # == None compiles to IS NULL (all entities)
    if row is not None and row.status in (CLOSE_PENDING, *CLOSED_STATES):
        raise ConflictException("This period is already closed or waiting to be closed.")
    b = blockers(db, organization_id, start, end)
    if row is None:
        row = TenantPeriodClose(organization_id=organization_id, seller_entity_id=seller_entity_id, period_start=start,
                                period_end=end, status=CLOSE_PENDING, requested_by=actor_id, requested_at=_now())
        db.add(row)
    else:                                                     # a rejected or reopened period can be asked for again
        row.status, row.requested_by, row.requested_at = CLOSE_PENDING, actor_id, _now()
        row.decided_by = row.decided_at = row.decision_reason = row.override_reason = None
    row.request_note = (note or "").strip() or None
    row.unresolved_count, row.unresolved_summary = b["count"], b["summary"]
    _log(row, actor_id, "close requested", row.request_note)
    db.flush()
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.CREATE, "TenantPeriodClose", row.id,
                                          new_values={"period": month, "seller_entity_id": seller_entity_id,
                                                      "unresolved": b["count"]})
    from app.modules.tax.approval_notices import approval_requested

    approval_requested(db, organization_id, actor_id, f"Close period {month}", entity_type="TenantPeriodClose", entity_id=row.id)
    db.commit()
    return row


def request_reopen(db: Session, organization_id: int, actor_id: int, period_id: int, reason: str) -> TenantPeriodClose:
    require_enabled(organization_id)
    _need_finance_approver(db, organization_id)
    row = _get(db, organization_id, period_id)
    if row.status not in (CLOSED, CLOSED_OVERRIDE):
        raise ConflictException("Only a closed period can be reopened.")
    if len((reason or "").strip()) < 3:
        raise BadRequestException("Say why the period must be reopened.")
    row.status, row.reopen_requested_by, row.reopen_requested_at = REOPEN_PENDING, actor_id, _now()
    row.reopen_reason = reason.strip()
    _log(row, actor_id, "reopen requested", row.reopen_reason)
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, "TenantPeriodClose", row.id,
                                          new_values={"status": REOPEN_PENDING, "reason": row.reopen_reason})
    from app.modules.tax.approval_notices import approval_requested

    approval_requested(db, organization_id, actor_id, f"Reopen period {row.period_start:%Y-%m}",
                       entity_type="TenantPeriodClose", entity_id=row.id)
    db.commit()
    return row


def decide(db: Session, organization_id: int, approver, period_id: int, *, approve: bool, reason: Optional[str],
           override_reason: Optional[str] = None, code: Optional[str] = None, recovery_code: Optional[str] = None,
           verify_mfa: Optional[Callable[[], None]] = None) -> TenantPeriodClose:
    """The Finance Approver decides a close or reopen request. Never the person who asked. A close over unresolved
    discrepancies needs a documented override (reason of at least 20 characters) and a fresh MFA factor; `verify_mfa` is
    called last, so a refused request never reaches the factor check and a failed factor changes nothing."""
    require_enabled(organization_id)
    row = _get(db, organization_id, period_id)
    if row.status not in (CLOSE_PENDING, REOPEN_PENDING):
        raise ConflictException("This request has already been decided.")
    reopening = row.status == REOPEN_PENDING
    maker = row.reopen_requested_by if reopening else row.requested_by
    if maker == approver.id:
        raise ForbiddenException("You requested this; a different Finance Approver must approve or reject it.")
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    what = f"{'Reopen' if reopening else 'Close'} period {row.period_start:%Y-%m}"
    overridden = False
    if approve and not reopening:
        b = blockers(db, organization_id, row.period_start, row.period_end)
        row.unresolved_count, row.unresolved_summary = b["count"], b["summary"]
        if b["count"]:
            override = (override_reason or "").strip()
            if len(override) < MIN_OVERRIDE_REASON:
                raise ConflictException(
                    f"{b['count']} unresolved financial discrepancies block this close. Resolve them, or record a documented "
                    f"override of at least {MIN_OVERRIDE_REASON} characters (and confirm with your authenticator code).",
                    error_code="PERIOD_CLOSE_BLOCKED", extra={"unresolved": b["count"], "summary": b["summary"]})
            (verify_mfa or (lambda: _verify_mfa(db, approver, code, recovery_code)))()
            row.override_reason, overridden = override[:1000], True
    now = _now()
    row.decided_by, row.decided_at, row.decision_reason = approver.id, now, (reason or None)
    if reopening:
        row.status = REOPENED if approve else (CLOSED_OVERRIDE if row.override_reason else CLOSED)
        _log(row, approver.id, "reopen approved" if approve else "reopen rejected", reason)
    else:
        row.status = (CLOSED_OVERRIDE if overridden else CLOSED) if approve else REJECTED
        _log(row, approver.id, ("closed over discrepancies (override)" if overridden else "close approved") if approve
             else "close rejected", override_reason if overridden else reason)
    BillingAuditService(db).log_no_commit(organization_id, approver.id,
                                          BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                                          "TenantPeriodClose", row.id,
                                          new_values={"status": row.status, "override": overridden,
                                                      "unresolved": row.unresolved_count})
    from app.modules.tax.approval_notices import approval_decided

    approval_decided(db, organization_id, maker, what, approve, reason=reason, entity_type="TenantPeriodClose", entity_id=row.id)
    db.commit()
    return row


def _verify_mfa(db: Session, user, code: Optional[str], recovery_code: Optional[str]) -> None:
    from app.config import step_up_bypass_active

    if not (code or recovery_code) and not step_up_bypass_active():
        raise BadRequestException("MFA step-up is required to close a period over unresolved discrepancies: "
                                  "provide a current authenticator code.")
    from app.modules.auth.mfa_service import verify_step_up

    verify_step_up(db, user, code=code, recovery_code=recovery_code, enforce_when_retired=True)


def list_periods(db: Session, organization_id: int, limit: int = 120) -> list[dict]:
    from app.modules.auth.models import User

    rows = (db.query(TenantPeriodClose).filter(TenantPeriodClose.organization_id == organization_id)
            .order_by(TenantPeriodClose.period_start.desc(), TenantPeriodClose.id.desc()).limit(limit).all())
    ids = {i for r in rows for i in (r.requested_by, r.decided_by) if i}
    names = {u.id: (f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email)
             for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    return [view(r, names) for r in rows]


def inbox_items(db: Session, organization_id: int, make_item) -> list[dict]:
    if mode(organization_id) == "off":
        return []
    out = []
    for r in db.query(TenantPeriodClose).filter(TenantPeriodClose.organization_id == organization_id,
                                                TenantPeriodClose.status.in_([CLOSE_PENDING, REOPEN_PENDING])):
        reopening = r.status == REOPEN_PENDING
        b = blockers(db, organization_id, r.period_start, r.period_end) if not reopening else {"count": 0, "summary": {}}
        diff = [{"field": "Period", "old": "Open" if not reopening else "Closed", "new": "Closed" if not reopening else "Open again"}]
        if b["count"]:
            diff.append({"field": "Unresolved discrepancies", "old": None, "new": f"{b['count']} ({b['summary']}) — a documented override and your authenticator code are needed"})
        out.append(make_item(
            "period_close", r.id, f"{'Reopen' if reopening else 'Close'} period {r.period_start:%Y-%m}",
            (r.reopen_reason if reopening else r.request_note) or "",
            r.reopen_requested_by if reopening else r.requested_by, r.reopen_requested_at if reopening else r.requested_at,
            "/billing/finance/period-close", diff=diff, needs_mfa=bool(b["count"]),
            consequence=("Approving reopens the month: new documents dated in it are accepted again." if reopening else
                         "Approving closes the month: new issues, credit notes and debit notes dated in it move to the next open period.")))
    return out


# ── Applying a closed period to a new document ──────────────────────────────────────────────────────────────────
def covering_close(db: Session, organization_id: int, seller_entity_id: Optional[int], day: date) -> Optional[TenantPeriodClose]:
    q = db.query(TenantPeriodClose).filter(
        TenantPeriodClose.organization_id == organization_id, TenantPeriodClose.status.in_(CLOSED_STATES),
        TenantPeriodClose.period_start <= day, TenantPeriodClose.period_end >= day)
    for row in q.order_by(TenantPeriodClose.id):
        if row.seller_entity_id is None or row.seller_entity_id == seller_entity_id:
            return row
    return None


def next_open_day(db: Session, organization_id: int, seller_entity_id: Optional[int], day: date) -> tuple[date, Optional[TenantPeriodClose]]:
    """The first day of the first open month on or after `day` (and the close that covered `day`, if any)."""
    first = covering_close(db, organization_id, seller_entity_id, day)
    if first is None:
        return day, None
    probe = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    for _ in range(240):                                       # 20 years is far beyond any real run of closed months
        if covering_close(db, organization_id, seller_entity_id, probe) is None:
            return probe, first
        probe = date(probe.year + (probe.month == 12), probe.month % 12 + 1, 1)
    raise ConflictException("Every period for the next 20 years is closed.")


def effective_date(db: Session, organization_id: int, seller_entity_id: Optional[int], day: date) -> tuple[date, Optional[TenantPeriodClose]]:
    """The date a new document takes. off: the date given. audit: the date given, and a count of what would move.
    enforce: the next open date when the given date is in a closed period (returned with the close that covered it)."""
    m = mode(organization_id)
    if m == "off" or organization_id is None or day is None:
        return day, None
    target, close = next_open_day(db, organization_id, seller_entity_id, day)
    if close is None:
        return day, None
    if m == "audit":
        record_would_refuse(organization_id, ACTION, "redirect")
        return day, None
    return target, close


def record_redirect(db: Session, organization_id: int, document_type: str, document_id: int, original: date, effective: date,
                    close: TenantPeriodClose) -> None:
    db.add(PeriodDateRedirect(organization_id=organization_id, document_type=document_type, document_id=document_id,
                              original_date=original, effective_date=effective, period_close_id=close.id, created_at=_now()))
    db.flush()
    # The audit trail keeps the date the person asked for (the document itself carries the date it took).
    entity = {"invoice": "Invoice", "credit_note": "CreditNote", "debit_note": "DebitNote"}.get(document_type, document_type)
    BillingAuditService(db).log_no_commit(
        organization_id, None, BillingAuditAction.UPDATE, entity, document_id,
        old_values={"date": original.isoformat()}, new_values={"date": effective.isoformat()},
        changes={"reason": "period_closed", "closed_period": close.period_start.strftime("%Y-%m"),
                 "original_date": original.isoformat(), "effective_date": effective.isoformat()})


def date_redirect(db: Session, organization_id: int, document_type: str, document_id: int) -> Optional[dict]:
    """The original and effective date of a document moved out of a closed month, or None."""
    row = (db.query(PeriodDateRedirect)
           .filter(PeriodDateRedirect.organization_id == organization_id, PeriodDateRedirect.document_type == document_type,
                   PeriodDateRedirect.document_id == document_id)
           .order_by(PeriodDateRedirect.id.desc()).first())
    if row is None:
        return None
    return {"document_type": document_type, "document_id": document_id, "original_date": row.original_date.isoformat(),
            "effective_date": row.effective_date.isoformat(),
            "message": f"You dated this {row.original_date:%d %b %Y}. That month was closed, so it was dated "
                       f"{row.effective_date:%d %b %Y}."}
