"""
app/modules/tax/certification_service.py
----------------------------------------
Certification register rules (P0-10, Doc 03 ZB-TAX-CERT-003).

* One record per release scope (scope key = seller + registration + jurisdiction
  + scenario + route + FX policy + payment model + document capability +
  pack/provider version). Scope components are immutable; a material change is a
  reopen: gates reset, flags off.
* Eight gates G1-G8, each PASS (with evidence) or a SIGNED NOT_APPLICABLE (with
  rationale), with an expiry. FAIL, BLOCKED, NOT_RUN or an expired approval is
  NO-GO for THAT scope only; other scopes are unaffected.
* Six capability flags (PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED,
  E_INVOICE, REPORTING), all OFF for a new scope. A flag can be turned ON only
  for a GO scope in CERTIFIED / PILOT_LIVE / LIVE; the EFFECTIVE flag also goes
  off at once when any approval expires or fails (fail closed). One tax engine
  per scope: TAX_NATIVE and TAX_PROVIDER are mutually exclusive.
* A release signatory signs only the gates assigned to that user. The G8 signer
  (CTO + Release Manager) is a different person from every other gate signer
  on the same scope (two-person execution and verification).
"""
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.tax.certification_models import (
    FLAG_COLUMNS,
    GATE_NAMES,
    CapabilityFlag,
    GateResult,
    ReleaseGate,
    ScopeState,
    TaxCertificationEvent,
    TaxCertificationGate,
    TaxCertificationScope,
    TaxReleaseSignatoryGate,
)

DEFAULT_APPROVAL_DAYS = 90
MAX_APPROVAL_DAYS = 366
LIVE_STATES = (ScopeState.CERTIFIED, ScopeState.PILOT_LIVE, ScopeState.LIVE)
#: Forward moves. BLOCKED (from any state) and the return from BLOCKED /
#: SUSPENDED are handled separately.
FORWARD = {
    ScopeState.INVENTORY: ScopeState.BUILD_READY,
    ScopeState.BUILD_READY: ScopeState.TESTED,
    ScopeState.TESTED: ScopeState.CERTIFIED,
    ScopeState.CERTIFIED: ScopeState.PILOT_LIVE,
    ScopeState.PILOT_LIVE: ScopeState.LIVE,
}
#: Register label -> Document 01 state (views, not a second state machine).
DOC01_STATE = {
    ScopeState.INVENTORY: "OPEN", ScopeState.BUILD_READY: "IN_PROGRESS", ScopeState.TESTED: "TESTED",
    ScopeState.CERTIFIED: "APPROVED", ScopeState.PILOT_LIVE: "LIVE", ScopeState.LIVE: "LIVE",
    ScopeState.BLOCKED: "BLOCKED", ScopeState.SUSPENDED: "BLOCKED",
}
SCOPE_FIELDS = ("seller_ref", "registration_ref", "jurisdiction_code", "scenario", "tax_route", "fx_policy",
                "payment_model", "document_capability", "pack_version")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def mask_reference(value: Optional[str]) -> Optional[str]:
    """Registrations and sellers are stored as masked references only."""
    value = (value or "").strip()
    if not value:
        return None
    if value.startswith("•"):
        return value
    return "•" * 4 + value[-4:] if len(value) > 4 else "•" * 4


def scope_key(parts: dict) -> str:
    norm = "|".join((str(parts.get(f) or "").strip().lower()) for f in SCOPE_FIELDS)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


# ── go / no-go ──────────────────────────────────────────────────────────

