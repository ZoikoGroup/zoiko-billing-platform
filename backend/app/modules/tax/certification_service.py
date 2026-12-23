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
    TaxCertificationGrandfather,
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
    if parts.get("registration_entity_id") is not None:     # R2-16: two registrations never collide on last 4
        norm += f"|reg:{parts['registration_entity_id']}"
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


def mfa_off_problem() -> Optional[str]:
    """Go-live check: a release is not signed while either MFA server setting is false."""
    from app.modules.auth import mfa_switch

    if mfa_switch.any_mfa_off():
        return ("MFA is turned off on this server (TENANT_MFA_ENABLED or SUPER_ADMIN_MFA_REQUIRED is false). "
                "Turn MFA back on before a governed tax release is signed.")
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

def _check_identity(db: Session, seller_entity_id, registration_entity_id, scenario=None):
    """Validate the internal keys of a scope (R2-16): the seller must exist; a registration must belong to that
    seller and is not allowed for the operational scenarios that carry no registration. Returns the registration
    row or None. Raises a clear 400."""
    from app.modules.tax import certification_resolver as resolver
    from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity

    if seller_entity_id is None:
        raise BadRequestException("seller_entity_id is required: a scope is matched to a seller legal entity by its "
                                  "internal id. Choose the existing seller legal entity.")
    if db.get(SellerLegalEntity, seller_entity_id) is None:
        raise BadRequestException("The seller legal entity does not exist.")
    if registration_entity_id is None:
        return None
    reg = db.get(EntityTaxRegistration, registration_entity_id)
    if reg is None or reg.seller_entity_id != seller_entity_id:
        raise BadRequestException("The tax registration does not exist for this seller legal entity.")
    if normalize_scenario(scenario) in (resolver.SCENARIO_PAYMENT_COLLECTION, resolver.SCENARIO_ACCOUNTING_EXPORT):
        raise BadRequestException("A payment collection or accounting export scope carries no registration.")
    return reg


def normalize_scenario(value) -> str:
    return str(value or "").strip().lower()


def _duplicate_identity(db: Session, scope_id, seller_entity_id, registration_entity_id, parts: dict):
    """Another scope with the same internal identity and vocabulary (would make a request match two scopes)."""
    q = db.query(TaxCertificationScope).filter(
        TaxCertificationScope.seller_entity_id == seller_entity_id,
        TaxCertificationScope.registration_entity_id == registration_entity_id) if registration_entity_id is not None         else db.query(TaxCertificationScope).filter(TaxCertificationScope.seller_entity_id == seller_entity_id,
                                                    TaxCertificationScope.registration_entity_id.is_(None))
    fields = ("jurisdiction_code", "scenario", "tax_route", "fx_policy", "payment_model", "document_capability",
              "pack_version")
    for other in q.all():
        if other.id != scope_id and all(normalize_scenario(getattr(other, f)) == normalize_scenario(parts.get(f))
                                        for f in fields):
            return other
    return None


