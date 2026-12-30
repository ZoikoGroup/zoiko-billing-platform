"""Suggested reasons (item 328). Read-only: nothing is requested, approved or saved here."""
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.capabilities import has_capability
from app.core.dependencies import _role_value, get_current_user, get_organization_id
from app.core.exceptions import ForbiddenException
from app.database import get_db
from app.modules.tax import reason_help

router = APIRouter(tags=["Suggested reasons"])
_IDS = Query(default=[], max_length=50)
_TYPE = Query(..., max_length=40, pattern=r"^[a-z_]+$")
_WRITERS = ("org_admin", "billing_admin", "finance_approver")


@router.get("/api/v1/reason-help", summary="A suggested reason from the item's facts, and my last reasons for the same action")
def tenant_help(action: Literal["approve", "request"], type: str = _TYPE, id: List[int] = _IDS, dry_run: bool = False,
                db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id), user=Depends(get_current_user)):
    role = _role_value(user)
    allowed = (("org_admin", "finance_approver") if action == "approve" else
               _WRITERS if f"{action}:{type}" in reason_help.ONLY_RECENT else ("org_admin",))
    if role not in allowed:
        raise ForbiddenException("You can't send or decide this, so there is no suggestion for it.")
    return reason_help.for_tenant(db, organization_id, user, action, type, id, dry_run=dry_run)


@router.get("/api/v1/super-admin/reason-help", summary="The same for Zoiko's staff screens")
def staff_help(action: Literal["approve", "request", "submit", "publish"], type: str = _TYPE, id: List[int] = _IDS,
               mode: Optional[str] = Query(None, max_length=20), flag: Optional[str] = Query(None, max_length=80),
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    needs = ("rollout.manage" if type == "rollout" else "tenant_tax.read" if type in ("activation", "regime_change", "legal_basis", "einvoice_obligation", "regime_migration")
             else "tax_registry.read")
    if not has_capability(user, needs):
        raise ForbiddenException("Your role can't open this.")
    return reason_help.for_staff(db, user, action, type, id, mode=mode, flag=flag)
