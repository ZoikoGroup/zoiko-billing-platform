"""Item 232 (29 Dec 2026): standard sale-type requests approved by policy. OFF everywhere until the Tax Lead decides.

One rollout flag per country (tax_policy_approval.GB, .AU); switching it on needs two platform administrators, like every
other flag. While it is on, a request is approved without a person only when ALL of these hold: the sale type is one the
country setup offers, its market is Active and not paused, the registration is in force on the start date, the start date is
not in the past, the organization has had no rejected or reversed request in the last 90 days, and every check a person's
approval runs passes. Anything else waits for a person, as today. The organization's own Finance Approver step, where it
applies, still comes first, and the move to governed tax is never approved here.

Such an approval has no approver: the reason says "Approved by policy" with the market, and Zoiko can reverse it."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.tax.enums import PlatformVersionStatus, TaxOperatingMode, TenantApprovalStatus
from app.modules.tax.models import EntityTaxActivation as Act

logger = logging.getLogger("zoiko_billing")
PREFIX = "Approved by policy: "
REVERSED = "Reversed by Zoiko: "
QUIET_DAYS = 90


def _utc(v):
    return v if v is None or v.tzinfo else v.replace(tzinfo=timezone.utc)


def is_on(db: Session, country: Optional[str], organization_id: int) -> bool:
    from app.core import rollout

    key = rollout.POLICY_APPROVAL + (country or "")
    return key in rollout.REGISTRY and rollout.effective(db, key, organization_id)[0] == "on"


def refused_recently(db: Session, organization_id: int, now: Optional[datetime] = None) -> bool:
    """A request of this organization was rejected (by its Finance Approver or by Zoiko) or reversed in the last 90 days."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=QUIET_DAYS)
    for a in db.query(Act).filter(Act.organization_id == organization_id, Act.status == TenantApprovalStatus.REJECTED):
        when = [_utc(v) for v in (a.approved_at, a.tenant_checked_at, a.superseded_at) if v is not None]
        if not when or max(when) >= since:              # a rejection without a date counts: when in doubt, a person decides
            return True
    return False


def why_not(db: Session, row: Act) -> list[str]:
    """Why a person must decide this request. Empty = every condition of the policy holds."""
    from app.modules.tax.country_setup import COUNTRIES
    from app.modules.tax.policy_service import current_availability
    from app.modules.tax.retro_service import legal_today
    from app.modules.tax.tenant_tax_service import TenantTaxService

    out = []
    code = row.jurisdiction.code if row.jurisdiction else None
    cfg = COUNTRIES.get(code or "")
    if cfg is None or row.transaction_class.name not in {s["key"] for s in cfg["sale_types"]}:
        out.append("it is not a standard sale type of a country setup")
    if row.mode != TaxOperatingMode.NATIVE_RULEPACK_APPROVED:
        out.append("it does not use Zoiko's approved rules")
    if row.tenant_check_state not in (None, "approved"):
        out.append("the organization's Finance Approver has not approved it")
    market = current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
    if market is None or market.status != PlatformVersionStatus.ACTIVE or market.mode != TaxOperatingMode.NATIVE_RULEPACK_APPROVED:
        out.append("its market is not active, or is paused")
    if row.effective_from < legal_today(row.jurisdiction.timezone if row.jurisdiction else None):
        out.append("its start date is in the past")
    if row.registration_id is None:
        out.append("it has no tax registration")
    if refused_recently(db, row.organization_id):
        out.append(f"the organization had a rejected or reversed request in the last {QUIET_DAYS} days")
    out += TenantTaxService(db).approval_problems(row)          # includes: the registration is in force on the start date
    return list(dict.fromkeys(out))


def run(db: Session, row: Act) -> bool:
    """Approves the request when its country's policy is on and every condition holds. Never raises: a problem here leaves the
    request waiting for a person."""
    try:
        code = row.jurisdiction.code if row.jurisdiction else None
        if row.status != TenantApprovalStatus.PROPOSED or not is_on(db, code, row.organization_id) or why_not(db, row):
            return False
        from app.modules.tax.policy_service import current_availability
        from app.modules.tax.tenant_tax_service import TenantTaxService

        market = current_availability(db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
        reason = f"{PREFIX}market #{market.id} active, registration in force, checks passed"
        TenantTaxService(db).decide_activation(row.organization_id, None, row.id, approve=True, reason=reason)
        _platform_audit(db, None, row, "approved_by_policy", reason)
        _tell(db, row, True, reason)
        db.commit()
        return True
    except Exception:                                            # noqa: BLE001 - fail closed: a person decides
        db.rollback()
        logger.exception("[policy_approval] activation %s was left for a person", getattr(row, "id", None))
        return False


def is_policy_approval(row: Act) -> bool:
    return row.approved_by is None and (row.decision_reason or "").startswith(PREFIX)


def approved_by_policy(db: Session, limit: int = 100) -> list[Act]:
    """What the policy approved and nobody reversed, newest first."""
    return (db.query(Act).filter(Act.status == TenantApprovalStatus.APPROVED, Act.approved_by.is_(None),
                                 Act.decision_reason.like(f"{PREFIX}%")).order_by(Act.id.desc()).limit(limit).all())


def reverse(db: Session, user, activation_id: int, reason: Optional[str], before_change=None) -> Act:
    """Zoiko's Tenant Tax Approver takes a policy approval back. The company's new governed invoices for that sale type are held
    until a new request is approved by a person. Separation as for any decision."""
    from app.modules.tax.decision_reason import require_decision_reason
    from app.modules.tax import same_person
    from app.modules.tax.tenant_approvals import decision_block

    row = db.get(Act, activation_id)
    if row is None or not is_policy_approval(row):
        raise NotFoundException("Request approved by policy", activation_id)
    if row.status != TenantApprovalStatus.APPROVED:
        raise BadRequestException(f"This request is {row.status.name} already.")
    same_person.refuse(db, "activation", row, user, False)                  # item 391
    if (blocked := decision_block(db, "activation", row, user)) is not None:
        raise ForbiddenException(blocked)
    reason = require_decision_reason(reason, False)
    if before_change is not None:
        before_change()
    # The original decision stays on the record (approved_at is frozen); superseded_at says when it stopped.
    row.status, row.superseded_at = TenantApprovalStatus.REJECTED, datetime.now(timezone.utc)
    row.decision_reason = f"{REVERSED}{reason}"
    db.flush()
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    BillingAuditService(db).log_no_commit(row.organization_id, None, BillingAuditAction.REJECT, "EntityTaxActivation", row.id,
                                          new_values={"status": "REJECTED", "event": "POLICY_APPROVAL_REVERSED", "reason": reason})
    _platform_audit(db, user, row, "policy_approval_reversed", reason)
    _tell(db, row, False, reason)
    db.commit()
    return row


def _platform_audit(db: Session, user, row: Act, event: str, reason: str) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=user.id if user else None, action=PlatformAuditAction.TENANT_TAX_DECISION, entity_type="tax_activation",
        entity_id=row.id, organization_id=row.organization_id, new_values={"status": row.status.name}, metadata={"event": event},
        actor_role=user.platform_role.value if user is not None and user.platform_role else "policy", reason=reason)


def _tell(db: Session, row: Act, approved: bool, reason: str) -> None:
    from app.modules.tax.approval_notices import sale_type_decided

    sale_type_decided(db, row, approved, reason)
