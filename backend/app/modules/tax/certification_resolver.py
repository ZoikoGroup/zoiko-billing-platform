"""
app/modules/tax/certification_resolver.py
-----------------------------------------
From a request to a certification scope (R2-2, Doc 03 ZB-TAX-CERT-003).

resolve_scope() answers one question: is this capability certified (or validly grandfathered) for exactly this
scope? Exact match only: never a guess, never a wildcard. A part that cannot be derived is NOT_DETERMINED
(CERT_INPUT_MISSING), not "allowed". Scopes are matched on the INTERNAL seller_entity_id column, never on the
masked seller_ref shown on the screen. A new pack version is a new scope (each publish needs its own GO).

Scope vocabulary (closed lists, taken from what the code already has; see "Scope vocabulary" in
docs/tax-implementation/CERT_FLAG_ENFORCEMENT_PLAN.md for Tax Lead review):
  scenario            TransactionClass values, plus the operational "payment_collection" / "accounting_export"
  tax_route           EngineKind values, or "none"
  fx_policy           "none" or "policy:<id>" (the statutory FX policy id)
  payment_model       "stripe_direct_charge" (Stripe Connect direct charge) or "none"
  document_capability "standard_invoice", "e_invoice" or "none"

Registration (R2-16): the request carries the INTERNAL id of the EntityTaxRegistration it relies on
(registration_entity_id; None when it relies on a legal basis or the scenario has no registration at all, which
is always the case for payment_collection and accounting_export). The match is exact equality with the scope's
registration_entity_id: a scope bound to a registration matches only requests using that registration; a scope
with none matches only requests that carry none. Never a wildcard, never the masked registration_ref. Anything
else is CERT_NO_SCOPE (blocked in enforce mode, logged in audit mode).
"""
import enum
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.certification_models import (
    FLAG_COLUMNS,
    CapabilityFlag,
    ReleaseGate,
    ScopeState,
    TaxCertificationGrandfather,
    TaxCertificationScope,
)
from app.modules.tax.enums import EngineKind, TransactionClass

# ── closed vocabulary ────────────────────────────────────────────────────
SCENARIO_PAYMENT_COLLECTION = "payment_collection"
SCENARIO_ACCOUNTING_EXPORT = "accounting_export"
SCENARIOS = frozenset({c.value for c in TransactionClass} | {SCENARIO_PAYMENT_COLLECTION, SCENARIO_ACCOUNTING_EXPORT})
TAX_ROUTE_NONE = "none"
TAX_ROUTES = frozenset({k.value for k in EngineKind} | {TAX_ROUTE_NONE})
FX_NONE = "none"
FX_POLICY_RE = re.compile(r"^policy:\d+$")
PAYMENT_STRIPE_DIRECT = "stripe_direct_charge"
PAYMENT_NONE = "none"
PAYMENT_MODELS = frozenset({PAYMENT_STRIPE_DIRECT, PAYMENT_NONE})
DOC_STANDARD = "standard_invoice"
DOC_E_INVOICE = "e_invoice"
DOC_NONE = "none"
DOCUMENT_CAPABILITIES = frozenset({DOC_STANDARD, DOC_E_INVOICE, DOC_NONE})
PACK_NONE = "none"

VOCABULARY = {
    "scenario": sorted(SCENARIOS),
    "tax_route": sorted(TAX_ROUTES),
    "fx_policy": ["none", "policy:<id>"],
    "payment_model": sorted(PAYMENT_MODELS),
    "document_capability": sorted(DOCUMENT_CAPABILITIES),
}

# ── reason codes ─────────────────────────────────────────────────────────
CERT_NO_SCOPE = "CERT_NO_SCOPE"
CERT_FLAG_OFF = "CERT_FLAG_OFF"
CERT_NO_GO = "CERT_NO_GO"
CERT_HELD = "CERT_HELD"
CERT_EXPIRED_APPROVAL = "CERT_EXPIRED_APPROVAL"
CERT_INPUT_MISSING = "CERT_INPUT_MISSING"
CERT_GRANDFATHERED = "CERT_GRANDFATHERED"
CERT_GRANDFATHER_EXPIRED = "CERT_GRANDFATHER_EXPIRED"
CERT_NOT_PILOT_TENANT = "CERT_NOT_PILOT_TENANT"
CERT_CODES = (CERT_NO_SCOPE, CERT_FLAG_OFF, CERT_NO_GO, CERT_HELD, CERT_EXPIRED_APPROVAL, CERT_INPUT_MISSING,
              CERT_GRANDFATHERED, CERT_GRANDFATHER_EXPIRED, CERT_NOT_PILOT_TENANT)