def create_scope(db: Session, actor, *, title: str, **parts) -> TaxCertificationScope:
    from app.modules.tax import certification_resolver as resolver

    seller_entity_id = parts.pop("seller_entity_id", None)
    registration_entity_id = parts.pop("registration_entity_id", None)
    reg = _check_identity(db, seller_entity_id, registration_entity_id, parts.get("scenario"))
    bad = resolver.validate_vocabulary(
        scenario=parts.get("scenario"), tax_route=parts.get("tax_route"), fx_policy=parts.get("fx_policy") or "none",
        payment_model=parts.get("payment_model"), document_capability=parts.get("document_capability") or "none")
    if bad:
        raise BadRequestException("A scope used for enforcement takes only the closed scope vocabulary; not "
                                  "recognised: " + ", ".join(bad) + ".")
    if reg is not None and not parts.get("registration_ref") and reg.registration_number_last4:
        parts["registration_ref"] = "•" * 4 + reg.registration_number_last4      # masked display only
    parts["seller_ref"] = mask_reference(parts.get("seller_ref")) or "unspecified"
    parts["registration_ref"] = mask_reference(parts.get("registration_ref"))
    for required in ("jurisdiction_code", "scenario", "tax_route", "payment_model", "pack_version"):
        if not (parts.get(required) or "").strip():
            raise BadRequestException(f"{required} is part of the scope key and is required.")
    parts.setdefault("fx_policy", "none")
    parts.setdefault("document_capability", "none")
    key = scope_key({**parts, "registration_entity_id": registration_entity_id})
    if db.query(TaxCertificationScope).filter(TaxCertificationScope.scope_key == key).first() or             _duplicate_identity(db, None, seller_entity_id, registration_entity_id, parts):
        raise BadRequestException("A register entry already exists for this exact scope.")
    now = _now()
    extras = {k: parts.pop(k) for k in ("owner_user_id", "rollback_owner", "release_id", "build_sha", "config_hash",
                                        "effective_from", "review_expires_at") if k in parts}
    scope = TaxCertificationScope(scope_key=key, title=title, state=ScopeState.INVENTORY, created_by=actor.id,
                                  created_at=now, updated_at=now, seller_entity_id=seller_entity_id,
                                  registration_entity_id=registration_entity_id, **parts, **extras)
    for gate in ReleaseGate:
        scope.gates.append(TaxCertificationGate(gate=gate, result=GateResult.NOT_RUN))
    db.add(scope)
    db.flush()
    _event(db, scope, actor.id, "created", {"title": title})
    db.commit()
    return scope


def list_scopes(db: Session) -> list:
    return db.query(TaxCertificationScope).order_by(TaxCertificationScope.id).all()


# ── R2-16: scopes that cannot match yet, and the explicit backfill ───────

MAX_BACKFILL = 200


def unmatched_scopes(db: Session) -> list:
    """Scopes that cannot match a request today: no seller_entity_id (never matches anything) or a masked
    registration_ref without an internal registration key (cannot match a request that uses a registration).
    Read-only; shows only the masked references, never the internal ids."""
    out = []
    for s in list_scopes(db):
        missing = []
        if s.seller_entity_id is None:
            missing.append("seller_entity_id")
        if s.registration_ref and s.registration_entity_id is None:
            missing.append("registration_entity_id")
        if missing:
            out.append({"id": s.id, "title": s.title, "state": s.state.name, "seller_ref": s.seller_ref,
                        "registration_ref": s.registration_ref, "jurisdiction_code": s.jurisdiction_code,
                        "scenario": s.scenario, "pack_version": s.pack_version, "missing": missing})
    return out


def count_scopes_without_seller(db: Session) -> int:
    return db.query(TaxCertificationScope).filter(TaxCertificationScope.seller_entity_id.is_(None)).count()


