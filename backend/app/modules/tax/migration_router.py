"""Legacy -> governed tax migration for one seller entity (Part 3, 17 Dec 2026). Behind the rollout flag
``tenant_regime_migration`` (off by default). Org Admin requests and rolls back; the Finance Approver (or the Org Admin
fallback) approves; Zoiko's tenant tax approver confirms with MFA."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.capabilities import get_current_tenant_tax_approver
from app.core.dependencies import _role_value, get_current_org_admin, get_current_user, get_organization_id
from app.core.exceptions import ForbiddenException
from app.database import get_db
from app.modules.tax import tenant_migration as tm

router = APIRouter(prefix="/api/v1/tax/regime-migrations", tags=["Tax regime migration"])


class RequestBody(BaseModel):
    seller_entity_id: int
    effective_date: date
    reason: str = Field(..., min_length=5, max_length=2000)


class DecideBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=2000)
    confirm_self_approval: bool = False
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class ReasonBody(BaseModel):
    reason: str = Field(..., min_length=5, max_length=2000)


def get_current_migration_viewer(current_user=Depends(get_current_user)):
    if _role_value(current_user) not in ("org_admin", "finance_approver"):
        raise ForbiddenException("Only an Org Admin or a Finance Approver can see this.")
    return current_user


@router.get("", summary="Migrations for this organization (newest first)")
def list_migrations(seller_entity_id: Optional[int] = Query(None), db: Session = Depends(get_db),
                    organization_id: int = Depends(get_organization_id), viewer=Depends(get_current_migration_viewer)):
    tm.require_enabled(organization_id)
    return {"items": tm.list_for(db, organization_id, seller_entity_id, viewer)}


@router.get("/readiness/{seller_entity_id}", summary="Readiness checklist for one seller")
def get_readiness(seller_entity_id: int, effective_date: Optional[date] = Query(None), db: Session = Depends(get_db),
                  organization_id: int = Depends(get_organization_id), viewer=Depends(get_current_migration_viewer)):
    tm.require_enabled(organization_id)
    return tm.readiness(db, organization_id, seller_entity_id, effective_date)


@router.post("/dry-run/{seller_entity_id}", summary="Governed vs legacy on recent invoices. Saves nothing.")
def post_dry_run(seller_entity_id: int, limit: int = Query(10, ge=1, le=50), db: Session = Depends(get_db),
                 organization_id: int = Depends(get_organization_id), admin=Depends(get_current_org_admin)):
    return tm.dry_run(db, organization_id, seller_entity_id, admin, limit=limit)


@router.post("", status_code=201, summary="Request the move (Org Admin)")
def post_request(body: RequestBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                 admin=Depends(get_current_org_admin)):
    row = tm.request(db, organization_id, admin, body.seller_entity_id, body.effective_date, body.reason)
    return tm.view(db, row, admin)


def _approve(approve_it: bool):
    def handler(migration_id: int, body: DecideBody, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), viewer=Depends(get_current_migration_viewer)):
        row = tm.approve(db, organization_id, viewer, migration_id, approve_it=approve_it, reason=body.reason,
                         confirm_self=body.confirm_self_approval)
        return tm.view(db, row, viewer)
    return handler


router.add_api_route("/{migration_id}/approve", _approve(True), methods=["POST"], summary="Finance Approver (or Org Admin fallback) approves")
router.add_api_route("/{migration_id}/reject", _approve(False), methods=["POST"], summary="Finance Approver (or Org Admin fallback) rejects")


def _confirm(approve_it: bool):
    def handler(migration_id: int, body: DecideBody, db: Session = Depends(get_db), approver=Depends(get_current_tenant_tax_approver)):
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        def step_up():
            require_tax_step_up(db, approver, StepUpRequest(code=body.code, recovery_code=body.recovery_code))
        return tm.view(db, tm.confirm(db, approver, migration_id, approve_it=approve_it, reason=body.reason, before_change=step_up))
    return handler


router.add_api_route("/{migration_id}/confirm", _confirm(True), methods=["POST"], summary="Zoiko's tenant tax approver confirms (MFA)")
router.add_api_route("/{migration_id}/decline", _confirm(False), methods=["POST"], summary="Zoiko's tenant tax approver declines (MFA)")


@router.post("/{migration_id}/rollback", summary="Roll back before any governed document is issued (Org Admin)")
def post_rollback(migration_id: int, body: ReasonBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                  admin=Depends(get_current_org_admin)):
    tm.require_enabled(organization_id)
    return tm.view(db, tm.roll_back(db, organization_id, admin, migration_id, body.reason))


@router.post("/{migration_id}/cancel", summary="Withdraw a request that has not been applied (Org Admin)")
def post_cancel(migration_id: int, body: ReasonBody, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                admin=Depends(get_current_org_admin)):
    tm.require_enabled(organization_id)
    return tm.view(db, tm.cancel(db, organization_id, admin, migration_id, body.reason), admin)
