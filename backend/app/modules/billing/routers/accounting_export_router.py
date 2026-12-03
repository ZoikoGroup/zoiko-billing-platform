"""modules/billing/routers/accounting_export_router.py

Tenant accounting export (P1-7), Org Admin only (billing admin), the caller's own organization only.

GET  /accounting-export/targets       the export targets this deployment offers
POST /accounting-export/batches       export a period (re-running the same period never duplicates)
GET  /accounting-export/batches       history: counts and reconciliation per batch
GET  /accounting-export/batches/{id}  one batch with the per-type, per-currency reconciliation
"""
from datetime import date

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_billing_admin, get_current_user, get_organization_id
from app.database import get_db
from app.modules.billing.services.accounting_export_contract import available_targets
from app.modules.billing.services.accounting_export_service import AccountingExportService

router = APIRouter(prefix="/accounting-export", tags=["Accounting export"],
                   dependencies=[Depends(get_current_billing_admin)])


class ExportRun(BaseModel):
    target: str = Field(..., min_length=1, max_length=40)
    period_start: date
    period_end: date


@router.get("/targets")
def targets():
    return {"items": available_targets()}


@router.post("/batches", status_code=status.HTTP_201_CREATED)
def run_export(data: ExportRun, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
               current_user=Depends(get_current_user)):
    return AccountingExportService(db).run(organization_id, current_user.id, data.target, data.period_start, data.period_end)


@router.get("/batches")
def list_batches(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db),
                 organization_id: int = Depends(get_organization_id)):
    return {"items": AccountingExportService(db).list_batches(organization_id, limit)}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    return AccountingExportService(db).get_batch(organization_id, batch_id)