def backfill_scope_identity(db: Session, actor, mappings: list, reason: str, before_change=None) -> list:
    """Set seller_entity_id / registration_entity_id on OLD scopes from an explicit mapping supplied by the caller
    (never guessed from the masked references). All or nothing. Only a missing value is filled: an identity
    already set is never changed here (register a new scope instead). The registration must belong to the
    seller; when both the scope and the registration carry a last-4 they must agree (a typo check)."""
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise BadRequestException("Setting the seller of a scope needs a reason (at least 10 characters).")
    if not mappings:
        raise BadRequestException("Supply at least one mapping.")
    if len(mappings) > MAX_BACKFILL:
        raise BadRequestException(f"At most {MAX_BACKFILL} scopes per request.")
    if len({m["scope_id"] for m in mappings}) != len(mappings):
        raise BadRequestException("A scope appears twice in the mapping.")
    plan = []
    for m in mappings:
        scope = get_scope(db, m["scope_id"])
        seller_id, reg_id = m.get("seller_entity_id"), m.get("registration_entity_id")
        if scope.seller_entity_id is not None and seller_id not in (None, scope.seller_entity_id):
            raise BadRequestException(f"Scope {scope.id} already has a seller; it is not changed here.")
        if scope.registration_entity_id is not None and reg_id not in (None, scope.registration_entity_id):
            raise BadRequestException(f"Scope {scope.id} already has a registration; it is not changed here.")
        seller_id = scope.seller_entity_id if scope.seller_entity_id is not None else seller_id
        reg_id = scope.registration_entity_id if scope.registration_entity_id is not None else reg_id
        reg = _check_identity(db, seller_id, reg_id, scope.scenario)
        if reg is not None and reg.registration_number_last4 and scope.registration_ref and                 not scope.registration_ref.endswith(reg.registration_number_last4):
            raise BadRequestException(f"Scope {scope.id}: the registration does not match the scope's masked "
                                      "registration reference.")
        if _duplicate_identity(db, scope.id, seller_id, reg_id, {f: getattr(scope, f) for f in (
                "jurisdiction_code", "scenario", "tax_route", "fx_policy", "payment_model", "document_capability",
                "pack_version")}):
            raise BadRequestException(f"Scope {scope.id}: another scope already exists for this seller and scope.")
        plan.append((scope, seller_id, reg_id))
    if before_change is not None:
        before_change()
    now = _now()
    for scope, seller_id, reg_id in plan:
        before = {"seller": scope.seller_entity_id, "registration": scope.registration_entity_id}
        scope.seller_entity_id, scope.registration_entity_id, scope.updated_at = seller_id, reg_id, now
        _event(db, scope, actor.id, "identity", {"reason": reason, "from": str(before), "to": str(
            {"seller": seller_id, "registration": reg_id})})
    db.commit()
    return [p[0] for p in plan]


def unmatched_scopes_summary(db: Session) -> dict:
    """R3-1: the unmatched list for the platform administrator: scope ids, masked references and what is missing,
    plus counts. No internal seller or registration ids, no tenant data."""
    items = unmatched_scopes(db)
    return {"items": items, "count": len(items),
            "without_seller": sum(1 for i in items if "seller_entity_id" in i["missing"]),
            "without_registration": sum(1 for i in items if "registration_entity_id" in i["missing"])}


def backfill_scope_identity_for_admin(db: Session, actor, mappings: list, reason: str, before_change=None) -> list:
    """R3-1: the platform administrator's backfill. Each mapping names the organization the scope belongs to
    (organization_id, required); the seller and the registration, and any seller/registration the scope already
    carries, must all belong to that organization or nothing is changed (fails closed, no cross-tenant link).
    Everything else (reason, all-or-nothing, never overwrite, typo check, MFA, audit) is backfill_scope_identity."""
    from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity

    if not mappings:
        raise BadRequestException("Supply at least one mapping.")
    for m in mappings:
        org_id = m.get("organization_id")
        if not org_id:
            raise BadRequestException("organization_id is required: say which organization the scope belongs to.")
        scope = get_scope(db, m["scope_id"])
        checks = []
        if m.get("seller_entity_id") is not None:
            checks.append(("seller legal entity", db.get(SellerLegalEntity, m["seller_entity_id"])))
        if m.get("registration_entity_id") is not None:
            checks.append(("tax registration", db.get(EntityTaxRegistration, m["registration_entity_id"])))
        if scope.seller_entity_id is not None:
            checks.append(("scope's seller legal entity", db.get(SellerLegalEntity, scope.seller_entity_id)))
        if scope.registration_entity_id is not None:
            checks.append(("scope's tax registration", db.get(EntityTaxRegistration, scope.registration_entity_id)))
        for label, row in checks:
            if row is None:
                raise BadRequestException(f"The {label} does not exist.")
            if row.organization_id != org_id:
                raise BadRequestException(f"Scope {scope.id}: the {label} does not belong to organization {org_id}; "
                                          "a scope is never linked across organizations.")
    return backfill_scope_identity(db, actor, [{k: v for k, v in m.items() if k != "organization_id"}
                                               for m in mappings], reason, before_change=before_change)


# ── signatories ─────────────────────────────────────────────────────────