def gate_problem(gate: Optional[TaxCertificationGate], now: Optional[datetime] = None) -> Optional[str]:
    """Why this gate does not clear the scope, or None when it does."""
    now = now or _now()
    if gate is None or gate.result == GateResult.NOT_RUN:
        return "NOT RUN"
    if gate.result in (GateResult.FAIL, GateResult.BLOCKED):
        return gate.result.name
    if gate.signed_by is None or gate.signed_at is None:
        return "NOT SIGNED"
    if gate.expires_at is None or _aware(gate.expires_at) <= now:
        return "EXPIRED APPROVAL"
    if gate.result == GateResult.NOT_APPLICABLE and not (gate.na_rationale or "").strip():
        return "N/A WITHOUT RATIONALE"
    if gate.result == GateResult.PASS and not (gate.evidence_ref or "").strip():
        return "NO EVIDENCE"
    return None


def go_no_go(scope: TaxCertificationScope, now: Optional[datetime] = None) -> dict:
    now = now or _now()
    by_gate = {g.gate.name: g for g in scope.gates}
    reasons = {}
    for gate in ReleaseGate:
        problem = gate_problem(by_gate.get(gate.name), now)
        if problem:
            reasons[gate.name] = problem
    return {"decision": "NO_GO" if reasons else "GO", "blocking": reasons}


def effective_flags(scope: TaxCertificationScope, now: Optional[datetime] = None) -> dict:
    """Stored flag AND GO AND a live-eligible state. Anything else is OFF."""
    allowed = go_no_go(scope, now)["decision"] == "GO" and scope.state in LIVE_STATES
    return {name: bool(getattr(scope, col)) and allowed for name, col in FLAG_COLUMNS.items()}


def flag_enabled(db: Session, scope_id: int, flag: CapabilityFlag) -> bool:
    """Enforcement helper: False for an unknown scope (fail closed)."""
    scope = db.get(TaxCertificationScope, scope_id)
    return bool(scope and effective_flags(scope)[flag.name])


# ── helpers ─────────────────────────────────────────────────────────────

def _event(db, scope, actor_id, kind, detail) -> None:
    db.add(TaxCertificationEvent(scope_id=scope.id, actor_id=actor_id, kind=kind, detail=detail, created_at=_now()))
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=actor_id, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE, entity_type="tax_certification_scope",
        entity_id=scope.id, metadata={"kind": kind, **{k: v for k, v in (detail or {}).items()
                                                        if k in ("gate", "result", "flag", "enabled", "to", "from")}},
        reason=(detail or {}).get("reason"),
    )


def get_scope(db: Session, scope_id: int) -> TaxCertificationScope:
    scope = db.get(TaxCertificationScope, scope_id)
    if scope is None:
        raise NotFoundException("Certification scope", scope_id)
    return scope


def assigned_gates(db: Session, user_id: int) -> list:
    return sorted(r.gate.name for r in db.query(TaxReleaseSignatoryGate).filter(
        TaxReleaseSignatoryGate.user_id == user_id))


# ── scopes ──────────────────────────────────────────────────────────────

def create_scope(db: Session, actor, *, title: str, **parts) -> TaxCertificationScope:
    parts["seller_ref"] = mask_reference(parts.get("seller_ref")) or "unspecified"
    parts["registration_ref"] = mask_reference(parts.get("registration_ref"))
    for required in ("jurisdiction_code", "scenario", "tax_route", "payment_model", "pack_version"):
        if not (parts.get(required) or "").strip():
            raise BadRequestException(f"{required} is part of the scope key and is required.")
    parts.setdefault("fx_policy", "none")
    parts.setdefault("document_capability", "none")
    key = scope_key(parts)
    if db.query(TaxCertificationScope).filter(TaxCertificationScope.scope_key == key).first():
        raise BadRequestException("A register entry already exists for this exact scope.")
    now = _now()
    extras = {k: parts.pop(k) for k in ("owner_user_id", "rollback_owner", "release_id", "build_sha", "config_hash",
                                        "effective_from", "review_expires_at") if k in parts}
    scope = TaxCertificationScope(scope_key=key, title=title, state=ScopeState.INVENTORY, created_by=actor.id,
                                  created_at=now, updated_at=now, **parts, **extras)
    for gate in ReleaseGate:
        scope.gates.append(TaxCertificationGate(gate=gate, result=GateResult.NOT_RUN))
    db.add(scope)
    db.flush()
    _event(db, scope, actor.id, "created", {"title": title})
    db.commit()
    return scope


