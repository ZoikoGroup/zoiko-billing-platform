"""Transactional outbox, delivery state machine, worker, bindings and emergency pause (Billing side only).

Recording is behind ``ZOIKOSUITE_OUTBOX_RECORDING`` (default OFF). Delivery goes through ``EffectTransport``; outside
tests that is the refusing transport, so nothing is ever sent.
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException
from app.modules.zoikosuite import transport as tp
from app.modules.zoikosuite.effects import EffectRegistry, build_envelope
from app.modules.zoikosuite.models import (
    SETTLED_STATES, ZoikoSuiteBinding, ZoikoSuiteException, ZoikoSuiteOutbox, ZoikoSuitePause,
)

BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600
LEASE_SECONDS = 120


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── recording (same transaction as the caller) ───────────────────────────────

def enqueue_effect(db: Session, organization_id: int, candidate: dict, components: Optional[list] = None,
                   dependency_effect_ids: Optional[List[str]] = None, correlation_id: Optional[str] = None,
                   binding: Optional[ZoikoSuiteBinding] = None, force: bool = False) -> Optional[ZoikoSuiteOutbox]:
    """Writes the effect and its outbox row with flush only: the CALLER's commit or rollback decides both. Does nothing
    unless the flag is on (``force`` is for tests). A conflict goes to the exceptions queue and no outbox row is made."""
    from app.core import rollout

    if not (force or rollout.is_on("zoikosuite.outbox_recording", organization_id, settings.ZOIKOSUITE_OUTBOX_RECORDING)):
        return None
    outcome, effect = EffectRegistry(db).record(organization_id, candidate, components)
    if effect is None or outcome == "CONFLICT":
        return None
    row = (db.query(ZoikoSuiteOutbox).filter_by(organization_id=organization_id, effect_id=effect.effect_id,
                                                financial_revision=effect.financial_revision).first())
    if row is not None:
        return row
    data = candidate["data"]
    env = build_envelope(effect, occurred_at=_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                         effective_date=data.get("issue_date") or data.get("payment_date"),
                         correlation_id=correlation_id or f"corr-{uuid.uuid4().hex[:16]}",
                         binding_id=str(binding.id) if binding else None, binding_epoch=binding.epoch if binding else None,
                         dependency_effect_ids=dependency_effect_ids)
    row = ZoikoSuiteOutbox(organization_id=organization_id, effect_id=effect.effect_id, financial_revision=effect.financial_revision,
                           binding_id=binding.id if binding else None, state="QUEUED", envelope=env,
                           dependency_effect_ids=sorted(dependency_effect_ids or []), attempts=0, next_attempt_at=_now())
    db.add(row)
    db.flush()
    return row


# ── pause and bindings ───────────────────────────────────────────────────────

def _latest_pause(db: Session, scope: str, binding_id: Optional[int] = None) -> bool:
    q = db.query(ZoikoSuitePause).filter(ZoikoSuitePause.scope == scope)
    if scope == "BINDING":
        q = q.filter(ZoikoSuitePause.binding_id == binding_id)
    row = q.order_by(ZoikoSuitePause.id.desc()).first()
    return bool(row and row.paused)


def is_paused(db: Session, binding_id: Optional[int]) -> bool:
    return _latest_pause(db, "GLOBAL") or (binding_id is not None and _latest_pause(db, "BINDING", binding_id))


def set_pause(db: Session, *, scope: str, paused: bool, reason: str, user_id: Optional[int], mfa_verified: bool,
              binding: Optional[ZoikoSuiteBinding] = None) -> ZoikoSuitePause:
    """Audited (append-only) pause or resume. Resuming needs MFA; pausing never does, so it works in an emergency."""
    if scope not in ("GLOBAL", "BINDING"):
        raise BadRequestException("Unknown pause scope.")
    if scope == "BINDING" and binding is None:
        raise BadRequestException("A binding pause needs a binding.")
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    if not paused and not mfa_verified:
        raise BadRequestException("Resuming delivery needs a fresh MFA check.")
    row = ZoikoSuitePause(scope=scope, binding_id=binding.id if binding else None,
                          organization_id=binding.organization_id if binding else None, paused=1 if paused else 0,
                          reason=reason.strip(), set_by=user_id, mfa_verified=1 if mfa_verified else 0)
    db.add(row)
    db.commit()
    return row


class HeldForApproval(Exception):
    """The export setup change was stored for the tenant's Finance Approver instead of being made (15 Dec 2026)."""

    def __init__(self, request):
        super().__init__("Waiting for the Finance Approver.")
        self.request = request


