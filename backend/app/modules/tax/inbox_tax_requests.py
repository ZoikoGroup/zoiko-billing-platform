"""Item 234 (30 Dec 2026): the last four kinds of tax request that only the Finance Approver decides, for the Approvals inbox:
tax provider connections (new, change of mode, resume), a test run next to manual tax, corrections of old records and tax
locations set by hand.

Like the rest of the inbox this lists and dispatches, it is not a second approval engine. Every decision runs in the service
that owns the record, so its rules stay as they are: the maker never decides, a change of mode needs the approver's
authenticator code, a tax location needs its evidence document, a correction runs only while it is switched on.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException
from app.modules.tax.enums import ConnectionStatus, TenantApprovalStatus

GOV = "/billing/tax/governance"
CONNECTION_TYPES = ("provider_connection", "provider_mode_change", "provider_resume")       # three questions about one record
TYPES = CONNECTION_TYPES + ("shadow_run", "remediation_batch", "manual_resolution")
_MODE = {"COMMIT": "Records tax with the provider", "ESTIMATE_ONLY": "Estimates only (nothing is recorded)"}
_ENVIRONMENT = {"SANDBOX": "Test", "PRODUCTION": "Live"}
_KIND = {"OVERCOLLECTION_CREDIT": "Credit notes for tax charged too much", "DUPLICATE_ROWS": "Remove tax lines recorded twice"}


def model_of(item_type: str):
    from app.modules.tax.models import TaxManualResolutionRequest
    from app.modules.tax.provider_models import TaxProviderConnection
    from app.modules.tax.remediation_models import TaxRemediationBatch
    from app.modules.tax.shadow_models import TaxShadowEnrolment

    return {**{t: TaxProviderConnection for t in CONNECTION_TYPES}, "shadow_run": TaxShadowEnrolment,
            "remediation_batch": TaxRemediationBatch, "manual_resolution": TaxManualResolutionRequest}[item_type]


def _company(db: Session, organization_id: int, entity_id: int) -> str:
    from app.modules.tax.models import SellerLegalEntity

    e = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id,
                                           SellerLegalEntity.organization_id == organization_id).first()
    return (e.display_name or e.legal_name) if e is not None else "A company"


def _mode(value: Optional[str]) -> str:
    return _MODE.get(value, str(value or "").replace("_", " ").capitalize())


def _invoices(db: Session, organization_id: int, ids) -> str:
    from app.modules.billing.models import Invoice

    ids = list(ids or [])
    numbers = [n for (n,) in db.query(Invoice.invoice_number).filter(Invoice.organization_id == organization_id,
                                                                     Invoice.id.in_(ids)).order_by(Invoice.id).limit(10)]
    return ", ".join(numbers) + (f" and {len(ids) - len(numbers)} more" if len(ids) > len(numbers) else "")


def _place(db: Session, organization_id: int, address_id: int):
    """(the address in one line, its customer id)"""
    from app.modules.tax.models import CustomerTaxAddress

    a = db.query(CustomerTaxAddress).filter(CustomerTaxAddress.id == address_id,
                                            CustomerTaxAddress.organization_id == organization_id).first()
    if a is None:
        return "", None
    parts = [a.line1, a.city, a.subdivision_code, a.postal_code, a.country_code]
    return ", ".join(p for p in parts if p), a.customer_id


def _districts(codes) -> str:
    return " › ".join(codes or [])


def items(db: Session, organization_id: int, make_item, customer_of) -> list[dict]:
    from app.modules.tax.models import TaxEvidenceFile
    from app.modules.tax.tenant_step_up import step_up_needed

    out: list[dict] = []
    org, proposed = organization_id, TenantApprovalStatus.PROPOSED
    Conn = model_of("provider_connection")
    waiting = ((Conn.status == ConnectionStatus.PROPOSED) | Conn.mode_change_to.isnot(None)
               | ((Conn.status == ConnectionStatus.SUSPENDED) & Conn.resume_requested_by.isnot(None)))
    for c in db.query(Conn).filter(Conn.organization_id == org, waiting).order_by(Conn.id):
        what = f"{_company(db, org, c.seller_entity_id)}, {c.provider_name}"
        env = {"field": "Environment", "old": None, "new": _ENVIRONMENT.get(c.environment.name, c.environment.name)}
        if c.status == ConnectionStatus.PROPOSED:
            out.append(make_item("provider_connection", c.id, "Tax provider connection", what, c.proposed_by, c.created_at, f"{GOV}/providers",
                                 diff=[env, {"field": "Mode", "old": None, "new": _mode(c.mode)}],
                                 consequence="Approving lets this company use the provider for tax. Rejecting closes the request."))
        if c.mode_change_to is not None:
            out.append(make_item("provider_mode_change", c.id, "Change how a tax provider is used", what, c.mode_change_requested_by,
                                 c.mode_change_requested_at, f"{GOV}/providers",
                                 diff=[env, {"field": "Mode", "old": _mode(c.mode), "new": _mode(c.mode_change_to)},
                                       {"field": "Reason given", "old": None, "new": c.mode_change_reason}],
                                 impact="Issued invoices never change.", needs_mfa=step_up_needed(),
                                 consequence="Approving changes the mode at once. Rejecting keeps the mode it has now."))
        if c.status == ConnectionStatus.SUSPENDED and c.resume_requested_by is not None:
            out.append(make_item("provider_resume", c.id, "Use a suspended tax provider again", what, c.resume_requested_by, c.updated_at,
                                 f"{GOV}/providers", diff=[env, {"field": "Suspended because", "old": None, "new": c.suspended_reason}],
                                 consequence="Approving lets tax quotes go to the provider again. Rejecting keeps the connection suspended."))

    Shadow, Batch, Manual = model_of("shadow_run"), model_of("remediation_batch"), model_of("manual_resolution")
    for s in db.query(Shadow).filter(Shadow.organization_id == org, Shadow.status == proposed).order_by(Shadow.id):
        out.append(make_item("shadow_run", s.id, "Test run next to manual tax", _company(db, org, s.seller_entity_id), s.proposed_by,
                             s.created_at, f"{GOV}/shadow", diff=[{"field": "Reason given", "old": None, "new": s.reason}] if s.reason else [],
                             impact="Invoices keep the tax entered by hand.",
                             consequence="Approving starts comparing automatic tax with the tax on new invoices. No invoice changes."))
    for b in db.query(Batch).filter(Batch.organization_id == org, Batch.status == proposed).order_by(Batch.id):
        n = len(b.invoice_ids or [])
        out.append(make_item("remediation_batch", b.id, "Correction of old tax records", _KIND.get(b.kind, b.kind), b.proposed_by, b.created_at,
                             f"{GOV}/remediation", diff=[{"field": f"Invoices ({n})", "old": None, "new": _invoices(db, org, b.invoice_ids)},
                                                         {"field": "Reason given", "old": None, "new": b.reason}],
                             impact="The invoices themselves don't change.",
                             consequence="Approving makes the draft credit notes; each one is then approved on its own."
                             if b.kind == "OVERCOLLECTION_CREDIT" else
                             "Approving removes the repeated lines at once and keeps a copy, so it can be put back."))
    for m in db.query(Manual).filter(Manual.organization_id == org, Manual.status == proposed).order_by(Manual.id):
        address, customer_id = _place(db, org, m.address_id)
        name = db.query(TaxEvidenceFile.filename).filter(TaxEvidenceFile.id == m.evidence_file_id,
                                                         TaxEvidenceFile.organization_id == org).scalar() if m.evidence_file_id else None
        item = make_item("manual_resolution", m.id, "Tax location set by hand", address, m.proposed_by, m.created_at, f"{GOV}/customers",
                         customer=customer_of(db, customer_id),
                         diff=[{"field": "Tax districts", "old": None, "new": _districts(m.jurisdiction_codes)},
                               {"field": "Reason given", "old": None, "new": m.reason},
                               {"field": "Evidence document", "old": None,
                                "new": (name or "Attached") if m.evidence_file_id else "Not attached yet"}],
                         consequence="Approving uses these districts for tax at this address. Rejecting leaves the address without them.")
        if m.evidence_file_id:
            item["evidence_url"] = f"/api/v1/tax/manual-resolutions/{m.id}/evidence"
        else:
            item["warning"] = "The evidence document is not attached yet. It can be approved only after it is attached."
        out.append(item)
    return out


def decided(db: Session, organization_id: int, make_decided, customer_of) -> list[dict]:
    """Who decided what. The connection, test-run and correction records keep only their latest state, so their audit entries are
    read: one connection can be approved, change mode and be resumed, and each decision is its own line."""
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog

    out: list[dict] = []
    org = organization_id
    entity_types = {"TaxProviderConnection": "provider_connection", "TaxShadowEnrolment": "shadow_run", "TaxRemediationBatch": "remediation_batch"}
    logs = db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == org,
                                            BillingAuditLog.entity_type.in_(list(entity_types))).order_by(BillingAuditLog.id).all()
    rows = {name: {r.id: r for r in db.query(model_of(t)).filter(model_of(t).organization_id == org)} if logs else {}
            for name, t in entity_types.items()}
    asked: dict = {}                                              # (record, question) -> who asked last, and when
    for log in logs:
        row, v = rows[log.entity_type].get(log.entity_id), log.new_values or {}
        if row is None:
            continue
        change = v.get("mode_change") or {}
        if log.action not in (BillingAuditAction.APPROVE, BillingAuditAction.REJECT):
            if change.get("event") == "requested":
                asked[(row.id, "mode")] = (log.actor_id, log.timestamp)
            elif v.get("resume_requested"):
                asked[(row.id, "resume")] = (log.actor_id, log.timestamp)
            continue
        type_, by, at, link = entity_types[log.entity_type], row.proposed_by, row.created_at, f"{GOV}/providers"
        if type_ == "provider_connection":
            title, summary = "Tax provider connection", f"{_company(db, org, row.seller_entity_id)}, {row.provider_name}"
            if change:
                type_, title = "provider_mode_change", "Change how a tax provider is used"
                summary += f": {_mode(change.get('to'))}"
                by, at = asked.get((row.id, "mode"), (None, None))
            elif "resumed" in v:
                type_, title = "provider_resume", "Use a suspended tax provider again"
                by, at = asked.get((row.id, "resume"), (None, None))
        elif type_ == "shadow_run":
            title, summary, link = "Test run next to manual tax", _company(db, org, row.seller_entity_id), f"{GOV}/shadow"
        else:
            title, summary, link = "Correction of old tax records", _KIND.get(row.kind, row.kind), f"{GOV}/remediation"
        out.append(make_decided(type_, row.id, title, summary, by, at, "approved" if log.action == BillingAuditAction.APPROVE else "rejected",
                                log.actor_id, log.timestamp, change.get("reason") or v.get("reason") or
                                (row.decision_reason if type_ == "remediation_batch" else None), link, event_key=str(log.id)))
    Manual = model_of("manual_resolution")
    for m in db.query(Manual).filter(Manual.organization_id == org, Manual.approved_by.isnot(None),
                                     Manual.status.in_([TenantApprovalStatus.APPROVED, TenantApprovalStatus.REJECTED])):
        address, customer_id = _place(db, org, m.address_id)
        out.append(make_decided("manual_resolution", m.id, "Tax location set by hand", address, m.proposed_by, m.created_at,
                                "approved" if m.status == TenantApprovalStatus.APPROVED else "rejected", m.approved_by, m.approved_at,
                                m.decision_reason, f"{GOV}/customers", customer=customer_of(db, customer_id)))
    return out


def decide(db: Session, organization_id: int, approver, item_type: str, item_id: int, *, approve: bool, reason: Optional[str],
           code: Optional[str] = None, recovery_code: Optional[str] = None) -> None:
    uid = approver.id
    if item_type in CONNECTION_TYPES:
        from app.modules.tax.connection_service import ProviderConnectionService

        svc = ProviderConnectionService(db)
        if item_type == "provider_connection":
            svc.decide(organization_id, uid, item_id, approve=approve, reason=reason)
        elif item_type == "provider_resume":
            svc.decide_resume(organization_id, uid, item_id, approve=approve, reason=reason)
        elif not approve:
            svc.decide_mode_change(organization_id, uid, item_id, approve=False, reason=reason)
        else:
            # The same order as the provider screen: the maker is refused first, then the code, then the change.
            from app.modules.tax.tenant_step_up import require_tenant_tax_step_up

            svc._checker(svc.get(organization_id, item_id).mode_change_requested_by, uid, "requested this mode change")
            step_up = require_tenant_tax_step_up(db, approver, code, recovery_code)
            svc.decide_mode_change(organization_id, uid, item_id, approve=True, reason=reason, step_up=step_up)
    elif item_type == "shadow_run":
        from app.modules.tax.shadow_service import ShadowEnrolmentService

        ShadowEnrolmentService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "remediation_batch":
        from app.modules.tax.remediation_service import RemediationService

        RemediationService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "manual_resolution":
        from app.modules.tax.address_resolver import ManualResolutionService

        ManualResolutionService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason)
    else:
        raise NotFoundException("Approval item", item_id)
