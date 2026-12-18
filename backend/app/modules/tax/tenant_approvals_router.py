"""
Super Admin tenant tax approvals and compliance dashboard (P0-9, decision D6).

/api/v1/super-admin/tenant-tax-approvals       redacted pending inbox (tenant_tax_approver)
/api/v1/super-admin/tenant-tax-approvals/{kind}/{id}   one redacted proposal
/api/v1/super-admin/tax-compliance/dashboard   counts only (tenant_tax_approver,
                                               tax_publisher, auditor)

Decisions are POST /api/v1/tax/activations|regime-changes|legal-bases|einvoice-obligations/{id}/approve|reject
(tax router), which take the organization from the proposal record.

D-R2-b: /tenant-tax-approvals/{kind}/{id}/evidence[/document] let the approver (only) read the evidence
reference and supporting document of a PENDING proposal; one audit entry per view.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.capabilities import get_current_tenant_tax_approver, require_capability
from app.database import get_db
from app.modules.tax import tenant_approvals as svc

router = APIRouter(prefix="/api/v1/super-admin", tags=["Tax Control Center (tenant approvals)"])


@router.get("/tenant-tax-approvals", summary="Pending tenant tax proposals (redacted)")
def inbox(db: Session = Depends(get_db), user=Depends(require_capability("tenant_tax.read"))):
    return {"items": svc.list_pending(db, user)}


@router.get("/tenant-tax-approvals/regime-migrations", summary="Moves to governed tax waiting for Zoiko's confirmation (redacted)")
def regime_migrations(db: Session = Depends(get_db), user=Depends(require_capability("tenant_tax.read"))):
    from app.modules.tax import tenant_migration

    return tenant_migration.pending_confirmations(db, user)


@router.get("/tenant-tax-approvals/{kind}/{proposal_id}", summary="One tenant tax proposal (redacted)")
def detail(kind: str, proposal_id: int, db: Session = Depends(get_db),
           _user=Depends(require_capability("tenant_tax.read"))):
    return svc.get_proposal_view(db, kind, proposal_id)


@router.get("/tenant-tax-approvals/{kind}/{proposal_id}/evidence",
            summary="Evidence reference of a PENDING proposal (view-only, audited, approver only)")
def evidence_reference(kind: str, proposal_id: int, db: Session = Depends(get_db),
                       user=Depends(get_current_tenant_tax_approver)):
    return svc.evidence_reference_view(db, user, kind, proposal_id)


@router.get("/tenant-tax-approvals/{kind}/{proposal_id}/evidence/document",
            summary="Supporting document of a PENDING proposal (view-only, audited, approver only)")
def evidence_document(kind: str, proposal_id: int, source: Optional[str] = Query(None, max_length=40),
                      db: Session = Depends(get_db), user=Depends(get_current_tenant_tax_approver)):
    stored = svc.evidence_document(db, user, kind, proposal_id, source)
    return Response(content=stored.content, media_type=stored.media_type,
                    headers={"X-Content-SHA256": stored.sha256, "Cache-Control": "no-store",
                             "Content-Disposition": f'inline; filename="{kind}-{proposal_id}"'})


@router.get("/tax-compliance/dashboard", summary="Tax compliance counts per organization (counts only)")
def dashboard(db: Session = Depends(get_db), _user=Depends(require_capability("tax_compliance.read"))):
    return svc.compliance_counts(db)
