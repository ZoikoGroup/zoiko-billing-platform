"""Rollout controls (16-17 Dec 2026, Part 1): flag modes in the database, per tenant, without a restart.

Resolution order for one flag and one tenant (first that exists wins):
    1. the tenant's own override (rollout_settings, organization_id = that tenant)
    2. the global mode in the database (rollout_settings, organization_id NULL)
    3. the environment (the existing settings: ROLE_ALIGNMENT_MODES, TENANT_PERIOD_CLOSE, ...)
    4. the code default (OFF)
With nothing set in the database nothing changes: steps 3 and 4 are exactly what ran before this module existed.

Modes: "off" | "audit" | "enforce" (role, approval, period and threshold flags) and "off" | "on" (switches). A move to an
enforcing mode ("enforce" / "on") is a request that a SECOND platform administrator confirms; any move that loosens
(back to audit or off) takes effect at once, so an emergency never waits for a second person. Every change is audited.

The switches are kept in memory and read again every CACHE_TTL_SECONDS by one background thread (start_refresher), so a change
reaches every worker within that time without a restart and a request never needs a second connection for them. A failure to
read the database never loosens a rule (item 384): the last known values stay in use for LAST_KNOWN_SECONDS, then each switch
takes its strict side (WHEN_UNKNOWN). It never falls back to steps 3 and 4.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, event as sa_event
from sqlalchemy.orm import Session

from app.core.exceptions import (
    BadRequestException, ConflictException, ForbiddenException, NotFoundException, ServiceUnavailableException,
)
from app.database import Base

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 10
#: Item 384 (a). After a failed read the last known switches stay in use this long; older than that they are unknown.
LAST_KNOWN_SECONDS = 300
#: How long after a failed read the next one is tried.
RETRY_SECONDS = 5
CHANGE_EXPIRY_DAYS = 7
ENFORCING = {"enforce", "on"}
LOOSENING_ORDER = {"off": 0, "audit": 1, "on": 2, "enforce": 2}
PENDING, APPLIED, REJECTED, WITHDRAWN, EXPIRED = "pending", "applied", "rejected", "withdrawn", "expired"
#: Item 225: an organization asked Zoiko to switch a flag on for it. A wish, not a change: nothing is in effect and no
#: administrator has asked yet, so it is never "pending" and can't be confirmed.
ASKED, TAKEN, DECLINED = "asked", "taken", "declined"
#: The only flags an organization may ask for.
ASKABLE = ("tenant_regime_migration",)
#: Item 232: one switch per country; "Approve standard sale-type requests by policy".
POLICY_APPROVAL = "tax_policy_approval."
INHERIT = "inherit"
INDIA_FLAGS = ("india_sac_digits_by_turnover", "india_einvoice_exports", "india_2027_einvoice_notice", "india_einvoice_inv01_v12")


class RolloutFlag(Base):
    """The registry: one row per flag, written from REGISTRY (code is the source of the definition)."""
    __tablename__ = "rollout_flags"

    key = Column(String(80), primary_key=True)
    label = Column(String(255), nullable=False)
    kind = Column(String(30), nullable=False)
    allowed_modes = Column(JSON, nullable=False)
    default_mode = Column(String(10), nullable=False, default="off")
    managed_by = Column(String(30), nullable=True)           # set when another screen owns the mode (certification)


class RolloutSetting(Base):
    __tablename__ = "rollout_settings"
    __table_args__ = (UniqueConstraint("flag_key", "organization_id", name="uq_rollout_setting"),)

    id = Column(Integer, primary_key=True)
    flag_key = Column(String(80), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    mode = Column(String(10), nullable=False)
    reason = Column(Text, nullable=True)
    set_by = Column(Integer, nullable=True)
    confirmed_by = Column(Integer, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False)


class RolloutChange(Base):
    __tablename__ = "rollout_changes"

    id = Column(Integer, primary_key=True)
    flag_key = Column(String(80), nullable=False, index=True)
    organization_id = Column(Integer, nullable=True, index=True)
    from_mode = Column(String(10), nullable=True)
    to_mode = Column(String(10), nullable=False)
    reason = Column(Text, nullable=False)
    status = Column(String(12), nullable=False, index=True)
    requested_by = Column(Integer, nullable=False)
    requested_at = Column(DateTime(timezone=True), nullable=False)
    decided_by = Column(Integer, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)


# ── the registry (code definition) ──────────────────────────────────────────────────────────────────────────────
TRI = ["off", "audit", "enforce"]
ONOFF = ["off", "on"]

_ROLE_ACTIONS = {                    # label text is shared with the Role alignment report
    "stripe_connect.manage": "Connect, sync or disconnect Stripe",
    "stripe_webhook.replay": "Replay a Stripe webhook event",
    "provider_credentials.manage": "Set or revoke tax provider credentials",
    "accounting_export.use": "Use the accounting export",
    "payout_reconciliation.manage": "View or run payout reconciliation",
    "tax_registration.write": "Record or update a tax registration",
    "tax_activation.propose": "Propose or withdraw a tax activation",
    "customer.hard_delete": "Permanently delete customers",
    "product.bulk_delete": "Bulk-archive products",
    "invoice.bulk_delete_drafts": "Bulk-delete draft invoices",
    "legal_basis.propose": "Propose or withdraw a tax legal basis",
}
_APPROVAL_ACTIONS = {
    "tax_activation.checker": "Activation request waits for the Finance Approver",
    "debit_note.approval": "Debit note waits for the Finance Approver",
    "tax_adjustment.approval": "Tax adjustment waits for the Finance Approver",
    "export_setup.approval": "Export setup, correction or redrive waits for the Finance Approver",
    "org_users.last_admin_guard": "The last active Org Admin cannot be changed or deactivated",
}


def _build_registry() -> dict:
    reg = {}
    for key, label in _ROLE_ACTIONS.items():
        reg[key] = dict(label=label, kind="role", modes=TRI, default="off")
    for key, label in _APPROVAL_ACTIONS.items():
        reg[key] = dict(label=label, kind="approval", modes=TRI, default="off")
    reg["tenant_period_close"] = dict(label="A document dated in a closed tenant period moves to the next open period",
                                      kind="period", modes=TRI, default="off")
    reg["approval_threshold.apply"] = dict(label="A document below the approved limit skips approval", kind="threshold",
                                           modes=TRI, default="off")
    reg["zoikosuite.outbox_recording"] = dict(label="Record ZoikoSuite effects in the outbox (nothing is sent)",
                                              kind="zoikosuite", modes=ONOFF, default="off")
    reg["zoikosuite.allocation_effects"] = dict(label="DRAFT: record receipt allocation effects (projection proj/2, not agreed with the Suite team)",
                                                kind="zoikosuite", modes=ONOFF, default="off")
    reg["ops_baseline.alerts"] = dict(label="Record the daily operations baseline and email threshold alerts to reliability operators",
                                      kind="operations", modes=ONOFF, default="off")
    reg["tenant_regime_migration"] = dict(label="Tenant move from legacy to governed tax (readiness, dry run, switch)",
                                          kind="tax_migration", modes=ONOFF, default="off")
    # UK Part B, B2 (VAT Notice 700 para 7.3.2(a)): an invoice- or quote-level discount reduces the amount VAT is
    # charged on (manual tax route). Default off: totals are exactly as before until switched on per tenant.
    reg["billing.discount_before_tax"] = dict(label="A document-level discount reduces the amount tax is charged on",
                                              kind="billing", modes=ONOFF, default="off")
    # UK Part C, C4: a subscription created from a contract bills the contract's own lines (product, VAT rate, price
    # type, contract discount) instead of one line at the contract value with no VAT, and a contract is never billed
    # both directly and through its subscription. Default off: every result stays as it was until switched on.
    reg["billing.contract_subscription_lines"] = dict(
        label="A subscription created from a contract bills the contract's lines, with their VAT, and is never billed twice",
        kind="billing", modes=ONOFF, default="off")
    # India (23 Dec 2026), all default OFF; see docs/tax-implementation/INDIA_D1_D3_PLAN.md.
    reg["india_sac_digits_by_turnover"] = dict(label="India: a seller up to Rs 5 crore may use a 4-digit SAC, and omit it on invoices to unregistered buyers (78/2020-CT). Never on e-invoices",
                                               kind="india", modes=TRI, default="off")
    reg["india_einvoice_exports"] = dict(label="India: exports need an e-invoice (13/2020-CT, 04/2026-CT). Detection only; the payload fields still need a source, so such an invoice is held",
                                         kind="india", modes=ONOFF, default="off")
    reg["india_2027_einvoice_notice"] = dict(label="India: show the 1 January 2027 e-invoice scope notice (04/2026-CT). Read-only notice",
                                             kind="india", modes=ONOFF, default="off")
    # Item 232 (29 Dec 2026): standard sale-type requests approved by policy, per country. OFF until the Tax Lead decides.
    for code, name in (("GB", "United Kingdom"), ("AU", "Australia")):
        reg[POLICY_APPROVAL + code] = dict(label=f"Approve standard sale-type requests by policy: {name}", kind="tax_policy",
                                           modes=ONOFF, default="off")
    reg["india_einvoice_inv01_v12"] = dict(label="India: build the complete e-invoice form (FORM GST INV-01, 05/2026-CT). Nothing is sent: live e-invoicing has its own switch",
                                           kind="india", modes=ONOFF, default="off")
    return reg


REGISTRY: dict = _build_registry()

#: Item 384 (a): what a switch counts as when it can't be read and no recent value is known. Always the strict side, never the
#: default. BUSY = no side is safe (it changes an amount or a financial record), so the request answers 503 and is tried again.
#: Every registry key must be listed (tests/test_rollout_fail_closed_384.py).
BUSY = "busy"
WHEN_UNKNOWN: dict[str, str] = {
    **{key: "enforce" for key in (*_ROLE_ACTIONS, *_APPROVAL_ACTIONS)},
    "tenant_period_close": "enforce",                   # a closed period stays closed
    "approval_threshold.apply": "off",                  # "enforce" SKIPS an approval, so off is the strict side
    **{POLICY_APPROVAL + code: "off" for code in ("GB", "AU")},    # "on" approves without a person
    "tenant_regime_migration": "off",                   # the move to governed tax stays shut
    "ops_baseline.alerts": "off",                       # operations emails only
    "billing.discount_before_tax": BUSY,
    "billing.contract_subscription_lines": BUSY,
    "zoikosuite.outbox_recording": BUSY,
    "zoikosuite.allocation_effects": BUSY,
    **{key: BUSY for key in INDIA_FLAGS},               # these screens read the database directly (effective)
}


def certification_flags() -> list[str]:
    from app.modules.tax.certification_models import CapabilityFlag

    return [f.name for f in CapabilityFlag]


def definition(key: str) -> dict:
    d = REGISTRY.get(key)
    if d is None:
        raise NotFoundException("Rollout flag", key)
    return d


def ensure_registry(db: Session) -> None:
    """Make the registry table match the code (idempotent; never touches settings)."""
    have = {r.key: r for r in db.query(RolloutFlag).all()}
    for key, d in REGISTRY.items():
        row = have.get(key)
        if row is None:
            db.add(RolloutFlag(key=key, label=d["label"], kind=d["kind"], allowed_modes=list(d["modes"]), default_mode=d["default"]))
        elif row.label != d["label"] or list(row.allowed_modes) != list(d["modes"]):
            row.label, row.allowed_modes = d["label"], list(d["modes"])
    db.flush()


# ── resolution (cached) ─────────────────────────────────────────────────────────────────────────────────────────
_cache: dict = {"at": float("-inf"), "rows": None, "loaded_at": 0.0}     # at = when to count the TTL from; loaded_at = the last good read


def session_factory():
    from app.database import SessionLocal

    return SessionLocal()


def invalidate() -> None:
    """Read the switches again now. The last known ones are kept, in case that read fails."""
    if _refresher is not None:
        _refresher.wake.set()
    else:
        _cache["at"] = float("-inf")


def _load() -> bool:
    """One read of the stored switches into memory. False when it failed: the last known ones stay, until they are too old."""
    try:
        db = session_factory()
        try:
            rows = {(s.flag_key, s.organization_id): s.mode for s in db.query(RolloutSetting).all()}
        finally:
            db.close()
    except Exception:                 # a missing table or a database error must never loosen a rule: never the defaults
        now = time.monotonic()        # the failed read may itself have waited for a connection
        _cache["at"] = now - CACHE_TTL_SECONDS + RETRY_SECONDS
        if _known(now) is None:
            logger.error("[ROLLOUT] could not read rollout_settings and no recent values are known; the strict side applies", exc_info=True)
        else:
            logger.error("[ROLLOUT] could not read rollout_settings; the last known values stay in use (%.0f s old)",
                         now - _cache["loaded_at"], exc_info=True)
        return False
    now = time.monotonic()
    _cache["rows"], _cache["loaded_at"], _cache["at"] = rows, now, now
    return True


def _known(now: float) -> Optional[dict]:
    if _cache["rows"] is not None and now - _cache["loaded_at"] > LAST_KNOWN_SECONDS:
        return None
    return _cache["rows"]


class _Refresher(threading.Thread):
    """Item 384 (b): the one place that reads the switches while the server runs. A request holds a connection already; reading
    them there needed a second one, and enough requests at once each waited for the other's."""

    def __init__(self):
        super().__init__(name="rollout-refresher", daemon=True)
        self.wake, self.stopped = threading.Event(), False

    def run(self):
        ok = _cache["loaded_at"] > 0
        while True:
            self.wake.wait(CACHE_TTL_SECONDS if ok else RETRY_SECONDS)
            self.wake.clear()
            if self.stopped:
                return
            ok = _load()


