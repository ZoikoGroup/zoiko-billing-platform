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
    role(s), old and new gates.

A user may hold SEVERAL platform roles (21 Dec 2026; table user_platform_roles, the single users.platform_role column
stays as the primary role and the fallback). The server refuses the pairs in ROLE_CONFLICTS (never tax_reviewer with
tax_publisher: one person could then both propose and publish a rate). Per-item maker != checker is untouched (nobody
approves or publishes their own item) and a move to enforce still needs a DIFFERENT platform administrator (compared
by user, so holding more roles never lets one person be both).

Every other role keeps its earlier behaviour (no step-up, no new refusals).
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException
from app.core.people import person_label
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin import owner_bootstrap as ob

SENSITIVE_ROLES = frozenset({
    PlatformRole.TENANT_TAX_APPROVER, PlatformRole.TAX_PUBLISHER, PlatformRole.RELEASE_SIGNATORY,
})

# Roles nobody may give to THEMSELVES (23 Dec 2026). The step-up set above stays as it was; this set is wider on purpose: every
# tax role and every role that can change who else holds a role, see customer data or act as support. A person may still remove
# roles from themselves, and may keep one they already hold.
SELF_ASSIGN_REFUSED = SENSITIVE_ROLES | frozenset({
    PlatformRole.TAX_REVIEWER, PlatformRole.PLATFORM_ADMINISTRATOR, PlatformRole.SECURITY_OPERATOR,
    PlatformRole.SUPPORT_OPERATOR,   # 22 Dec 2026: support access is sensitive too
})


# Pairs of platform roles one user may NOT hold together, with the reason shown on the Platform Roles screen.
ROLE_CONFLICTS = {
    frozenset({PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER}):
        "A tax reviewer proposes rates and a tax publisher approves them. One person holding both could propose and "
        "publish the same rate, so the two roles can never sit on the same user.",
}


class RoleConflict(BadRequestException):
    """409 ROLE_CONFLICT: the requested role set contains a refused pair."""

    def __init__(self, pairs: list):
        from app.core.exceptions import ZoikoException

        text = " ".join(f"{' + '.join(sorted(r.value for r in p))}: {ROLE_CONFLICTS[p]}" for p in pairs)
        ZoikoException.__init__(self, status_code=409, error_code="ROLE_CONFLICT",
                                message=f"These platform roles cannot be held by the same user. {text}")


def conflicts_in(roles) -> list:
    roles = set(roles)
    return [pair for pair in ROLE_CONFLICTS if pair <= roles]


def conflict_matrix() -> list:
    return [{"roles": sorted(r.value for r in pair), "reason": why} for pair, why in ROLE_CONFLICTS.items()]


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


def role_holders(db: Session, roles: list) -> list:
    """[{role, holders: [label]}] in the order asked: active Zoiko staff only, named as staff screens name people."""
    return [{"role": role.value,
             "holders": sorted((person_label(u) for u in db.query(User).filter(
                 User.role == UserRole.SUPER_ADMIN, User.organization_id.is_(None), User.is_active.is_(True),
                 User.holds_platform_role(role))), key=str.lower)}
            for role in roles]


def other_active_approvers(db: Session, target: User) -> int:
    return db.query(User).filter(
        User.role == UserRole.SUPER_ADMIN, User.holds_platform_role(PlatformRole.TENANT_TAX_APPROVER),
        User.is_active.is_(True), User.id != target.id).count()


def other_active_signatories(db: Session, target: User, gate: str) -> int:
    from app.modules.tax.certification_models import ReleaseGate, TaxReleaseSignatoryGate

    return db.query(User).join(TaxReleaseSignatoryGate, TaxReleaseSignatoryGate.user_id == User.id).filter(
        User.role == UserRole.SUPER_ADMIN, User.holds_platform_role(PlatformRole.RELEASE_SIGNATORY),
        User.is_active.is_(True), User.id != target.id, TaxReleaseSignatoryGate.gate == ReleaseGate[gate]).count()


