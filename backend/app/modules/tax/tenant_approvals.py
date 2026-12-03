"""
app/modules/tax/tenant_approvals.py
-----------------------------------
Tenant tax approvals by Zoiko's Tenant Tax Approver (P0-9, TAX_ROLES_GUIDE.md
"Design change from the spec").

Scope: tax activations and tax regime changes only. The approver is a Super
Admin with the explicit tenant_tax_approver platform role. They see a REDACTED
view of one proposal at a time (organization name, seller entity legal name and
country, proposed market, registration status/dates/verification with the
number masked, who proposed and when, market published and gates passed). They
never see invoices, customers, tax IDs, certificates, payments or reports.

Decisions read the organization from the proposal record (a Super Admin has no
organization). Safeguards on every decision: MFA step-up (at the route), not the
proposer, not the author/submitter/approver of the market availability involved,
audit entry (tenant audit log, visible to that org's admins, plus the platform
audit trail).

The compliance dashboard is counts only, per organization.
"""
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenException, NotFoundException
from app.modules.organizations.models import Organization
from app.modules.tax.enums import RegistrationStatus, TaxQuoteStatus, TenantApprovalStatus
from app.modules.tax.identifier_crypto import last4, mask_from_last4
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, SellerLegalEntity, TaxRegimeChange
from app.modules.tax.policy_service import current_availability
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.tenant_tax_service import TenantTaxService

KINDS = ("activation", "regime_change")
BLOCKING_QUOTE_STATUSES = (
    TaxQuoteStatus.NEEDS_EVIDENCE, TaxQuoteStatus.UNSUPPORTED, TaxQuoteStatus.STALE,
    TaxQuoteStatus.PROVIDER_UNAVAILABLE, TaxQuoteStatus.REVIEW_REQUIRED,
)
EXPIRY_WINDOW_DAYS = 30


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _org_name(db: Session, organization_id: int) -> Optional[str]:
    org = db.get(Organization, organization_id)
    return (org.display_name or org.organization_name) if org else None


def _entity_view(entity: Optional[SellerLegalEntity]) -> dict:
    return {"legal_name": entity.legal_name if entity else None,
            "country_code": entity.country_code if entity else None}


def _gates(availability) -> Optional[dict]:
    if availability is None:
        return None
    return {name: (g or {}).get("status") for name, g in (availability.gates or {}).items()}


def _registration_view(reg: Optional[EntityTaxRegistration]) -> Optional[dict]:
    if reg is None:
        return None
    return {
        "registration_number": mask_from_last4(reg.registration_number_last4 or last4(reg.registration_number)),
        "status": reg.status.name, "verification_status": reg.verification_status.name,
        "valid_from": _iso(reg.valid_from), "valid_to": _iso(reg.valid_to),
        "verified_at": _iso(reg.verified_at),
    }


def activation_view(db: Session, row: EntityTaxActivation) -> dict:
    """The redacted activation: only the guide's 'can see' fields."""
    availability = current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    return {
        "kind": "activation", "id": row.id, "status": row.status.name,
        "organization_name": _org_name(db, row.organization_id),
        "seller_entity": _entity_view(entity),
        "market": {
            "jurisdiction_code": row.jurisdiction.code if row.jurisdiction else None,
            "tax_type": row.tax_type.code if row.tax_type else None,
            "transaction_class": row.transaction_class.name, "mode": row.mode.name,
            "effective_from": _iso(row.effective_from), "effective_to": _iso(row.effective_to),
        },
        "registration": _registration_view(row.registration if row.registration_id else None),
        "legal_basis": ({"valid_from": _iso(row.legal_basis.valid_from), "valid_to": _iso(row.legal_basis.valid_to),
                         "status": row.legal_basis.status.name} if row.legal_basis_id and row.legal_basis else None),
        "market_published": availability is not None,
        "market_gates": _gates(availability),
        "proposed_by": row.proposed_by, "proposed_at": _iso(row.created_at),
        "decision_reason": row.decision_reason, "decided_at": _iso(row.approved_at),
    }


def regime_view(db: Session, row: TaxRegimeChange) -> dict:
    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    return {
        "kind": "regime_change", "id": row.id, "status": row.status.name,
        "organization_name": _org_name(db, row.organization_id),
        "seller_entity": _entity_view(entity),
        "from_regime": row.from_regime, "to_regime": row.to_regime, "reason": row.reason,
        "proposed_by": row.proposed_by, "proposed_at": _iso(row.created_at),
        "decision_reason": row.decision_reason, "decided_at": _iso(row.approved_at),
    }


def _model(kind: str):
    if kind == "activation":
        return EntityTaxActivation
    if kind == "regime_change":
        return TaxRegimeChange
    raise NotFoundException("Approval kind", kind)


def load_proposal(db: Session, kind: str, proposal_id: int):
    """The proposal by id ONLY (no organization filter): the approver has no
    organization, the record names it."""
    row = db.get(_model(kind), proposal_id)
    if row is None:
        raise NotFoundException("Tax proposal", proposal_id)
    return row


