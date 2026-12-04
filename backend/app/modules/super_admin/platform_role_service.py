"""
modules/super_admin/platform_role_service.py
--------------------------------------------
Assigning a Super Admin's PlatformRole (R2-1). The route needs the
`platform_role.manage` capability (platform_administrator only); the guards
here cover the tax-governance roles, whose misuse would break separation of
duties:

  * tenant_tax_approver, tax_publisher, release_signatory (SENSITIVE_ROLES):
      - cannot be assigned to yourself;
      - granting or removing them needs a fresh MFA step-up (same pattern as
        the tenant tax approver's own decisions: require_tax_step_up);
  * the last active tenant_tax_approver cannot be removed while tenant tax
    proposals (activations, regime changes, legal bases) are PROPOSED and waiting, and the only active
    release_signatory of a gate with a waiting sign-off cannot be removed either. guard_last_holder is the
    one guard for every path (role change, user status, tenant user deactivation, tenant user update);
  * release_signatory carries a per-user list of gates G1-G8; leaving the role
    clears the list;
  * every change writes one platform audit entry: actor, target, old and new
    role, old and new gates.

Every other role keeps its earlier behaviour (no step-up, no new refusals).
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.models import PlatformRole, User, UserRole

SENSITIVE_ROLES = frozenset({
    PlatformRole.TENANT_TAX_APPROVER, PlatformRole.TAX_PUBLISHER, PlatformRole.RELEASE_SIGNATORY,
})


class LastHolderBlocked(BadRequestException):
    """409 with a distinct code per role (LAST_TENANT_TAX_APPROVER, LAST_RELEASE_SIGNATORY)."""

    def __init__(self, code: str, message: str):
        from app.core.exceptions import ZoikoException

        ZoikoException.__init__(self, status_code=409, error_code=code, message=message)


class LastApproverBlocked(LastHolderBlocked):
    def __init__(self, pending: int):
        super().__init__(
            "LAST_TENANT_TAX_APPROVER",
            f"This is the last active tenant tax approver and {pending} tenant tax proposal(s) "
            "(activations, regime changes or legal bases) are waiting for a decision. Assign another tenant tax "
            "approver first, or wait until the proposals are decided.")


class LastReleaseSignatoryBlocked(LastHolderBlocked):
    def __init__(self, gates: list):
        super().__init__(
            "LAST_RELEASE_SIGNATORY",
            "This is the only active release signatory for gate(s) " + ", ".join(gates) + " and a sign-off is "
            "waiting on them. Assign another release signatory to those gates first, or wait until the "
            "sign-offs are done.")


def pending_tenant_proposals(db: Session) -> int:
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation, EntityTaxLegalBasis, TaxRegimeChange

    return sum(db.query(m).filter(m.status == TenantApprovalStatus.PROPOSED).count()
               for m in (EntityTaxActivation, TaxRegimeChange, EntityTaxLegalBasis))


def pending_signoff_gates(db: Session) -> dict:
    """Gates awaiting a signature -> number of waiting items. A waiting item is (a) a gate still NOT_RUN on a
    scope that is moving toward certification (BUILD_READY or TESTED; an INVENTORY scope has not started, a
    BLOCKED/SUSPENDED one is on hold) or (b) a live grandfather exception still missing the G8 signature."""
    from app.modules.tax import certification_service as cs
    from app.modules.tax.certification_models import (
        GateResult, ScopeState, TaxCertificationGate, TaxCertificationGrandfather, TaxCertificationScope)

    out: dict = {}
    rows = (db.query(TaxCertificationGate.gate).join(
        TaxCertificationScope, TaxCertificationScope.id == TaxCertificationGate.scope_id)
        .filter(TaxCertificationGate.result == GateResult.NOT_RUN,
                TaxCertificationScope.state.in_([ScopeState.BUILD_READY, ScopeState.TESTED])).all())
    for (gate,) in rows:
        out[gate.name] = out.get(gate.name, 0) + 1
    now = cs._now()
    for g in db.query(TaxCertificationGrandfather).filter(
            TaxCertificationGrandfather.revoked_at.is_(None),
            TaxCertificationGrandfather.signatory_signed_by.is_(None)):
        if cs._aware(g.expires_at) > now:
            out["G8"] = out.get("G8", 0) + 1
    return out


def other_active_approvers(db: Session, target: User) -> int:
    return db.query(User).filter(
        User.role == UserRole.SUPER_ADMIN, User.platform_role == PlatformRole.TENANT_TAX_APPROVER,
        User.is_active.is_(True), User.id != target.id).count()


def other_active_signatories(db: Session, target: User, gate: str) -> int:
    from app.modules.tax.certification_models import ReleaseGate, TaxReleaseSignatoryGate

    return db.query(User).join(TaxReleaseSignatoryGate, TaxReleaseSignatoryGate.user_id == User.id).filter(
        User.role == UserRole.SUPER_ADMIN, User.platform_role == PlatformRole.RELEASE_SIGNATORY,
        User.is_active.is_(True), User.id != target.id, TaxReleaseSignatoryGate.gate == ReleaseGate[gate]).count()


def guard_last_holder(db: Session, target: User) -> None:
    """THE shared guard (R2-8). Call it from every path that stops `target` from being an active holder of its
    platform role: a role change, deactivation, suspension, deletion. It raises a 409 when that would leave
    tenant tax proposals with no active tenant_tax_approver (LAST_TENANT_TAX_APPROVER) or a pending sign-off
    with no active release_signatory for its gate (LAST_RELEASE_SIGNATORY). It changes nothing and writes no
    audit row. Any other user or role passes straight through."""
    if target.role != UserRole.SUPER_ADMIN or not target.is_active:
        return                                  # an inactive holder is already not counted
    if target.platform_role == PlatformRole.TENANT_TAX_APPROVER:
        pending = pending_tenant_proposals(db)
        if pending and other_active_approvers(db, target) == 0:
            raise LastApproverBlocked(pending)
    elif target.platform_role == PlatformRole.RELEASE_SIGNATORY:
        waiting = pending_signoff_gates(db)
        if waiting:
            mine = set(current_gates(db, target.id))
            stuck = sorted(g for g in waiting if g in mine and other_active_signatories(db, target, g) == 0)
            if stuck:
                raise LastReleaseSignatoryBlocked(stuck)


def current_gates(db: Session, user_id: int) -> list:
    from app.modules.tax import certification_service as cs

    return cs.assigned_gates(db, user_id)


def describe(db: Session, target: User) -> dict:
    return {
        "user_id": target.id, "email": target.email,
        "platform_role": target.platform_role.value if target.platform_role else None,
        "gates": current_gates(db, target.id) if target.platform_role == PlatformRole.RELEASE_SIGNATORY else [],
        "pending_tenant_proposals": pending_tenant_proposals(db),
        "other_active_tenant_tax_approvers": other_active_approvers(db, target),
    }


def assign(db: Session, actor: User, target: User, new_role: PlatformRole, *, gates: Optional[list] = None,
           reason: Optional[str] = None, step_up=None) -> dict:
    """`step_up` is a zero-argument callable that verifies a fresh MFA factor
    (it commits the session, so it runs after validation and before any change)."""
    from app.modules.tax.certification_models import TaxReleaseSignatoryGate
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    old_role = target.platform_role
    touches_sensitive = new_role in SENSITIVE_ROLES or (old_role in SENSITIVE_ROLES and old_role != new_role)

    if gates is not None:
        from app.modules.tax.certification_models import ReleaseGate

        if new_role != PlatformRole.RELEASE_SIGNATORY:
            raise BadRequestException("Gates apply only to the release_signatory role.")
        for g in gates:
            if str(g).upper() not in ReleaseGate.__members__:
                raise BadRequestException(f"Unknown gate {g!r}; use G1 to G8.")
    if target.id == actor.id and new_role in SENSITIVE_ROLES:
        raise ForbiddenException(
            f"You cannot assign the {new_role.value} role to yourself. Another platform administrator must do it.")
    if new_role != old_role:
        guard_last_holder(db, target)

    if touches_sensitive and step_up is not None:
        step_up()

    old_gates = current_gates(db, target.id) if old_role == PlatformRole.RELEASE_SIGNATORY else []
    target.platform_role = new_role
    new_gates = old_gates if new_role == PlatformRole.RELEASE_SIGNATORY else []
    if old_role == PlatformRole.RELEASE_SIGNATORY and new_role != old_role:
        db.query(TaxReleaseSignatoryGate).filter(TaxReleaseSignatoryGate.user_id == target.id).delete()
    db.flush()
    if gates is not None:
        from app.modules.tax import certification_service as cs

        new_gates = sorted({str(g).upper() for g in gates})

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id,
        actor_role=actor.platform_role.value if actor.platform_role else "super_admin",
        action=PlatformAuditAction.UPDATE, entity_type="User", entity_id=target.id,
        old_values={"platform_role": old_role.value if old_role else None, "gates": old_gates},
        new_values={"platform_role": new_role.value, "gates": new_gates},
        metadata={"kind": "platform_role_change", "actor_user_id": actor.id, "target_user_id": target.id,
                  "step_up": bool(touches_sensitive and step_up is not None)},
        reason=reason)
    if gates is not None:
        cs.set_signatory_gates(db, actor, target, new_gates)     # commits role, audit and gates together
    else:
        db.commit()
    return describe(db, target)
