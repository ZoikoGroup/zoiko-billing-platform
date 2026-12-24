"""Two-person approval of sensitive platform-role grants (24 Dec 2026, product decision).

A role change needs a second Platform Administrator only when it GRANTS a sensitive role:

  * APPROVAL_ROLES: platform_administrator, tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory (and any change to
    a release signatory's gates), security_operator;
  * granting support_operator, reliability_operator, auditor or finance_readonly, and EVERY removal, applies immediately (audited by
    platform_role_service.assign_roles; its last-administrator / last-tax-approver guards still apply).

A save that mixes both applies the non-sensitive part now and holds the sensitive part as ONE pending request per person. If the
immediate part would leave the person with no role at all (an account with no platform role is a full Platform Administrator), the
roles it removes are kept until the approval and removed then.

The approver is a DIFFERENT active Platform Administrator: never the proposer, never the person who gets the roles. Approving needs a
fresh MFA factor (require_tax_step_up, which follows the MFA setting). Rejecting needs a reason; only the proposer may withdraw. Every
step writes a platform audit entry, which is also what the approvers' notification bell shows; approvers also get an email
(ZB-SEC-020) sent through the background task queue, never inside the request.

Unchanged: no self-granting of these roles (the owner bootstrap still covers the owner's own non-tax role while they are the only
Platform Administrator), the Reviewer + Publisher conflict, the gate checks, and maker != checker on every tax item.
"""
import logging
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.super_admin import owner_bootstrap as ob
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin.role_change_models import APPROVED, PENDING, REJECTED, WITHDRAWN, PlatformRoleChangeRequest

logger = logging.getLogger(__name__)

APPROVAL_ROLES = frozenset({
    PlatformRole.PLATFORM_ADMINISTRATOR, PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER,
    PlatformRole.TENANT_TAX_APPROVER, PlatformRole.RELEASE_SIGNATORY, PlatformRole.SECURITY_OPERATOR,
})
REJECT_MIN_REASON = 5
ENTITY = "PlatformRoleChangeRequest"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _label(user: Optional[User]) -> str:
    if user is None:
        return "a removed account"
    name = " ".join(x for x in (user.first_name, user.last_name) if x).strip()
    return f"{name} ({user.email})" if name else user.email


def _sorted_values(roles) -> list:
    return sorted(getattr(r, "value", r) for r in roles)


def _get(db: Session, request_id: int) -> PlatformRoleChangeRequest:
    req = db.query(PlatformRoleChangeRequest).filter(PlatformRoleChangeRequest.id == request_id).first()
    if req is None:
        raise NotFoundException("Role change", "id")
    return req


def pending_for(db: Session, user_id: int) -> Optional[PlatformRoleChangeRequest]:
    return db.query(PlatformRoleChangeRequest).filter(PlatformRoleChangeRequest.target_user_id == user_id,
                                                      PlatformRoleChangeRequest.status == PENDING).first()


def approvers(db: Session, req: PlatformRoleChangeRequest) -> list:
    """Who may decide: every active Platform Administrator except the proposer and the person who gets the roles."""
    from app.modules.auth import mfa_switch
    from app.modules.auth.mfa_service import is_mfa_enabled

    mfa_off = not mfa_switch.staff_mfa_required()
    out = []
    for u in ob.active_platform_administrators(db):
        if u.id in (req.requested_by, req.target_user_id):
            continue
        out.append({"id": u.id, "name": " ".join(x for x in (u.first_name, u.last_name) if x).strip() or u.email,
                    "email": u.email, "mfa_ready": mfa_off or is_mfa_enabled(db, u.id)})
    return sorted(out, key=lambda a: a["name"].lower())


