"""GET /api/v1/me/capabilities: what the signed-in user can do in their organization, so screens hide what they
cannot use instead of calling routes that refuse. Informational only: the server still enforces every route."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.company_numbers import is_test_organization
from app.core.dependencies import _role_value, get_current_user
from app.core.role_alignment import capabilities_for
from app.database import get_db

router = APIRouter(prefix="/api/v1/me", tags=["Me"])


@router.get("/capabilities", summary="What I can do (per my role and my organization)")
def my_capabilities(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    role = _role_value(current_user)
    return {"role": role, "organization_id": getattr(current_user, "organization_id", None),
            "capabilities": capabilities_for(role, getattr(current_user, "organization_id", None)), "uses_legacy_tax": _uses_legacy_tax(db, getattr(current_user, "organization_id", None)),
            # Item 381: only these may save a test number such as GB123456789.
            "test_organization": is_test_organization(db, getattr(current_user, "organization_id", None))}


def _uses_legacy_tax(db: Session, organization_id) -> bool:
    """True while any seller entity of the organization is on the LEGACY (manual) regime, or it has none yet. The
    legacy tax pages (rates, configuration) are shown only then."""
    if organization_id is None:
        return False
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity

    regimes = [r for (r,) in db.query(SellerLegalEntity.tax_regime).filter(SellerLegalEntity.organization_id == organization_id)]
    return not regimes or any(r == EntityTaxRegime.LEGACY_MANUAL for r in regimes)
