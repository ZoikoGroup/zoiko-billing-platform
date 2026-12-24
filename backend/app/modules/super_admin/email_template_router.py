"""Super Admin "Email templates" page (24 Dec 2026). See email_template_service for the rules.

GET is read-only for any staff role that can read email delivery; switching needs email_template.manage (Platform
Administrators only), a reason of at least 10 characters and a fresh MFA step-up (verify_step_up; skipped and audited while
SUPER_ADMIN_MFA_REQUIRED is false), and is refused for security templates (ZB-SEC-*)."""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.capabilities import has_capability, require_capability
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.database import get_db
from app.modules.notifications.template_state_service import AlwaysOnTemplateError
from app.modules.super_admin import email_template_service as svc

router = APIRouter(prefix="/api/super-admin/email-templates", tags=["Email templates"])


class ToggleBody(BaseModel):
    enabled: bool
    reason: str = Field(..., min_length=svc.REASON_MIN, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


def _step_up(db: Session, user, body: ToggleBody) -> None:
    """The existing privileged step-up. While SUPER_ADMIN_MFA_REQUIRED is false it is skipped (and the skip audited by
    mfa_switch.record_skip). Otherwise no code = the step-up error the page answers with its code prompt, and a code is
    checked by verify_step_up (lockout and all). Runs before any write: verify_step_up commits the session."""
    from app.config import step_up_bypass_active
    from app.modules.auth import mfa_switch
    from app.modules.auth.mfa_service import verify_step_up
    from app.modules.tax.registry_router import TaxStepUpRequired

    if mfa_switch.record_skip(db, user, "email_template_switch"):
        return
    if not (body.code or body.recovery_code) and not step_up_bypass_active():
        raise TaxStepUpRequired("MFA step-up is required: provide a current authenticator code or a recovery code.")
    verify_step_up(db, user, code=body.code, recovery_code=body.recovery_code, enforce_when_retired=True)


@router.get("", summary="Every email template, who receives it, its branding and whether it is on (read-only)")
def list_email_templates(db: Session = Depends(get_db), user=Depends(require_capability("reliability.read"))):
    out = svc.list_templates(db)
    out["can_manage"] = has_capability(user, "email_template.manage")
    return out


@router.get("/{template_id}/preview", summary="Preview a template with sample values (nothing is sent)")
def preview_email_template(template_id: str, db: Session = Depends(get_db), _u=Depends(require_capability("reliability.read"))):
    try:
        return svc.preview(db, template_id)
    except svc.TemplateNotFound:
        raise NotFoundException("Email template", template_id)


@router.post("/{template_id}/toggle", summary="Switch a template on or off (Platform Administrators, reason required)")
def toggle_email_template(template_id: str, body: ToggleBody, db: Session = Depends(get_db),
                          user=Depends(require_capability("email_template.manage"))):
    try:
        svc.get_template(db, template_id)                       # unknown id: 404 before asking for a code
    except svc.TemplateNotFound:
        raise NotFoundException("Email template", template_id)
    if svc.is_always_on(template_id) and not body.enabled:     # refused before a code is asked for (nothing to approve)
        raise ForbiddenException(f"{svc.ALWAYS_ON_NOTE}. {template_id} cannot be switched off.")
    _step_up(db, user, body)
    try:
        return svc.set_template_enabled(db, user, template_id, body.enabled, body.reason)
    except svc.TemplateNotFound:
        raise NotFoundException("Email template", template_id)
    except AlwaysOnTemplateError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
