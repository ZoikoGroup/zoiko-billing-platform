"""modules/billing/routers/accounting_export_router.py

Tenant accounting export (P1-7), Org Admin only (billing admin), the caller's own organization only.

GET  /accounting-export/context       header context (organization, seller, destination, environment, data as of)
GET  /accounting-export/targets       targets: codes in "items", readable labels and availability in "targets"
POST /accounting-export/download      JSON file download for a period (audit-logged; nothing is written on the server)
POST /accounting-export/v2/download  versioned CSV+JSON ZIP with manifest (download only, never posted)
POST /accounting-export/batches       export a period (re-running the same period never duplicates)
GET  /accounting-export/batches       history: counts and reconciliation per batch
GET  /accounting-export/batches/{id}  one batch with the per-type, per-currency reconciliation
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_organization_id
from app.core.role_alignment import org_admin_or_finance
from app.database import get_db
from app.core.exceptions import BadRequestException
from app.modules.billing.services.accounting_export_contract import available_targets, connection_status, target_capabilities
from app.modules.billing.services.accounting_export_service import AccountingExportService

router = APIRouter(prefix="/accounting-export", tags=["Accounting export"],
                   dependencies=[Depends(org_admin_or_finance("accounting_export.use"))])


class ExportDownload(BaseModel):
    period_start: date
    period_end: date
    seller_entity_id: int | None = None     # one seller entity of the organization; None = all of them


class ExportRun(BaseModel):
    target: str = Field(..., min_length=1, max_length=40)
    period_start: date
    period_end: date


@router.get("/targets")
def targets(organization_id: int = Depends(get_organization_id)):
    return {"items": available_targets(), "targets": target_capabilities(organization_id),
            "connection": connection_status(organization_id)}


@router.get("/context")
def context(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    """Header context for the screen. Nothing here is guessed: what is not recorded says so."""
    import os
    from app.modules.organizations.models import Organization
    from app.modules.auth.models import UserRole
    from app.modules.tax import company_name
    from app.modules.tax.legal_entity_service import LegalEntityService
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    entities = LegalEntityService(db).list_entities(organization_id)
    primary = next((e for e in entities if e.is_default), entities[0] if entities else None)
    env = (os.environ.get("ENVIRONMENT") or "production").strip().lower()
    return {"organization": org.organization_name if org else "Not recorded",
            "seller": company_name.shown(primary, getattr(org, "organization_name", None)) if primary else "Not recorded",
            "sellers": [{"id": e.id, "entity_code": e.entity_code, "legal_name": e.legal_name, "country_code": e.country_code,
                         "name": company_name.shown(e, getattr(org, "organization_name", None)),
                         "is_default": bool(e.is_default)} for e in entities],
            "default_seller_id": primary.id if primary else None,
            # Until ZoikoSuite is connected the only destination is a file the user downloads.
            "destination": "ZoikoSuite" if connection_status(organization_id).get("state") == "CONNECTED" else "File download",
            # Item 357: an internal word, for Zoiko staff only.
            "environment": env.capitalize() if current_user.role == UserRole.SUPER_ADMIN else None, "date_format": _org_date_format(db, organization_id, org),
            "data_as_of": datetime.now(timezone.utc).isoformat()}


def _org_date_format(db, organization_id: int, org) -> str:
    """The organization's own date style (billing setting, else its country's default), e.g. DD-MM-YYYY."""
    from app.modules.auth.country_currency import get_default_date_format_for_country
    from app.modules.billing.models import BillingConfiguration

    cfg = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first()
    value = getattr(getattr(cfg, "date_format", None), "value", getattr(cfg, "date_format", None))
    return value or get_default_date_format_for_country(getattr(org, "country", None)) or "DD-MM-YYYY"


@router.get("/downloads")
def list_downloads(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db),
                   organization_id: int = Depends(get_organization_id)):
    """Who downloaded which export file, and when (from the audit log). A download is not a ZoikoSuite run."""
    from app.modules.auth.models import User
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog

    rows = (db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == organization_id,
                                             BillingAuditLog.action == BillingAuditAction.EXPORT,
                                             BillingAuditLog.entity_type.in_(["AccountingExport", "AccountingExportV2"]))
            .order_by(BillingAuditLog.id.desc()).limit(limit).all())
    names = {}
    for u in db.query(User).filter(User.id.in_({r.actor_id for r in rows if r.actor_id})).all():
        names[u.id] = (f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email)
    out = []
    for r in rows:
        nv = r.new_values or {}
        v2 = r.entity_type == "AccountingExportV2"
        ref = nv.get("export_id") if v2 else nv.get("batch_ref")
        out.append({"id": r.id, "downloaded_at": r.timestamp.isoformat() if r.timestamp else None,
                    "downloaded_by": names.get(r.actor_id, "Unknown"), "seller_entity_id": nv.get("seller_entity_id"),
                    "format": "CSV + JSON package" if v2 else "JSON file (legacy format)",
                    "file": nv.get("file") or (f"{ref}.zip" if v2 else f"{ref}.json"),
                    "period_start": str(nv.get("period_start") or ""), "period_end": str(nv.get("period_end") or ""),
                    "records": nv.get("documents") if v2 else nv.get("record_count")})
    return {"items": out}


@router.post("/download")
def download_json(data: ExportDownload, request: Request, db: Session = Depends(get_db),
                  organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    doc = AccountingExportService(db).download_json(organization_id, current_user.id, data.period_start, data.period_end,
                                                    ip_address=request.client.host if request.client else None,
                                                    seller_entity_id=data.seller_entity_id)
    return JSONResponse(doc, headers={"Content-Disposition": f'attachment; filename="{doc["batch"]}.json"',
                                      "Cache-Control": "no-store"})


@router.post("/v2/download")
def download_v2(data: ExportDownload, request: Request, db: Session = Depends(get_db),
                organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    """Versioned CSV+JSON package with a manifest (a ZIP). A download only: nothing is posted to ZoikoSuite."""
    from fastapi.responses import Response
    from app.modules.billing.services.accounting_export_v2 import ExportV2

    out = ExportV2(db).build(organization_id, current_user.id, data.period_start, data.period_end,
                             ip_address=request.client.host if request.client else None, seller_entity_id=data.seller_entity_id)
    if out["nothing_to_export"]:
        return JSONResponse({"nothing_to_export": True, "manifest": out["manifest"]}, headers={"Cache-Control": "no-store"})
    return Response(ExportV2.to_zip(out["files"]), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{out["export_id"]}.zip"',
                             "Cache-Control": "no-store", "X-Export-Id": out["export_id"],
                             "X-Posted-To-ZoikoSuite": "false"})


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


@router.get("/zoikosuite/exceptions")
def zoikosuite_exceptions(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """Exceptions queue (conflicts, blocked, rejected) for the caller's organization. Read only."""
    from app.modules.zoikosuite.models import ZoikoSuiteException
    rows = (db.query(ZoikoSuiteException).filter(ZoikoSuiteException.organization_id == organization_id)
            .order_by(ZoikoSuiteException.id.desc()).limit(200).all())
    return {"items": [{"id": r.id, "effect_id": r.effect_id, "kind": r.kind, "status": r.status, "detail": r.detail,
                       "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]}


@router.get("/zoikosuite/queue")
def zoikosuite_queue(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """What is stuck on the way to ZoikoSuite, with severity, owner, reason and a link to the document. Read only."""
    from app.modules.zoikosuite.queue_view import queue
    return queue(db, organization_id)


class RedriveBody(BaseModel):
    note: str = Field(..., min_length=3, max_length=500)
    code: str | None = Field(None, max_length=12)
    recovery_code: str | None = Field(None, max_length=64)


@router.post("/zoikosuite/exceptions/{exception_id}/redrive")
def zoikosuite_redrive(exception_id: int, body: RedriveBody, db: Session = Depends(get_db),
                       organization_id: int = Depends(get_organization_id), current_user=Depends(get_current_user)):
    """Re-queue a BLOCKED or REJECTED row after a fresh MFA check. A conflict is refused. When Export setup approval is
    enforced and the tenant has a Finance Approver, the request waits for them instead."""
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest
    from app.modules.zoikosuite import outbox

    require_tax_step_up(db, current_user, StepUpRequest(code=body.code, recovery_code=body.recovery_code))
    try:
        row = outbox.redrive(db, exception_id, organization_id, current_user.id, True, body.note)
    except outbox.HeldForApproval as held:
        db.commit()
        return JSONResponse(status_code=202, content={"state": "waiting_for_finance_approver", "request_id": held.request.id})
    db.commit()
    return {"state": "requeued", "outbox_id": row.id}


@router.get("/zoikosuite/reconciliation")
def zoikosuite_reconciliation(db: Session = Depends(get_db), organization_id: int = Depends(get_organization_id)):
    """Reconciliation run history (immutable runs), newest first. Read only."""
    from app.modules.zoikosuite.models import ZoikoSuiteReconRun
    rows = (db.query(ZoikoSuiteReconRun).filter(ZoikoSuiteReconRun.organization_id == organization_id)
            .order_by(ZoikoSuiteReconRun.id.desc()).limit(50).all())
    return {"items": [{"id": r.id, "layer": r.layer, "state": r.state, "as_of": r.as_of.isoformat(), "totals": r.totals}
                      for r in rows]}
