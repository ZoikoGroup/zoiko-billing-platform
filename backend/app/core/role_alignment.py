"""Role alignment gate (decisions of 15 Dec 2026).

Some routes are open to more tenant roles than the specs allow (Billing Admin passes `get_current_billing_admin`
because Org Admin does). ROLE_ALIGNMENT_MODE moves them to the specified roles without a big bang:

  off      (default) exactly today's behaviour. Nothing is recorded.
  audit    today's behaviour, and every request a role could make today but the aligned rule would refuse is
           counted (tenant, action, role, day) so the Super Admin report shows who would be affected.
  enforce  the aligned rule decides; roles outside it get a 403.

The Super Admin switches modes, in the environment. Counting never blocks or slows a request: it runs in its own
session, and any failure to count is swallowed (and logged).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Collection

from fastapi import Depends
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.sql import func

from app.config import settings
from app.core.dependencies import (
    ROLE_AUDITOR, ROLE_BILLING_ADMIN, ROLE_FINANCE_APPROVER, ROLE_ORG_ADMIN, ROLE_SUPER_ADMIN, _role_value, get_current_user,
)
from app.core.exceptions import ForbiddenException
from app.database import Base

logger = logging.getLogger(__name__)

MODES = ("off", "audit", "enforce")


class RoleAlignmentEvent(Base):
    """One counter per tenant, action, role and day: how many requests the aligned rule would have refused."""
    __tablename__ = "role_alignment_events"
    __table_args__ = (UniqueConstraint("organization_id", "action", "role", "day", name="uq_role_alignment_event"),)

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    action = Column(String(80), nullable=False, index=True)
    role = Column(String(40), nullable=False)
    day = Column(Date, nullable=False)
    would_refuse_count = Column(Integer, nullable=False, default=0)
    first_seen = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


#: Actions that have their own named setting instead of relying on the global default. New features (period close,
#: approval threshold) must never switch on just because ROLE_ALIGNMENT_MODE is audit or enforce for something else.
ACTION_OWN_SETTING = {"tenant_period_close": "TENANT_PERIOD_CLOSE", "approval_threshold.apply": "APPROVAL_THRESHOLD_MODE"}


def env_mode(action: str | None = None) -> str:
    """Steps 3 and 4 of the resolution order: the environment (ROLE_ALIGNMENT_MODES entry, the action's own named setting,
    else ROLE_ALIGNMENT_MODE), else off. An unknown value is treated as off, so a typo can never switch a rule on."""
    own = (getattr(settings, "ROLE_ALIGNMENT_MODES", None) or {}).get(action) if action else None
    if not own and action in ACTION_OWN_SETTING:          # an action with its own named flag (e.g. TENANT_PERIOD_CLOSE)
        # Its own flag is the only switch: ROLE_ALIGNMENT_MODE (the global default) does not turn it on.
        mode = str(getattr(settings, ACTION_OWN_SETTING[action], "off") or "off").lower()
        return mode if mode in MODES else "off"
    mode = str(own or getattr(settings, "ROLE_ALIGNMENT_MODE", "off") or "off").lower()
    return mode if mode in MODES else "off"


def current_mode(action: str | None = None, organization_id=None) -> str:
    """The mode for one action and (optionally) one tenant. Order: the tenant's override, the global database mode
    (Super Admin > Rollout controls, no restart needed), then the environment, then off (app/core/rollout.py). With nothing
    stored in the database this is exactly the environment value, as before. When the database can't be read: the last known
    value, else the strict side, never the default (item 384)."""
    if action:
        from app.core import rollout

        stored = rollout.stored_mode(action, organization_id)
        if stored in MODES:
            return stored
    return env_mode(action)


def record_would_refuse(organization_id, action: str, role: str) -> None:
    """Count one would-refuse (or, for the checker rules, one would-hold: role is then "hold"). Own session; never raises."""
    try:
        from app.database import SessionLocal

        today = date.today()
        now = datetime.now(timezone.utc)
        with SessionLocal() as db:
            row = (db.query(RoleAlignmentEvent)
                   .filter_by(organization_id=organization_id, action=action, role=role, day=today).first())
            if row is None:
                db.add(RoleAlignmentEvent(organization_id=organization_id, action=action, role=role, day=today,
                                          would_refuse_count=1, first_seen=now, last_seen=now))
            else:
                row.would_refuse_count = (row.would_refuse_count or 0) + 1
                row.last_seen = now
            db.commit()
        logger.info("[ROLE_ALIGNMENT] would refuse: org=%s action=%s role=%s", organization_id, action, role)
    except Exception:  # counting must never affect the request
        logger.exception("[ROLE_ALIGNMENT] could not record a would-refuse (org=%s action=%s role=%s)", organization_id, action, role)


def _phrase(roles: Collection[str]) -> str:
    names = {ROLE_ORG_ADMIN: "organization admin", ROLE_FINANCE_APPROVER: "finance approver",
             ROLE_BILLING_ADMIN: "billing admin", ROLE_AUDITOR: "auditor"}
    shown = [names[r] for r in (ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER, ROLE_BILLING_ADMIN, ROLE_AUDITOR) if r in roles]
    return " or ".join(shown) or "a different role"


#: action -> (roles allowed today, roles allowed once enforced). Filled by aligned_gate, so the capability list the
#: screens use is always the same rule the route applies.
GATE_RULES: dict[str, tuple[frozenset, frozenset]] = {}


def aligned_gate(action: str, *, legacy: Collection[str], aligned: Collection[str]):
    """A route dependency. `legacy` = roles allowed today, `aligned` = roles allowed once enforced.
    `action` is the stable name shown in the Super Admin report."""
    legacy_set, aligned_set = frozenset(legacy), frozenset(aligned)
    GATE_RULES[action] = (legacy_set, aligned_set)

    def dependency(current_user=Depends(get_current_user)):
        role = _role_value(current_user)
        mode = current_mode(action, getattr(current_user, "organization_id", None))
        if mode == "enforce":
            if role not in aligned_set:
                raise ForbiddenException(f"This action requires {_phrase(aligned_set)} privileges. Your role: {role}")
            return current_user
        if role not in legacy_set:
            raise ForbiddenException(f"This action requires {_phrase(legacy_set)} privileges. Your role: {role}")
        if mode == "audit" and role not in aligned_set:
            record_would_refuse(getattr(current_user, "organization_id", None), action, role)
        return current_user

    dependency.__name__ = f"aligned_gate_{action.replace('.', '_')}"
    return dependency


_PLATFORM = {ROLE_SUPER_ADMIN}
_BILLING_LEGACY = {ROLE_ORG_ADMIN, ROLE_BILLING_ADMIN, ROLE_SUPER_ADMIN}

# Ready-made gates, one per rule, so every route that shares a rule shares its action name in the report.
org_admin_only = lambda action: aligned_gate(action, legacy=_BILLING_LEGACY, aligned={ROLE_ORG_ADMIN} | _PLATFORM)  # noqa: E731
# Finance Approver already has access (granted 15 Dec 2026 without a flag: it only adds access). Billing Admin keeps it
# until the action is enforced.
org_admin_or_finance = lambda action: aligned_gate(  # noqa: E731
    action, legacy=_BILLING_LEGACY | {ROLE_FINANCE_APPROVER}, aligned={ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER} | _PLATFORM)


# ── Checker rules (held, not refused) ──────────────────────────────────────────────────────────────────────────
def tenant_has_finance_approver(db, organization_id) -> bool:
    """True when the tenant has at least one active Finance Approver user. Without one, the checker rules do nothing
    and today's flow applies (the platform tenant_tax_approver acts as checker for activations)."""
    from app.modules.auth.models import User, UserRole  # local: avoids an import cycle at module load

    return db.query(User.id).filter(User.organization_id == organization_id, User.role == UserRole.FINANCE_APPROVER,
                                    User.is_active == True).first() is not None  # noqa: E712


