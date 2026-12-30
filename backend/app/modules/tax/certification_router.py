"""
Certification & Release (P0-10, decision D6), Super Admin.

/api/v1/super-admin/tax-certification
    GET  /scopes, /scopes/{id}            tax_certification.read (release_signatory, tax_publisher, auditor)
    POST /scopes                          tax_certification.manage (release_signatory)
    POST /scopes/{id}/gates/{gate}/sign   tax_certification.sign + that gate assigned to the caller, MFA step-up
    POST /scopes/{id}/transition|reopen   tax_certification.manage
    POST /scopes/{id}/flags/{flag}        tax_certification.manage + G8 assigned, MFA step-up to turn ON
    GET  /unmatched-scopes                tax_certification.read: scopes with no seller/registration key yet
    POST /unmatched-scopes/identity       tax_certification.manage (release_signatory), explicit mapping, reason, MFA
    GET  /signatories                     tax_certification.read
    PUT  /signatories/{user_id}/gates     tax_certification.assign (platform administrator)
    GET  /modes                           tax_certification.read or .mode: per-flag enforcement mode
    PUT  /modes/{flag}                    tax_certification.mode (platform administrator), reason + MFA step-up
    GET  /vocabulary                      the closed scope vocabulary
    GET  /grandfathers                    exceptions with days left
    POST /scopes/{id}/grandfathers        tax_certification.manage: request an exception (<= 90 days)
    POST /grandfathers/{id}/sign-publisher|sign-signatory|revoke   two different people, MFA step-up
    GET  /gate-evidence, /scopes/{id}/release-evidence[/summary]   tax_certification.evidence (release_signatory, auditor)
The tax publisher and auditor never write here.
"""
from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.capabilities import require_any_capability, require_capability
from app.core.exceptions import BadRequestException, NotFoundException
from app.database import get_db
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.tax import certification_service as svc
from app.modules.tax.certification_models import FLAG_COLUMNS

router = APIRouter(prefix="/api/v1/super-admin/tax-certification", tags=["Tax Certification & Release"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScopeCreate(_Strict):
    title: str = Field(..., min_length=3, max_length=200)
    seller_ref: str = Field(..., min_length=1, max_length=120, description="Masked or opaque seller reference")
    registration_ref: Optional[str] = Field(None, max_length=60)
    jurisdiction_code: str = Field(..., min_length=2, max_length=20)
    scenario: str = Field(..., min_length=2, max_length=120)
    tax_route: str = Field(..., min_length=2, max_length=60)
    fx_policy: str = Field("none", max_length=60)
    payment_model: str = Field(..., min_length=2, max_length=60)
    document_capability: str = Field("none", max_length=60)
    pack_version: str = Field(..., min_length=1, max_length=100)
    rollback_owner: Optional[str] = Field(None, max_length=120)
    release_id: Optional[str] = Field(None, max_length=100)
    build_sha: Optional[str] = Field(None, max_length=64)
    config_hash: Optional[str] = Field(None, max_length=64)
    seller_entity_id: int = Field(..., ge=1, description="REQUIRED. Internal id of the seller legal entity "
                                  "enforcement matches on; never shown")
    registration_entity_id: Optional[int] = Field(None, ge=1, description="Internal id of the tax registration this "
                                                  "scope is certified for; empty for payment/export scopes")


class GateSign(_Strict):
    result: str
    evidence_ref: Optional[str] = Field(None, max_length=500)
    na_rationale: Optional[str] = Field(None, max_length=2000)
    notes: Optional[str] = Field(None, max_length=2000)
    expires_at: Optional[datetime] = None
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class Transition(_Strict):
    to_state: str
    reason: Optional[str] = Field(None, max_length=2000)


class FlagSet(_Strict):
    enabled: bool
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class Reopen(_Strict):
    reason: str = Field(..., min_length=3, max_length=2000)


class GateAssignment(_Strict):
    gates: list[str] = Field(default_factory=list, max_length=8)


def _step_up(db, user, data):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return lambda: require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))


class IdentityMapping(_Strict):
    scope_id: int = Field(..., ge=1)
    seller_entity_id: Optional[int] = Field(None, ge=1)
    registration_entity_id: Optional[int] = Field(None, ge=1)


class IdentityBackfill(_Strict):
    mappings: list[IdentityMapping] = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=10, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.get("/unmatched-scopes", summary="Scopes that cannot match a request yet (no seller or registration key)")
def unmatched_scopes(db: Session = Depends(get_db), _user=Depends(require_capability("tax_certification.read"))):
    items = svc.unmatched_scopes(db)
    return {"items": items, "count": len(items)}