def set_signatory_gates(db: Session, actor, user, gates: list) -> list:
    from app.modules.auth.models import PlatformRole

    if not user.has_platform_role(PlatformRole.RELEASE_SIGNATORY):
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
    release_mfa_problem = mfa_off_problem()
    if release_mfa_problem and outcome in (GateResult.PASS, GateResult.NOT_APPLICABLE):
        raise BadRequestException(release_mfa_problem)              # MFA must be back on before a gate is passed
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


# ── grandfathering (R2-2, Q4): a signed, expiring exception ───────────────

MAX_GRANDFATHER_DAYS = 90


def _flag_names(flags) -> list:
    names = []
    for f in flags or []:
        try:
            names.append(CapabilityFlag[str(f).upper()].name)
        except KeyError:
            raise BadRequestException(f"Unknown capability flag {f!r}.")
    if not names:
        raise BadRequestException("Choose at least one capability flag to grandfather.")
    return sorted(set(names))


def _grandfather(db: Session, grandfather_id: int) -> TaxCertificationGrandfather:
    row = db.get(TaxCertificationGrandfather, grandfather_id)
    if row is None:
        raise NotFoundException("Grandfather exception", grandfather_id)
    return row


def request_grandfather(db: Session, actor, scope_id: int, *, flags: list, reason: str, days: int) -> TaxCertificationGrandfather:
    """Open an exception for one scope. It does nothing until BOTH signatures are in."""
    scope = get_scope(db, scope_id)
    if scope.seller_entity_id is None:
        raise BadRequestException("This scope has no seller entity key, so no request can match it; register the "
                                  "scope with a seller entity first.")
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise BadRequestException("A grandfather exception needs a reason (at least 10 characters).")
    if not 1 <= int(days) <= MAX_GRANDFATHER_DAYS:
        raise BadRequestException(f"A grandfather exception lasts 1 to {MAX_GRANDFATHER_DAYS} days.")
    now = _now()
    row = TaxCertificationGrandfather(scope_id=scope.id, flags=_flag_names(flags), reason=reason,
                                      expires_at=now + timedelta(days=int(days)), created_by=actor.id, created_at=now)
    db.add(row)
    db.flush()
    _event(db, scope, actor.id, "grandfather", {"action": "requested", "flag": ",".join(row.flags), "reason": reason,
                                                "to": row.expires_at.isoformat()})
    db.commit()
    return row


def sign_grandfather(db: Session, actor, grandfather_id: int, role: str, before_change=None) -> TaxCertificationGrandfather:
    """role = "publisher" (a tax publisher) or "signatory" (a release signatory holding G8). The two must be
    different people. A renewal is a new exception and needs both signatures again."""
    from app.modules.auth.models import PlatformRole
    from app.modules.tax.certification_resolver import grandfather_status

    row = _grandfather(db, grandfather_id)
    scope = get_scope(db, row.scope_id)
    status = grandfather_status(row)
    if status in ("REVOKED", "EXPIRED"):
        raise BadRequestException(f"This exception is {status}; request a new one.")
    if role == "publisher":
        if not actor.has_platform_role(PlatformRole.TAX_PUBLISHER):
            raise ForbiddenException("The first signature is the tax publisher's (Tax Lead).")
        if row.publisher_signed_by is not None:
            raise BadRequestException("The tax publisher has already signed this exception.")
        if row.signatory_signed_by == actor.id:
            raise ForbiddenException("The two signatures must be from different people.")
    elif role == "signatory":
        if not actor.has_platform_role(PlatformRole.RELEASE_SIGNATORY) or "G8" not in assigned_gates(db, actor.id):
            raise ForbiddenException("The second signature is a release signatory holding G8 (CTO + Release Manager).")
        if row.signatory_signed_by is not None:
            raise BadRequestException("The release signatory has already signed this exception.")
        if row.publisher_signed_by == actor.id:
            raise ForbiddenException("The two signatures must be from different people.")
    else:
        raise BadRequestException("Unknown signature role.")
    if before_change is not None:
        before_change()
    now = _now()
    if role == "publisher":
        row.publisher_signed_by, row.publisher_signed_at = actor.id, now
    else:
        row.signatory_signed_by, row.signatory_signed_at = actor.id, now
    _event(db, scope, actor.id, "grandfather", {"action": f"signed_{role}", "flag": ",".join(row.flags),
                                                "to": row.expires_at.isoformat()})
    db.commit()
    return row


