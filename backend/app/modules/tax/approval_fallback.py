"""Who decides when a tenant has NO Finance Approver (decisions of 16 Dec 2026, afternoon).

Credit notes, refunds, write-offs, debit notes, tax adjustments, accounting-export setup changes and held registrations
must never become impossible to decide. Without an active Finance Approver:

* another Org Admin, who is not the maker, approves or rejects;
* if the organization has only ONE active Org Admin and that person is the maker, they may approve their own entry after an
  explicit confirmation; it is recorded in the audit as SINGLE_USER_SELF_APPROVED, and the screen suggests adding a Finance
  Approver.

Activations keep today's flow (Zoiko's tenant_tax_approver). Period close and approval limits still need a Finance Approver.
With a Finance Approver, nothing here applies: only a Finance Approver other than the maker decides.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictException, ForbiddenException

SELF_APPROVED = "SINGLE_USER_SELF_APPROVED"
CONFIRM_QUESTION = "You are the only admin. Approve your own entry?"
FALLBACK_TYPES = ("credit_note", "refund", "write_off", "debit_note", "tax_adjustment", "export_setup", "registration", "number_check", "regime_migration")
MESSAGES = {
    "sole_admin": ("You're the only admin: you approve your own credit notes, refunds, write-offs, debit notes and tax adjustments "
                   "after confirming. Tax activations are approved by Zoiko. Period close needs a Finance Approver. "
                   "Add a Finance Approver for a second check."),
    "org_admins": ("You have no Finance Approver: another Org Admin (never the requester) approves your credit notes, refunds, "
                        "write-offs, debit notes and tax adjustments. Tax activations are approved by Zoiko. Period close needs "
                        "a Finance Approver. Add a Finance Approver for a dedicated second check."),
}


BANNER = ("Your organization has no Finance Approver, so an Org Admin decides these. "
          "Add a Finance Approver (Users > Invite User) so a second person always checks.")


def _role(user) -> Optional[str]:
    return getattr(getattr(user, "role", None), "value", getattr(user, "role", None))


def has_finance_approver(db: Session, organization_id: int) -> bool:
    from app.core.role_alignment import tenant_has_finance_approver

    return tenant_has_finance_approver(db, organization_id)


def finance_approver_label(db: Session, organization_id: int) -> str:
    """Who a waiting request waits for, with the name(s): "your Finance Approver (A. Khan)"."""
    from app.modules.auth.models import User, UserRole

    names = [u.full_name or u.email for u in db.query(User).filter(
        User.organization_id == organization_id, User.role == UserRole.FINANCE_APPROVER, User.is_active.is_(True)).order_by(User.id)]
    if not names:
        return "your Finance Approver"
    shown = ", ".join(names[:2]) + (f" or {len(names) - 2} more" if len(names) > 2 else "")
    return f"your Finance Approver ({shown})"


def org_admin_label(db: Session, organization_id: int) -> str:
    """Who a step of the Org Admin waits for, with the name(s), no emails: "your Org Admin (A. Khan)"."""
    from app.modules.auth.models import User, UserRole

    names = [u.full_name for u in db.query(User).filter(
        User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True)).order_by(User.id) if u.full_name]
    shown = ", ".join(names[:2]) + (f" or {len(names) - 2} more" if len(names) > 2 else "")
    return f"your Org Admin ({shown})" if names else "your Org Admin"


def waits_for(db: Session, organization_id: int, item_type: str, maker_id: Optional[int], viewer=None) -> dict:
    """Item 224: who can decide this waiting item, by name and role: {"text", "people", "nobody", "advice"}. The people are the
    ones `resolve` would let decide, so the screen never names someone the server would refuse. Names only, no emails."""
    from app.modules.auth.models import User, UserRole

    def people(role):
        return db.query(User).filter(User.organization_id == organization_id, User.role == role, User.is_active.is_(True)).order_by(User.id).all()

    def out(users, role_word):
        names = [u.full_name or role_word for u in users]
        shown = ", ".join(names[:2]) + (f" or {len(names) - 2} more" if len(names) > 2 else "")
        return {"text": f"{shown} ({role_word})", "people": names, "nobody": False, "advice": None}

    def nobody(text, advice):
        return {"text": text, "people": [], "nobody": True, "advice": advice}

    approvers = people(UserRole.FINANCE_APPROVER)
    if approvers:
        able = [u for u in approvers if u.id != maker_id]
        return out(able, "Finance Approver") if able else nobody(
            "nobody yet: the only Finance Approver made this request",
            "Add a second Finance Approver in Users, or cancel this and let someone else ask.")
    if item_type not in FALLBACK_TYPES:
        return nobody("nobody yet: your organization has no Finance Approver", "Add a Finance Approver in Users.")
    admins = people(UserRole.ORG_ADMIN)
    able = [u for u in admins if u.id != maker_id]
    if able:
        return out(able, "Org Admin")
    if len(admins) == 1:
        own = viewer is not None and viewer.id == maker_id
        return {"text": "you, after confirming (you are the only admin)" if own else out(admins, "Org Admin")["text"],
                "people": [admins[0].full_name or "Org Admin"], "nobody": False, "advice": None}
    return nobody("nobody yet: your organization has no active Org Admin", "Ask Zoiko support to restore an Org Admin.")


# The same words whatever keeps Zoiko's approvers from deciding (they made the market, or asked for this): the organization is not
# told that one of its people also works for Zoiko (item 391).
ASK_FOR_FREE_APPROVER = "Ask Zoiko support to name a Tenant Tax Approver who is free to decide this."


def zoiko_waits(db: Optional[Session] = None, activation=None, move=None) -> dict:
    """A step Zoiko decides, in the organization's own words: the role, never a name or an email (app/core/people.py). For a sale
    type it also says when nobody at Zoiko may decide it (every approver made its market)."""
    if db is not None and activation is not None:
        from app.modules.tax.tenant_approvals import active_approvers, decision_block

        if not any(decision_block(db, "activation", activation, u) is None for u in active_approvers(db)):
            return {"text": "nobody yet: Zoiko has no Tenant Tax Approver free to decide this", "people": [], "nobody": True,
                    "advice": ASK_FOR_FREE_APPROVER}
    if db is not None and move is not None:                             # item 236
        from app.modules.tax.tenant_approvals import active_approvers, move_conflict

        if not any(move_conflict(db, move, u) is None for u in active_approvers(db)):
            return {"text": "nobody yet: Zoiko has no Tenant Tax Approver free to decide this", "people": [], "nobody": True,
                    "advice": ASK_FOR_FREE_APPROVER}
    return {"text": "Zoiko's Tenant Tax Approver", "people": [], "nobody": False, "advice": None}


def active_org_admins(db: Session, organization_id: int) -> int:
    from app.modules.auth.models import User, UserRole

    return db.query(User.id).filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN,
                                    User.is_active == True).count()  # noqa: E712


def is_sole_admin(db: Session, organization_id: int, user) -> bool:
    return _role(user) == "org_admin" and active_org_admins(db, organization_id) == 1


def resolve(db: Session, organization_id: int, viewer, item_type: str, maker_id: Optional[int]) -> dict:
    """What the viewer may do with one waiting item: {can, mode, needs_confirmation, reason}."""
    role, own = _role(viewer), maker_id is not None and maker_id == viewer.id
    if has_finance_approver(db, organization_id):
        if role == "finance_approver" and not own:
            return dict(can=True, mode="finance_approver", needs_confirmation=False, reason=None)
        reason = ("You requested this; a different Finance Approver must decide it." if own and role == "finance_approver"
                  else "Only a Finance Approver can approve or reject.")
        return dict(can=False, mode=None, needs_confirmation=False, reason=reason)
    if item_type not in FALLBACK_TYPES:
        reason = ("Zoiko's tax approver decides this now that you have no Finance Approver." if item_type == "activation"
                  else "This needs a Finance Approver. Add one first.")
        return dict(can=False, mode=None, needs_confirmation=False, reason=reason)
    if role != "org_admin":
        return dict(can=False, mode=None, needs_confirmation=False,
                    reason="Your organization has no Finance Approver. An Org Admin decides this.")
    if not own:
        return dict(can=True, mode="org_admin_fallback", needs_confirmation=False, reason=None)
    if is_sole_admin(db, organization_id, viewer):
        return dict(can=True, mode="single_user_self", needs_confirmation=True, reason=None)
    return dict(can=False, mode=None, needs_confirmation=False,
                reason="You requested this; another Org Admin must decide it, or add a Finance Approver.")


def self_gate(db: Session, organization_id: int, user_id: int, *, confirm: bool, approve: bool, entity_type: str,
              entity_id: int, refusal: str) -> None:
    """Called by a service where the maker is also the person deciding. Returns only when the single-user rule applies and
    (for an approval) was confirmed; otherwise raises the service's own refusal. Writes the audit entry."""
    from app.modules.auth.models import User

    user = db.query(User).filter(User.id == user_id, User.organization_id == organization_id).first()
    if user is None or has_finance_approver(db, organization_id) or not is_sole_admin(db, organization_id, user):
        raise ForbiddenException(refusal)
    if approve and not confirm:
        raise ConflictException(CONFIRM_QUESTION, error_code="SELF_APPROVAL_CONFIRMATION_REQUIRED")
    if approve:
        from app.modules.billing.models import BillingAuditAction
        from app.modules.billing.services.audit_service import BillingAuditService

        BillingAuditService(db).log_no_commit(
            organization_id, user_id, BillingAuditAction.APPROVE, entity_type, entity_id,
            changes={"event": SELF_APPROVED, "note": "The only active Org Admin approved their own entry after confirming."})