def guard_last_holder(db: Session, target: User, losing=None) -> None:
    """THE shared guard (R2-8). Call it from every path that stops `target` from being an active holder of its
    platform role: a role change, deactivation, suspension, deletion. It raises a 409 when that would leave
    tenant tax proposals with no active tenant_tax_approver (LAST_TENANT_TAX_APPROVER) or a pending sign-off
    with no active release_signatory for its gate (LAST_RELEASE_SIGNATORY). It changes nothing and writes no
    audit row. Any other user or role passes straight through. `losing` = the roles the target is about to lose
    (None = all of them: deactivation, deletion)."""
    if target.role != UserRole.SUPER_ADMIN or not target.is_active:
        return                                  # an inactive holder is already not counted
    lost = set(target.platform_roles) if losing is None else set(losing)
    if PlatformRole.TENANT_TAX_APPROVER in lost and target.has_platform_role(PlatformRole.TENANT_TAX_APPROVER):
        pending = pending_tenant_proposals(db)
        if pending and other_active_approvers(db, target) == 0:
            raise LastApproverBlocked(pending)
    if PlatformRole.RELEASE_SIGNATORY in lost and target.has_platform_role(PlatformRole.RELEASE_SIGNATORY):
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
        "platform_roles": sorted(r.value for r in target.platform_roles),
        "role_conflicts": conflict_matrix(),
        "gates": current_gates(db, target.id) if target.has_platform_role(PlatformRole.RELEASE_SIGNATORY) else [],
        "pending_tenant_proposals": pending_tenant_proposals(db),
        "other_active_tenant_tax_approvers": other_active_approvers(db, target),
    }


def assign(db: Session, actor: User, target: User, new_role: PlatformRole, *, gates: Optional[list] = None,
           reason: Optional[str] = None, step_up=None, owner_self_approve: bool = False) -> dict:
    """Single-role call (kept for the existing endpoint): the user ends up with exactly this one role."""
    return assign_roles(db, actor, target, [new_role], gates=gates, reason=reason, step_up=step_up,
                        owner_self_approve=owner_self_approve)


