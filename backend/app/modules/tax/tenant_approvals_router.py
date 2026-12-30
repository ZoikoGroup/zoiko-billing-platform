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
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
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


class BundlePart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["activation", "regime_migration"]
    id: int = Field(..., ge=1)


class StepUpReason(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., max_length=2000)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class BundleDecision(StepUpReason):
    approve: bool
    parts: List[BundlePart] = Field(..., min_length=1, max_length=20)


def _step_up(db, user, data):
    from app.modules.tax.registry_router import require_tax_step_up
    from app.modules.tax.registry_schemas import StepUpRequest

    return lambda: require_tax_step_up(db, user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))


@router.get("/tenant-tax-approvals/bundles", summary="A company's sale types and its move, together (redacted)")
def bundles(db: Session = Depends(get_db), user=Depends(require_capability("tenant_tax.read"))):
    from app.modules.tax import setup_bundle

    return {"items": setup_bundle.bundles(db, user)}


@router.post("/tenant-tax-approvals/bundles/{entity_id}/decide",
             summary="Decide the ticked requests of one company: one reason and one MFA code, each checked and recorded separately")
def decide_bundle(entity_id: int, data: BundleDecision, db: Session = Depends(get_db),
                  user=Depends(get_current_tenant_tax_approver)):
    from app.modules.tax import setup_bundle

    return setup_bundle.decide(db, user, entity_id, [p.model_dump() for p in data.parts], approve=data.approve,
                               reason=data.reason, before_change=_step_up(db, user, data))


@router.get("/tenant-tax-approvals/by-policy", summary="Sale types approved by policy and not reversed (redacted)")
def by_policy(db: Session = Depends(get_db), user=Depends(require_capability("tenant_tax.read"))):
    from app.modules.tax import policy_approval

    return {"items": [{**svc.activation_view(db, r), "not_you": svc.decision_block(db, "activation", r, user)}
                      for r in policy_approval.approved_by_policy(db)]}


@router.post("/tenant-tax-approvals/by-policy/{activation_id}/reverse", summary="Take back an approval given by policy (reason, MFA)")
def reverse_policy_approval(activation_id: int, data: StepUpReason, db: Session = Depends(get_db),
                            user=Depends(get_current_tenant_tax_approver)):
    from app.modules.tax import policy_approval

    return svc.activation_view(db, policy_approval.reverse(db, user, activation_id, data.reason, before_change=_step_up(db, user, data)))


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