def view(db: Session, req: PlatformRoleChangeRequest, viewer: Optional[User] = None) -> dict:
    target = db.query(User).filter(User.id == req.target_user_id).first()
    proposer = db.query(User).filter(User.id == req.requested_by).first()
    who = approvers(db, req) if req.status == PENDING else []
    out = {
        "id": req.id, "status": req.status,
        "target_user_id": req.target_user_id, "target_email": target.email if target else None, "target_label": _label(target),
        "grant_roles": list(req.grant_roles or []), "gates": req.gates, "remove_on_approval": list(req.remove_on_approval or []),
        "reason": req.reason,
        "requested_by": req.requested_by, "requested_by_label": _label(proposer),
        "requested_at": req.requested_at.isoformat() if req.requested_at else None,
        "decided_by": req.decided_by, "decided_at": req.decided_at.isoformat() if req.decided_at else None,
        "decision_reason": req.decision_reason,
        "approvers": who,
    }
    if viewer is not None:
        mine = req.requested_by == viewer.id
        out["requested_by_you"] = mine
        out["for_you"] = req.target_user_id == viewer.id
        out["you_can_decide"] = (req.status == PENDING and not mine and req.target_user_id != viewer.id
                                 and ob.is_platform_administrator(viewer))
    return out


def list_changes(db: Session, viewer: User, status: Optional[str] = PENDING) -> list:
    q = db.query(PlatformRoleChangeRequest)
    if status:
        q = q.filter(PlatformRoleChangeRequest.status == status)
    return [view(db, r, viewer) for r in q.order_by(PlatformRoleChangeRequest.requested_at.desc(), PlatformRoleChangeRequest.id.desc())]


def _audit(db: Session, actor: User, action, req: PlatformRoleChangeRequest, *, event: str, reason: Optional[str],
           extra: Optional[dict] = None) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role=actor.platform_role.value if actor.platform_role else "super_admin",
        action=action, entity_type=ENTITY, entity_id=req.id,
        new_values={"grant_roles": list(req.grant_roles or []), "gates": req.gates,
                    "remove_on_approval": list(req.remove_on_approval or []), "status": req.status},
        metadata={"kind": event, "event": event, "request_id": req.id, "target_user_id": req.target_user_id,
                  "requested_by": req.requested_by, **(extra or {})},
        reason=reason)


def _notify_approvers(db: Session, req: PlatformRoleChangeRequest, proposer: User, target: User, background_tasks) -> int:
    """ZB-SEC-020 to each possible approver, queued on the request's background tasks (never sent inside the request). Without a
    background queue (a direct service call) only the audit entry and the bell announce it."""
    if background_tasks is None:
        return 0
    from app.modules.notifications.service import dispatch_email

    summary = describe_change(req)
    queued = 0
    for a in approvers(db, req):
        try:
            dispatch_email(
                template_id="ZB-SEC-020", recipient_email=a["email"],
                context={"recipient_first_name": a["name"].split(" ")[0] or "there", "target_label": _label(target),
                         "change_summary": summary, "proposer_label": _label(proposer),
                         "review_url": "/super-admin/platform-roles"},
                event_name="platform_role.change_requested", entity_type=ENTITY, entity_id=req.id, organization_id=None,
                db=db, background_tasks=background_tasks,
                idempotency_key=f"platform_role.change_requested:{req.id}:{a['email']}",
            )
            queued += 1
        except Exception:                               # a notice failure never undoes the request
            logger.exception("Role change notice to an approver failed for request %s", req.id)
    return queued


def describe_change(req: PlatformRoleChangeRequest) -> str:
    parts = []
    if req.grant_roles:
        parts.append("adds " + ", ".join(req.grant_roles))
    if req.gates is not None:
        parts.append("release gates " + (", ".join(req.gates) if req.gates else "none"))
    if req.remove_on_approval:
        parts.append("then removes " + ", ".join(req.remove_on_approval))
    return "; ".join(parts) or "no change"