def assign_roles(db: Session, actor: User, target: User, new_roles: list, *, gates: Optional[list] = None,
                 reason: Optional[str] = None, step_up=None, owner_self_approve: bool = False,
                 step_up_required: bool = False, before_commit=None) -> dict:
    """Set the COMPLETE list of platform roles the target holds. `step_up` is a zero-argument callable that
    verifies a fresh MFA factor (it commits the session, so it runs after validation and before any change).
    step_up_required asks for it even when this change alone would not (a held sensitive grant, an approval);
    before_commit runs after the change and its audit entry, inside the same transaction (role_change_service)."""
    from app.modules.tax.certification_models import ReleaseGate, TaxReleaseSignatoryGate
    from app.modules.auth.models import UserPlatformRole
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    ordered: list = []
    for r in new_roles or []:
        if r not in ordered:
            ordered.append(r)
    if not ordered:
        raise BadRequestException("Choose at least one platform role.")
    new_set = set(ordered)
    old_set = set(target.platform_roles)
    old_primary = target.platform_role
    added, removed = new_set - old_set, old_set - new_set
    touches_sensitive = bool((added | removed) & SENSITIVE_ROLES)
    owner_bootstrap = False

    bad = conflicts_in(new_set)
    if bad:
        raise RoleConflict(bad)
    if gates is not None:
        if PlatformRole.RELEASE_SIGNATORY not in new_set:
            raise BadRequestException("Gates apply only to the release_signatory role.")
        for g in gates:
            if str(g).upper() not in ReleaseGate.__members__:
                raise BadRequestException(f"Unknown gate {g!r}; use G1 to G8.")
    if target.id == actor.id:
        # An account with no platform role at all is a full Platform Administrator (see PlatformRole), so that role is not "new" for it.
        already = old_set or {PlatformRole.PLATFORM_ADMINISTRATOR}
        blocked = (new_set - already) & SELF_ASSIGN_REFUSED
        # Owner bootstrap (22 Dec 2026): the owner, while the only active Platform Administrator, may give themselves a NON-tax
        # role from the refused list after an explicit confirmation, a reason and MFA. Tax roles are never self-granted.
        if blocked and not (blocked & ob.TAX_ROLES) and ob.applies(db, actor):
            if not owner_self_approve:
                raise ob.OwnerConfirmationRequired()
            if step_up is None:
                raise ForbiddenException("Owner self-approval needs an MFA check.")
            if len((reason or "").strip()) < 5:
                raise BadRequestException("Give a reason (at least 5 characters) for approving your own role change.")
            owner_bootstrap = True
            blocked = set()
        if blocked:
            mine = sorted(r.value for r in blocked)
            message = (f"You cannot give yourself the {', '.join(mine)} role. Another platform administrator must assign it to you.")
            PlatformAuditService(db).log_no_commit(
                actor_id=actor.id, actor_role=actor.platform_role.value if actor.platform_role else "super_admin",
                action=PlatformAuditAction.REJECT, entity_type="User", entity_id=target.id,
                old_values={"platform_roles": sorted(r.value for r in old_set)},
                new_values={"platform_roles": sorted(r.value for r in new_set)},
                metadata={"kind": "platform_role_self_assignment_refused", "actor_user_id": actor.id, "target_user_id": target.id,
                          "refused": mine, "requested": sorted(r.value for r in new_set)},
                reason=reason)
            db.commit()                                   # the refusal itself is on the record
            if blocked & ob.TAX_ROLES:
                raise ob.OwnerBootstrapRefused("OWNER_BOOTSTRAP_TAX_ROLE", f"{message} {ob.TAX_ROLE}")
            why = ob.refusal(db, actor)
            if why is not None:
                raise ob.OwnerBootstrapRefused(why.error_code, f"{message} {why.message}")
            raise ForbiddenException(message)
    if removed:
        guard_last_holder(db, target, losing=removed)

    if (touches_sensitive or owner_bootstrap or step_up_required) and step_up is not None:
        step_up()

    had_signatory = PlatformRole.RELEASE_SIGNATORY in old_set
    old_gates = current_gates(db, target.id) if had_signatory else []
    primary = old_primary if old_primary in new_set else ordered[0]
    target.platform_role = primary
    for link in list(target.platform_role_links):
        if link.platform_role not in new_set:
            db.delete(link)
    have = {link.platform_role for link in target.platform_role_links}
    for r in ordered:
        if r not in have:
            db.add(UserPlatformRole(user_id=target.id, platform_role=r, assigned_by=actor.id))
    new_gates = old_gates if PlatformRole.RELEASE_SIGNATORY in new_set else []
    if had_signatory and PlatformRole.RELEASE_SIGNATORY not in new_set:
        db.query(TaxReleaseSignatoryGate).filter(TaxReleaseSignatoryGate.user_id == target.id).delete()
    db.flush()
    db.expire(target, ["platform_role_links"])
    if gates is not None:
        from app.modules.tax import certification_service as cs

        new_gates = sorted({str(g).upper() for g in gates})

    actor_primary = actor.platform_role
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id,
        actor_role=actor_primary.value if actor_primary else "super_admin",
        action=PlatformAuditAction.UPDATE, entity_type="User", entity_id=target.id,
        old_values={"platform_role": old_primary.value if old_primary else None, "gates": old_gates},
        new_values={"platform_role": primary.value, "gates": new_gates},
        metadata={"kind": "platform_role_change", "actor_user_id": actor.id, "target_user_id": target.id,
                  "old_roles": sorted(r.value for r in old_set), "new_roles": sorted(r.value for r in new_set),
                  "added": sorted(r.value for r in added), "removed": sorted(r.value for r in removed),
                  "step_up": bool((touches_sensitive or owner_bootstrap or step_up_required) and step_up is not None),
                  **({"event": ob.EVENT, "owner_bootstrap": True, "sole_platform_administrator": True} if owner_bootstrap else {})},
        reason=reason)
    if before_commit is not None:
        before_commit()
    if gates is not None:
        cs.set_signatory_gates(db, actor, target, new_gates)     # commits roles, audit and gates together
    else:
        db.commit()
    return describe(db, target)