def get_approver(db: Session, organization_id: int, user) -> None:
    """The role gate for a decision route: a Finance Approver, or an Org Admin when the tenant has no Finance Approver."""
    role = _role(user)
    if role == "finance_approver":
        return
    if role == "org_admin" and not has_finance_approver(db, organization_id):
        return
    raise ForbiddenException(f"This action requires Finance Approver privileges. Your role: {role}")


def situation_for(db: Session, organization_id: int, viewer) -> dict:
    """Who decides the waiting items, for the intro text of the Approvals page (shown whether or not anything waits):
    finance_approver (the organization has one), org_admins (none, and 2+ Org Admins), sole_admin (none, one Org Admin)."""
    if has_finance_approver(db, organization_id):
        mode = "finance_approver"
    elif active_org_admins(db, organization_id) <= 1:
        mode = "sole_admin"
    else:
        mode = "org_admins"
    from app.modules.auth.models import User, UserRole

    # Item 277: the page names the people. Names only, no emails.
    names = [u.full_name for u in db.query(User).filter(
        User.organization_id == organization_id, User.role == UserRole.FINANCE_APPROVER, User.is_active.is_(True)).order_by(User.id) if u.full_name]
    return {"mode": mode, "has_finance_approver": mode == "finance_approver", "link": "/organization-admin/users", "approvers": names,
            "banner": MESSAGES.get(mode), "message": MESSAGES.get(mode)}


