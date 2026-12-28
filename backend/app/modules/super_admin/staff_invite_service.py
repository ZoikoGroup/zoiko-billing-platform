"""
app/modules/super_admin/staff_invite_service.py
-----------------------------------------------
Invite Zoiko staff (22 Dec 2026). Super Admin accounts can be created without the server seed script (which stays for the
very first account only). Maker-checker:

  1. A Platform Administrator (maker) requests an invitation: name, a company email on an allow-listed domain
     (settings.PLATFORM_STAFF_EMAIL_DOMAINS) and the platform roles to grant (same conflict matrix as Platform Roles).
  2. A DIFFERENT Platform Administrator (checker) approves it with a fresh MFA factor. Only then is the account created
     and the invitation email sent. The requester can never approve their own request.
  3. The invitee sets a password through the existing invite-token flow. Their account stays is_verified=False and every
     Super Admin page answers 403 MFA_ENROLMENT_REQUIRED until they enrol an authenticator; completing enrolment is what
     sets is_verified=True (see core/dependencies.get_current_user and auth/mfa_service.verify_enrollment).

Never reachable from /auth/register. Both steps (and reject / withdraw) write a platform audit entry.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.auth.models import PlatformRole, SecurityActionPurpose, User, UserRole
from app.modules.super_admin import owner_bootstrap as ob
from app.modules.super_admin import platform_role_service as prs
from app.modules.super_admin.staff_invite_models import APPROVED, EXPIRED, PENDING, REJECTED, WITHDRAWN, PlatformStaffInvite


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def allowed_domains() -> list:
    return [d.strip().lower().lstrip("@") for d in (settings.PLATFORM_STAFF_EMAIL_DOMAINS or "").split(",") if d.strip()]


def _clean_email(email: str) -> str:
    value = (email or "").strip().lower()
    local, _, domain = value.rpartition("@")
    if not local or not domain or " " in value or "." not in domain:
        raise BadRequestException("Enter a valid company email address.")
    allowed = allowed_domains()
    if domain not in allowed:
        raise BadRequestException(f"Zoiko staff must use a company email address ({', '.join('@' + d for d in allowed) or 'none configured'}).")
    return value


def _parse_roles(raw) -> list:
    ordered: list = []
    for item in raw or []:
        try:
            role = PlatformRole(str(item).lower())
        except ValueError:
            raise BadRequestException(f"Unknown platform role {item!r}. Valid values: {[r.value for r in PlatformRole]}")
        if role not in ordered:
            ordered.append(role)
    if not ordered:
        raise BadRequestException("Choose at least one platform role.")
    bad = prs.conflicts_in(ordered)
    if bad:
        raise prs.RoleConflict(bad)
    return ordered


def _reason(text: Optional[str], what: str = "An invitation") -> str:
    value = (text or "").strip()
    if len(value) < 5:
        raise BadRequestException(f"{what} needs a reason (at least 5 characters).")
    return value


def _audit(db: Session, actor, action, invite, *, event: str, reason: Optional[str], extra: Optional[dict] = None,
           entity_type: str = "PlatformStaffInvite", entity_id: Optional[int] = None) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="platform_administrator", action=action, entity_type=entity_type,
        entity_id=entity_id if entity_id is not None else invite.id,
        new_values={"status": invite.status, "email": invite.email, "roles": list(invite.roles)},
        metadata={"event": event, "invite_id": invite.id, "requested_by": invite.requested_by,
                  "actor_account_type": "staff", **(extra or {})}, reason=reason)


def view(invite: PlatformStaffInvite) -> dict:
    return {"id": invite.id, "email": invite.email, "first_name": invite.first_name, "last_name": invite.last_name,
            "roles": list(invite.roles), "reason": invite.reason, "status": invite.status,
            "requested_by": invite.requested_by, "requested_at": invite.requested_at.isoformat() if invite.requested_at else None,
            "decided_by": invite.decided_by, "decided_at": invite.decided_at.isoformat() if invite.decided_at else None,
            "decision_reason": invite.decision_reason, "user_id": invite.user_id, "email_sent": invite.email_sent,
            "owner_self_approved": invite.status == APPROVED and invite.decided_by is not None and invite.decided_by == invite.requested_by}


def _expired(invite: PlatformStaffInvite) -> bool:
    return _aware(invite.requested_at) + timedelta(days=settings.PLATFORM_STAFF_INVITE_EXPIRY_DAYS) <= _now()


def _expired_view(view_dict: dict) -> bool:
    """For the read-only readiness list: has this waiting invite already run past its expiry date?"""
    at = view_dict.get("requested_at")
    if not at:
        return False
    from datetime import datetime

    return _aware(datetime.fromisoformat(at)) + timedelta(days=settings.PLATFORM_STAFF_INVITE_EXPIRY_DAYS) <= _now()


STAFF_EMAIL_TAKEN = "This email already belongs to a Zoiko staff account."


def _staff_account_exists(db: Session, email: str) -> bool:
    """Only a STAFF account blocks an invite. The same email may already have a tenant account: staff identity is separate
    (22 Dec 2026), so that person gets a second, staff-only account with its own password."""
    return db.query(User).filter(func.lower(User.email) == email, User.role == UserRole.SUPER_ADMIN).first() is not None


def _get(db: Session, invite_id: int) -> PlatformStaffInvite:
    invite = db.query(PlatformStaffInvite).filter(PlatformStaffInvite.id == invite_id).first()
    if invite is None:
        raise NotFoundException("Staff invitation", str(invite_id))
    return invite


def list_invites(db: Session, status: Optional[str] = None) -> list:
    q = db.query(PlatformStaffInvite)
    if status:
        q = q.filter(PlatformStaffInvite.status == status)
    return [view(i) for i in q.order_by(PlatformStaffInvite.id.desc()).limit(200)]


# ── 1. request ───────────────────────────────────────────────────────────────────────────────────────────────
def request_invite(db: Session, actor: User, *, email: str, first_name: str, last_name: str, roles: list,
                   reason: str) -> dict:
    email = _clean_email(email)
    first, last = (first_name or "").strip(), (last_name or "").strip()
    if not first or not last:
        raise BadRequestException("First name and last name are required.")
    ordered = _parse_roles(roles)
    reason = _reason(reason)
    if email == (actor.email or "").lower():
        raise ForbiddenException("You cannot invite yourself.")
    if _staff_account_exists(db, email):
        raise ConflictException(STAFF_EMAIL_TAKEN, error_code="STAFF_EMAIL_EXISTS", extra={"field": "email"})
    if db.query(PlatformStaffInvite).filter(PlatformStaffInvite.email == email, PlatformStaffInvite.status == PENDING).first():
        raise ConflictException("An invitation for this email is already waiting for approval.")
    invite = PlatformStaffInvite(email=email, first_name=first, last_name=last, roles=[r.value for r in ordered], reason=reason,
                                 status=PENDING, requested_by=actor.id, requested_at=_now())
    db.add(invite)
    db.flush()
    from app.modules.super_admin.models import PlatformAuditAction

    _audit(db, actor, PlatformAuditAction.CREATE, invite, event="staff_invite_requested", reason=reason)
    db.commit()
    return view(invite)


# ── 2. approve (a different administrator, MFA) ──────────────────────────────────────────────────────────────
def approve(db: Session, actor: User, invite_id: int, *, step_up: Callable[[], None], reason: Optional[str] = None,
            send: Optional[Callable] = None, owner_self_approve: bool = False) -> dict:
    invite = _get(db, invite_id)
    if invite.status != PENDING:
        raise ConflictException(f"This invitation is already {invite.status}.")
    bootstrap = False
    if invite.requested_by == actor.id:
        if not ob.applies(db, actor):                 # the normal rule: another administrator approves
            why = ob.refusal(db, actor)
            if why is None:
                raise ForbiddenException("You cannot approve your own invitation. Another platform administrator must approve it.")
            raise ob.OwnerBootstrapRefused(why.error_code, f"You cannot approve your own invitation. {why.message}")
        if not owner_self_approve:
            raise ob.OwnerConfirmationRequired()
        reason = _reason(reason, "Approving your own invitation")
        bootstrap = True
    if _expired(invite):
        invite.status, invite.decided_at = EXPIRED, _now()
        db.commit()
        raise ConflictException("This invitation expired. Ask for a new one.")
    email = _clean_email(invite.email)                           # the allow-list may have changed since the request
    ordered = _parse_roles(invite.roles)
    if _staff_account_exists(db, email):
        raise ConflictException(STAFF_EMAIL_TAKEN, error_code="STAFF_EMAIL_EXISTS", extra={"field": "email"})

    step_up()                                                      # a fresh MFA factor (it commits the session): before any write
    invite = _get(db, invite_id)
    if invite.status != PENDING:                                  # decided while the factor was being checked
        raise ConflictException(f"This invitation is already {invite.status}.")

    from app.core.security import hash_password
    from app.modules.auth import service as auth_service
    from app.modules.super_admin.models import PlatformAuditAction

    user = User(email=email, hashed_password=hash_password(secrets.token_urlsafe(32)),    # unusable until the invitee sets one
                role=UserRole.SUPER_ADMIN, platform_role=ordered[0], organization_id=None,
                first_name=invite.first_name, last_name=invite.last_name, phone="", is_active=True, is_verified=False)
    db.add(user)
    db.flush()
    raw_token, _ = auth_service._issue_action_token(db, email, None, SecurityActionPurpose.INVITE, user_id=user.id)
    invite.status, invite.decided_by, invite.decided_at = APPROVED, actor.id, _now()
    invite.decision_reason = (reason or "").strip() or None
    invite.user_id = user.id
    _audit(db, actor, PlatformAuditAction.UPDATE, invite, event="staff_invite_approved", reason=invite.decision_reason or invite.reason,
           extra={"new_user_id": user.id, "step_up": True, "owner_bootstrap": bootstrap, "account_type": "staff",
                  "tenant_account_with_same_email": db.query(User).filter(func.lower(User.email) == email, User.role != UserRole.SUPER_ADMIN).first() is not None})
    if bootstrap:
        _audit(db, actor, PlatformAuditAction.UPDATE, invite, event=ob.EVENT, reason=reason,
               extra={"new_user_id": user.id, "step_up": True, "sole_platform_administrator": True})
    _audit(db, actor, PlatformAuditAction.CREATE, invite, event="staff_account_created", reason=invite.reason,
           entity_type="User", entity_id=user.id, extra={"roles": list(invite.roles), "is_verified": False})
    # grants the full role set (links + conflict check + audit) and commits invite, user, token and audit rows together
    prs.assign_roles(db, actor, user, ordered, reason=f"Zoiko staff invitation #{invite.id}")
    link = auth_service._action_link(SecurityActionPurpose.INVITE, raw_token)
    try:
        sent = bool((send or auth_service._send_invite_email)(db, user, actor, link))
    except Exception:                                              # noqa: BLE001 - the account exists; the email can be resent
        sent = False
    invite = _get(db, invite_id)
    invite.email_sent = sent
    db.commit()
    return {**view(invite), "email_sent": sent}


# ── reject / withdraw ────────────────────────────────────────────────────────────────────────────────────────
def reject(db: Session, actor: User, invite_id: int, reason: str) -> dict:
    invite = _get(db, invite_id)
    if invite.status != PENDING:
        raise ConflictException(f"This invitation is already {invite.status}.")
    if invite.requested_by == actor.id:
        raise ForbiddenException("You made this request; withdraw it instead.")
    reason = _reason(reason, "Rejecting an invitation")
    invite.status, invite.decided_by, invite.decided_at, invite.decision_reason = REJECTED, actor.id, _now(), reason
    from app.modules.super_admin.models import PlatformAuditAction

    _audit(db, actor, PlatformAuditAction.REJECT, invite, event="staff_invite_rejected", reason=reason)
    db.commit()
    return view(invite)


def withdraw(db: Session, actor: User, invite_id: int) -> dict:
    invite = _get(db, invite_id)
    if invite.status != PENDING:
        raise ConflictException(f"This invitation is already {invite.status}.")
    if invite.requested_by != actor.id:
        raise ForbiddenException("Only the administrator who made the request can withdraw it.")
    invite.status, invite.decided_by, invite.decided_at = WITHDRAWN, actor.id, _now()
    from app.modules.super_admin.models import PlatformAuditAction

    _audit(db, actor, PlatformAuditAction.UPDATE, invite, event="staff_invite_withdrawn", reason=invite.reason)
    db.commit()
    return view(invite)


def resend(db: Session, actor: User, invite_id: int, send: Optional[Callable] = None) -> dict:
    """Re-issue the setup link for an approved invitation whose invitee has not set a password yet."""
    invite = _get(db, invite_id)
    user = db.query(User).filter(User.id == invite.user_id).first() if invite.user_id else None
    if invite.status != APPROVED or user is None:
        raise ConflictException("Only an approved invitation can be resent.")
    if user.is_verified:
        raise ConflictException("This person has already finished setting up their account.")
    from app.modules.auth import service as auth_service

    auth_service._invalidate_pending_action_tokens(db, user.email, SecurityActionPurpose.INVITE, user_id=user.id)
    raw, _ = auth_service._issue_action_token(db, user.email, None, SecurityActionPurpose.INVITE, user_id=user.id)
    db.commit()
    sent = bool((send or auth_service._send_invite_email)(db, user, actor, auth_service._action_link(SecurityActionPurpose.INVITE, raw)))
    invite.email_sent = sent
    db.commit()
    return view(invite)


# ── copy a setup link (no email needed) ────────────────────────────────────────────────────────────
SETUP_LINK_EVENT = "STAFF_SETUP_LINK_ISSUED"
INVITE_LINK_EVENT = "STAFF_INVITE_LINK_COPIED"


def _link_audit(db: Session, actor: User, target: User, *, event: str, invalidated: int, reason: str, invite_id: Optional[int] = None) -> None:
    """Who issued a link for whom and when. The token and the link are NEVER written here."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="platform_administrator", action=PlatformAuditAction.UPDATE, entity_type="User",
        entity_id=target.id, new_values={"email": target.email},
        metadata={"event": event, "target_user_id": target.id, "invite_id": invite_id, "actor_account_type": "staff",
                  "earlier_links_invalidated": invalidated, "expires_in_hours": 24, "at": _now().isoformat()},
        reason=reason)