def list_scopes(db: Session) -> list:
    return db.query(TaxCertificationScope).order_by(TaxCertificationScope.id).all()


# ── signatories ─────────────────────────────────────────────────────────

def set_signatory_gates(db: Session, actor, user, gates: list) -> list:
    from app.modules.auth.models import PlatformRole

    if user.platform_role != PlatformRole.RELEASE_SIGNATORY:
        raise BadRequestException("Gates can be assigned only to a user with the release_signatory platform role.")
    wanted = set()
    for g in gates:
        try:
            wanted.add(ReleaseGate[str(g).upper()])
        except KeyError:
            raise BadRequestException(f"Unknown gate {g!r}; use G1 to G8.")
    db.query(TaxReleaseSignatoryGate).filter(TaxReleaseSignatoryGate.user_id == user.id).delete()
    for gate in sorted(wanted, key=lambda g: g.name):
        db.add(TaxReleaseSignatoryGate(user_id=user.id, gate=gate, assigned_by=actor.id, assigned_at=_now()))
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE, entity_type="release_signatory",
        entity_id=user.id, new_values={"gates": sorted(g.name for g in wanted)}, metadata={"kind": "assignment"})
    db.commit()
    return assigned_gates(db, user.id)


# ── gate decisions ──────────────────────────────────────────────────────

def sign_gate(db: Session, actor, scope_id: int, gate_name: str, *, result: str, evidence_ref: Optional[str] = None,
              na_rationale: Optional[str] = None, notes: Optional[str] = None,
              expires_at: Optional[datetime] = None, before_change=None) -> TaxCertificationScope:
    scope = get_scope(db, scope_id)
    try:
        gate_enum = ReleaseGate[gate_name.upper()]
        outcome = GateResult[result.upper()]
    except KeyError:
        raise BadRequestException("Unknown gate or result.")
    if outcome == GateResult.NOT_RUN:
        raise BadRequestException("NOT_RUN is not a decision; reopen the scope to reset gates.")
    if gate_enum.name not in assigned_gates(db, actor.id):
        raise ForbiddenException(f"Gate {gate_enum.name} is not assigned to you; you can sign only your own gates.")
    if scope.state in (ScopeState.BLOCKED,) and outcome in (GateResult.PASS, GateResult.NOT_APPLICABLE):
        raise BadRequestException("The scope is BLOCKED; unblock it before recording a pass.")
    evidence_ref = (evidence_ref or "").strip() or None
    na_rationale = (na_rationale or "").strip() or None
    notes = (notes or "").strip() or None
    if outcome == GateResult.PASS and not evidence_ref:
        raise BadRequestException("A pass needs an evidence reference.")
    if outcome == GateResult.NOT_APPLICABLE and (not na_rationale or len(na_rationale) < 10):
        raise BadRequestException("Not applicable needs a signed rationale (at least 10 characters).")
    if outcome in (GateResult.FAIL, GateResult.BLOCKED) and not notes:
        raise BadRequestException("A fail or blocked decision needs a note saying why.")
    now = _now()
    if outcome in (GateResult.PASS, GateResult.NOT_APPLICABLE):
        expires_at = _aware(expires_at) or now + timedelta(days=DEFAULT_APPROVAL_DAYS)
        if expires_at <= now:
            raise BadRequestException("The approval expiry must be in the future.")
        if expires_at > now + timedelta(days=MAX_APPROVAL_DAYS):
            raise BadRequestException(f"An approval can last at most {MAX_APPROVAL_DAYS} days.")
    else:
        expires_at = None
    row = next(g for g in scope.gates if g.gate == gate_enum)
    # Two-person execution and verification: the G8 signer differs from every other gate's signer.
    others = {g.signed_by for g in scope.gates if g.gate != gate_enum and g.signed_by is not None
              and g.result != GateResult.NOT_RUN}
    if gate_enum == ReleaseGate.G8 and actor.id in others:
        raise ForbiddenException("G8 must be signed by a different person from every other gate on this scope.")
    if gate_enum != ReleaseGate.G8:
        g8 = next(g for g in scope.gates if g.gate == ReleaseGate.G8)
        if g8.signed_by == actor.id and g8.result != GateResult.NOT_RUN:
            raise ForbiddenException("You signed G8 on this scope; a different person signs the other gates.")
    if before_change is not None:
        before_change()
    row.result, row.evidence_ref, row.na_rationale, row.notes = outcome, evidence_ref, na_rationale, notes
    row.signed_by, row.signed_at, row.expires_at = actor.id, now, expires_at
    scope.updated_at = now
    _event(db, scope, actor.id, "gate", {"gate": gate_enum.name, "result": outcome.name, "evidence_ref": evidence_ref,
                                         "expires_at": expires_at.isoformat() if expires_at else None})
    db.commit()
    return scope