_refresher: Optional[_Refresher] = None


def start_refresher(dialect: Optional[str] = None) -> None:
    """Called once before the server takes requests: reads the switches, then keeps them fresh from one thread. SQLite (tests,
    a laptop) has no connection pool to protect and keeps reading on demand."""
    global _refresher
    if dialect is None:
        from app.database import engine

        dialect = engine.dialect.name
    if _refresher is not None or dialect != "postgresql":
        return
    _load()
    _refresher = _Refresher()
    _refresher.start()


def stop_refresher() -> None:
    global _refresher
    thread, _refresher = _refresher, None
    if thread is not None:
        thread.stopped = True
        thread.wake.set()


def _rows() -> Optional[dict]:
    """The stored switches, or None when they are unknown: nothing was read in the last LAST_KNOWN_SECONDS. Never touches the
    database while the refresher runs; without it (a script, the tax worker, a test) the read happens here."""
    now = time.monotonic()
    if _refresher is None and now - _cache["at"] >= CACHE_TTL_SECONDS:
        _load()
        now = time.monotonic()
    return _known(now)


def stored_mode(key: str, organization_id: Optional[int] = None) -> Optional[str]:
    """Steps 1 and 2: the tenant override, else the global database mode. None when nothing is stored. When the switches are
    unknown it is the strict side (WHEN_UNKNOWN), and a switch without one raises 503: a guess could loosen a rule or bill wrongly."""
    rows = _rows()
    if rows is None:
        mode = WHEN_UNKNOWN.get(key, BUSY)
        if mode == BUSY:
            raise ServiceUnavailableException("Your settings can't be read right now, so nothing was changed. Please try again in a moment.")
        return mode
    if organization_id is not None and (key, organization_id) in rows:
        return rows[(key, organization_id)]
    return rows.get((key, None))