# ── propose (the Save on Platform Roles) ─────────────────────────────────────────────────────────────────────
def propose(db: Session, actor: User, target: User, new_roles: list, *, gates: Optional[list] = None,
            reason: Optional[str] = None, step_up: Optional[Callable[[], None]] = None, owner_self_approve: bool = False,
            background_tasks=None) -> dict:
    """Apply what may apply now and hold any sensitive grant for a second Platform Administrator. Returns
    {applied, platform_roles, pending (or None), held_roles}."""
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.tax.certification_models import ReleaseGate

    ordered: list = []
    for r in new_roles or []:
        if r not in ordered:
            ordered.append(r)
    if not ordered:
        raise BadRequestException("Choose at least one platform role.")
    new_set, old_set = set(ordered), set(target.platform_roles)
    bad = prs.conflicts_in(new_set)
    if bad:
        raise prs.RoleConflict(bad)
    wanted_gates = None
    if gates is not None:
        if PlatformRole.RELEASE_SIGNATORY not in new_set:
            raise BadRequestException("Gates apply only to the release_signatory role.")
        for g in gates:
            if str(g).upper() not in ReleaseGate.__members__:
                raise BadRequestException(f"Unknown gate {g!r}; use G1 to G8.")
        wanted_gates = sorted({str(g).upper() for g in gates})

    effective_old = old_set or {PlatformRole.PLATFORM_ADMINISTRATOR}      # no role at all = full Platform Administrator
    grants = (new_set - effective_old) & APPROVAL_ROLES
    keeps_signatory = PlatformRole.RELEASE_SIGNATORY in old_set and PlatformRole.RELEASE_SIGNATORY in new_set
    old_gates = prs.current_gates(db, target.id) if PlatformRole.RELEASE_SIGNATORY in old_set else []
    gate_change = keeps_signatory and wanted_gates is not None and wanted_gates != sorted(old_gates)

    # Nothing sensitive is granted, or it is your own grant (refused, or the owner bootstrap): exactly the earlier behaviour.
    if not (grants or gate_change) or (target.id == actor.id and grants):
        out = prs.assign_roles(db, actor, target, ordered, gates=gates, reason=reason, step_up=step_up,
                               owner_self_approve=owner_self_approve)
        return {"applied": True, "platform_roles": out["platform_roles"], "pending": None, "held_roles": []}

    existing = pending_for(db, target.id)
    if existing is not None:
        raise ConflictException(
            f"A role change for {target.email} is already waiting for approval ({describe_change(existing)}). "
            "Approve, reject or withdraw it first.", error_code="ROLE_CHANGE_PENDING", extra={"request_id": existing.id})

    immediate = [r for r in ordered if r not in grants]
    remove_later: list = []
    if not immediate:                                   # the change only grants held roles: keep the current ones until approval
        immediate = sorted(old_set, key=lambda r: r.value)
        remove_later = _sorted_values(old_set - new_set)
    req = PlatformRoleChangeRequest(
        target_user_id=target.id, grant_roles=_sorted_values(grants),
        gates=wanted_gates if (PlatformRole.RELEASE_SIGNATORY in grants or gate_change) else None,
        remove_on_approval=remove_later, reason=(reason or "").strip() or None, status=PENDING,
        requested_by=actor.id, requested_at=_now())
    needs_step_up = bool(grants & prs.SENSITIVE_ROLES)       # granting these always asked for a fresh factor; it still does

    def record():
        db.add(req)
        db.flush()
        _audit(db, actor, PlatformAuditAction.CREATE, req, event="platform_role_change_requested", reason=req.reason,
               extra={"applied_now": _sorted_values(set(immediate) ^ old_set) if set(immediate) != old_set else []})

    if immediate and set(immediate) != old_set:
        prs.assign_roles(db, actor, target, immediate, gates=None, reason=reason, step_up=step_up,
                         step_up_required=needs_step_up, before_commit=record)
        applied = True
    else:
        if needs_step_up and step_up is not None:
            step_up()                                    # commits; nothing has been added yet
        record()
        db.commit()
        applied = False
    db.refresh(target)
    _notify_approvers(db, req, actor, target, background_tasks)
    return {"applied": applied, "platform_roles": _sorted_values(target.platform_roles), "pending": view(db, req, actor),
            "held_roles": list(req.grant_roles)}


