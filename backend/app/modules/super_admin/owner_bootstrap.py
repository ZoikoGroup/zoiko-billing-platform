"""Owner bootstrap for Zoiko staff approvals (22 Dec 2026).

The two-person rule needs a second Platform Administrator. On a new installation there is only one. The platform OWNER (the active
Super Admin whose email equals the server setting PLATFORM_OWNER_EMAIL; empty = feature off) may then approve THEIR OWN staff invite
and THEIR OWN non-tax platform-role change, after an explicit confirmation, a reason and MFA. Every use is audited as
OWNER_BOOTSTRAP_SELF_APPROVED.

The moment a second Platform Administrator is active the normal rule applies again (the count is read on every request).
Never bypassed, for the owner either: tax roles (never self-granted), the tax_reviewer + tax_publisher conflict, MFA, and the per-item
maker != checker rule on tax and certification actions (none of which this module touches).
"""
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import ZoikoException
from app.modules.auth.models import PlatformRole, User, UserRole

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


def active_platform_administrators(db: Session) -> list:
    return db.query(User).filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True),
                                 User.holds_platform_role(PlatformRole.PLATFORM_ADMINISTRATOR)).all()


def applies(db: Session, actor) -> bool:
    """True only for the configured owner while they are the one and only active Platform Administrator."""
    if not is_owner(actor):
        return False
    admins = active_platform_administrators(db)
    return len(admins) == 1 and admins[0].id == actor.id