def _hold_export_setup(db: Session, organization_id: int, user_id: Optional[int], subject: str, payload: dict, reason: str):
    """Export setup (binding, mapping, schedule) and manual corrections or redrive wait for the Finance Approver once
    `export_setup.approval` is enforced and the tenant has one. Downloads and automated runs are not held."""
    from app.core.role_alignment import must_hold
    from app.modules.tax.finance_approvals import FinanceApprovalService

    if must_hold(db, "export_setup.approval", organization_id):
        raise HeldForApproval(FinanceApprovalService(db).hold(organization_id, user_id, "export_setup",
                                                              subject_ref=subject, payload=payload, reason=reason))


def create_binding(db: Session, organization_id: int, seller_entity_id: int, environment: str, user_id: Optional[int],
                   *, approved: bool = False) -> ZoikoSuiteBinding:
    if not approved:
        _hold_export_setup(db, organization_id, user_id, f"binding:{seller_entity_id}:{environment}",
                           {"op": "create_binding", "seller_entity_id": seller_entity_id, "environment": environment},
                           "Create a ZoikoSuite binding")
    b = ZoikoSuiteBinding(organization_id=organization_id, seller_entity_id=seller_entity_id, environment=environment,
                          status="DRAFT", epoch=1, created_by=user_id)
    db.add(b)
    db.commit()
    return b


def activate_binding(db: Session, binding: ZoikoSuiteBinding, transport: Optional[tp.EffectTransport] = None) -> ZoikoSuiteBinding:
    """Impossible while the transport refuses: there is nothing a live binding could do."""
    if not tp.transport_can_activate_binding(transport):
        raise BadRequestException("A ZoikoSuite binding cannot be activated: no live ZoikoSuite connection is configured.")
    if not binding.suite_company_ref:
        raise BadRequestException("A binding needs the ZoikoSuite company reference first.")
    binding.status, binding.epoch = "ACTIVE", binding.epoch + 1
    db.commit()
    return binding


# ── worker ───────────────────────────────────────────────────────────────────

def backoff_seconds(attempts: int, rng: random.Random, retry_after: Optional[int] = None) -> int:
    base = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * (2 ** max(0, attempts - 1)))
    jittered = int(base * (0.5 + rng.random() / 2))             # between half and the full backoff
    return max(jittered, retry_after or 0)


