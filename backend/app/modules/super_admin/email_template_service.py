"""Super Admin "Email templates" page (24 Dec 2026): every ZB-* email template with who receives it, whose branding it
carries and whether it is switched on, plus the switch itself.

The switch is the existing per-template setting (notifications.template_state_service, table notification_template_states):
no row = the template's default (on, except DEFAULT_OFF_TEMPLATES). Security templates (ZB-SEC-*) are always on and cannot be
switched off. Every change needs a reason and is written to the platform audit trail as EMAIL_TEMPLATE_ENABLED /
EMAIL_TEMPLATE_DISABLED (actor, template, reason, time).
"""
from __future__ import annotations

import inspect
import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.notifications.models import NotificationTemplateState
from app.modules.notifications.template_state_service import (
    DEFAULT_OFF_TEMPLATES,
    AlwaysOnTemplateError,
    NotificationTemplateStateService,
    default_enabled,
    is_always_on,
)

ENABLED_EVENT = "EMAIL_TEMPLATE_ENABLED"
DISABLED_EVENT = "EMAIL_TEMPLATE_DISABLED"
ALWAYS_ON_NOTE = "Security emails are always on"
TEMPLATE_NOTES = {
    "ZB-INV-013": "Sent to your tenants' customers. Turn on only after tenants agree.",
}
REASON_MIN = 10

# Who receives each template. Family default first, then the templates whose catalogue title shows a different audience
# (for example an invoice approval request goes to the tenant's own team, an issued invoice to the tenant's customer).
STAFF, TENANT, CUSTOMERS, STAFF_AND_TENANT, PROSPECTS = "staff", "tenant", "tenant_customers", "staff_and_tenant", "prospects"
RECIPIENT_LABELS = {
    STAFF: "Zoiko staff",
    TENANT: "Tenant",
    CUSTOMERS: "Tenant's customers",
    STAFF_AND_TENANT: "Staff and tenant users",
    PROSPECTS: "Prospects",
}
_FAMILY_RECIPIENT = {
    "SEC": STAFF_AND_TENANT, "OPS": STAFF, "TAX": STAFF, "ACQ": PROSPECTS,
    "INV": TENANT, "PAY": TENANT, "CHG": TENANT, "COL": TENANT, "SUB": CUSTOMERS, "CUS": TENANT,
}
_TO_CUSTOMERS = {
    "INV": (6, 11, 12, 13, 14, 15, 16, 17, 18, 19),
    "PAY": (1, 2, 4, 5, 7, 8, 9, 10, 11, 12, 13),
    "CHG": (6,),
    "COL": (1, 3, 4, 5, 6, 7, 8, 12),
    "CUS": (4, 5, 6, 7, 8),
    "GAP": (2,),
}
_TO_TENANT_IN_CUSTOMER_FAMILY = {"SUB": (12, 13, 14)}
_STAFF_AND_TENANT_IDS = {"ZB-GAP-007", "ZB-GAP-008"}        # role / status change: a staff or a tenant account

PLATFORM_FAMILIES_BY_CODE = ("SEC", "OPS")                   # email_service.PLATFORM_BRANDED_FAMILIES
_GENERIC_FILES = {"account_notification.html", "product_update_notification.html"}


class TemplateNotFound(LookupError):
    pass


def _family(template_id: str) -> str:
    parts = template_id.split("-")
    return parts[1] if len(parts) > 2 else ""


def _number(template_id: str) -> int:
    try:
        return int(template_id.split("-")[2])
    except (IndexError, ValueError):
        return 0


def recipient_type(template_id: str) -> str:
    if template_id in _STAFF_AND_TENANT_IDS:
        return STAFF_AND_TENANT
    fam, num = _family(template_id), _number(template_id)
    if num in _TO_CUSTOMERS.get(fam, ()):
        return CUSTOMERS
    if num in _TO_TENANT_IN_CUSTOMER_FAMILY.get(fam, ()):
        return TENANT
    return _FAMILY_RECIPIENT.get(fam, TENANT)