def is_on(key: str, organization_id: Optional[int], env_default: bool) -> bool:
    """A switch flag (off | on): database first, else the environment value passed in."""
    stored = stored_mode(key, organization_id)
    return (stored == "on") if stored is not None else bool(env_default)


# ── effective mode for the console (with its source) ────────────────────────────────────────────────────────────
def _env_mode(key: str) -> str:
    from app.config import settings

    if key == "zoikosuite.outbox_recording":
        return "on" if settings.ZOIKOSUITE_OUTBOX_RECORDING else "off"
    if key == "zoikosuite.allocation_effects":
        return "off"                                    # no environment switch: draft, per-tenant only
    if key == "billing.discount_before_tax":
        return "off"                                    # no environment switch: per tenant (or global) only
    if key == "billing.contract_subscription_lines":
        return "off"                                    # no environment switch: per tenant (or global) only
    if key == "tenant_regime_migration":
        return "on" if getattr(settings, "TENANT_REGIME_MIGRATION", False) else "off"
    if key.startswith(POLICY_APPROVAL):
        return "off"                                    # no environment switch: two platform administrators, in the database only
    if key in INDIA_FLAGS:
        return "off"                                    # no environment switch: per tenant (or global) in the database only; the shared role-alignment default must never turn these on
    from app.core.role_alignment import env_mode

    return env_mode(key)


