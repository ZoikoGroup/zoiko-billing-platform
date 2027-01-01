"""
app/modules/tax/tenant_approvals.py
-----------------------------------
Tenant tax approvals by Zoiko's Tenant Tax Approver (P0-9, TAX_ROLES_GUIDE.md
"Design change from the spec").

Scope: tax activations, tax regime changes, legal bases for collecting
without a registration (R2-3; before that the tenant Finance Approver decided
legal bases) and e-invoice obligations (R2-14, D-R2-a; before that a tenant
maker-checker). The approver is a Super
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
from app.modules.tax import same_person
from app.modules.tax.decision_reason import DECISION_REASON_MIN, require_decision_reason  # noqa: F401
from app.modules.tax.einvoice_models import EInvoiceObligation
from app.modules.tax.enums import RegistrationStatus, TaxQuoteStatus, TenantApprovalStatus
from app.modules.tax.identifier_crypto import last4, mask_from_last4
from app.modules.tax.models import (
    EntityTaxActivation, EntityTaxLegalBasis, EntityTaxRegistration, SellerLegalEntity, TaxRegimeChange,
)
from app.modules.tax.policy_service import current_availability
from app.modules.tax.quote_models import TaxQuote
from app.modules.tax.tenant_tax_service import TenantTaxService

KINDS = ("activation", "regime_change", "legal_basis", "einvoice_obligation")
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


def _gate_details(availability) -> Optional[dict]:
    """The seven launch gates with their evidence reference, for the staff card (item 56). Platform records, no tenant data."""
    if availability is None:
        return None
    return {name: {"status": (g or {}).get("status"), "evidence_ref": (g or {}).get("evidence_ref") or None,
                   "notes": (g or {}).get("notes") or None} for name, g in (availability.gates or {}).items()}


APPROVED_BY_LABEL = {
    "finance_approver": "Finance Approver", "org_admin": "Another Org Admin",
    "single_user_self_approved": "SINGLE_USER_SELF_APPROVED (the only Org Admin approved their own entry)",
    "no_check": "No tenant check (recorded while the organization had no Finance Approver)",
    "not_switched_on": "No tenant check (the Finance Approver check for tax numbers was not switched on when this was recorded)",
    "waiting": "Waiting for the organization's check", "rejected": "Rejected by the organization",
}


def _no_check(db: Session, reg: EntityTaxRegistration) -> str:
    """Why nobody in the organization checked this registration (item 212): it had no Finance Approver then, or it had one and
    the check was not switched on. New records say which; for older ones, a Finance Approver account that already existed."""
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog

    created = db.query(BillingAuditLog).filter(
        BillingAuditLog.organization_id == reg.organization_id, BillingAuditLog.entity_type == "EntityTaxRegistration",
        BillingAuditLog.entity_id == reg.id, BillingAuditLog.action == BillingAuditAction.CREATE).first()
    known = ((created.new_values if created else None) or {}).get("finance_approver_at_request")
    if known is None:
        known = db.query(User.id).filter(User.organization_id == reg.organization_id, User.role == UserRole.FINANCE_APPROVER,
                                         User.created_at <= reg.created_at).first() is not None
    return "not_switched_on" if known else "no_check"


def registration_approved_by(reg: EntityTaxRegistration) -> dict:
    """Who approved this registration inside the tenant: a Finance Approver, another Org Admin (no Finance Approver), the
    only Org Admin approving their own entry (SINGLE_USER_SELF_APPROVED), or nobody (no check applied). No names: this
    screen is redacted."""
    from sqlalchemy.orm import object_session

    from app.modules.billing.models import BillingAuditLog

    state = reg.check_state
    if state == "pending":
        how = "waiting"
    elif state == "rejected":
        how = "rejected"
    elif state != "approved" or reg.checked_by is None:
        db = object_session(reg)
        how = _no_check(db, reg) if db is not None else "no_check"
    else:
        db = object_session(reg)
        rows = db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == reg.organization_id,
                                                BillingAuditLog.entity_type == "EntityTaxRegistration",
                                                BillingAuditLog.entity_id == reg.id).order_by(BillingAuditLog.id.desc()).all()
        if any((r.changes or {}).get("event") == "SINGLE_USER_SELF_APPROVED" for r in rows):
            how = "single_user_self_approved"
        else:
            role = next(((r.new_values or {}).get("approved_by_role") for r in rows if (r.new_values or {}).get("approved_by_role")), None)
            if role is None:
                from app.modules.auth.models import User

                u = db.get(User, reg.checked_by)
                role = getattr(getattr(u, "role", None), "value", None)
            how = "finance_approver" if role == "finance_approver" else "org_admin"
    return {"how": how, "label": APPROVED_BY_LABEL[how]}


def _registration_view(reg: Optional[EntityTaxRegistration]) -> Optional[dict]:
    if reg is None:
        return None
    return {"approved_by": registration_approved_by(reg),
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
        "registrations": [_registration_view(r) for r in db.query(EntityTaxRegistration).filter(
            EntityTaxRegistration.organization_id == row.organization_id,
            EntityTaxRegistration.seller_entity_id == row.seller_entity_id,
            EntityTaxRegistration.jurisdiction_id == row.jurisdiction_id).order_by(EntityTaxRegistration.id)],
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


def legal_basis_view(db: Session, row: EntityTaxLegalBasis) -> dict:
    """The redacted legal basis (R2-3): who, where, the basis text the approver
    has to judge, dates, who proposed. The evidence reference and the attached
    evidence file stay with the tenant (only whether a document is attached is
    shown); no registration data, customers or invoices."""
    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    jurisdiction = db.get(TaxJurisdiction, row.jurisdiction_id)
    tax_type = db.get(TaxTypeDefinition, row.tax_type_id)
    return {
        "kind": "legal_basis", "id": row.id, "status": row.status.name,
        "organization_name": _org_name(db, row.organization_id),
        "seller_entity": _entity_view(entity),
        "market": {"jurisdiction_code": jurisdiction.code if jurisdiction else None,
                   "tax_type": tax_type.code if tax_type else None,
                   "effective_from": _iso(row.valid_from), "effective_to": _iso(row.valid_to)},
        "legal_basis": row.legal_basis,
        "evidence_attached": row.evidence_file_id is not None,
        "replaces_id": row.predecessor_id,
        "proposed_by": row.recorded_by, "proposed_at": _iso(row.created_at),
        "decision_reason": row.decision_reason, "decided_at": _iso(row.approved_at),
    }


def einvoice_obligation_view(db: Session, row: EInvoiceObligation) -> dict:
    """Redacted e-invoice obligation (R2-14): who, which entity, dates, covered
    document types, who proposed. The turnover evidence reference is not shown
    here; the approver fetches it through the audited evidence view (D-R2-b)."""
    entity = db.get(SellerLegalEntity, row.seller_entity_id)
    return {
        "kind": "einvoice_obligation", "id": row.id, "status": row.status.name,
        "organization_name": _org_name(db, row.organization_id),
        "seller_entity": _entity_view(entity),
        "effective_from": _iso(row.effective_from), "effective_to": _iso(row.effective_to),
        "document_types": list(row.document_types or []),
        "evidence_attached": bool((row.turnover_evidence_ref or "").strip()),
        "proposed_by": row.proposed_by, "proposed_at": _iso(row.created_at),
        "decision_reason": row.decision_reason, "decided_at": _iso(row.approved_at),
    }


def _model(kind: str):
    if kind == "einvoice_obligation":
        return EInvoiceObligation
    if kind == "activation":
        return EntityTaxActivation
    if kind == "regime_change":
        return TaxRegimeChange
    if kind == "legal_basis":
        return EntityTaxLegalBasis
    raise NotFoundException("Approval kind", kind)


def load_proposal(db: Session, kind: str, proposal_id: int):
    """The proposal by id ONLY (no organization filter): the approver has no
    organization, the record names it."""
    row = db.get(_model(kind), proposal_id)
    if row is None:
        raise NotFoundException("Tax proposal", proposal_id)
    return row


def _proposer(row) -> Optional[int]:
    return row.recorded_by if isinstance(row, EntityTaxLegalBasis) else row.proposed_by


def _view(db, kind, row):
    if kind == "activation":
        return activation_view(db, row)
    if kind == "legal_basis":
        return legal_basis_view(db, row)
    if kind == "einvoice_obligation":
        return einvoice_obligation_view(db, row)
    return regime_view(db, row)


_TENANT_ROLE_WORDS = {"org_admin": "org admin", "billing_admin": "billing admin", "finance_approver": "Finance Approver",
                      "auditor": "auditor"}


def proposer_label(db: Session, user_id: Optional[int], organization_name: Optional[str]) -> Optional[str]:
    """ "Name (email), ORG org admin": who asked, for the staff screen (item 55)."""
    from app.core.people import person_label
    from app.modules.auth.models import User

    user = db.get(User, user_id) if user_id else None
    if user is None:
        return None
    words = _TENANT_ROLE_WORDS.get(getattr(user.role, "value", None))
    return f"{person_label(user)}, {organization_name or 'organization'} {words}" if words else person_label(user)


def _availability_of(db: Session, kind: str, row):
    return (current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
            if kind == "activation" else None)


def _market_people(db: Session, availability) -> Optional[dict]:
    """Who drafted, submitted and published the market this activation depends on (the people who may not decide it)."""
    from app.core.people import person_label
    from app.modules.auth.models import User

    if availability is None:
        return None
    publisher = availability.publisher_user_id or availability.checker_user_id
    return {key: person_label(db.get(User, uid)) if uid else None
            for key, uid in (("drafted_by", availability.created_by_user_id), ("submitted_by", availability.maker_user_id),
                             ("published_by", publisher))}


def active_approvers(db: Session) -> list:
    from app.modules.auth.models import PlatformRole, User, UserRole

    return db.query(User).filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True),
                                 User.holds_platform_role(PlatformRole.TENANT_TAX_APPROVER)).order_by(User.email).all()


def _staff_facts(db: Session, kind: str, row, view: dict, approvers: list) -> dict:
    """Staff-only additions to the redacted view: who asked, who made the market, its gates, and who can decide. Read-only,
    and built from the same checks `decide` runs, so the list never promises what the server would refuse."""
    availability = _availability_of(db, kind, row)
    eligible = [u for u in approvers if decision_block(db, kind, row, u) is None]
    return {
        "proposed_by_label": proposer_label(db, _proposer(row), view.get("organization_name")),
        "market_people": _market_people(db, availability),
        "market_gate_details": _gate_details(availability),
        "who_can_decide": {"role": "Tenant Tax Approver", "emails": [u.email for u in eligible]},
    }


def decision_block(db: Session, kind: str, row, user) -> Optional[str]:
    """Why this approver may not decide this proposal, or None."""
    return (same_person.problem(db, kind, row, user) or market_conflict(db, kind, row, user)      # item 391, then item 64
            or ("You proposed this change." if _proposer(row) == user.id else None))


def list_pending(db: Session, user) -> list:
    items = []
    approvers = active_approvers(db)
    for kind in KINDS:
        model = _model(kind)
        for row in db.query(model).filter(model.status == TenantApprovalStatus.PROPOSED).order_by(model.id):
            view = _view(db, kind, row)
            blocked = decision_block(db, kind, row, user)
            view.update(_staff_facts(db, kind, row, view, approvers))
            view["can_decide"] = blocked is None
            view["reason_if_not"] = blocked
            part = market_part(_availability_of(db, kind, row), user.id)              # item 166: display only
            view["not_you"] = f"you {part} this market" if part else same_person.NOT_YOU.get(blocked, "you made this request") if blocked else None
            items.append(view)
    return items


def get_proposal_view(db: Session, kind: str, proposal_id: int) -> dict:
    return _view(db, kind, load_proposal(db, kind, proposal_id))


def market_part(availability, user_id: int) -> Optional[str]:
    """What this person did to the market: "drafted and submitted", "published"… None when they had no part in it."""
    if availability is None:
        return None
    did = [word for word, who in (("drafted", availability.created_by_user_id), ("submitted", availability.maker_user_id),
                                  ("approved", availability.checker_user_id), ("published", availability.publisher_user_id))
           if who is not None and who == user_id]
    return " and ".join(filter(None, (", ".join(did[:-1]), did[-1]))) if did else None


def market_conflict(db: Session, kind: str, row, user) -> Optional[str]:
    """Reason the approver may not decide: they authored, submitted or approved
    the market availability this activation depends on."""
    if kind != "activation":
        return None
    availability = current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
    if market_part(availability, user.id):
        return "You authored or published this market; a different approver must decide tenant proposals for it."
    return None


def move_conflict(db: Session, move, user) -> Optional[str]:
    """Item 236: the same separation for a company's move to automatic tax. Whoever drafted, submitted, approved or published a
    market that is active in the company's country may not confirm or decline it. Names who can. Item 391: nor may whoever
    asked for or approved it in the organization."""
    if (why := same_person.problem(db, same_person.MOVE, move, user)) is not None:
        return why
    part = _part_in_country(db, move.seller_entity_id, user.id)
    if part is None:
        return None
    able = [u.email for u in active_approvers(db) if u.id != user.id and _part_in_country(db, move.seller_entity_id, u.id) is None
            and same_person.problem(db, same_person.MOVE, move, u) is None]
    who = f"It can be confirmed by {', '.join(able)}." if able else "Nobody can confirm it yet: name a Tenant Tax Approver who had no part in this country's markets."
    return f"You {part} an active market of this country, so a different approver must decide the move. {who}"


def _part_in_country(db: Session, seller_entity_id: int, user_id: int) -> Optional[str]:
    from app.modules.tax.enums import PlatformVersionStatus
    from app.modules.tax.models import SellerLegalEntity
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as M
    from app.modules.tax.registry_models import TaxJurisdiction as J

    entity = db.get(SellerLegalEntity, seller_entity_id)
    if entity is None or not entity.country_code:
        return None
    rows = db.query(M).join(J, J.id == M.jurisdiction_id).filter(M.status == PlatformVersionStatus.ACTIVE,
                                                                J.country_code == entity.country_code).order_by(M.id)
    return next(filter(None, (market_part(m, user_id) for m in rows)), None)


def decide(db: Session, user, kind: str, proposal_id: int, *, approve: bool, reason: Optional[str],
           before_change=None) -> dict:
    """Run the decision as the tenant service would, for the proposal's own
    organization. `before_change` is the route's MFA step-up hook: it runs after
    the cheap refusals and before any change (verify_step_up commits)."""
    row = load_proposal(db, kind, proposal_id)
    organization_id = row.organization_id
    same_person.refuse(db, kind, row, user, approve)                        # item 391
    conflict = market_conflict(db, kind, row, user)
    if conflict:
        raise ForbiddenException(conflict)
    if _proposer(row) is not None and _proposer(row) == user.id:
        raise ForbiddenException("You proposed this change; a different user must approve or reject it.")
    if kind == "activation" and row.tenant_check_state in ("pending", "rejected"):
        # The tenant's Finance Approver decides first. If the tenant no longer has one, today's flow applies.
        from app.core.role_alignment import tenant_has_finance_approver

        if tenant_has_finance_approver(db, organization_id):
            raise ForbiddenException("The organization's Finance Approver has not approved this activation yet.")
    reason = require_decision_reason(reason, approve)
    if before_change is not None:
        before_change()
    svc = TenantTaxService(db)
    if kind == "activation":
        decided = svc.decide_activation(organization_id, user.id, proposal_id, approve=approve, reason=reason)
        from app.modules.tax.approval_notices import sale_type_decided

        sale_type_decided(db, decided, approve, reason)
    elif kind == "legal_basis":
        decided = svc.decide_legal_basis(organization_id, user.id, proposal_id, approve=approve, reason=reason)
    elif kind == "einvoice_obligation":
        from app.modules.billing.models import BillingAuditAction
        from app.modules.billing.services.audit_service import BillingAuditService
        from app.modules.tax.einvoice_service import EInvoiceService

        decided = EInvoiceService(db).decide_obligation(organization_id, user.id, proposal_id, approve=approve,
                                                        reason=reason)
        BillingAuditService(db).log(      # tenant-visible log: the organization's admins see who decided
            organization_id, user.id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
            "EInvoiceObligation", decided.id, new_values={"status": decided.status.name})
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

    for model in (EntityTaxActivation, TaxRegimeChange, EntityTaxLegalBasis, EInvoiceObligation):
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
    from app.modules.tax.certification_service import grandfather_counts

    return {"as_of": today.isoformat(), "expiry_window_days": EXPIRY_WINDOW_DAYS, "totals": totals, "items": items,
            "grandfathered": grandfather_counts(db)}     # R2-2: platform-level counts of signed exceptions


# -- D-R2-b: audited, view-only evidence while a proposal is pending ----------

EVIDENCE_KINDS = ("activation", "legal_basis", "einvoice_obligation")


def _evidence_sources(db: Session, kind: str, row) -> list:
    """(label, evidence_ref, evidence_file_id) for what backs this proposal."""
    if kind == "legal_basis":
        return [("legal_basis", row.evidence_ref, row.evidence_file_id)]
    if kind == "einvoice_obligation":
        return [("turnover_evidence", row.turnover_evidence_ref, None)]
    sources = []
    if row.registration_id and row.registration is not None:
        sources.append(("registration", row.registration.evidence_ref, row.registration.evidence_file_id))
    if row.legal_basis_id and row.legal_basis is not None:
        sources.append(("legal_basis", row.legal_basis.evidence_ref, row.legal_basis.evidence_file_id))
    return sources


def _pending_for_evidence(db: Session, kind: str, proposal_id: int):
    """Evidence is visible only while the proposal is PROPOSED; afterwards (or for a
    kind without evidence) the answer is the same 404 as an unknown id."""
    if kind not in EVIDENCE_KINDS:
        raise NotFoundException("Evidence", proposal_id)
    row = load_proposal(db, kind, proposal_id)
    if row.status != TenantApprovalStatus.PROPOSED:
        raise NotFoundException("Evidence", proposal_id)
    return row


def _audit_evidence_view(db: Session, user, kind: str, row, what: str) -> None:
    """One platform audit entry per view: who, what, when (the entry's timestamp).
    No evidence content or reference text is written."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=user.id, action=PlatformAuditAction.TENANT_TAX_DECISION, entity_type=f"tax_{kind}_evidence_view",
        entity_id=row.id, organization_id=row.organization_id, metadata={"viewed": what},
        actor_role=user.platform_role.value if user.platform_role else None)
    db.commit()


def evidence_reference_view(db: Session, user, kind: str, proposal_id: int) -> dict:
    row = _pending_for_evidence(db, kind, proposal_id)
    sources = [{"source": label, "evidence_ref": ref, "document_attached": file_id is not None}
               for label, ref, file_id in _evidence_sources(db, kind, row)]
    _audit_evidence_view(db, user, kind, row, "evidence_reference")
    return {"kind": kind, "id": row.id, "status": row.status.name, "sources": sources}


def evidence_document(db: Session, user, kind: str, proposal_id: int, source: Optional[str] = None):
    """The stored supporting document (first source that has one, or the named one)."""
    from app.modules.tax.models import TaxEvidenceFile

    row = _pending_for_evidence(db, kind, proposal_id)
    for label, _ref, file_id in _evidence_sources(db, kind, row):
        if file_id is not None and (source is None or source == label):
            stored = db.get(TaxEvidenceFile, file_id)
            if stored is not None and stored.organization_id == row.organization_id:
                _audit_evidence_view(db, user, kind, row, f"document:{label}")
                return stored
    raise NotFoundException("Evidence", proposal_id)