def branding(template_id: str) -> str:
    """What the send code applies (email_service.uses_platform_branding): Zoiko Billing for security and ops mail and for mail
    with no organisation (staff, prospects), otherwise the organisation's own branding."""
    if recipient_type(template_id) in (STAFF, PROSPECTS) or _family(template_id) in PLATFORM_FAMILIES_BY_CODE:
        return "zoiko_billing"
    return "organisation"


@lru_cache(maxsize=1)
def _catalogue() -> Dict[str, Dict[str, Any]]:
    """Both registries joined: the notifications catalogue (title, subject, wording) and the foundation registry (family,
    description). ZB-GEN-000 is the internal carrier of the notification pipeline, not a template anyone switches."""
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY as notif
    from app.services.email_foundation.registries import TEMPLATE_REGISTRY as found

    out: Dict[str, Dict[str, Any]] = {}
    for tid in sorted(set(notif) | set(found)):
        if tid == "ZB-GEN-000":
            continue
        n, f = notif.get(tid), found.get(tid)
        out[tid] = {
            "name": (n.title if n else None) or (f.description if f else tid),
            "family": (f.family if f else None) or _family(tid),
            "meta": n,
        }
    return out


@lru_cache(maxsize=1)
def _template_files() -> Dict[str, str]:
    """template id -> its own HTML file, read from the send calls in email_service (code is the truth)."""
    from app.services import email_service as es

    found: Dict[str, str] = {}
    for chunk in re.split(r"\ndef ", inspect.getsource(es)):
        for call in re.finditer(r'send_approval_email\(\s*[\w\.]+,\s*"([\w\-]+\.html)"', chunk):
            html = call.group(1)
            explicit = re.search(r'"template_id":\s*"(ZB-[A-Z]+-\d+)"', chunk[call.start():])
            tid = explicit.group(1) if explicit else es.TEMPLATE_NAME_TO_ID.get(html)
            if tid and html not in _GENERIC_FILES:
                found.setdefault(tid, html)
    for html, tid in es.TEMPLATE_NAME_TO_ID.items():
        if html not in _GENERIC_FILES:
            found.setdefault(tid, html)
    found.pop("ZB-SEC-003", None)      # the reset mail is rendered by the notification renderer, not the org-admin reset file
    return found


def _person(user: Optional[User]) -> Optional[str]:
    if user is None:
        return None
    name = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return name or f"User #{user.id}"


def _row_view(tid: str, entry: Dict[str, Any], state: Optional[NotificationTemplateState], users: Dict[int, User]) -> Dict[str, Any]:
    always_on = is_always_on(tid)
    if always_on:
        enabled = True
    elif state is None:
        enabled = default_enabled(tid)
    else:
        enabled = bool(state.enabled)
    rtype = recipient_type(tid)
    brand = branding(tid)
    return {
        "template_id": tid,
        "name": entry["name"],
        "family": entry["family"],
        "recipient_type": rtype,
        "recipient_label": RECIPIENT_LABELS[rtype],
        "branding": brand,
        "branding_label": "Zoiko Billing" if brand == "zoiko_billing" else "Organisation",
        "enabled": enabled,
        "always_on": always_on,
        "default_off": tid in DEFAULT_OFF_TEMPLATES,
        "note": ALWAYS_ON_NOTE if always_on else TEMPLATE_NOTES.get(tid),
        "changed_by": _person(users.get(state.changed_by_user_id)) if state is not None and state.changed_by_user_id else None,
        "changed_at": state.changed_at if state is not None else None,
        "reason": state.reason if state is not None else None,
        "has_preview": True,
    }


def list_templates(db: Session) -> Dict[str, Any]:
    cat = _catalogue()
    states = {s.template_id: s for s in db.query(NotificationTemplateState).all()}
    ids = {s.changed_by_user_id for s in states.values() if s.changed_by_user_id}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    items = [_row_view(tid, entry, states.get(tid), users) for tid, entry in cat.items()]
    return {
        "items": items,
        "total": len(items),
        "families": sorted({i["family"] for i in items}),
        "recipient_types": [{"value": k, "label": v} for k, v in RECIPIENT_LABELS.items()],
    }