def must_hold(db, action: str, organization_id) -> bool:
    """Should this write wait for the tenant's Finance Approver?
    off: never. audit: never, but count what would have been held. enforce: yes, when the tenant has a Finance Approver."""
    mode = current_mode(action, organization_id)
    if mode == "off" or organization_id is None or not tenant_has_finance_approver(db, organization_id):
        return False
    if mode == "audit":
        record_would_refuse(organization_id, action, "hold")
        return False
    return True


def guard(db, action: str, organization_id, violated: bool, message: str, role: str = "guard") -> None:
    """A safety check that refuses something (e.g. removing the last Org Admin), behind its own per-action mode.
    off: nothing. audit: count what would be refused, allow. enforce: refuse."""
    if not violated:
        return
    mode = current_mode(action, organization_id)
    if mode == "off":
        return
    if mode == "audit":
        record_would_refuse(organization_id, action, role)
        return
    raise ForbiddenException(message)


# Capabilities that are plain role sets today (no flag). Mirrors the route gates named in the comment.
_FIXED_CAPABILITIES: dict[str, frozenset] = {
    "invoice.issue": frozenset(_BILLING_LEGACY),             # finalize, cancel, void: get_current_billing_admin
    "audit_log.read": frozenset(_BILLING_LEGACY),            # /billing/audit-logs
    "einvoice.read": frozenset(_BILLING_LEGACY),             # /api/v1/tax/einvoices, operations
    "debit_note.create": frozenset(_BILLING_LEGACY),
    "settings_health.read": frozenset(_BILLING_LEGACY),     # /billing/settings/health
    "customer_import.use": frozenset(_BILLING_LEGACY),      # /billing/customers/template-rows
    "tax_evidence.read": frozenset({ROLE_ORG_ADMIN, ROLE_BILLING_ADMIN, ROLE_FINANCE_APPROVER, ROLE_SUPER_ADMIN}),
    "tax_reports.read": frozenset({ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER, ROLE_SUPER_ADMIN}),
    "finance_approval.decide": frozenset({ROLE_FINANCE_APPROVER}),
    "tax_registration.check": frozenset({ROLE_FINANCE_APPROVER}),
    "tax_activation.check": frozenset({ROLE_FINANCE_APPROVER}),
    # Finance Approver model (16 Dec 2026). Reads are open to every tenant role (no gate on the routes); everything that
    # creates, edits or issues a billing document is the billing operator's (Org Admin, Billing Admin).
    "invoice.read": frozenset({ROLE_ORG_ADMIN, ROLE_BILLING_ADMIN, ROLE_FINANCE_APPROVER, ROLE_AUDITOR, ROLE_SUPER_ADMIN}),
    "customer.read": frozenset({ROLE_ORG_ADMIN, ROLE_BILLING_ADMIN, ROLE_FINANCE_APPROVER, ROLE_AUDITOR, ROLE_SUPER_ADMIN}),
    "billing_document.write": frozenset(_BILLING_LEGACY),    # create/edit customers, products, quotes, invoices, notes
    "org_settings.write": frozenset({ROLE_ORG_ADMIN, ROLE_SUPER_ADMIN}),
    "users.manage": frozenset({ROLE_ORG_ADMIN, ROLE_SUPER_ADMIN}),
    "india_evidence.manage": frozenset({ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER, ROLE_SUPER_ADMIN}),
    "approvals.view": frozenset({ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER}),    # the Approvals inbox: Org Admin sees, FA decides
    "approvals.decide": frozenset({ROLE_FINANCE_APPROVER}),
    "period_close.view": frozenset({ROLE_ORG_ADMIN, ROLE_FINANCE_APPROVER}),
    "period_close.request": frozenset({ROLE_ORG_ADMIN}),
    "period_close.decide": frozenset({ROLE_FINANCE_APPROVER}),
    "approval_threshold.propose": frozenset({ROLE_ORG_ADMIN}),
    "approval_threshold.decide": frozenset({ROLE_FINANCE_APPROVER}),
}


def capabilities_for(role: str, organization_id=None) -> dict[str, bool]:
    """What this role can do right now, per the current mode of each action. The server still enforces every route:
    this list only lets a screen hide what the person cannot do instead of calling and being refused."""
    out = {name: role in allowed for name, allowed in _FIXED_CAPABILITIES.items()}
    for action, (legacy, aligned) in GATE_RULES.items():
        out[action] = role in (aligned if current_mode(action, organization_id) == "enforce" else legacy)
    # New features that are switched off do not exist for the screens either.
    if current_mode("tenant_period_close", organization_id) == "off":
        for k in ("period_close.view", "period_close.request", "period_close.decide"):
            out[k] = False
    if current_mode("approval_threshold.apply", organization_id) == "off":
        for k in ("approval_threshold.propose", "approval_threshold.decide"):
            out[k] = False
    return dict(sorted(out.items()))