def _reset_mail_sent(db: Session, token_id: int) -> bool:
    """The reset mail runs inline here (no background task), so its send row already says SENT or FAILED. Report what really
    happened rather than "no exception was raised"."""
    from app.modules.notifications.models import CommunicationSend, CommunicationSendStatus

    db.expire_all()
    row = db.query(CommunicationSend).filter(
        CommunicationSend.dedupe_key == f"identity.password_reset_requested:SecurityActionToken:{token_id}").first()
    return row is not None and row.status == CommunicationSendStatus.SENT


DISPLAY_NAME_EVENT = "STAFF_DISPLAY_NAME_SET"


def set_display_name(db: Session, actor: User, user_id: int, first_name: str, last_name: str) -> dict:
    """Item 53 (28 Dec 2026): the name shown for a Zoiko staff account. Names only: the email, roles and sign-in never change.
    Audited with the old and the new name."""
    from app.core.person_name import validate_person_name
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    target = db.query(User).filter(User.id == user_id, User.role == UserRole.SUPER_ADMIN).first()
    if target is None:
        raise NotFoundException("Zoiko staff account", "id")
    try:
        new = {"first_name": validate_person_name(first_name.strip(), "First name"),
               "last_name": validate_person_name(last_name.strip(), "Last name")}
    except ValueError as exc:
        raise BadRequestException(str(exc)) from exc
    old = {"first_name": target.first_name, "last_name": target.last_name}
    if new != old:
        target.first_name, target.last_name = new["first_name"], new["last_name"]
        PlatformAuditService(db).log_no_commit(
            actor_id=actor.id, actor_role="platform_administrator", action=PlatformAuditAction.UPDATE, entity_type="User",
            entity_id=target.id, old_values=old, new_values=new,
            metadata={"event": DISPLAY_NAME_EVENT, "target_user_id": target.id}, reason="Display name set")
        db.commit()
    return {"id": target.id, "email": target.email, **new}