def effective(db: Session, key: str, organization_id: Optional[int] = None) -> tuple[str, str]:
    """(mode, source) with source one of tenant | global | env | default. Reads the database directly (no cache)."""
    definition(key)
    if organization_id is not None:
        row = db.query(RolloutSetting).filter_by(flag_key=key, organization_id=organization_id).first()
        if row is not None:
            return row.mode, "tenant"
    row = db.query(RolloutSetting).filter(RolloutSetting.flag_key == key, RolloutSetting.organization_id.is_(None)).first()
    if row is not None:
        return row.mode, "global"
    env = _env_mode(key)
    return env, ("env" if env != REGISTRY[key]["default"] else "default")


# ── changes ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_reason(reason) -> str:
    r = (reason or "").strip()
    if len(r) < 5:
        raise BadRequestException("A change needs a reason (at least 5 characters).")
    return r


def _audit(db: Session, actor, what: str, key: str, organization_id, old, new, reason, extra=None) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=getattr(actor, "id", None), actor_role="platform_administrator", action=PlatformAuditAction.UPDATE,
        entity_type="rollout_flag", organization_id=organization_id, old_values={"mode": old}, new_values={"mode": new},
        metadata={"flag": key, "event": what, "scope": "tenant" if organization_id else "global", **(extra or {})}, reason=reason)