# ── decide ───────────────────────────────────────────────────────────────────────────────────────────────────
def _decider_checks(db: Session, actor: User, req: PlatformRoleChangeRequest, verb: str) -> User:
    if req.status != PENDING:
        raise ConflictException(f"This role change is already {req.status}.")
    if not ob.is_platform_administrator(actor) or not actor.is_active:
        raise ForbiddenException(f"Only a Platform Administrator can {verb} a role change.")
    if req.requested_by == actor.id:
        raise ForbiddenException(
            "You proposed this change. Another Platform Administrator must approve it; you can withdraw it." if verb == "approve"
            else "You proposed this change; withdraw it instead.")
    if req.target_user_id == actor.id:
        raise ForbiddenException("This change gives roles to you. Another Platform Administrator must decide it.")
    target = db.query(User).filter(User.id == req.target_user_id).first()
    return target


def approve(db: Session, actor: User, request_id: int, *, step_up: Optional[Callable[[], None]] = None,
            reason: Optional[str] = None) -> dict:
    from app.modules.super_admin.models import PlatformAuditAction

    req = _get(db, request_id)
    target = _decider_checks(db, actor, req, "approve")
    if target is None or not target.is_active or target.role != UserRole.SUPER_ADMIN:
        raise ConflictException("This person is no longer an active Zoiko staff account. Reject the change.")
    current = set(target.platform_roles)
    grants = [PlatformRole(v) for v in req.grant_roles or []]
    final = (current | set(grants)) - {PlatformRole(v) for v in req.remove_on_approval or []}
    bad = prs.conflicts_in(final)
    if bad:
        raise prs.RoleConflict(bad)
    if req.gates is not None and PlatformRole.RELEASE_SIGNATORY not in final:
        raise ConflictException("This person no longer holds Release Signatory, so the gate change cannot apply. Reject it.")
    ordered = [r for r in sorted(current, key=lambda r: r.value) if r in final] + [g for g in grants if g not in current]
    note = (reason or "").strip() or None

    def record():
        db.refresh(req)
        if req.status != PENDING:                       # decided by someone else while the factor was checked
            raise ConflictException(f"This role change is already {req.status}.")
        req.status, req.decided_by, req.decided_at, req.decision_reason = APPROVED, actor.id, _now(), note
        _audit(db, actor, PlatformAuditAction.UPDATE, req, event="platform_role_change_approved", reason=note or req.reason,
               extra={"step_up": step_up is not None, "approved_by": actor.id})

    prs.assign_roles(db, actor, target, ordered, gates=req.gates, reason=f"Approved role change #{req.id}" + (f": {req.reason}" if req.reason else ""),
                     step_up=step_up, step_up_required=True, before_commit=record)
    db.refresh(target)
    return {**view(db, req, actor), "platform_roles": _sorted_values(target.platform_roles)}


def reject(db: Session, actor: User, request_id: int, reason: str) -> dict:
    from app.modules.super_admin.models import PlatformAuditAction

    req = _get(db, request_id)
    _decider_checks(db, actor, req, "reject")
    reason = (reason or "").strip()
    if len(reason) < REJECT_MIN_REASON:
        raise BadRequestException(f"Give a reason (at least {REJECT_MIN_REASON} characters) for rejecting the change.")
    req.status, req.decided_by, req.decided_at, req.decision_reason = REJECTED, actor.id, _now(), reason
    _audit(db, actor, PlatformAuditAction.REJECT, req, event="platform_role_change_rejected", reason=reason)
    db.commit()
    return view(db, req, actor)


def withdraw(db: Session, actor: User, request_id: int) -> dict:
    from app.modules.super_admin.models import PlatformAuditAction

    req = _get(db, request_id)
    if req.status != PENDING:
        raise ConflictException(f"This role change is already {req.status}.")
    if req.requested_by != actor.id:
        raise ForbiddenException("Only the administrator who proposed the change can withdraw it.")
    req.status, req.decided_by, req.decided_at = WITHDRAWN, actor.id, _now()
    _audit(db, actor, PlatformAuditAction.UPDATE, req, event="platform_role_change_withdrawn", reason=req.reason)
    db.commit()
    return view(db, req, actor)