class Verdict(str, enum.Enum):
    ALLOWED = "ALLOWED"
    BLOCKED = "BLOCKED"
    NOT_DETERMINED = "NOT_DETERMINED"


@dataclass
class ScopeDecision:
    verdict: Verdict
    reason_code: Optional[str] = None
    scope_id: Optional[int] = None
    grandfathered: bool = False
    detail: dict = field(default_factory=dict)

    @property
    def allowed(self) -> bool:
        return self.verdict == Verdict.ALLOWED

    def as_dict(self) -> dict:
        return {"verdict": self.verdict.value, "reason_code": self.reason_code, "scope_id": self.scope_id,
                "grandfathered": self.grandfathered, "detail": self.detail}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def normalize_part(value) -> str:
    return str(value or "").strip().lower()


def validate_vocabulary(*, scenario, tax_route, fx_policy, payment_model, document_capability) -> list:
    """Problems with values outside the closed lists (empty list = valid)."""
    problems = []
    if normalize_part(scenario) not in SCENARIOS:
        problems.append(f"scenario {scenario!r}")
    if normalize_part(tax_route) not in TAX_ROUTES:
        problems.append(f"tax_route {tax_route!r}")
    fx = normalize_part(fx_policy)
    if fx != FX_NONE and not FX_POLICY_RE.match(fx):
        problems.append(f"fx_policy {fx_policy!r}")
    if normalize_part(payment_model) not in PAYMENT_MODELS:
        problems.append(f"payment_model {payment_model!r}")
    if normalize_part(document_capability) not in DOCUMENT_CAPABILITIES:
        problems.append(f"document_capability {document_capability!r}")
    return problems


def active_grandfather(db: Session, scope_id: int, flag: CapabilityFlag,
                       now: Optional[datetime] = None) -> Optional[TaxCertificationGrandfather]:
    """The signed, unexpired, unrevoked exception covering this flag on this scope, or None."""
    now = now or _now()
    rows = db.query(TaxCertificationGrandfather).filter(TaxCertificationGrandfather.scope_id == scope_id,
                                                        TaxCertificationGrandfather.revoked_at.is_(None)).all()
    for g in rows:
        if grandfather_status(g, now) == "ACTIVE" and flag.name in (g.flags or []):
            return g
    return None


def grandfather_status(g: TaxCertificationGrandfather, now: Optional[datetime] = None) -> str:
    now = now or _now()
    if g.revoked_at is not None:
        return "REVOKED"
    if g.publisher_signed_by is None or g.signatory_signed_by is None:
        return "AWAITING_SIGNATURE"
    if _aware(g.expires_at) <= now:
        return "EXPIRED"
    return "ACTIVE"


def _normal_verdict(scope: TaxCertificationScope, flag: CapabilityFlag, now: datetime) -> ScopeDecision:
    """The ordinary gate result for one scope (no exception considered)."""
    from app.modules.tax.certification_service import LIVE_STATES, effective_flags, gate_problem

    if scope.state in (ScopeState.BLOCKED, ScopeState.SUSPENDED):
        return ScopeDecision(Verdict.BLOCKED, CERT_HELD, scope.id, detail={"state": scope.state.name})
    by_gate = {g.gate.name: g for g in scope.gates}
    problems = {}
    for gate in ReleaseGate:
        problem = gate_problem(by_gate.get(gate.name), now)
        if problem:
            problems[gate.name] = problem
    if problems:
        code = CERT_EXPIRED_APPROVAL if all(p == "EXPIRED APPROVAL" for p in problems.values()) else CERT_NO_GO
        return ScopeDecision(Verdict.BLOCKED, code, scope.id, detail={"blocking": problems})
    if scope.state not in LIVE_STATES:
        return ScopeDecision(Verdict.BLOCKED, CERT_NO_GO, scope.id, detail={"state": scope.state.name})
    if not effective_flags(scope, now)[flag.name]:
        return ScopeDecision(Verdict.BLOCKED, CERT_FLAG_OFF, scope.id, detail={"flag": flag.name})
    return ScopeDecision(Verdict.ALLOWED, None, scope.id)


def _evaluate(db: Session, scope: TaxCertificationScope, flag: CapabilityFlag, now: datetime) -> ScopeDecision:
    normal = _normal_verdict(scope, flag, now)
    if normal.allowed:
        return normal
    if normal.reason_code != CERT_HELD:                # a blocked or suspended scope is never grandfathered
        g = active_grandfather(db, scope.id, flag, now)
        if g is not None:
            return ScopeDecision(Verdict.ALLOWED, CERT_GRANDFATHERED, scope.id, True,
                                 {"grandfather_id": g.id, "expires_at": _aware(g.expires_at).isoformat(),
                                  "normal_result": normal.reason_code})
        expired = db.query(TaxCertificationGrandfather).filter(
            TaxCertificationGrandfather.scope_id == scope.id, TaxCertificationGrandfather.revoked_at.is_(None),
            TaxCertificationGrandfather.publisher_signed_by.isnot(None),
            TaxCertificationGrandfather.signatory_signed_by.isnot(None)).all()
        expired = [g for g in expired if flag.name in (g.flags or []) and grandfather_status(g, now) == "EXPIRED"]
        if expired:
            normal.detail["grandfather"] = CERT_GRANDFATHER_EXPIRED
            normal.detail["grandfather_expired_at"] = max(_aware(g.expires_at) for g in expired).isoformat()
    return normal