@router.post("/unmatched-scopes/identity", summary="Set the seller (and registration) of old scopes from an explicit "
                                                    "mapping (MFA, reason, audited)")
def backfill_identity(data: IdentityBackfill, db: Session = Depends(get_db),
                      user=Depends(require_capability("tax_certification.manage"))):
    done = svc.backfill_scope_identity(db, user, [m.model_dump() for m in data.mappings], data.reason,
                                       before_change=_step_up(db, user, data))
    return {"updated": [s.id for s in done], "remaining_unmatched": len(svc.unmatched_scopes(db))}


class AdminIdentityMapping(IdentityMapping):
    organization_id: int = Field(..., ge=1)


class AdminIdentityBackfill(_Strict):
    mappings: list[AdminIdentityMapping] = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=10, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.get("/backfill/unmatched", summary="Platform administrator: scopes still lacking a seller or registration key")
def admin_unmatched_scopes(db: Session = Depends(get_db), _user=Depends(require_capability("tax_certification.backfill"))):
    return svc.unmatched_scopes_summary(db)


@router.post("/backfill/identity", summary="Platform administrator: set the seller / registration of old scopes "
                                           "(organization named, MFA, reason, audited)")
def admin_backfill_identity(data: AdminIdentityBackfill, db: Session = Depends(get_db),
                            user=Depends(require_capability("tax_certification.backfill"))):
    done = svc.backfill_scope_identity_for_admin(db, user, [m.model_dump() for m in data.mappings], data.reason,
                                                 before_change=_step_up(db, user, data))
    return {"updated": [s.id for s in done], "remaining_unmatched": len(svc.unmatched_scopes(db))}


