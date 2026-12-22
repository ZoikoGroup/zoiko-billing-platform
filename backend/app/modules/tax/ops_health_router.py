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


# ── T4 (22 Dec 2026): baseline, proposed thresholds, accept with MFA ────────────────────────────────────────────
from typing import Optional                                              # noqa: E402

from pydantic import BaseModel, Field                                    # noqa: E402

from app.modules.tax import ops_baseline                                 # noqa: E402


@router.get("/baseline")
def baseline(factor: float = ops_baseline.DEFAULT_FACTOR, db: Session = Depends(get_db),
             _u=Depends(require_capability("ops_health.read"))):
    """The 14-day baseline and the thresholds it proposes. Read-only: nothing is applied from here."""
    return ops_baseline.proposals(db, factor)


class AcceptItem(BaseModel):
    scope: str = Field(..., max_length=40)
    metric: str = Field(..., max_length=60)


class AcceptBody(BaseModel):
    items: list[AcceptItem] = Field(..., min_length=1, max_length=200)
    factor: float = ops_baseline.DEFAULT_FACTOR
    reason: str = Field(..., min_length=5, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


@router.post("/baseline/accept")
def accept_thresholds(data: AcceptBody, db: Session = Depends(get_db),
                      user=Depends(require_capability("ops_health.accept_thresholds"))):
    """A person accepts chosen proposals. MFA step-up, a reason and an audit entry; the numbers are recomputed here."""
    def _step_up():
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    return ops_baseline.accept(db, user, [i.model_dump() for i in data.items], data.factor, data.reason, _step_up)
