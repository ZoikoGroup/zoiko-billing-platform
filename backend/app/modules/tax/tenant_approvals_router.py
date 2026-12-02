"""
Super Admin tenant tax approvals and compliance dashboard (P0-9, decision D6).

/api/v1/super-admin/tenant-tax-approvals       redacted pending inbox (tenant_tax_approver)
/api/v1/super-admin/tenant-tax-approvals/{kind}/{id}   one redacted proposal
/api/v1/super-admin/tax-compliance/dashboard   counts only (tenant_tax_approver,
                                               tax_publisher, auditor)

Decisions are POST /api/v1/tax/activations/{id}/approve|reject and
/api/v1/tax/regime-changes/{id}/approve|reject (tax router), which take the
organization from the proposal record.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.database import get_db
from app.modules.tax import tenant_approvals as svc

router = APIRouter(prefix="/api/v1/super-admin", tags=["Tax Control Center (tenant approvals)"])


@router.get("/tenant-tax-approvals", summary="Pending tenant tax proposals (redacted)")
def inbox(db: Session = Depends(get_db), user=Depends(require_capability("tenant_tax.read"))):
    return {"items": svc.list_pending(db, user)}


@router.get("/tenant-tax-approvals/{kind}/{proposal_id}", summary="One tenant tax proposal (redacted)")
def detail(kind: str, proposal_id: int, db: Session = Depends(get_db),
           _user=Depends(require_capability("tenant_tax.read"))):
    return svc.get_proposal_view(db, kind, proposal_id)


@router.get("/tax-compliance/dashboard", summary="Tax compliance counts per organization (counts only)")
def dashboard(db: Session = Depends(get_db), _user=Depends(require_capability("tax_compliance.read"))):
    return svc.compliance_counts(db)
