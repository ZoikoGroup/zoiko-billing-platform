"""
Certification & Release (P0-10, decision D6), Super Admin.

/api/v1/super-admin/tax-certification
    GET  /scopes, /scopes/{id}            tax_certification.read (release_signatory, tax_publisher, auditor)
    POST /scopes                          tax_certification.manage (release_signatory)
    POST /scopes/{id}/gates/{gate}/sign   tax_certification.sign + that gate assigned to the caller, MFA step-up
    POST /scopes/{id}/transition|reopen   tax_certification.manage
    POST /scopes/{id}/flags/{flag}        tax_certification.manage + G8 assigned, MFA step-up to turn ON
    GET  /signatories                     tax_certification.read
    PUT  /signatories/{user_id}/gates     tax_certification.assign (platform administrator)
The tax publisher and auditor never write here.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.core.exceptions import NotFoundException
from app.database import get_db
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.tax import certification_service as svc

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


@router.get("/scopes", summary="Certification register: every scope with its gates, decision and flags")
def list_scopes(db: Session = Depends(get_db), user=Depends(require_capability("tax_certification.read"))):
    scopes = svc.list_scopes(db)
    return {"items": [svc.scope_view(db, s, user) for s in scopes], "my_gates": svc.assigned_gates(db, user.id)}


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
                                  User.platform_role == PlatformRole.RELEASE_SIGNATORY).order_by(User.id).all()
    return {"items": [{"user_id": u.id, "name": f"{u.first_name} {u.last_name}".strip(),
                       "gates": svc.assigned_gates(db, u.id)} for u in users]}


@router.put("/signatories/{user_id}/gates", summary="Set which gates a release signatory may sign")
def assign_gates(user_id: int, data: GateAssignment, db: Session = Depends(get_db),
                 admin=Depends(require_capability("tax_certification.assign"))):
    user = db.get(User, user_id)
    if user is None or user.role != UserRole.SUPER_ADMIN:
        raise NotFoundException("Release signatory", user_id)
    return {"user_id": user.id, "gates": svc.set_signatory_gates(db, admin, user, data.gates)}