def get_template(db: Session, template_id: str) -> Dict[str, Any]:
    cat = _catalogue()
    if template_id not in cat:
        raise TemplateNotFound(template_id)
    state = db.query(NotificationTemplateState).filter(NotificationTemplateState.template_id == template_id).first()
    users = {}
    if state is not None and state.changed_by_user_id:
        u = db.query(User).filter(User.id == state.changed_by_user_id).first()
        users = {u.id: u} if u else {}
    return _row_view(template_id, cat[template_id], state, users)


def set_template_enabled(db: Session, actor: User, template_id: str, enabled: bool, reason: str) -> Dict[str, Any]:
    """Switch one template on or off. The reason is required (at least REASON_MIN characters); security templates refuse to
    go off. The state row and the audit row are committed together."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if template_id not in _catalogue():
        raise TemplateNotFound(template_id)
    reason = (reason or "").strip()
    if len(reason) < REASON_MIN:
        raise ValueError(f"Give a reason of at least {REASON_MIN} characters.")
    if is_always_on(template_id) and not enabled:
        raise AlwaysOnTemplateError(f"{ALWAYS_ON_NOTE}. {template_id} cannot be switched off.")
    svc = NotificationTemplateStateService(db)
    was = svc.is_enabled(template_id)
    svc.set_enabled(template_id, enabled, reason=reason, actor_id=actor.id)
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="platform_administrator", action=PlatformAuditAction.UPDATE,
        entity_type="EmailTemplate", entity_id=None,
        old_values={"enabled": was}, new_values={"enabled": enabled},
        metadata={"event": ENABLED_EVENT if enabled else DISABLED_EVENT, "template_id": template_id,
                  "at": datetime.now(timezone.utc).isoformat()},
        reason=reason)
    db.commit()
    return get_template(db, template_id)


def _sample(name: str) -> str:
    return f"[{name}]"


def preview(db: Session, template_id: str) -> Dict[str, Any]:
    """Reuses the existing preview renderer (BillingAdminService.preview_email_template). A template with its own HTML file is
    shown with that file; any other is shown in the standard notification layout with the catalogue wording. Sample values
    appear as [variable_name]. Nothing is sent."""
    from app.modules.billing.services.admin_service import BillingAdminService

    cat = _catalogue()
    if template_id not in cat:
        raise TemplateNotFound(template_id)
    entry = cat[template_id]
    meta = entry["meta"]
    admin = BillingAdminService(db)
    def fill(text: str) -> str:
        text = re.sub(r"\{\{\s*([\w\.]+)\s*\}\}", lambda m: _sample(m.group(1)), text or "")
        return re.sub(r"\{([\w\.]+)\}", lambda m: _sample(m.group(1)), text)      # some catalogue copy uses {name}

    html_file = _template_files().get(template_id)
    if html_file:
        found = admin.preview_email_template(html_file)
        res = admin.preview_email_template(html_file, {v: _sample(v) for v in found.variables_found})
        subject = fill(meta.subject) if meta and meta.subject else res.subject
        return {"template_id": template_id, "name": entry["name"], "subject": subject, "rendered_html": res.rendered_html,
                "source": "template_file", "source_label": f"Template file {html_file}"}

    subject = fill(meta.subject) if meta else entry["name"]
    body = fill(meta.body_template).replace("\n", "<br>") if meta else (
        "The wording of this email is written by the code that sends it.")
    variables = {
        "notification_title": fill(meta.title) if meta else entry["name"],
        "notification_body": body,
        "preheader": fill(meta.preheader) if meta else "",
        "primary_action_label": (meta.primary_action_label if meta else "") or "Open Zoiko Billing",
        "primary_action_url": "#",
        "recipient_first_name": "Alex",
        "company_name": "Zoiko Billing" if branding(template_id) == "zoiko_billing" else "[organisation name]",
        "logo_url": "",
    }
    res = admin.preview_email_template("account_notification.html", variables)
    return {"template_id": template_id, "name": entry["name"], "subject": subject, "rendered_html": res.rendered_html,
            "source": "catalogue", "source_label": "Catalogue wording in the standard notification layout"}