def _check_scope(db: Session, key: str, to_mode: str, organization_id: Optional[int]) -> None:
    d = definition(key)
    if to_mode != INHERIT and to_mode not in d["modes"]:
        raise BadRequestException(f"{key} accepts only: {', '.join(d['modes'])}.")
    if to_mode == INHERIT and organization_id is None:
        raise BadRequestException("Only a tenant override can go back to the global mode.")
    if organization_id is not None:
        from app.modules.organizations.models import Organization

        if db.get(Organization, organization_id) is None:
            raise NotFoundException("Organization", organization_id)


def _apply(db: Session, actor, key: str, organization_id: Optional[int], to_mode: str, reason: str,
           confirmed_by: Optional[int] = None, event: str = "change") -> str:
    before, _ = effective(db, key, organization_id)
    row = db.query(RolloutSetting).filter(RolloutSetting.flag_key == key, (RolloutSetting.organization_id == organization_id)
                                          if organization_id is not None else RolloutSetting.organization_id.is_(None)).first()
    if to_mode == INHERIT:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(RolloutSetting(flag_key=key, organization_id=organization_id, mode=to_mode, reason=reason,
                              set_by=getattr(actor, "id", None), confirmed_by=confirmed_by, updated_at=_now()))
    else:
        row.mode, row.reason, row.set_by, row.confirmed_by, row.updated_at = (to_mode, reason, getattr(actor, "id", None),
                                                                              confirmed_by, _now())
    db.flush()
    after, _ = effective(db, key, organization_id)
    _audit(db, actor, event, key, organization_id, before, after, reason, {"to": to_mode, "confirmed_by": confirmed_by})
    invalidate()
    sa_event.listen(db, "after_commit", lambda _session: invalidate(), once=True)     # and again when the others can see it
    return after


def request_change(db: Session, actor, key: str, organization_id: Optional[int], to_mode: str, reason: str,
                   before_change=None) -> dict:
    """Set a flag's mode globally or for one tenant. Loosening (or no change in strictness) applies at once; a move to an
    enforcing mode waits for a second platform administrator (confirm_change)."""
    reason = _clean_reason(reason)
    to_mode = (to_mode or "").strip().lower()
    _check_scope(db, key, to_mode, organization_id)
    if definition(key).get("managed_by"):
        raise BadRequestException("This flag is managed on another screen.")
    current, _ = effective(db, key, organization_id)
    target = to_mode
    if to_mode == INHERIT:
        target, _ = effective(db, key, None)
    own = (db.query(RolloutSetting).filter_by(flag_key=key, organization_id=organization_id).first()
           if organization_id is not None else None)
    same_here = (own is not None and own.mode == to_mode) if organization_id is not None else (target == current)
    if same_here and to_mode != INHERIT:
        raise ConflictException(f"{key} is already {current} here.", error_code="ROLLOUT_NO_CHANGE")
    # A move to an enforcing mode needs a second person; so does pinning a tenant to it (the pin outlives the global mode).
    tightening = target in ENFORCING and (current not in ENFORCING or (organization_id is not None and own is None))
    if before_change is not None:
        before_change()
    if tightening:
        pend = db.query(RolloutChange).filter_by(flag_key=key, organization_id=organization_id, status=PENDING).first()
        if pend is not None and _fresh(pend):
            raise ConflictException("A change to enforce is already waiting for a second administrator.",
                                    error_code="ROLLOUT_ALREADY_PENDING")
        ch = RolloutChange(flag_key=key, organization_id=organization_id, from_mode=current, to_mode=to_mode, reason=reason,
                           status=PENDING, requested_by=actor.id, requested_at=_now())
        db.add(ch)
        _take_asks(db, actor, key, organization_id)
        db.flush()
        _audit(db, actor, "requested", key, organization_id, current, target, reason, {"change_id": ch.id})
        db.commit()
        return {"state": "pending_confirmation", "change": view_change(ch, *_people(db, [ch])),
                "who_can_confirm": second_admins(db, actor.id)}
    after = _apply(db, actor, key, organization_id, to_mode, reason)
    db.commit()
    return {"state": "applied", "mode": after}