@router.get("/scopes", summary="Certification register: every scope with its gates, decision and flags")
def list_scopes(db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.read"))):
    scopes = svc.list_scopes(db)
    return {"items": [svc.scope_view(db, s, user) for s in scopes], "my_gates": svc.assigned_gates(db, user.id)}


@router.get("/market-capabilities", summary="Market capability registry: every country x capability, catalogued unless the register says otherwise")
def market_capabilities(country: Optional[str] = None, db: Session = Depends(get_db),
                        _u=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import market_capabilities as mc

    rows = mc.build(db, country)
    return {"states": list(mc.STATES), "capabilities": list(mc.CAPABILITIES), "items": rows}


@router.get("/gate-evidence", summary="Per scope: which of G1-G8 have evidence attached and which are missing")
def gate_evidence(db: Session = Depends(get_db), _u=Depends(require_capability("tax_certification.evidence"))):
    from app.modules.tax import release_evidence_bundle as reb

    return {"items": reb.gate_view_all(db)}


@router.get("/scopes/{scope_id}/release-evidence", summary="Read-only sealed release evidence bundle for one scope "
            "(audited; people-only fields stay REQUIRED)")
def release_evidence(scope_id: int, db: Session = Depends(get_db),
                     user=Depends(require_capability("tax_certification.evidence"))):
    from app.modules.tax import release_evidence_bundle as reb

    return reb.build_bundle(db, scope_id, user)


@router.get("/scopes/{scope_id}/release-evidence/summary", summary="Printable HTML summary of the bundle (print to PDF)")
def release_evidence_summary(scope_id: int, db: Session = Depends(get_db),
                             user=Depends(require_capability("tax_certification.evidence"))):
    from fastapi.responses import HTMLResponse
    from app.modules.tax import release_evidence_bundle as reb

    return HTMLResponse(reb.render_summary_html(reb.build_bundle(db, scope_id, user)))


@router.get("/scopes/{scope_id}", summary="One scope with its history")
def get_scope(scope_id: int, db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.read"))):
    return svc.scope_view(db, svc.get_scope(db, scope_id), user, detail=True)


@router.post("/scopes", status_code=status.HTTP_201_CREATED, summary="Register a release scope (all flags OFF)")
def create_scope(data: ScopeCreate, db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.manage"))):
    scope = svc.create_scope(db, user, **data.model_dump())
    return svc.scope_view(db, scope, user, detail=True)


@router.post("/scopes/{scope_id}/gates/{gate}/sign", summary="Record a gate decision (only your assigned gates)")
def sign_gate(scope_id: int, gate: str, data: GateSign, db: Session = Depends(get_db),
              user=Depends(require_capability("tax_certification.sign"))):
    scope = svc.sign_gate(db, user, scope_id, gate, result=data.result, evidence_ref=data.evidence_ref,
                          na_rationale=data.na_rationale, notes=data.notes, expires_at=data.expires_at,
                          before_change=_step_up(db, user, data))
    return svc.scope_view(db, scope, user, detail=True)


@router.post("/scopes/{scope_id}/transition", summary="Move a scope along the register states")
def transition(scope_id: int, data: Transition, db: Session = Depends(get_db),
               user=Depends(require_capability("tax_certification.manage"))):
    return svc.scope_view(db, svc.transition(db, user, scope_id, data.to_state, data.reason), user, detail=True)


@router.post("/scopes/{scope_id}/flags/{flag}", summary="Turn a capability flag on or off for one scope")
def set_flag(scope_id: int, flag: str, data: FlagSet, db: Session = Depends(get_db),
             user=Depends(require_capability("tax_certification.manage"))):
    scope = svc.set_flag(db, user, scope_id, flag, data.enabled, before_change=_step_up(db, user, data))
    return svc.scope_view(db, scope, user, detail=True)


@router.post("/scopes/{scope_id}/reopen", summary="Material change: reset every approval and turn all flags off")
def reopen(scope_id: int, data: Reopen, db: Session = Depends(get_db),
           user=Depends(require_capability("tax_certification.manage"))):
    return svc.scope_view(db, svc.reopen(db, user, scope_id, data.reason), user, detail=True)


@router.get("/signatories", summary="Release signatories and the gates assigned to each")
def signatories(db: Session = Depends(get_db), _user=Depends(require_capability("tax_certification.read"))):
    users = db.query(User).filter(User.role == UserRole.SUPER_ADMIN,
                                  User.holds_platform_role(PlatformRole.RELEASE_SIGNATORY)).order_by(User.id).all()
    return {"items": [{"user_id": u.id, "name": f"{u.first_name} {u.last_name}".strip(),
                       "gates": svc.assigned_gates(db, u.id)} for u in users]}


@router.put("/signatories/{user_id}/gates", summary="Set which gates a release signatory may sign")
def assign_gates(user_id: int, data: GateAssignment, db: Session = Depends(get_db),
                 admin=Depends(require_capability("tax_certification.assign"))):
    user = db.get(User, user_id)
    if user is None or user.role != UserRole.SUPER_ADMIN:
        raise NotFoundException("Release signatory", user_id)
    return {"user_id": user.id, "gates": svc.set_signatory_gates(db, admin, user, data.gates)}


# ── R2-2: enforcement modes, vocabulary, grandfathering ──────────────────

class ModeSet(_Strict):
    mode: str = Field(..., min_length=3, max_length=10)
    reason: str = Field(..., min_length=5, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class GrandfatherRequest(_Strict):
    flags: list[str] = Field(..., min_length=1, max_length=6)
    reason: str = Field(..., min_length=10, max_length=2000)
    days: int = Field(..., ge=1, le=90)


class GrandfatherSign(_Strict):
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class GrandfatherRevoke(_Strict):
    reason: str = Field(..., min_length=5, max_length=2000)


@router.get("/modes", summary="Enforcement mode of every capability flag (off | audit | enforce)")
def get_modes(db: Session = Depends(get_db),
              _user=Depends(require_any_capability("tax_certification.read", "tax_certification.mode"))):
    from app.modules.tax import certification_enforcement as cert

    from app.modules.tax.certification_service import count_scopes_without_seller

    # R2-14: modes plus one platform-level count (no tenant data) so the administrator's panel can explain a 409.
    return {"items": cert.all_modes(db), "modes": list(cert.MODES),
            "scopes_without_seller": count_scopes_without_seller(db)}


@router.put("/modes/{flag}", summary="Change a flag's enforcement mode (platform administrator, MFA, reason)")
def set_mode(flag: str, data: ModeSet, db: Session = Depends(get_db),
             user=Depends(require_capability("tax_certification.mode"))):
    from app.modules.tax import certification_enforcement as cert

    return cert.set_mode(db, user, flag, data.mode, data.reason, before_change=_step_up(db, user, data))


@router.get("/vocabulary", summary="The closed scope vocabulary (for Tax Lead review)")
def vocabulary(_user=Depends(require_any_capability("tax_certification.read", "tax_certification.mode"))):
    from app.modules.tax.certification_resolver import VOCABULARY

    return VOCABULARY


@router.get("/grandfathers", summary="Grandfather exceptions: active and awaiting signature, with days left")
def grandfathers(include_closed: bool = False, db: Session = Depends(get_db),
                 _user=Depends(require_capability("tax_certification.read"))):
    return {"items": svc.list_grandfathers(db, include_closed)}


@router.post("/scopes/{scope_id}/grandfathers", status_code=status.HTTP_201_CREATED,
             summary="Request a grandfather exception for one scope (needs two signatures to take effect)")
def request_grandfather(scope_id: int, data: GrandfatherRequest, db: Session = Depends(get_db),
                        user=Depends(require_capability("tax_certification.manage"))):
    return svc.grandfather_view(svc.request_grandfather(db, user, scope_id, flags=data.flags, reason=data.reason,
                                                        days=data.days))


@router.post("/grandfathers/{grandfather_id}/sign-publisher", summary="The tax publisher's (Tax Lead) signature")
def sign_publisher(grandfather_id: int, data: GrandfatherSign, db: Session = Depends(get_db),
                   user=Depends(require_capability("tax_certification.grandfather_publish"))):
    return svc.grandfather_view(svc.sign_grandfather(db, user, grandfather_id, "publisher",
                                                     before_change=_step_up(db, user, data)))


@router.post("/grandfathers/{grandfather_id}/sign-signatory", summary="The release signatory's (G8) signature")
def sign_signatory(grandfather_id: int, data: GrandfatherSign, db: Session = Depends(get_db),
                   user=Depends(require_capability("tax_certification.sign"))):
    return svc.grandfather_view(svc.sign_grandfather(db, user, grandfather_id, "signatory",
                                                     before_change=_step_up(db, user, data)))


@router.post("/grandfathers/{grandfather_id}/revoke", summary="Revoke a grandfather exception")
def revoke_grandfather(grandfather_id: int, data: GrandfatherRevoke, db: Session = Depends(get_db),
                       user=Depends(require_capability("tax_certification.manage"))):
    return svc.grandfather_view(svc.revoke_grandfather(db, user, grandfather_id, data.reason))


# ── Task 3: would-have-blocked report, grandfathering dry-run ────────────


@router.get("/would-have-blocked", summary="Read-only: requests an enforce mode would have refused, per flag per day "
                                           "(release signatory, tax publisher, auditor)")
def would_have_blocked_report(date_from: date, date_to: date, flag: Optional[str] = None, db: Session = Depends(get_db),
                              _user=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import would_have_blocked as whb

    if flag is not None and flag.upper() not in FLAG_COLUMNS:
        raise BadRequestException(f"Unknown flag. Choose one of: {', '.join(sorted(FLAG_COLUMNS))}.")
    return whb.would_have_blocked(db, date_from, date_to, flag)


class GrandfatherBaseline(_Strict):
    dry_run: bool = True
    reason: str = Field(..., min_length=10, max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.post("/grandfather-baseline", summary="Platform administrator: dry-run of the grandfathered scopes a baseline "
                                              "would cover. Creates nothing; MFA and audited.")
def grandfather_baseline(data: GrandfatherBaseline, db: Session = Depends(get_db),
                         user=Depends(require_capability("tax_certification.backfill"))):
    from app.modules.tax import would_have_blocked as whb

    return whb.grandfather_baseline(db, user, dry_run=data.dry_run, reason=data.reason,
                                    before_change=_step_up(db, user, data))


# ── Part C: pilot readiness (UK, AU), pilot tenants, daily reconciliation, filing preview ──────────────────

class PilotTenantRequest(_Strict):
    organization_id: int = Field(..., ge=1)
    reason: str = Field(..., min_length=10, max_length=2000)


@router.get("/pilot/{country}/readiness", summary="Pilot readiness for UK or AU: every precondition, status and owner "
            "(read-only; approves nothing)")
def pilot_readiness(country: str, db: Session = Depends(get_db), _u=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import pilot_service

    return pilot_service.readiness(db, country)


class TenantTestTick(_Strict):
    done: bool
    note: Optional[str] = Field(None, max_length=500)


@router.post("/pilot/{country}/tenant-test/{step}", summary="Tick or untick one step of the tenant test (item 192). Information "
             "only: an audit entry with the person and the time; it changes nothing that is required")
def tick_tenant_test(country: str, step: str, data: TenantTestTick, db: Session = Depends(get_db),
                     user=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import readiness_view

    return readiness_view.tick_tenant_test(db, user, country, step, data.done, data.note)


class GoNoGoSign(_Strict):
    decision: Literal["GO", "NO-GO"]
    reason: str = Field(..., min_length=10, max_length=2000)
    evidence_link: Optional[str] = Field(None, max_length=500)
    fingerprint: str = Field(..., min_length=64, max_length=64)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.get("/pilot/{country}/go-no-go", summary="Every go/no-go gate, its evidence and sign-off, and the decision they allow (item 243)")
def go_no_go(country: str, db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import go_no_go as record

    return record.build(db, country, user)


@router.post("/pilot/{country}/go-no-go/{gate}/sign", summary="Sign one gate GO or NO-GO (item 244): never the person whose work is its evidence (MFA)")
def sign_go_no_go(country: str, gate: str, data: GoNoGoSign, db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import go_no_go as record

    return record.sign(db, user, country, gate, decision=data.decision, reason=data.reason, evidence_link=data.evidence_link,
                       fingerprint=data.fingerprint, before_change=_step_up(db, user, data))


@router.get("/pilot/{country}/go-no-go/export", summary="The go/no-go record as PDF or Word, from recorded facts only (item 243)")
def export_go_no_go(country: str, format: Literal["pdf", "docx"] = "pdf", db: Session = Depends(get_db),
                    user=Depends(require_capability("tax_certification.read"))):
    from fastapi.responses import Response

    from app.modules.tax import go_no_go as record

    data, media, name = record.export(db, user, country, format)
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
                                                              "Access-Control-Expose-Headers": "Content-Disposition"})


@router.get("/pilot/tenants", summary="Pilot tenant allow-list")
def pilot_tenants(scope_id: Optional[int] = None, include_revoked: bool = False, db: Session = Depends(get_db),
                  _u=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import pilot_service

    return {"items": pilot_service.list_pilot_tenants(db, scope_id, include_revoked, named=True)}


@router.get("/pilot/organizations", summary="Names to choose a pilot company from (only for who may name one)")
def pilot_organizations(db: Session = Depends(get_db), _u=Depends(require_capability("tax_certification.manage"))):
    from app.modules.tax import pilot_service

    return {"items": pilot_service.organization_names(db)}


@router.post("/scopes/{scope_id}/pilot-tenants", status_code=status.HTTP_201_CREATED,
             summary="Request a pilot tenant for one scope (two signatures to take effect)")
def request_pilot_tenant(scope_id: int, data: PilotTenantRequest, db: Session = Depends(get_db),
                         user=Depends(require_capability("tax_certification.manage"))):
    from app.modules.tax import pilot_service

    return pilot_service.pilot_view(pilot_service.add_pilot_tenant(db, user, scope_id, data.organization_id, data.reason))


@router.post("/pilot-tenants/{pilot_id}/sign-publisher", summary="The tax publisher's (Tax Lead) signature (MFA)")
def sign_pilot_publisher(pilot_id: int, data: GrandfatherSign, db: Session = Depends(get_db),
                         user=Depends(require_capability("tax_certification.grandfather_publish"))):
    from app.modules.tax import pilot_service

    return pilot_service.pilot_view(pilot_service.sign_pilot_tenant(db, user, pilot_id, "publisher",
                                                                    before_change=_step_up(db, user, data)))


@router.post("/pilot-tenants/{pilot_id}/sign-signatory", summary="The release signatory's (G8) signature (MFA)")
def sign_pilot_signatory(pilot_id: int, data: GrandfatherSign, db: Session = Depends(get_db),
                         user=Depends(require_capability("tax_certification.sign"))):
    from app.modules.tax import pilot_service

    return pilot_service.pilot_view(pilot_service.sign_pilot_tenant(db, user, pilot_id, "signatory",
                                                                    before_change=_step_up(db, user, data)))


@router.post("/pilot-tenants/{pilot_id}/revoke", summary="Revoke a pilot tenant entry")
def revoke_pilot_tenant(pilot_id: int, data: GrandfatherRevoke, db: Session = Depends(get_db),
                        user=Depends(require_capability("tax_certification.manage"))):
    from app.modules.tax import pilot_service

    return pilot_service.pilot_view(pilot_service.revoke_pilot_tenant(db, user, pilot_id, data.reason))


@router.get("/pilot/reconciliations", summary="Daily pilot reconciliation results (counts and exceptions)")
def pilot_reconciliations(scope_id: Optional[int] = None, db: Session = Depends(get_db),
                          _u=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import pilot_service

    return {"items": pilot_service.list_reconciliations(db, scope_id)}


@router.get("/scopes/{scope_id}/filing-preview", summary="Simulation: UK VAT / AU BAS period totals from issued "
            "documents. Not a filing, not submitted.")
def filing_preview(scope_id: int, period_start: date, period_end: date, db: Session = Depends(get_db),
                   _u=Depends(require_capability("tax_certification.read"))):
    from app.modules.tax import pilot_service

    return pilot_service.filing_preview(db, scope_id, period_start, period_end)