def issue_setup_link(db: Session, actor: User, user_id: int, send: Optional[Callable] = None) -> dict:
    """Existing staff account: a normal single-use RESET link (the forgot-password token system: 24 h, bound to that account id)
    that the administrator can hand over privately. It also goes out by email as usual. The link is returned ONCE and never
    stored in clear; no password is shown or set. Not for your own account (use Forgot password) or a deactivated one."""
    from app.modules.auth import service as auth_service

    target = db.query(User).filter(User.id == user_id, User.role == UserRole.SUPER_ADMIN).first()
    if target is None:
        raise NotFoundException("Zoiko staff account", "id")
    if target.id == actor.id:
        raise ForbiddenException("You cannot create a setup link for your own account. Use Forgot password on the sign-in page.")
    if not target.is_active:
        raise ConflictException("This account is deactivated. Reactivate it before creating a setup link.")
    invalidated = auth_service._invalidate_pending_action_tokens(db, target.email, SecurityActionPurpose.RESET, user_id=target.id)
    raw, expires_at, row = auth_service._issue_action_token_row(db, target.email, None, SecurityActionPurpose.RESET, user_id=target.id)
    link = auth_service._action_link(SecurityActionPurpose.RESET, raw)
    _link_audit(db, actor, target, event=SETUP_LINK_EVENT, invalidated=invalidated, reason="Password setup link issued")
    db.commit()
    emailed = False
    try:
        (send or auth_service._send_reset_email)(db, target, link, token_id=row.id)
        emailed = _reset_mail_sent(db, row.id) if send is None else True
    except Exception:                                              # noqa: BLE001 - the link is valid; the copy still works
        emailed = False
    return {"link": link, "expires_at": expires_at.isoformat(), "expires_in_hours": 24, "email_sent": emailed,
            "user_id": target.id, "email": target.email}