def _pilot_filter(db: Session, scope: TaxCertificationScope, decision: ScopeDecision,
                  organization_id: Optional[int]) -> ScopeDecision:
    """Part C: a PILOT_LIVE scope with an allow-list is active only for tenants on it (two signatures). A scope with
    no allow-list rows, or any other state, is unchanged. Fail closed: a request without a tenant is refused."""
    if not decision.allowed or scope.state != ScopeState.PILOT_LIVE:
        return decision
    from app.modules.tax import pilot_service

    if not pilot_service.scope_has_allow_list(db, scope.id):
        return decision
    if pilot_service.is_active_pilot_tenant(db, scope.id, organization_id):
        return decision
    return ScopeDecision(Verdict.BLOCKED, CERT_NOT_PILOT_TENANT, scope.id, detail={"pilot": "tenant not on the allow-list"})


_RANK = {CERT_FLAG_OFF: 1, CERT_EXPIRED_APPROVAL: 2, CERT_NO_GO: 3, CERT_NOT_PILOT_TENANT: 3, CERT_HELD: 4}


def resolve_scope(db: Session, *, capability: CapabilityFlag, seller_entity_id: Optional[int],
                  jurisdiction_code: Optional[str], scenario: Optional[str], tax_route: Optional[str],
                  fx_policy: Optional[str] = FX_NONE, payment_model: Optional[str] = PAYMENT_NONE,
                  document_capability: Optional[str] = DOC_NONE, pack_version: Optional[str] = None,
                  registration_entity_id: Optional[int] = None, now: Optional[datetime] = None,
                  organization_id: Optional[int] = None) -> ScopeDecision:
    now = now or _now()
    missing = [name for name, value in (("seller_entity_id", seller_entity_id), ("jurisdiction_code", jurisdiction_code),
                                        ("scenario", scenario), ("tax_route", tax_route),
                                        ("pack_version", pack_version)) if value in (None, "")]
    if missing:
        return ScopeDecision(Verdict.NOT_DETERMINED, CERT_INPUT_MISSING, detail={"missing": missing})
    bad = validate_vocabulary(scenario=scenario, tax_route=tax_route, fx_policy=fx_policy,
                              payment_model=payment_model, document_capability=document_capability)
    if bad:
        return ScopeDecision(Verdict.NOT_DETERMINED, CERT_INPUT_MISSING, detail={"unknown_values": bad})
    q = db.query(TaxCertificationScope).filter(
        TaxCertificationScope.seller_entity_id == seller_entity_id)
    candidates = [s for s in q.all()
                  if s.registration_entity_id == registration_entity_id
                  and normalize_part(s.jurisdiction_code) == normalize_part(jurisdiction_code)
                  and normalize_part(s.scenario) == normalize_part(scenario)
                  and normalize_part(s.tax_route) == normalize_part(tax_route)
                  and normalize_part(s.fx_policy) == normalize_part(fx_policy)
                  and normalize_part(s.payment_model) == normalize_part(payment_model)
                  and normalize_part(s.document_capability) == normalize_part(document_capability)
                  and normalize_part(s.pack_version) == normalize_part(pack_version)]
    if not candidates:
        return ScopeDecision(Verdict.BLOCKED, CERT_NO_SCOPE, detail={
            "capability": capability.name, "jurisdiction_code": jurisdiction_code, "scenario": scenario,
            "registration_entity_id": registration_entity_id,
            "tax_route": tax_route, "fx_policy": fx_policy, "payment_model": payment_model,
            "document_capability": document_capability, "pack_version": pack_version})
    results = [_pilot_filter(db, s, _evaluate(db, s, capability, now), organization_id) for s in candidates]
    allowed = [r for r in results if r.allowed]
    if allowed:
        return sorted(allowed, key=lambda r: r.grandfathered)[0]        # a certified scope beats a grandfathered one
    return sorted(results, key=lambda r: _RANK.get(r.reason_code, 0))[0]


__all__ = ["CapabilityFlag", "FLAG_COLUMNS", "ScopeDecision", "Verdict", "resolve_scope", "VOCABULARY"]
