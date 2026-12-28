"""Owner bootstrap for Zoiko staff approvals (22 Dec 2026).

The two-person rule needs a second Platform Administrator. On a new installation there is only one. The platform OWNER (the active
Super Admin whose email equals the server setting PLATFORM_OWNER_EMAIL; empty = feature off) may then approve THEIR OWN staff invite
and THEIR OWN non-tax platform-role change, after an explicit confirmation, a reason and MFA. Every use is audited as
OWNER_BOOTSTRAP_SELF_APPROVED.

The moment a second Platform Administrator is active the normal rule applies again (the count is read on every request).
Never bypassed, for the owner either: tax roles (never self-granted), the tax_reviewer + tax_publisher conflict, MFA, and the per-item
maker != checker rule on tax and certification actions (none of which this module touches).
"""
from app.core.people import person_label
from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import ForbiddenException, ZoikoException
from app.modules.auth.models import PlatformRole, User, UserPlatformRole, UserRole

EVENT = "OWNER_BOOTSTRAP_SELF_APPROVED"
QUESTION = "You are the only Platform Administrator. Approve this yourself?"
TAX_ROLES = frozenset({PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER, PlatformRole.TENANT_TAX_APPROVER,
                       PlatformRole.RELEASE_SIGNATORY})


class OwnerConfirmationRequired(ZoikoException):
    def __init__(self):
        ZoikoException.__init__(self, status_code=409, error_code="OWNER_SELF_APPROVAL_CONFIRMATION_REQUIRED", message=QUESTION)


def owner_email() -> str:
    return (settings.PLATFORM_OWNER_EMAIL or "").strip().lower()


def is_owner(user) -> bool:
    configured = owner_email()
    return bool(configured and user is not None and user.is_active and user.role == UserRole.SUPER_ADMIN
                and (user.email or "").strip().lower() == configured)


def is_platform_administrator(user) -> bool:
    """A Super Admin with no platform role at all is a FULL Platform Administrator (PlatformRole docstring: NULL = full access, so
    accounts that pre-date platform roles keep their access). It counts here exactly as the capability check counts it."""
    held = user.platform_roles
    return PlatformRole.PLATFORM_ADMINISTRATOR in held or not held


def _platform_administrator_sql():
    no_role = and_(User.platform_role.is_(None), ~exists().where(UserPlatformRole.user_id == User.id))
    return or_(User.holds_platform_role(PlatformRole.PLATFORM_ADMINISTRATOR), no_role)


def active_platform_administrators(db: Session) -> list:
    return db.query(User).filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True), _platform_administrator_sql()).all()


def applies(db: Session, actor) -> bool:
    """True only for the configured owner while they are the one and only active Platform Administrator."""
    if not is_owner(actor):
        return False
    admins = active_platform_administrators(db)
    return len(admins) == 1 and admins[0].id == actor.id


# ── why not? (read-only; used by the refusals and by GET /api/super-admin/approvals/readiness) ───────────────────

class OwnerBootstrapRefused(ForbiddenException):
    """A 403 that names the rule that refused it (error_code), not a generic FORBIDDEN."""
    def __init__(self, code: str, message: str, extra: dict | None = None):
        ZoikoException.__init__(self, status_code=403, error_code=code, message=message, extra=extra)


NOT_CONFIGURED = ("Owner approval is off: the server setting PLATFORM_OWNER_EMAIL isn't set. "
                  "Ask the server admin to set it to the owner's staff email.")
NOT_OWNER = "You are not the configured owner, so you cannot approve your own request. Another Platform Administrator must approve it."
OTHER_ADMIN = ("Another active Platform Administrator exists. Owner approval only works while you are the only one: deactivate "
               "that account, or ask that person to approve.")
TAX_ROLE = "Tax roles are never self-granted, not even by the owner. Another Platform Administrator must assign it."
MFA_FIRST = "Set up MFA first: approvals need a fresh authenticator code."


def other_active_administrators(db: Session, actor) -> list:
    return [u for u in active_platform_administrators(db) if u.id != getattr(actor, "id", None)]


def refusal(db: Session, actor) -> "OwnerBootstrapRefused | None":
    """The first rule that stops `actor` approving their OWN item through the owner bootstrap, or None when it applies."""
    if not owner_email():
        return OwnerBootstrapRefused("OWNER_BOOTSTRAP_NOT_CONFIGURED", NOT_CONFIGURED)
    if not is_owner(actor):
        return OwnerBootstrapRefused("OWNER_BOOTSTRAP_NOT_OWNER", NOT_OWNER)
    if other_active_administrators(db, actor):
        return OwnerBootstrapRefused("OWNER_BOOTSTRAP_OTHER_ADMIN_ACTIVE", OTHER_ADMIN)
    return None


def readiness(db: Session, actor) -> dict:
    """Booleans plus a plain reason and fix for each check. Read-only. NEVER returns the owner email value."""
    from app.modules.auth.mfa_service import is_mfa_enabled

    configured = bool(owner_email())
    owner = is_owner(actor)
    others = other_active_administrators(db, actor)
    from app.modules.auth import mfa_switch

    mfa_off = not mfa_switch.staff_mfa_required()               # SUPER_ADMIN_MFA_REQUIRED=false: MFA is not a blocker
    mfa = is_mfa_enabled(db, actor.id)
    sole = not others and is_platform_administrator(actor) and actor.is_active
    checks = [
        {"key": "owner_email_configured", "ok": configured,
         "message": "Owner approval is switched on." if configured else NOT_CONFIGURED},
        {"key": "you_are_owner", "ok": owner,
         "message": "You are the configured owner." if owner else (
             "Owner approval is off, so nobody is the owner yet." if not configured else
             "You are not the configured owner. Sign in to the owner's Zoiko staff account.")},
        {"key": "only_platform_administrator", "ok": sole,
         "message": "You are the only active Platform Administrator." if sole else (
             "Another active Platform Administrator exists (" + ", ".join(u.email for u in others) + "). Deactivate it, or ask them to approve."
             if others else "You do not hold the Platform Administrator role.")},
        {"key": "mfa_enrolled", "ok": mfa or mfa_off, "off_by_setting": mfa_off,
         "message": "Off (server setting)." if mfa_off else ("MFA is set up." if mfa else MFA_FIRST)},
    ]
    applies_now = configured and owner and sole
    return {
        "owner_email_configured": configured,                       # true/false only: the address itself is never returned
        "you_are_owner": owner,
        "active_platform_admins_count": len(others) + (1 if is_platform_administrator(actor) and actor.is_active else 0),
        "other_active_platform_admins": [{"name": f"{u.first_name or ''} {u.last_name or ''}".strip(), "email": u.email,
                                          "label": person_label(u)} for u in others],
        "mfa_enrolled": mfa,
        "mfa_off_by_setting": mfa_off,
        "bootstrap_applies": applies_now,
        "can_approve_own_items": applies_now and (mfa or mfa_off or not settings.TAX_REGISTRY_STEP_UP_REQUIRED),
        "checks": checks,
    }
