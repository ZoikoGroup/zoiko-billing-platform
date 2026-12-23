"""app/modules/auth/mfa_switch.py
--------------------------------
Server switches for MFA (23 Dec 2026). Two settings in the server environment (.env, restart to apply; never editable in the app):

  TENANT_MFA_ENABLED         default true. false: customer (tenant) MFA is off: no enrolment, no step-up for tax approvals.
  SUPER_ADMIN_MFA_REQUIRED   default true. false: Zoiko staff are not asked for a TOTP step-up.

Nothing is deleted: enrolments, recovery codes, endpoints and tests stay, so turning a setting back on restores the control with
no code change. Each skipped step-up is audited (TENANT_MFA_STEP_UP_SKIPPED_BY_SETTING / STAFF_MFA_STEP_UP_SKIPPED_BY_SETTING) with
the action and the actor. These switches affect MFA only: maker != checker, two-person approval, role rules, owner bootstrap, login
lockout and the no-enumeration rule are enforced elsewhere and are not touched here.
"""
from __future__ import annotations

import sys

from app.config import settings

TENANT_EVENT = "TENANT_MFA_STEP_UP_SKIPPED_BY_SETTING"
STAFF_EVENT = "STAFF_MFA_STEP_UP_SKIPPED_BY_SETTING"
MFA_DISABLED_CODE = "MFA_DISABLED"
MFA_DISABLED_MESSAGE = "MFA is turned off for this platform."


def tenant_mfa_enabled() -> bool:
    return bool(settings.TENANT_MFA_ENABLED)


def staff_mfa_required() -> bool:
    return bool(settings.SUPER_ADMIN_MFA_REQUIRED)


def any_mfa_off() -> bool:
    return not (tenant_mfa_enabled() and staff_mfa_required())


def is_staff(user) -> bool:
    return getattr(getattr(user, "role", None), "value", getattr(user, "role", None)) == "super_admin"


def step_up_switched_off_for(user) -> bool:
    """True when this account's kind of MFA is switched off by the server setting."""
    return (not staff_mfa_required()) if is_staff(user) else (not tenant_mfa_enabled())


def record_skip(db, user, action: str | None = None) -> bool:
    """If the setting for this account's kind switches step-up off: audit the skip (action and actor) and return True.
    The caller then proceeds without a code. Returns False when MFA applies as usual."""
    if not step_up_switched_off_for(user):
        return False
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    staff = is_staff(user)
    # the caller's function name is the "action" unless one is given
    action = action or sys._getframe(2).f_code.co_name
    PlatformAuditService(db).log_no_commit(
        actor_id=getattr(user, "id", None), actor_role="super_admin" if staff else "tenant_user",
        action=PlatformAuditAction.UPDATE, entity_type="mfa_step_up", entity_id=None,
        organization_id=None if staff else getattr(user, "organization_id", None),
        metadata={"event": STAFF_EVENT if staff else TENANT_EVENT, "step_up_action": action,
                  "actor_account_type": "staff" if staff else "tenant"},
        reason="Step-up skipped because the server setting turns MFA off")
    db.commit()
    return True


def refuse_if_tenant_mfa_off(user) -> None:
    """Enrolment and reset endpoints for a customer account: MFA_DISABLED while TENANT_MFA_ENABLED is false (data is kept)."""
    if not is_staff(user) and not tenant_mfa_enabled():
        from app.core.exceptions import BadRequestException, ZoikoException

        exc = BadRequestException(MFA_DISABLED_MESSAGE)
        ZoikoException.__init__(exc, status_code=400, error_code=MFA_DISABLED_CODE, message=MFA_DISABLED_MESSAGE)
        raise exc
