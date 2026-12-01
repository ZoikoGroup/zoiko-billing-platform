from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_billing_admin, get_current_user
from app.database import get_db
from app.modules.billing.services import tax_mapping_service as svc

router = APIRouter(prefix="/tax-rate-mappings", tags=["Tax Pricing"])


class TaxRateMappingSet(BaseModel):
    product_id: Optional[int] = None
    category_id: Optional[int] = None
    tax_rate_id: Optional[int] = None      # null removes the mapping


@router.get("/effective", summary="Every product with the tax rate a new line for it gets, and why")
def effective_rates(search: Optional[str] = Query(None), page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=200),
                    db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return svc.effective_rates(db, current_user.organization_id, search, page, per_page)


@router.get("", summary="List the product / category tax rate mappings")
def list_mappings(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return svc.list_mappings(db, current_user.organization_id)


@router.put("", summary="Map a product or category to a tax rate (null removes the mapping)",
            dependencies=[Depends(get_current_billing_admin)])
def set_mapping(body: TaxRateMappingSet, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    row = svc.set_mapping(db, current_user.organization_id, current_user.id, product_id=body.product_id,
                          category_id=body.category_id, tax_rate_id=body.tax_rate_id)
    return {"id": row.id if row else None, "tax_rate_id": body.tax_rate_id}
