"""
Super Admin "Operations health" (Task 12). Aggregate per-scope metrics and the alerts firing, no customer data.
GET /api/v1/super-admin/ops-health          full per-scope metrics (page and monitoring)
GET /api/v1/super-admin/ops-health/alerts   only what is firing, flat, for a monitoring poller
Read-only. ops_health.read: reliability_operator and auditor.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.tax import ops_health

router = APIRouter(prefix="/api/v1/super-admin/ops-health", tags=["Operations health"])


@router.get("")
def health(db: Session = Depends(get_db), _u=Depends(require_capability("ops_health.read"))):
    return ops_health.collect(db)


@router.get("/alerts")
def firing(db: Session = Depends(get_db), _u=Depends(require_capability("ops_health.read"))):
    data = ops_health.collect(db)
    items = [{"scope": s["scope"], **a} for s in data["scopes"] for a in s["alerts"] if a["firing"]]
    return {"generated_at": data["generated_at"], "threshold_status": data["threshold_status"],
            "firing": items, "count": len(items)}