def _view(db, kind, row):
    return activation_view(db, row) if kind == "activation" else regime_view(db, row)


def list_pending(db: Session, user) -> list:
    items = []
    for kind in KINDS:
        model = _model(kind)
        for row in db.query(model).filter(model.status == TenantApprovalStatus.PROPOSED).order_by(model.id):
            view = _view(db, kind, row)
            blocked = market_conflict(db, kind, row, user) or (
                "You proposed this change." if row.proposed_by == user.id else None)
            view["can_decide"] = blocked is None
            view["reason_if_not"] = blocked
            items.append(view)
    return items


def get_proposal_view(db: Session, kind: str, proposal_id: int) -> dict:
    return _view(db, kind, load_proposal(db, kind, proposal_id))


def market_conflict(db: Session, kind: str, row, user) -> Optional[str]:
    """Reason the approver may not decide: they authored, submitted or approved
    the market availability this activation depends on."""
    if kind != "activation":
        return None
    availability = current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
    if availability is None:
        return None
    involved = {availability.created_by_user_id, availability.maker_user_id, availability.checker_user_id} - {None}
    if user.id in involved:
        return "You authored or published this market; a different approver must decide tenant proposals for it."
    return None


def decide(db: Session, user, kind: str, proposal_id: int, *, approve: bool, reason: Optional[str],
           before_change=None) -> dict:
    """Run the decision as the tenant service would, for the proposal's own
    organization. `before_change` is the route's MFA step-up hook: it runs after
    the cheap refusals and before any change (verify_step_up commits)."""
    row = load_proposal(db, kind, proposal_id)
    organization_id = row.organization_id
    conflict = market_conflict(db, kind, row, user)
    if conflict:
        raise ForbiddenException(conflict)
    if row.proposed_by is not None and row.proposed_by == user.id:
        raise ForbiddenException("You proposed this change; a different user must approve or reject it.")
    if before_change is not None:
        before_change()
    svc = TenantTaxService(db)
    if kind == "activation":
        decided = svc.decide_activation(organization_id, user.id, proposal_id, approve=approve, reason=reason)
    else:
        decided = svc.decide_regime_change(organization_id, user.id, proposal_id, approve=approve, reason=reason)
    _platform_audit(db, user, kind, decided, organization_id, approve, reason)
    return _view(db, kind, decided)


def _platform_audit(db, user, kind, row, organization_id, approve, reason) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=user.id, action=PlatformAuditAction.TENANT_TAX_DECISION, entity_type=f"tax_{kind}",
        entity_id=row.id, organization_id=organization_id,
        new_values={"status": row.status.name}, metadata={"approve": approve},
        actor_role=user.platform_role.value if user.platform_role else None, reason=reason,
    )
    db.commit()


# ── compliance dashboard: counts only ────────────────────────────────────

def compliance_counts(db: Session, today: Optional[date] = None) -> dict:
    """Per organization: pending tax approvals, registrations expiring within 30
    days, invoice tax quotes blocked. Counts only: no identifiers, no amounts,
    no customer or entity names; the organization name is the only label."""
    today = today or date.today()
    horizon = today + timedelta(days=EXPIRY_WINDOW_DAYS)
    rows: dict[int, dict] = {}

    def bucket(org_id):
        return rows.setdefault(org_id, {"pending_approvals": 0, "registrations_expiring": 0, "invoices_blocked": 0})

    for model in (EntityTaxActivation, TaxRegimeChange):
        for org_id, n in db.query(model.organization_id, func.count(model.id)).filter(
                model.status == TenantApprovalStatus.PROPOSED).group_by(model.organization_id):
            bucket(org_id)["pending_approvals"] += n
    for org_id, n in db.query(EntityTaxRegistration.organization_id, func.count(EntityTaxRegistration.id)).filter(
            EntityTaxRegistration.status == RegistrationStatus.ACTIVE,
            EntityTaxRegistration.valid_to.isnot(None),
            EntityTaxRegistration.valid_to >= today, EntityTaxRegistration.valid_to <= horizon,
    ).group_by(EntityTaxRegistration.organization_id):
        bucket(org_id)["registrations_expiring"] += n
    for org_id, n in db.query(TaxQuote.organization_id, func.count(TaxQuote.id)).filter(
            TaxQuote.document_type == "invoice", TaxQuote.status.in_(BLOCKING_QUOTE_STATUSES),
    ).group_by(TaxQuote.organization_id):
        bucket(org_id)["invoices_blocked"] += n

    items = [{"organization_id": org_id, "organization_name": _org_name(db, org_id), **counts}
             for org_id, counts in sorted(rows.items())]
    totals = {k: sum(i[k] for i in items) for k in ("pending_approvals", "registrations_expiring", "invoices_blocked")}
    return {"as_of": today.isoformat(), "expiry_window_days": EXPIRY_WINDOW_DAYS, "totals": totals, "items": items}
