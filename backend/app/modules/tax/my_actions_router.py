"""GET /api/v1/my-actions (the organization's Org Admin and Finance Approver) and /api/super-admin/my-actions (Zoiko's
staff): what I can decide or must do next (item 221). Read-only; see my_actions.py."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_super_admin, get_organization_id
from app.database import get_db
from app.modules.tax import my_actions
from app.modules.tax.approvals_router import get_approvals_viewer

router = APIRouter(tags=["My actions"])


@router.get("/api/v1/my-actions", summary="What I can decide or must do next, and what waits on someone else")
def tenant_actions(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                   viewer=Depends(get_approvals_viewer)):
    return my_actions.tenant(db, organization_id, viewer)


@router.get("/api/super-admin/my-actions", summary="Zoiko staff: what I can decide or must do next, by my platform roles")
def staff_actions(db: Session = Depends(get_db), user=Depends(get_current_super_admin)):
    return my_actions.staff(db, user)


@router.get("/api/v1/my-actions/sent-to", summary="Who a request just went to")
def tenant_sent_to(key: str, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
                   viewer=Depends(get_approvals_viewer)):
    return my_actions.sent_to(my_actions.tenant(db, organization_id, viewer), key)


@router.get("/api/super-admin/my-actions/sent-to", summary="Zoiko staff: who a request just went to")
def staff_sent_to(key: str, db: Session = Depends(get_db), user=Depends(get_current_super_admin)):
    return my_actions.sent_to(my_actions.staff(db, user), key)