# ── state, flags, reopen ────────────────────────────────────────────────

def transition(db: Session, actor, scope_id: int, to_state: str, reason: Optional[str] = None) -> TaxCertificationScope:
    scope = get_scope(db, scope_id)
    try:
        target = ScopeState[to_state.upper()]
    except KeyError:
        raise BadRequestException("Unknown state.")
    current = scope.state
    reason = (reason or "").strip() or None
    if target == current:
        raise BadRequestException(f"The scope is already {current.name}.")
    restore = None
    if target == ScopeState.BLOCKED:
        if not reason:
            raise BadRequestException("Blocking a scope needs a reason.")
        scope.state_before_hold = current
    elif current in (ScopeState.BLOCKED, ScopeState.SUSPENDED):
        if target != scope.state_before_hold:
            raise BadRequestException(
                f"A {current.name} scope can only return to {scope.state_before_hold.name if scope.state_before_hold else 'INVENTORY'}.")
        restore = target
    elif target == ScopeState.SUSPENDED:
        if current not in (ScopeState.PILOT_LIVE, ScopeState.LIVE):
            raise BadRequestException("Only a live scope can be suspended.")
        if not reason:
            raise BadRequestException("Suspending a scope needs a reason.")
        scope.state_before_hold = current
    elif FORWARD.get(current) != target:
        raise BadRequestException(f"{current.name} cannot move to {target.name}.")
    if target in LIVE_STATES:
        verdict = go_no_go(scope)
        if verdict["decision"] != "GO":
            raise BadRequestException("NO-GO: " + "; ".join(f"{g} {why}" for g, why in verdict["blocking"].items()) + ".")
    old = scope.state
    scope.state = target
    if restore is not None:
        scope.state_before_hold = None
    if target in (ScopeState.BLOCKED, ScopeState.SUSPENDED):
        for col in FLAG_COLUMNS.values():           # a held scope carries no enabled flags
            setattr(scope, col, False)
    scope.updated_at = _now()
    _event(db, scope, actor.id, "state", {"from": old.name, "to": target.name, "reason": reason})
    db.commit()
    return scope


def set_flag(db: Session, actor, scope_id: int, flag_name: str, enabled: bool, before_change=None) -> TaxCertificationScope:
    scope = get_scope(db, scope_id)
    try:
        flag = CapabilityFlag[flag_name.upper()]
    except KeyError:
        raise BadRequestException("Unknown capability flag.")
    if "G8" not in assigned_gates(db, actor.id):
        raise ForbiddenException("Capability flags are switched by the G8 (CTO + Release Manager) signatory.")
    column = FLAG_COLUMNS[flag.name]
    if enabled:
        verdict = go_no_go(scope)
        if verdict["decision"] != "GO":
            raise BadRequestException("NO-GO: " + "; ".join(f"{g} {why}" for g, why in verdict["blocking"].items())
                                      + ". A flag cannot be turned on until every gate is signed.")
        if scope.state not in LIVE_STATES:
            raise BadRequestException(f"A flag can be turned on only for a CERTIFIED, PILOT_LIVE or LIVE scope, "
                                      f"not {scope.state.name}.")
        if flag == CapabilityFlag.TAX_NATIVE and scope.flag_tax_provider or \
                flag == CapabilityFlag.TAX_PROVIDER and scope.flag_tax_native:
            raise BadRequestException("One tax engine per tax scope: turn the other engine off first.")
        if before_change is not None:
            before_change()
    setattr(scope, column, bool(enabled))
    scope.updated_at = _now()
    _event(db, scope, actor.id, "flag", {"flag": flag.name, "enabled": bool(enabled)})
    db.commit()
    return scope


