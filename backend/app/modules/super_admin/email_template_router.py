"""Super Admin "Email templates" page (24 Dec 2026). See email_template_service for the rules.

GET is read-only for any staff role that can read email delivery; switching needs email_template.manage (Platform
Administrators only), a reason of at least 10 characters, and is refused for security templates (ZB-SEC-*)."""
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
        return svc.set_template_enabled(db, user, template_id, body.enabled, body.reason)
    except svc.TemplateNotFound:
        raise NotFoundException("Email template", template_id)
    except AlwaysOnTemplateError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
