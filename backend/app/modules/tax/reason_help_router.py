"""Suggested reasons (item 328). Read-only: nothing is requested, approved or saved here."""
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.capabilities import has_capability
from app.core.dependencies import _role_value, get_current_user, get_organization_id
from app.core.exceptions import ForbiddenException
from app.database import get_db
from app.modules.tax import reason_help, reason_help_more, reason_help_rest

router = APIRouter(tags=["Suggested reasons"])
_IDS = Query(default=[], max_length=50)
_TYPE = Query(..., max_length=40, pattern=r"^[a-z_]+$")
_WRITERS = ("org_admin", "billing_admin", "finance_approver")


@router.get("/api/v1/reason-help", summary="A suggested reason from the item's facts, and my last reasons for the same action")
def tenant_help(action: Literal["approve", "request", "void", "cancel", "roll_back"], type: str = _TYPE, id: List[int] = _IDS, dry_run: bool = False,
                mode: Optional[str] = Query(None, max_length=20), flag: Optional[str] = Query(None, max_length=80),
                line: List[int] = Query(default=[], max_length=200, description="Only these products of a tax code request"),
                db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id), user=Depends(get_current_user)):
    role = _role_value(user)
    key = f"{action}:{type}"
    allowed = reason_help_more.TENANT.get(key) or reason_help_rest.TENANT.get(key, (None,))[0] or (("org_admin", "finance_approver") if action == "approve" else
               _WRITERS if f"{action}:{type}" in reason_help.ONLY_RECENT else ("org_admin",))
    if role not in allowed:
        raise ForbiddenException("You can't send or decide this, so there is no suggestion for it.")
    return reason_help.for_tenant(db, organization_id, user, action, type, id, dry_run=dry_run, mode=mode, flag=flag, lines=line)


@router.get("/api/v1/super-admin/reason-help", summary="The same for Zoiko's staff screens")
def staff_help(action: Literal["approve", "request", "submit", "publish", "cancel", "deactivate", "revoke", "withdraw"], type: str = _TYPE, id: List[int] = _IDS,
               mode: Optional[str] = Query(None, max_length=20), flag: Optional[str] = Query(None, max_length=80),
               platform_role: List[str] = Query(default=[], max_length=20),
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    needs = ("rollout.manage" if type == "rollout" else "tenant_tax.read" if type in ("activation", "regime_change", "legal_basis", "einvoice_obligation", "regime_migration")
             else "tax_registry.read")
    key = f"{action}:{type}"
    needs = reason_help_rest.STAFF[key][0] if key in reason_help_rest.STAFF else reason_help_more.STAFF.get(key, needs)
    needs = (needs,) if isinstance(needs, str) else needs or ()
    if _role_value(user) != "super_admin" or (needs and not any(has_capability(user, n) for n in needs)):
        raise ForbiddenException("Your role can't open this.")
    return reason_help.for_staff(db, user, action, type, id, mode=mode, flag=flag, roles=platform_role)
