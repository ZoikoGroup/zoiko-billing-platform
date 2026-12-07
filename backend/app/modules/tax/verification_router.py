"""
Super Admin "Verification services" tab (P1-9): service on/off state and outcome counts only.
GET /api/v1/super-admin/tax-verification/status   tax_registry.read (tax_reviewer, tax_publisher)
No tenant, customer, number or name is read or returned.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.tax.verification_runner import service_status

router = APIRouter(prefix="/api/v1/super-admin/tax-verification", tags=["Tax verification services"])


@router.get("/status")
def status(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
           _u=Depends(require_capability("tax_registry.read"))):
    return service_status(db, days)
