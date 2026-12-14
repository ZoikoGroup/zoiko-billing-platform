"""
Super Admin: reconciliation period close with a maker-checker override (Task 12, spec 05).
GET  /api/super-admin/reconciliation-periods/{org_id}                      financial_consistency.read
POST /api/super-admin/reconciliation-periods/{org_id}/close                reconciliation_period.close
POST /api/super-admin/reconciliation-periods/{org_id}/{period_id}/override reconciliation_period.override + MFA
Counts only: no exception details, amounts or customer data in any response.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import step_up_bypass_active
from app.core.capabilities import require_capability
from app.core.exceptions import BadRequestException, NotFoundException
from app.database import get_db
from app.modules.organizations.models import Organization
from app.modules.super_admin import reconciliation_period_service as svc

router = APIRouter(prefix="/api/super-admin/reconciliation-periods", tags=["Super Admin"])


class CloseRequest(BaseModel):
    period_start: date
    period_end: date


class OverrideRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


def _require_org(db: Session, org_id: int) -> None:
    if db.query(Organization.id).filter(Organization.id == org_id).first() is None:
        raise NotFoundException("Organization", org_id)


@router.get("/{org_id}")
def list_periods(org_id: int, db: Session = Depends(get_db), _u=Depends(require_capability("financial_consistency.read"))):
    _require_org(db, org_id)
    return {"items": svc.list_periods(db, org_id)}


@router.post("/{org_id}/close")
def close_period(org_id: int, body: CloseRequest, db: Session = Depends(get_db),
                 user=Depends(require_capability("reconciliation_period.close"))):
    _require_org(db, org_id)
    return svc.request_close(db, org_id, user.id, body.period_start, body.period_end)


@router.post("/{org_id}/{period_id}/override")
def override_period(org_id: int, period_id: int, body: OverrideRequest, db: Session = Depends(get_db),
                    user=Depends(require_capability("reconciliation_period.override"))):
    _require_org(db, org_id)
    if not (body.code or body.recovery_code) and not step_up_bypass_active():
        raise BadRequestException("MFA step-up is required to override a period close: provide a current authenticator code.")

    def verify():
        from app.modules.auth.mfa_service import verify_step_up

        verify_step_up(db, user, code=body.code, recovery_code=body.recovery_code, enforce_when_retired=True)

    return svc.override_close(db, org_id, user.id, period_id, body.reason, verify)
