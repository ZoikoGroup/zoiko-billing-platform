"""Super Admin: what the role-alignment rules would refuse (15 Dec 2026).

GET /api/super-admin/role-alignment/would-refuse   governance.read

Counts only (tenant, action, role, day): no names, amounts or document data. Shows the current ROLE_ALIGNMENT_MODE
and, per tenant and action, how many requests the aligned rule would have refused while the mode was `audit`.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.capabilities import require_capability
from app.config import settings
from app.core.role_alignment import RoleAlignmentEvent, current_mode
from app.database import get_db
from app.modules.organizations.models import Organization

router = APIRouter(prefix="/api/super-admin/role-alignment", tags=["Super Admin"])

ACTION_LABELS = {
    "stripe_connect.manage": "Connect, sync or disconnect Stripe",
    "stripe_webhook.replay": "Replay a Stripe webhook event",
    "provider_credentials.manage": "Set or revoke tax provider credentials",
    "accounting_export.use": "Use the accounting export",
    "payout_reconciliation.manage": "View or run payout reconciliation",
    "tax_registration.write": "Record or update a tax registration",
    "tax_activation.propose": "Propose or withdraw a tax activation",
    "customer.hard_delete": "Permanently delete customers",
    "product.bulk_delete": "Bulk-archive products",
    "invoice.bulk_delete_drafts": "Bulk-delete draft invoices",
    "legal_basis.propose": "Propose or withdraw a tax legal basis",
    "tax_registration.checker": "New or changed registration waits for the Finance Approver",   # always on since 30 Dec 2026: old counts only
    "tax_activation.checker": "Activation request waits for the Finance Approver",
    "debit_note.approval": "Debit note waits for the Finance Approver",
    "tax_adjustment.approval": "Tax adjustment waits for the Finance Approver",
    "export_setup.approval": "Export setup, correction or redrive waits for the Finance Approver",
    "org_users.last_admin_guard": "The last active Org Admin cannot be changed or deactivated",
    "tenant_period_close": "A document dated in a closed tenant period moves to the next open period",
    "approval_threshold.apply": "A document below the approved limit skips approval",
}
# Rules that HOLD something for a second person rather than refuse a role: the report counts "would hold".
HOLD_ACTIONS = {"tax_registration.checker", "tax_activation.checker", "debit_note.approval", "tax_adjustment.approval",
                "export_setup.approval"}
# Counted as "would change" rather than "would refuse": redirected documents and documents that would skip approval.
CHANGE_ACTIONS = {"tenant_period_close": "would_redirect", "approval_threshold.apply": "would_skip_approval"}


@router.get("/would-refuse", summary="Requests the aligned role rules would refuse, per tenant and action",
            dependencies=[Depends(require_capability("governance.read"))])
def would_refuse(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)):
    since = date.today() - timedelta(days=days)
    rows = (db.query(RoleAlignmentEvent.organization_id, RoleAlignmentEvent.action, RoleAlignmentEvent.role,
                     func.sum(RoleAlignmentEvent.would_refuse_count), func.max(RoleAlignmentEvent.last_seen))
            .filter(RoleAlignmentEvent.day >= since)
            .group_by(RoleAlignmentEvent.organization_id, RoleAlignmentEvent.action, RoleAlignmentEvent.role)
            .order_by(RoleAlignmentEvent.organization_id, RoleAlignmentEvent.action).all())
    names = {oid: (name, code) for oid, name, code in db.query(
        Organization.id, Organization.organization_name, Organization.organization_code).all()}
    items = [{
        "organization_id": oid,
        "organization": (names.get(oid) or ("(unknown)", ""))[0],
        "organization_code": (names.get(oid) or ("", ""))[1],
        "action": action,
        "action_label": ACTION_LABELS.get(action, action),
        "role": role,
        "would_refuse": int(total or 0),
        "kind": "would_hold" if action in HOLD_ACTIONS else CHANGE_ACTIONS.get(action, "would_refuse"),
        "last_seen": last.isoformat() if last else None,
    } for oid, action, role, total, last in rows]
    # Impact view for the checker rule: tenants that have no active Finance Approver user today.
    from app.modules.auth.models import User, UserRole

    with_fa = {oid for (oid,) in db.query(User.organization_id).filter(
        User.role == UserRole.FINANCE_APPROVER, User.is_active == True).distinct()}  # noqa: E712
    without_fa = [{"organization_id": oid, "organization": name, "organization_code": code}
                  for oid, name, code in db.query(Organization.id, Organization.organization_name, Organization.organization_code)
                  .order_by(Organization.id).all() if oid not in with_fa]
    by_action: dict = {}
    for i in items:
        by_action[i["action"]] = by_action.get(i["action"], 0) + i["would_refuse"]
    return {
        "mode": current_mode(),
        "modes_by_action": {a: current_mode(a) for a in ACTION_LABELS},
        "action_labels": dict(ACTION_LABELS),
        "overrides": dict(getattr(settings, "ROLE_ALIGNMENT_MODES", None) or {}),
        "days": days,
        "totals_by_action": [{"action": a, "action_label": ACTION_LABELS.get(a, a), "would_refuse": n}
                             for a, n in sorted(by_action.items())],
        "items": items,
        "tenants_without_finance_approver": without_fa,
        "note": "Counted only while an action's mode is 'audit'. Nothing is refused or held until its mode is 'enforce'. Each action has its own mode (ROLE_ALIGNMENT_MODES), falling back to ROLE_ALIGNMENT_MODE.",
    }
