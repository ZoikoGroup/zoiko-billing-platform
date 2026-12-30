"""Handing over the Org Admin of an organization (items 332, 336 and 337, 31 Dec 2026).

Zoiko adds the new Org Admin and says which one they take over from. When the new one has logged in, the organization's page offers
to deactivate the previous one; a person still clicks it and gives the reason. No table of its own: who takes over from whom is in
the audit row of the invitation."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.auth.models import SecurityActionPurpose, SecurityActionToken, User, UserRole

LAST_ORG_ADMIN = ("This is the organization's only active Org Admin. Add another Org Admin first, and wait until they have logged in, "
                  "before you deactivate this one.")
HANDOVER = "handover_from"


def _in_use(db: Session, organization_id: int):
    """Org Admins who can really run the organization: active, and their account is set up. An invitation nobody accepted doesn't count."""
    return db.query(User).filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True),
                                 or_(User.is_verified.is_(True), User.last_login_at.isnot(None)))


def refuse_last_org_admin(db: Session, user: User) -> None:
    """Before an account is deactivated. The rows are locked in one order, so two people can't deactivate each other's at once."""
    if user.role != UserRole.ORG_ADMIN or user.organization_id is None or not user.is_active:
        return
    if not user.is_verified and user.last_login_at is None:
        return                                                       # an invitation to a wrong address can always be taken back
    left = [i for (i,) in _in_use(db, user.organization_id).with_entities(User.id).order_by(User.id).with_for_update() if i != user.id]
    if not left:
        raise ConflictException(LAST_ORG_ADMIN, error_code="LAST_ORG_ADMIN")


def handover_ids(db: Session, organization_id: int, ids: list) -> list:
    """The Org Admins the new one takes over from: only accounts in use, of this organization."""
    wanted = sorted(set(ids or []))
    if wanted and _in_use(db, organization_id).filter(User.id.in_(wanted)).count() != len(wanted):
        raise BadRequestException("Choose an active Org Admin of this organization to take over from.")
    return wanted


def handovers(db: Session, organization_id: int) -> list:
    """[{"previous": …, "new": …}]: a new Org Admin has logged in and the one they take over from is still active."""
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog as A

    in_use = {u.id: u for u in _in_use(db, organization_id)}
    out, seen = [], set()
    if len(in_use) < 2:
        return out
    rows = db.query(A.entity_id, A.metadata_).filter(A.organization_id == organization_id, A.entity_type == "User", A.action == PlatformAuditAction.CREATE,
                                                     A.entity_id.in_(list(in_use))).order_by(A.id.desc())
    for new_id, said in rows:
        new = in_use[new_id]
        for old_id in (said or {}).get(HANDOVER) or [] if isinstance(said, dict) else []:
            if new.last_login_at is None or old_id not in in_use or old_id == new_id or old_id in seen:
                continue
            seen.add(old_id)
            out.append({"previous": _who(in_use[old_id]), "new": {**_who(new), "last_login_at": new.last_login_at}})
    return out


def _who(u: User) -> dict:
    return {"id": u.id, "name": f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email, "email": u.email}


def invites_sent_at(db: Session, users: list) -> dict:
    """{user id: when the newest invitation link was made}, for the people who haven't accepted yet."""
    ids = [u.id for u in users if u.is_active and not u.is_verified]
    if not ids:
        return {}
    return dict(db.query(SecurityActionToken.user_id, func.max(SecurityActionToken.created_at)).filter(
        SecurityActionToken.user_id.in_(ids), SecurityActionToken.purpose == SecurityActionPurpose.INVITE).group_by(SecurityActionToken.user_id))


def email_use(db: Session, email: str, organization_id: Optional[int] = None) -> dict:
    """Whether a tenant account already has this email. For Zoiko staff only: an Org Admin never learns this (items 286 and 317)."""
    from app.modules.organizations.models import Organization

    user = db.query(User).filter(func.lower(User.email) == email.strip().lower(), User.role != UserRole.SUPER_ADMIN).first()
    if user is None:
        return {"in_use": False, "message": None, "account": None}
    org = db.query(Organization.organization_name).filter(Organization.id == user.organization_id).scalar()
    role = {"org_admin": "Org Admin", "billing_admin": "Billing Admin", "finance_approver": "Finance Approver", "auditor": "Auditor"}[user.role.value.lower()]
    here = organization_id is not None and user.organization_id == organization_id
    where = "this organization" if here else org or "no organization"
    if not user.is_active:
        message = f"A deactivated account at {where} ({role}) still holds this email. Release the email first; the old account stays as history."
    else:
        message = f"This email already belongs to an active account at {where} ({role}). One email can have one account. " + (
            "Use another email." if here else "Use another email, or deactivate that account and release its email first.")
    return {"in_use": True, "message": message,
            "account": {"id": user.id, "email": user.email, "organization_id": user.organization_id, "organization_name": org, "role": user.role.value.lower(), "is_active": bool(user.is_active)}}
