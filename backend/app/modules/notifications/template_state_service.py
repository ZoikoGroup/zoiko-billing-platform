"""
modules/notifications/template_state_service.py
--------------------------------------------------
DB-level kill switch per template_id. Same precedent as
super_admin.kill_switch_service.BillingKillSwitchService, but with no
auto-expiry — disabling a template because its copy or legal review
failed must never silently self-re-enable.
"""

from app.core.time_utils import utc_now_naive
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.notifications.models import NotificationTemplateState


# Templates that are OFF until an operator switches them on (no state row = this default).
# ZB-INV-013 past due notice goes to tenants' customers and never sent before 24 Dec 2026, so it
# starts switched off rather than reaching existing tenants' customers unannounced.
DEFAULT_OFF_TEMPLATES = frozenset({"ZB-INV-013"})


# Security emails (password reset, account locked, MFA changes ...) can never be switched off: a stale or stray
# state row for them is ignored, and set_enabled refuses to turn one off.
ALWAYS_ON_PREFIX = "ZB-SEC-"


def is_always_on(template_id: str) -> bool:
    return bool(template_id) and template_id.startswith(ALWAYS_ON_PREFIX)


class AlwaysOnTemplateError(ValueError):
    """Raised when something tries to switch off a security template."""


def default_enabled(template_id: str) -> bool:
    return template_id not in DEFAULT_OFF_TEMPLATES


class NotificationTemplateStateService:
    def __init__(self, db: Session):
        self.db = db

    def ensure_row(self, template_id: str) -> NotificationTemplateState:
        row = (
            self.db.query(NotificationTemplateState)
            .filter(NotificationTemplateState.template_id == template_id)
            .first()
        )
        if row is None:
            row = NotificationTemplateState(template_id=template_id, enabled=default_enabled(template_id))
            self.db.add(row)
            self.db.flush()
        return row

    def is_enabled(self, template_id: str) -> bool:
        if is_always_on(template_id):
            return True
        row = (
            self.db.query(NotificationTemplateState)
            .filter(NotificationTemplateState.template_id == template_id)
            .first()
        )
        # No row yet means no operator has ever toggled this template: use its default
        # (on, except DEFAULT_OFF_TEMPLATES; code-level `active` is the real gate).
        return default_enabled(template_id) if row is None else bool(row.enabled)

    def set_enabled(
        self,
        template_id: str,
        enabled: bool,
        *,
        reason: str,
        actor_id: Optional[int] = None,
    ) -> NotificationTemplateState:
        if is_always_on(template_id) and not enabled:
            raise AlwaysOnTemplateError("Security emails are always on.")
        row = self.ensure_row(template_id)
        row.enabled = enabled
        row.reason = reason
        row.changed_by_user_id = actor_id
        row.changed_at = utc_now_naive()
        self.db.flush()
        return row