def reopen(db: Session, actor, scope_id: int, reason: str) -> TaxCertificationScope:
    """Material change: every approval is reset, flags go off, the scope drops to BUILD_READY."""
    scope = get_scope(db, scope_id)
    if not (reason or "").strip():
        raise BadRequestException("Reopening needs a reason (what changed).")
    for g in scope.gates:
        g.result, g.evidence_ref, g.na_rationale, g.notes = GateResult.NOT_RUN, None, None, None
        g.signed_by = g.signed_at = g.expires_at = None
    for col in FLAG_COLUMNS.values():
        setattr(scope, col, False)
    old = scope.state
    if scope.state not in (ScopeState.INVENTORY, ScopeState.BLOCKED):
        scope.state = ScopeState.BUILD_READY
        scope.state_before_hold = None
    scope.updated_at = _now()
    _event(db, scope, actor.id, "reopen", {"from": old.name, "to": scope.state.name, "reason": reason.strip()})
    db.commit()
    return scope


# ── views ───────────────────────────────────────────────────────────────

def scope_view(db: Session, scope: TaxCertificationScope, user, *, detail: bool = False) -> dict:
    now = _now()
    mine = assigned_gates(db, user.id)
    verdict = go_no_go(scope, now)
    gates = []
    for g in scope.gates:
        problem = gate_problem(g, now)
        gates.append({
            "gate": g.gate.name, "name": GATE_NAMES[g.gate.name], "result": g.result.name,
            "evidence_ref": g.evidence_ref, "na_rationale": g.na_rationale, "notes": g.notes,
            "signed_by": g.signed_by, "signed_at": g.signed_at.isoformat() if g.signed_at else None,
            "expires_at": g.expires_at.isoformat() if g.expires_at else None,
            "expired": problem == "EXPIRED APPROVAL", "clears": problem is None,
            "can_sign": g.gate.name in mine,
        })
    view = {
        "id": scope.id, "title": scope.title, "state": scope.state.name,
        "doc01_state": DOC01_STATE[scope.state],
        "jurisdiction_code": scope.jurisdiction_code, "seller_ref": scope.seller_ref,
        "registration_ref": scope.registration_ref, "scenario": scope.scenario, "tax_route": scope.tax_route,
        "fx_policy": scope.fx_policy, "payment_model": scope.payment_model,
        "document_capability": scope.document_capability, "pack_version": scope.pack_version,
        "release_id": scope.release_id, "rollback_owner": scope.rollback_owner,
        "build_sha": scope.build_sha, "config_hash": scope.config_hash,
        "decision": verdict["decision"], "blocking": verdict["blocking"],
        "flags": {name: bool(getattr(scope, col)) for name, col in FLAG_COLUMNS.items()},
        "effective_flags": effective_flags(scope, now),
        "gates": gates,
        "my_gates": mine,
    }
    if detail:
        events = db.query(TaxCertificationEvent).filter(TaxCertificationEvent.scope_id == scope.id).order_by(
            TaxCertificationEvent.id.desc()).limit(100).all()
        view["history"] = [{"kind": e.kind, "actor_id": e.actor_id, "detail": e.detail,
                            "at": e.created_at.isoformat()} for e in events]
    return view