# ── an organization asks (item 225) ─────────────────────────────────────────────────────────────────────────────
def open_ask(db: Session, key: str, organization_id: int) -> Optional[RolloutChange]:
    return (db.query(RolloutChange).filter_by(flag_key=key, organization_id=organization_id, status=ASKED)
            .order_by(RolloutChange.id.desc()).first())


def ask(db: Session, actor, key: str, organization_id: int, reason: str) -> dict:
    """An Org Admin asks Zoiko to switch a flag on for their own organization. Asking twice returns the waiting request.
    It changes nothing: an administrator still makes the change and a second one still confirms it."""
    if key not in ASKABLE:
        raise NotFoundException("Rollout flag", key)
    reason = _clean_reason(reason)
    if effective(db, key, organization_id)[0] in ENFORCING:
        raise ConflictException("This is already open for your organization.", error_code="ROLLOUT_NO_CHANGE")
    if open_ask(db, key, organization_id) is None and _waiting(db, key, organization_id) is None:
        ch = RolloutChange(flag_key=key, organization_id=organization_id, from_mode=effective(db, key, organization_id)[0],
                           to_mode="on", reason=reason, status=ASKED, requested_by=actor.id, requested_at=_now())
        db.add(ch)
        db.flush()
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        PlatformAuditService(db).log_no_commit(
            actor_id=actor.id, actor_role="org_admin", action=PlatformAuditAction.CREATE, entity_type="rollout_flag",
            organization_id=organization_id, metadata={"flag": key, "event": "asked", "scope": "tenant", "change_id": ch.id},
            reason=reason)
        db.commit()
    return ask_state(db, key, organization_id)


def _waiting(db: Session, key: str, organization_id: int) -> Optional[RolloutChange]:
    """A fresh change to this flag that a second administrator has not decided, for this organization or for everyone."""
    rows = db.query(RolloutChange).filter(RolloutChange.flag_key == key, RolloutChange.status == PENDING,
                                          (RolloutChange.organization_id == organization_id)
                                          | (RolloutChange.organization_id.is_(None))).order_by(RolloutChange.id.desc()).all()
    return next((r for r in rows if _fresh(r) and r.to_mode in ENFORCING), None)


def ask_state(db: Session, key: str, organization_id: int) -> dict:
    """What the organization sees: open | asked (waits for an administrator) | confirming (waits for the second one) |
    declined (with the reason) | closed. No Zoiko names."""
    if effective(db, key, organization_id)[0] in ENFORCING:
        return {"state": "open"}
    if (p := _waiting(db, key, organization_id)) is not None:
        return {"state": "confirming", "asked_at": p.requested_at.isoformat()}
    last = (db.query(RolloutChange).filter(RolloutChange.flag_key == key, RolloutChange.organization_id == organization_id,
                                           RolloutChange.status.in_((ASKED, DECLINED))).order_by(RolloutChange.id.desc()).first())
    if last is not None and last.status == ASKED:
        return {"state": "asked", "asked_at": last.requested_at.isoformat()}
    if last is not None:
        return {"state": "declined", "reason": last.decision_reason, "asked_at": last.requested_at.isoformat()}
    return {"state": "closed"}


def decline_ask(db: Session, actor, change_id: int, reason: str) -> dict:
    ch = db.get(RolloutChange, change_id)
    if ch is None or ch.status != ASKED:
        raise NotFoundException("Request from an organization", change_id)
    reason = _clean_reason(reason)
    ch.status, ch.decided_by, ch.decided_at, ch.decision_reason = DECLINED, actor.id, _now(), reason
    _audit(db, actor, "ask_declined", ch.flag_key, ch.organization_id, ch.from_mode, ch.from_mode, reason, {"change_id": ch.id})
    db.commit()
    return {"state": DECLINED, "change": view_change(ch, *_people(db, [ch]))}


def _take_asks(db: Session, actor, key: str, organization_id: Optional[int]) -> None:
    """The administrator acted on it: the wish is done, whatever the second administrator then decides."""
    q = db.query(RolloutChange).filter_by(flag_key=key, status=ASKED)
    for ch in (q if organization_id is None else q.filter_by(organization_id=organization_id)).all():
        ch.status, ch.decided_by, ch.decided_at = TAKEN, actor.id, _now()


