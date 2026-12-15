"""GET /api/v1/me/capabilities: what the signed-in user can do in their organization, so screens hide what they
cannot use instead of calling routes that refuse. Informational only: the server still enforces every route."""
from fastapi import APIRouter, Depends

from app.core.dependencies import _role_value, get_current_user
from app.core.role_alignment import capabilities_for

router = APIRouter(prefix="/api/v1/me", tags=["Me"])


@router.get("/capabilities", summary="What I can do (per my role and my organization)")
def my_capabilities(current_user=Depends(get_current_user)):
    role = _role_value(current_user)
    return {"role": role, "organization_id": getattr(current_user, "organization_id", None),
            "capabilities": capabilities_for(role)}