class OutboxWorker:
    def __init__(self, db: Session, transport: Optional[tp.EffectTransport] = None, *, chunk_size: int = 50,
                 per_binding_limit: int = 20, now: Callable[[], datetime] = _now, rng: Optional[random.Random] = None,
                 owner: Optional[str] = None):
        self.db, self.transport = db, transport or tp.get_effect_transport()
        self.chunk_size, self.per_binding_limit = chunk_size, per_binding_limit
        self.now, self.rng = now, rng or random.Random()
        self.owner = owner or f"worker-{uuid.uuid4().hex[:8]}"

    def run_once(self) -> dict:
        now = self.now()
        stats = {"claimed": 0, "posted": 0, "retry": 0, "blocked": 0, "rejected": 0, "conflict": 0, "unknown": 0,
                 "skipped_paused": 0, "skipped_dependency": 0, "skipped_rate_limit": 0}
        if _latest_pause(self.db, "GLOBAL"):
            stats["skipped_paused"] = self.db.query(ZoikoSuiteOutbox).filter(ZoikoSuiteOutbox.state.in_(("QUEUED", "UNKNOWN"))).count()
            return stats
        rows = (self.db.query(ZoikoSuiteOutbox).filter(ZoikoSuiteOutbox.state.in_(("QUEUED", "UNKNOWN")))
                .order_by(ZoikoSuiteOutbox.id).limit(self.chunk_size * 4).all())
        used: dict = {}
        claimed: List[ZoikoSuiteOutbox] = []
        for r in rows:
            if len(claimed) >= self.chunk_size:
                break
            if r.next_attempt_at is not None and _aware(r.next_attempt_at) > now:
                continue
            if r.lease_until is not None and _aware(r.lease_until) > now and r.lease_owner != self.owner:
                continue                                          # leased by another worker
            if is_paused(self.db, r.binding_id):
                stats["skipped_paused"] += 1
                continue
            if used.get(r.binding_id, 0) >= self.per_binding_limit:
                stats["skipped_rate_limit"] += 1
                continue
            if not self._dependencies_settled(r):
                stats["skipped_dependency"] += 1
                continue
            used[r.binding_id] = used.get(r.binding_id, 0) + 1
            r.lease_owner, r.lease_until = self.owner, now + timedelta(seconds=LEASE_SECONDS)
            claimed.append(r)
        self.db.commit()
        for r in claimed:
            stats["claimed"] += 1
            self._deliver(r, now, stats)
            self.db.commit()
        return stats

    def _dependencies_settled(self, r: ZoikoSuiteOutbox) -> bool:
        deps = r.dependency_effect_ids or []
        if not deps:
            return True
        done = {x for (x,) in self.db.query(ZoikoSuiteOutbox.effect_id).filter(
            ZoikoSuiteOutbox.organization_id == r.organization_id, ZoikoSuiteOutbox.effect_id.in_(deps),
            ZoikoSuiteOutbox.state.in_(SETTLED_STATES)).all()}
        return set(deps) <= done

    def _deliver(self, r: ZoikoSuiteOutbox, now: datetime, stats: dict) -> None:
        r.attempts += 1
        r.updated_at = now
        try:
            if r.state == "UNKNOWN":                              # ask first: it may already be posted
                seen = self.transport.query_status(r.effect_id, r.financial_revision)
                if seen is not None and seen.kind in (tp.POSTED, tp.DUPLICATE):
                    return self._settle(r, seen, stats)
            res = self.transport.submit(r.envelope)
        except Exception:                                         # refusing transport or transport crash: nothing was sent
            r.state, r.last_error_code = "QUEUED", "TRANSPORT_UNAVAILABLE"
            r.next_attempt_at = now + timedelta(seconds=backoff_seconds(r.attempts, self.rng))
            r.lease_owner = r.lease_until = None
            stats["retry"] += 1
            return
        r.lease_owner = r.lease_until = None
        if res.kind in (tp.POSTED, tp.DUPLICATE):
            return self._settle(r, res, stats)
        if res.kind == tp.TIMEOUT:                                # outcome unknown: query before any retry
            r.state, r.last_error_code = "UNKNOWN", "TIMEOUT"
            r.next_attempt_at = now + timedelta(seconds=backoff_seconds(r.attempts, self.rng, res.retry_after_seconds))
            stats["unknown"] += 1
        elif res.kind == tp.RETRYABLE:
            r.state, r.last_error_code = "QUEUED", res.code or "RETRYABLE"
            r.next_attempt_at = now + timedelta(seconds=backoff_seconds(r.attempts, self.rng, res.retry_after_seconds))
            stats["retry"] += 1
        else:                                                     # never retried: auth, validation, period, conflict
            state = {tp.UNAUTHORIZED: "BLOCKED", tp.PERIOD_CLOSED: "BLOCKED", tp.VALIDATION: "REJECTED", tp.CONFLICT: "CONFLICT"}.get(res.kind, "BLOCKED")
            r.state, r.last_error_code, r.next_attempt_at = state, res.code or res.kind, None
            self.db.add(ZoikoSuiteException(organization_id=r.organization_id, effect_id=r.effect_id, kind=state, status="OPEN",
                                            detail={"outbox_id": r.id, "error": res.code or res.kind, "attempts": r.attempts}))
            stats[state.lower() if state in ("BLOCKED", "REJECTED") else "conflict"] += 1

    def _settle(self, r: ZoikoSuiteOutbox, res: tp.TransportResult, stats: dict) -> None:
        r.state = "DUPLICATE_POSTED" if res.kind == tp.DUPLICATE else "POSTED"
        r.external_ref, r.last_error_code, r.next_attempt_at = res.external_ref, None, None
        r.lease_owner = r.lease_until = None
        stats["posted"] += 1


def redrive(db: Session, exception_id: int, organization_id: int, user_id: Optional[int], mfa_verified: bool, note: str,
            *, approved: bool = False) -> ZoikoSuiteOutbox:
    """A person re-queues a BLOCKED or REJECTED row. MFA required, audited. A CONFLICT is never redriven: it needs a new revision."""
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    if not mfa_verified:
        raise BadRequestException("Redrive needs a fresh MFA check.")
    if not approved:
        _hold_export_setup(db, organization_id, user_id, f"redrive:{exception_id}",
                           {"op": "redrive", "exception_id": exception_id, "note": note}, note or "Redrive")
    exc = db.query(ZoikoSuiteException).filter_by(id=exception_id, organization_id=organization_id).first()
    if exc is None:
        raise BadRequestException("Exception not found.")
    if exc.kind == "CONFLICT":
        raise BadRequestException("A conflict is never reposted automatically. Resolve it with a new financial revision.")
    if exc.status != "OPEN":
        raise BadRequestException("This exception is already resolved.")
    row = db.query(ZoikoSuiteOutbox).filter_by(id=(exc.detail or {}).get("outbox_id"), organization_id=organization_id).first()
    if row is None:
        raise BadRequestException("The outbox row for this exception is gone.")
    row.state, row.attempts, row.next_attempt_at, row.last_error_code = "QUEUED", 0, _now(), None
    exc.status, exc.resolved_by, exc.resolved_at, exc.resolution_note = "RESOLVED", user_id, _now(), (note or "")[:500]
    BillingAuditService(db).log(organization_id, user_id, BillingAuditAction.UPDATE, "ZoikoSuiteOutbox", row.id,
                                new_values={"action": "redrive", "exception_id": exception_id, "mfa_verified": True})
    return row