def copy_invite_link(db: Session, actor: User, invite_id: int) -> dict:
    """Approved invitation whose person has not set a password yet: a fresh single-use invite link to copy (the earlier unused
    link stops working). Only after approval; a pending, rejected, withdrawn or expired invitation has no account to link to."""
    from app.modules.auth import service as auth_service

    invite = _get(db, invite_id)
    user = db.query(User).filter(User.id == invite.user_id).first() if invite.user_id else None
    if invite.status != APPROVED or user is None:
        raise ConflictException("An invitation link can be copied only after the invitation has been approved.")
    if user.is_verified:
        raise ConflictException("This person has already finished setting up their account.")
    if not user.is_active:
        raise ConflictException("This account is deactivated.")
    invalidated = auth_service._invalidate_pending_action_tokens(db, user.email, SecurityActionPurpose.INVITE, user_id=user.id)
    raw, expires_at = auth_service._issue_action_token(db, user.email, None, SecurityActionPurpose.INVITE, user_id=user.id)
    link = auth_service._action_link(SecurityActionPurpose.INVITE, raw)
    _link_audit(db, actor, user, event=INVITE_LINK_EVENT, invalidated=invalidated, reason="Invitation link copied", invite_id=invite.id)
    db.commit()
    return {"link": link, "expires_at": expires_at.isoformat(), "expires_in_hours": 24, "invite_id": invite.id, "email": user.email}
