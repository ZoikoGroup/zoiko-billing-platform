"""modules/billing/routers/accounting_export_router.py

Tenant accounting export (P1-7), Org Admin only (billing admin), the caller's own organization only.

GET  /accounting-export/context       header context (organization, seller, destination, environment, data as of)
GET  /accounting-export/targets       targets: codes in "items", readable labels and availability in "targets"
POST /accounting-export/download      JSON file download for a period (audit-logged; nothing is written on the server)
POST /accounting-export/batches       export a period (re-running the same period never duplicates)
GET  /accounting-export/batches       history: counts and reconciliation per batch
GET  /accounting-export/batches/{id}  one batch with the per-type, per-currency reconciliation
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_billing_admin, get_current_user, get_organization_id
from app.database import get_db
from app.core.exceptions import BadRequestException
from app.modules.billing.services.accounting_export_contract import available_targets, connection_status, target_capabilities
from app.modules.billing.services.accounting_export_service import AccountingExportService

router = APIRouter(prefix="/accounting-export", tags=["Accounting export"],
                   dependencies=[Depends(get_current_billing_admin)])


class ExportDownload(BaseModel):
    period_start: date
    period_end: date


class ExportRun(BaseModel):
    target: str = Field(..., min_length=1, max_length=40)
    period_start: date
    period_end: date


@router.get("/targets")
def targets(organization_id: int = Depends(get_organization_id)):
    return {"items": available_targets(), "targets": target_capabilities(organization_id),
            "connection": connection_status(organization_id)}


@router.get("/context")
def context(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """Header context for the screen. Nothing here is guessed: what is not recorded says so."""
    import os
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return {"organization": org.organization_name if org else "Not recorded", "seller": "Not recorded",
            "destination": "ZoikoSuite", "environment": os.environ.get("ENVIRONMENT") or "Not recorded",
            "data_as_of": datetime.now(timezone.utc).isoformat()}


@router.post("/download")
def download_json(data: ExportDownload, request: Request, db: Session = Depends(get_db),
                  organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    doc = AccountingExportService(db).download_json(organization_id, current_user.id, data.period_start, data.period_end,
                                                    ip_address=request.client.host if request.client else None)
    return JSONResponse(doc, headers={"Content-Disposition": f'attachment; filename="{doc["batch"]}.json"',
                                      "Cache-Control": "no-store"})


@router.post("/batches", status_code=status.HTTP_201_CREATED)
def run_export(data: ExportRun, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id),
               current_user=Depends(get_current_user)):
    if data.target == "file_json":      # tenants get a file download, never a server-side file sink
        raise BadRequestException("Use the JSON file download for this target.")
    return AccountingExportService(db).run(organization_id, current_user.id, data.target, data.period_start, data.period_end)


@router.get("/batches")
def list_batches(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db),
                 organization_id: int = Depends(get_organization_id)):
    return {"items": AccountingExportService(db).list_batches(organization_id, limit)}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    return AccountingExportService(db).get_batch(organization_id, batch_id)