def revoke_grandfather(db: Session, actor, grandfather_id: int, reason: str) -> TaxCertificationGrandfather:
    row = _grandfather(db, grandfather_id)
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Revoking an exception needs a reason.")
    if row.revoked_at is not None:
        raise BadRequestException("This exception is already revoked.")
    row.revoked_at, row.revoked_by, row.revoke_reason = _now(), actor.id, reason
    _event(db, get_scope(db, row.scope_id), actor.id, "grandfather", {"action": "revoked", "flag": ",".join(row.flags),
                                                                      "reason": reason})
    db.commit()
    return row


def grandfather_view(row: TaxCertificationGrandfather, scope: Optional[TaxCertificationScope] = None,
                     now: Optional[datetime] = None) -> dict:
    from app.modules.tax.certification_resolver import grandfather_status

    now = now or _now()
    scope = scope or row.scope
    expires = _aware(row.expires_at)
    return {"id": row.id, "scope_id": row.scope_id, "scope_title": scope.title, "seller_ref": scope.seller_ref,
            "jurisdiction_code": scope.jurisdiction_code, "flags": list(row.flags or []), "reason": row.reason,
            "status": grandfather_status(row, now), "expires_at": expires.isoformat(),
            "days_left": max(0, (expires - now).days) if expires > now else 0,
            "publisher_signed": row.publisher_signed_by is not None,
            "publisher_signed_by": row.publisher_signed_by, "signatory_signed": row.signatory_signed_by is not None,
            "signatory_signed_by": row.signatory_signed_by, "created_at": _aware(row.created_at).isoformat()}


def list_grandfathers(db: Session, include_closed: bool = False) -> list:
    from app.modules.tax.certification_resolver import grandfather_status

    now = _now()
    out = []
    for row in db.query(TaxCertificationGrandfather).order_by(TaxCertificationGrandfather.id.desc()).all():
        if grandfather_status(row, now) in ("ACTIVE", "AWAITING_SIGNATURE") or include_closed:
            out.append(grandfather_view(row, now=now))
    return out


def grandfather_counts(db: Session) -> dict:
    """Counts only, for the Compliance Dashboard."""
    from app.modules.tax.certification_resolver import grandfather_status

    now = _now()
    counts = {"active": 0, "expiring_30_days": 0, "awaiting_signature": 0, "expired": 0}
    for row in db.query(TaxCertificationGrandfather).filter(TaxCertificationGrandfather.revoked_at.is_(None)):
        status = grandfather_status(row, now)
        if status == "ACTIVE":
            counts["active"] += 1
            if _aware(row.expires_at) <= now + timedelta(days=30):
                counts["expiring_30_days"] += 1
        elif status == "AWAITING_SIGNATURE":
            counts["awaiting_signature"] += 1
        elif status == "EXPIRED":
            counts["expired"] += 1
    return counts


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
    exceptions = [grandfather_view(g, scope, now) for g in db.query(TaxCertificationGrandfather).filter(
        TaxCertificationGrandfather.scope_id == scope.id).order_by(TaxCertificationGrandfather.id.desc()).all()]
    grandfathered = any(e["status"] == "ACTIVE" for e in exceptions) and not (
        verdict["decision"] == "GO" and scope.state in LIVE_STATES)
    view = {
        "id": scope.id, "title": scope.title, "state": scope.state.name,
        # GRANDFATHERED is its own status: never shown as CERTIFIED (R2-2, Q4). The seller entity key stays internal.
        "display_status": "GRANDFATHERED" if grandfathered else scope.state.name,
        "grandfathered": grandfathered, "grandfathers": exceptions,
        "enforceable": scope.seller_entity_id is not None,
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
