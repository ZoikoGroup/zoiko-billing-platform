"""Invite Zoiko staff (22 Dec 2026): maker-checker. See staff_invite_service for the rules."""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.super_admin import staff_invite_service as svc

router = APIRouter(prefix="/api/super-admin/staff-invites", tags=["Zoiko staff invitations"])


class InviteBody(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=255)
    roles: list[str] = Field(..., min_length=1, max_length=12)
    reason: str = Field(..., min_length=5, max_length=500)


class ApproveBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)
    owner_self_approve: bool = False                      # the owner bootstrap confirmation (owner_bootstrap.py)


class RejectBody(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


@router.get("/config")
def config(db: Session = Depends(get_db), _u=Depends(require_capability("platform_staff.manage"))):
    from app.modules.super_admin import platform_role_service as prs
    from app.modules.auth.models import PlatformRole

    return {"allowed_domains": svc.allowed_domains(), "roles": [r.value for r in PlatformRole],
            "conflicts": prs.conflict_matrix(), "expiry_days": svc.settings.PLATFORM_STAFF_INVITE_EXPIRY_DAYS,
            # true only for the configured owner while they are the sole active Platform Administrator (the email is never sent)
            "owner_bootstrap_available": svc.ob.applies(db, _u)}


@router.get("")
def list_invites(status: Optional[str] = None, db: Session = Depends(get_db),
                 _u=Depends(require_capability("platform_staff.manage"))):
    return {"invites": svc.list_invites(db, status)}


@router.post("")
def request_invite(data: InviteBody, db: Session = Depends(get_db), user=Depends(require_capability("platform_staff.manage"))):
    return svc.request_invite(db, user, email=data.email, first_name=data.first_name, last_name=data.last_name,
                              roles=data.roles, reason=data.reason)


@router.post("/{invite_id}/approve")
def approve_invite(invite_id: int, data: ApproveBody, db: Session = Depends(get_db),
                   user=Depends(require_capability("platform_staff.manage"))):
    def _step_up():
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    return svc.approve(db, user, invite_id, step_up=_step_up, reason=data.reason, owner_self_approve=data.owner_self_approve)


@router.post("/{invite_id}/reject")
def reject_invite(invite_id: int, data: RejectBody, db: Session = Depends(get_db),
                  user=Depends(require_capability("platform_staff.manage"))):
    return svc.reject(db, user, invite_id, data.reason)


@router.post("/{invite_id}/withdraw")
def withdraw_invite(invite_id: int, db: Session = Depends(get_db), user=Depends(require_capability("platform_staff.manage"))):
    return svc.withdraw(db, user, invite_id)


@router.post("/{invite_id}/resend")
def resend_invite(invite_id: int, db: Session = Depends(get_db), user=Depends(require_capability("platform_staff.manage"))):
    return svc.resend(db, user, invite_id)