def _fresh(ch: RolloutChange) -> bool:
    at = ch.requested_at
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at is not None and _now() - at < timedelta(days=CHANGE_EXPIRY_DAYS)


def confirm_change(db: Session, actor, change_id: int, *, approve: bool, reason: Optional[str], before_change=None) -> dict:
    ch = db.get(RolloutChange, change_id)
    if ch is None:
        raise NotFoundException("Rollout change", change_id)
    if ch.status != PENDING:
        raise ConflictException("This change has already been decided.", error_code="ROLLOUT_NOT_PENDING")
    if ch.requested_by == actor.id:
        raise ForbiddenException("A second platform administrator must confirm a move to enforce, not the person who asked.")
    if not _fresh(ch):
        ch.status = EXPIRED
        db.commit()
        raise ConflictException("This request has expired. Ask again.", error_code="ROLLOUT_EXPIRED")
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    if before_change is not None:
        before_change()
    ch.decided_by, ch.decided_at, ch.decision_reason = actor.id, _now(), (reason or None)
    if not approve:
        ch.status = REJECTED
        _audit(db, actor, "rejected", ch.flag_key, ch.organization_id, ch.from_mode, ch.to_mode, reason or "", {"change_id": ch.id})
        db.commit()
        return {"state": "rejected", "change": view_change(ch)}
    ch.status = APPLIED
    after = _apply(db, actor, ch.flag_key, ch.organization_id, ch.to_mode, ch.reason, confirmed_by=actor.id, event="confirmed")
    db.commit()
    return {"state": "applied", "mode": after, "change": view_change(ch)}


def withdraw_change(db: Session, actor, change_id: int) -> dict:
    ch = db.get(RolloutChange, change_id)
    if ch is None or ch.status != PENDING:
        raise NotFoundException("Pending rollout change", change_id)
    if ch.requested_by != actor.id:
        raise ForbiddenException("Only the person who asked can withdraw the request.")
    ch.status, ch.decided_by, ch.decided_at = WITHDRAWN, actor.id, _now()
    _audit(db, actor, "withdrawn", ch.flag_key, ch.organization_id, ch.from_mode, ch.to_mode, ch.reason, {"change_id": ch.id})
    db.commit()
    return {"state": "withdrawn", "change": view_change(ch)}


def back_to_audit(db: Session, actor, key: str, organization_id: Optional[int], reason: str, before_change=None) -> dict:
    """The emergency button: the flag (globally, or for one tenant) goes back to audit (to off for an on/off switch), at
    once, with no second person. Every enforcing tenant override of that flag goes back too when the scope is global."""
    reason = _clean_reason(reason)
    d = definition(key)
    if d.get("managed_by"):
        raise BadRequestException("This flag is managed on another screen.")
    safe = "audit" if "audit" in d["modes"] else "off"
    if before_change is not None:
        before_change()
    changed = []
    scopes = [organization_id]
    if organization_id is None:
        scopes += [s.organization_id for s in db.query(RolloutSetting).filter(
            RolloutSetting.flag_key == key, RolloutSetting.organization_id.isnot(None), RolloutSetting.mode.in_(ENFORCING)).all()]
    for scope in scopes:
        cur, _ = effective(db, key, scope)
        if cur in ENFORCING or (scope is None and cur != safe):
            _apply(db, actor, key, scope, safe, reason, event="emergency_back_to_audit")
            changed.append(scope)
    for ch in db.query(RolloutChange).filter_by(flag_key=key, status=PENDING).all():       # nothing waits to tighten again
        if organization_id is None or ch.organization_id == organization_id:
            ch.status, ch.decided_by, ch.decided_at, ch.decision_reason = WITHDRAWN, actor.id, _now(), "Emergency back to audit"
    db.commit()
    return {"state": "applied", "mode": safe, "scopes_changed": changed}


# ── views ───────────────────────────────────────────────────────────────────────────────────────────────────────
def second_admins(db: Session, requester_id: Optional[int]) -> list:
    """The platform administrators who may confirm a change this person asked for, as "Name (email)". Staff screens only."""
    from app.core.people import person_label
    from app.modules.auth.models import PlatformRole, User, UserRole

    return [person_label(u) for u in db.query(User).filter(
        User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True), User.id != (requester_id or 0),
        User.holds_platform_role(PlatformRole.PLATFORM_ADMINISTRATOR)).order_by(User.email)]