STRAIGHT_TO_ZOIKO = "Sent straight to Zoiko: you had no Finance Approver when this was requested."
MOVED_TO_ZOIKO = "Sent on to Zoiko: your last Finance Approver was removed while this was waiting."


def routing_note(db: Session, activation) -> Optional[str]:
    """Why an activation skipped the organization's own check (28 Dec 2026, item 57), or None when it did not, or when the
    record can't tell. New requests store whether there was a Finance Approver; for older ones it is only said when it is
    certain: the check was on, or nobody in the organization who is a Finance Approver today existed yet."""
    if activation.tenant_check_state is not None:
        return None
    from app.core.role_alignment import current_mode
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import BillingAuditAction, BillingAuditLog

    org = activation.organization_id
    logs = db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == org,
                                            BillingAuditLog.entity_type == "EntityTaxActivation",
                                            BillingAuditLog.entity_id == activation.id).order_by(BillingAuditLog.id).all()
    if any((r.changes or {}).get("event") == "REROUTED_NO_FINANCE_APPROVER" for r in logs):
        return MOVED_TO_ZOIKO
    created = next((r.new_values or {} for r in logs if r.action == BillingAuditAction.CREATE), {})
    if "finance_approver_at_request" in created:
        return None if created["finance_approver_at_request"] else STRAIGHT_TO_ZOIKO
    if current_mode("tax_activation.checker", org) == "enforce":
        return STRAIGHT_TO_ZOIKO
    earlier = db.query(User.id).filter(User.organization_id == org, User.role == UserRole.FINANCE_APPROVER,
                                       User.created_at <= activation.created_at).first()
    return STRAIGHT_TO_ZOIKO if earlier is None else None


def banner_for(db: Session, organization_id: int, viewer, items: list[dict]) -> Optional[dict]:
    if _role(viewer) != "org_admin" or has_finance_approver(db, organization_id):
        return None
    if not any(i["type"] in FALLBACK_TYPES for i in items):
        return None
    return {"message": BANNER, "link": "/organization-admin/users", "sole_admin": is_sole_admin(db, organization_id, viewer)}


def after_user_change(db: Session, organization_id: int, actor_id: Optional[int], was_finance_approver: bool) -> int:
    """Call after a user's role or active flag changed (before commit). When that took away the tenant's last active Finance
    Approver: activations waiting for the tenant check go on to Zoiko's tenant_tax_approver (today's flow), every other waiting
    item becomes decidable by another Org Admin (or by a single admin with confirmation), and the Org Admins are told."""
    if not was_finance_approver or has_finance_approver(db, organization_id):
        return 0
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.notifications import in_app
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation

    audit = BillingAuditService(db)
    moved = 0
    for a in db.query(EntityTaxActivation).filter(EntityTaxActivation.organization_id == organization_id,
                                                  EntityTaxActivation.status == TenantApprovalStatus.PROPOSED,
                                                  EntityTaxActivation.tenant_check_state == "pending").all():
        a.tenant_check_state = None
        audit.log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, "EntityTaxActivation", a.id,
                            changes={"event": "REROUTED_NO_FINANCE_APPROVER", "to": "tenant_tax_approver"})
        moved += 1
    from app.modules.tax import finance_approvals_inbox

    waiting = [i for i in finance_approvals_inbox.collect(db, organization_id) if i["type"] in FALLBACK_TYPES]
    sole = active_org_admins(db, organization_id) == 1
    where = ("you, as the only Org Admin (you will be asked to confirm approving your own entries)" if sole
             else "another Org Admin who did not request them")
    in_app.notify_recipients(
        db, organization_id, in_app.APPROVAL_REQUESTED, "Your last Finance Approver was removed",
        roles=["org_admin"], body=f"Approvals now go to {where}; tax activations go to Zoiko's tax approver. "
                                  f"{len(waiting)} item(s) are waiting. Add a Finance Approver to restore the second check.",
        link="/billing/approvals", entity_type="Organization", entity_id=organization_id)
    return moved + len(waiting)