def _people(db: Session, changes) -> tuple:
    """({organization id: name}, {user id: "Name (email)"}) for these changes (item 220)."""
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.organizations.models import Organization

    orgs = {c.organization_id for c in changes if c.organization_id}
    users = {c.requested_by for c in changes if c.requested_by}
    return ({i: n for i, n in db.query(Organization.id, Organization.organization_name).filter(Organization.id.in_(orgs or {0}))},
            {u.id: person_label(u) for u in db.query(User).filter(User.id.in_(users or {0}))})


def waiting_changes(db: Session, status: str = PENDING) -> list:
    """Every change waiting for a second administrator, or (status=ASKED) every request from an organization. Oldest first."""
    rows = [c for c in db.query(RolloutChange).filter_by(status=status).order_by(RolloutChange.id)
            if c.flag_key in REGISTRY and (status != PENDING or _fresh(c))]
    names = _people(db, rows)
    return [{**view_change(c, *names), "label": REGISTRY[c.flag_key]["label"],
             "who_can_confirm": second_admins(db, c.requested_by) if status == PENDING else None} for c in rows]


def view_change(ch: RolloutChange, organizations: Optional[dict] = None, people: Optional[dict] = None) -> dict:
    return {"id": ch.id, "flag": ch.flag_key, "organization_id": ch.organization_id, "from": ch.from_mode, "to": ch.to_mode,
            "organization": (organizations or {}).get(ch.organization_id), "requested_by_label": (people or {}).get(ch.requested_by),
            "reason": ch.reason, "status": ch.status, "requested_by": ch.requested_by,
            "requested_at": ch.requested_at.isoformat() if ch.requested_at else None, "decided_by": ch.decided_by,
            "decision_reason": ch.decision_reason, "expires_in_days": CHANGE_EXPIRY_DAYS}


def console(db: Session, days: int = 30) -> dict:
    """Everything the Rollout controls screen shows: per flag the global mode and source, tenant overrides, the counts and
    pending changes. Counts only (no document data)."""
    from datetime import date

    from sqlalchemy import func

    from app.core.role_alignment import RoleAlignmentEvent
    from app.modules.organizations.models import Organization

    ensure_registry(db)
    since = date.today() - timedelta(days=days)
    counts: dict = {}
    for action, oid, n in (db.query(RoleAlignmentEvent.action, RoleAlignmentEvent.organization_id,
                                    func.sum(RoleAlignmentEvent.would_refuse_count))
                           .filter(RoleAlignmentEvent.day >= since).group_by(RoleAlignmentEvent.action,
                                                                             RoleAlignmentEvent.organization_id)):
        counts.setdefault(action, {})[oid] = int(n or 0)
    names = {i: (n, c) for i, n, c in db.query(Organization.id, Organization.organization_name, Organization.organization_code)}
    overrides: dict = {}
    for s in db.query(RolloutSetting).filter(RolloutSetting.organization_id.isnot(None)).order_by(RolloutSetting.id):
        overrides.setdefault(s.flag_key, []).append(s)
    pending = waiting_changes(db)
    flags = []
    for key, d in REGISTRY.items():
        mode, source = effective(db, key)
        per = counts.get(key, {})
        flags.append({
            "key": key, "label": d["label"], "kind": d["kind"], "modes": d["modes"], "default": d["default"], "mode": mode,
            "source": source, "would_count": sum(per.values()), "count_note": "would refuse / hold / change, last %d days" % days,
            "tenants": [{"organization_id": s.organization_id, "organization": (names.get(s.organization_id) or ("(unknown)", ""))[0],
                         "organization_code": (names.get(s.organization_id) or ("", ""))[1], "mode": s.mode, "reason": s.reason,
                         "would_count": per.get(s.organization_id, 0), "updated_at": s.updated_at.isoformat() if s.updated_at else None}
                        for s in overrides.get(key, [])],
            "pending": [c for c in pending if c["flag"] == key]})
    from app.modules.tax import certification_enforcement as cert

    linked = [{"key": m["flag"], "label": f"Certification: {m['flag']}", "mode": m["mode"], "source": m["source"],
               "managed_on": "/super-admin/tax-certification"} for m in cert.all_modes(db)]
    return {"flags": flags, "certification": linked, "cache_seconds": CACHE_TTL_SECONDS, "days": days,
            "pending": pending, "asked": waiting_changes(db, ASKED),
            "organizations": [{"id": i, "name": n, "code": c} for i, (n, c) in sorted(names.items())][:500]}
