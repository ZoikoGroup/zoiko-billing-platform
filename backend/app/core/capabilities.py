"""
core/capabilities.py
----------------------
ZB-SA-CMD-003 §26 — real, enforced capability-based authorization.

Two-dimensional model:
  - `UserRole.SUPER_ADMIN` (auth/models.py) remains the FLOOR every
    Command Center endpoint requires — unchanged, still the base identity
    check (a super_admin belongs to no organization, requires MFA, etc.).
  - `PlatformRole` (auth/models.py) narrows WHICH capabilities that
    specific super_admin account holds within the Command Center surface.
    A NULL `platform_role` grants NO capabilities (GOV-01). Earlier
    versions treated NULL as PLATFORM_ADMINISTRATOR; migration a7c3e91d4b52
    backfilled every existing super_admin to an explicit
    `platform_administrator`, and every creation path now sets a platform
    role explicitly. A NULL role is logged as a warning and denied.

This replaces the session-5 scaffolding (where every capability resolved
to the same coarse `get_current_super_admin` check) with real
differentiation: a `support_operator` calling an `auditor`-only or
`platform_administrator`-only endpoint now gets a genuine 403, not a
documented-but-unenforced gap.
"""

import logging
import time
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_super_admin
from app.core.exceptions import ForbiddenException
from app.database import get_db
from app.modules.auth.models import PlatformRole

logger = logging.getLogger(__name__)

# capability -> set of PlatformRoles that hold it. PLATFORM_ADMINISTRATOR
# is implicitly added to every capability below (see require_capability) —
# it is never listed explicitly to avoid the list silently drifting if a
# capability is added here without remembering to include it.
_CAPABILITY_ROLE_MAP: dict[str, set[PlatformRole]] = {
    "triage.read": {
        PlatformRole.SUPPORT_OPERATOR, PlatformRole.SECURITY_OPERATOR,
        PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR,
    },
    "reliability.read": {
        PlatformRole.RELIABILITY_OPERATOR, PlatformRole.SECURITY_OPERATOR,
        PlatformRole.AUDITOR, PlatformRole.SUPPORT_OPERATOR,
    },
    "governance.read": {
        PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR,
        PlatformRole.AUDITOR, PlatformRole.SUPPORT_OPERATOR,
    },
    "tenant_support.request": {PlatformRole.SUPPORT_OPERATOR},
    "tenant_support.activate": {PlatformRole.SUPPORT_OPERATOR},
    "tenant_support.exit": {PlatformRole.SUPPORT_OPERATOR},
    "tenant_support.approve": {PlatformRole.SECURITY_OPERATOR, PlatformRole.PLATFORM_ADMINISTRATOR},
    "tenant_support.revoke": {PlatformRole.SECURITY_OPERATOR, PlatformRole.PLATFORM_ADMINISTRATOR},
    "tenant_support.break_glass": {PlatformRole.SECURITY_OPERATOR},
    "tenant_support.review_break_glass": {PlatformRole.SECURITY_OPERATOR, PlatformRole.AUDITOR},
    "incident.acknowledge": {PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR},
    "incident.assign": {PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR},
    "incident.transition": {PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR},
    "incident.suppress": {PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR},
    "job.retry": {PlatformRole.RELIABILITY_OPERATOR},
    # B3 — manual resend of a failed/suppressed email delivery. Same
    # operational-write precedent as job.retry (RELIABILITY_OPERATOR), plus
    # SECURITY_OPERATOR since a resend can be the fix for a security-relevant
    # suppression review.
    "email_delivery.resend": {PlatformRole.RELIABILITY_OPERATOR, PlatformRole.SECURITY_OPERATOR},
    "audit.read": {PlatformRole.SECURITY_OPERATOR, PlatformRole.AUDITOR},
    "launch_readiness.read": {PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR},
    "global_search.read": {
        PlatformRole.SUPPORT_OPERATOR, PlatformRole.SECURITY_OPERATOR,
        PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR,
    },
    "metric_dictionary.read": {
        PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR,
        PlatformRole.AUDITOR, PlatformRole.FINANCE_READONLY,
    },
    "financial_consistency.read": {PlatformRole.AUDITOR, PlatformRole.FINANCE_READONLY},
    # MUTATING reconciliation actions (manually triggering a run — including
    # the Stripe-comparison leg — and acknowledging/resolving exceptions)
    # were previously gated behind the SAME `financial_consistency.read`
    # capability as the read-only report endpoints. That let a
    # FINANCE_READONLY account — a role whose own name promises read-only
    # access — actually mutate reconciliation state, breaking the read/write
    # split this file otherwise enforces everywhere else (circuit_breaker.read
    # vs .manage, platform_config.read vs .manage, commercial_financial.read
    # vs .write). SECURITY_OPERATOR is this codebase's established
    # "operational write" role for consequential platform mutations
    # (commercial_payment.write, commercial_financial.write,
    # circuit_breaker.manage, platform_config.manage) — reconciliation writes
    # follow the same precedent.
    "financial_consistency.write": {PlatformRole.SECURITY_OPERATOR},
    "circuit_breaker.read": {
        PlatformRole.SECURITY_OPERATOR, PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR,
    },
    "circuit_breaker.manage": {PlatformRole.SECURITY_OPERATOR},
    # ── Phase 4 (G-02/G-03) — configuration governance ────────────────────
    # Reading the configuration inventory is an operator-level need (every
    # platform role may need to see what thresholds/integrations exist);
    # MUTATING platform settings is a security-operator function, audited.
    "platform_config.read": {
        PlatformRole.SUPPORT_OPERATOR, PlatformRole.SECURITY_OPERATOR,
        PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR,
    },
    "platform_config.manage": {PlatformRole.SECURITY_OPERATOR},
    "platform_role.manage": set(),  # PLATFORM_ADMINISTRATOR only — see below
    # ── Plane 1 Commercial Billing capabilities ─────────────────────────────
    "commercial_quote.write": {PlatformRole.SUPPORT_OPERATOR},
    "commercial_quote.approve": {PlatformRole.AUDITOR},
    "commercial_payment.write": {PlatformRole.SECURITY_OPERATOR},
    "commercial_financial.read": {PlatformRole.AUDITOR, PlatformRole.FINANCE_READONLY},
    # Deliberately SECURITY_OPERATOR, not AUDITOR: AUDITOR already holds
    # commercial_quote.approve (independent-review role, §25 maker-checker),
    # so the same person must not also be the one authoring/finalizing/
    # sending the Plane 1 invoices those quotes convert into. SECURITY_OPERATOR
    # already holds commercial_payment.write (the operational money-movement
    # role) — invoice creation/finalize/void/send is the same class of
    # operational write the payment side already trusts it with, and every
    # payment allocation needs a finalized invoice to allocate against, so
    # splitting invoice-write into a third role would just force two operator
    # roles to complete one workflow with no separation-of-duties benefit.
    "commercial_financial.write": {PlatformRole.SECURITY_OPERATOR},
    # PLATFORM_ADMINISTRATOR only (empty explicit set, same pattern as
    # platform_role.manage) — activating a trial program is a commercial
    # policy decision, not a day-to-day operational task.
    "commercial_evaluation_program.write": set(),
    # ── Global Tax Reference Registry (ZB-TAX-ARCH-001 Phase 1) ─────────────
    # Maker (TAX_REVIEWER) and checker/publisher (TAX_PUBLISHER) are distinct
    # roles, and all three are EXPLICIT_ONLY: a PLATFORM_ADMINISTRATOR does not
    # implicitly hold them, so registry publication is never open to every
    # super admin (§10.1, §14.1 two-person review).
    "tax_registry.read": {PlatformRole.TAX_REVIEWER, PlatformRole.TAX_PUBLISHER},
    "tax_registry.write": {PlatformRole.TAX_REVIEWER},
    "tax_registry.approve": {PlatformRole.TAX_PUBLISHER},
    # ── Webhook inbox (P0-6): the reliability operator reads inbox counts and
    # metadata and replays failed / dead-letter events. Explicit-only: payload
    # bodies are never exposed and a replay re-runs money-affecting handlers.
    "webhook_inbox.read": {PlatformRole.RELIABILITY_OPERATOR},
    "webhook_inbox.replay": {PlatformRole.RELIABILITY_OPERATOR},
    # Task 12: aggregate per-scope health (no customer data). Read-only for both roles.
    "ops_health.read": {PlatformRole.RELIABILITY_OPERATOR, PlatformRole.AUDITOR},
    # Task 12 (spec 05): close a tenant reconciliation period (the "maker", same role as other reconciliation writes) and
    # the second-person override over unresolved items (platform administrator only; MFA; never the same user).
    "reconciliation_period.close": {PlatformRole.SECURITY_OPERATOR},
    "reconciliation_period.override": set(),
    # ── Tenant tax approvals (P0-9): Zoiko's approver decides a tenant's tax
    # activation / regime change from a redacted view. Explicit-only.
    "tenant_tax.read": {PlatformRole.TENANT_TAX_APPROVER},
    "tenant_tax.decide": {PlatformRole.TENANT_TAX_APPROVER},
    # Counts-only compliance dashboard: no identifiers, no amounts.
    "tax_compliance.read": {PlatformRole.TENANT_TAX_APPROVER, PlatformRole.TAX_PUBLISHER, PlatformRole.AUDITOR},
    # ── Certification & release (P0-10). Read is open to the tax publisher and
    # auditor; only the release signatory signs, and only gates assigned to them.
    "tax_certification.read": {PlatformRole.RELEASE_SIGNATORY, PlatformRole.TAX_PUBLISHER, PlatformRole.AUDITOR},
    "tax_certification.sign": {PlatformRole.RELEASE_SIGNATORY},
    # Release evidence bundle and gate evidence view (read-only, audited): release signatory and auditor.
    "tax_certification.evidence": {PlatformRole.RELEASE_SIGNATORY, PlatformRole.AUDITOR},
    # Registering scopes, moving state, reopening, switching flags (G8 only). The
    # tax publisher and auditor stay read-only on this screen.
    "tax_certification.manage": {PlatformRole.RELEASE_SIGNATORY},
    # Assigning gates to signatories is a platform-administration decision.
    "tax_certification.assign": set(),
    # R2-2: change a flag's enforcement mode (off | audit | enforce). Platform administrator (implicit), with
    # MFA step-up, a reason and an audit entry. Not explicit-only.
    "tax_certification.mode": set(),
    # R3-1 (D-R2-c): list unmatched scopes and set their seller / registration. Platform administrator (implicit),
    # MFA step-up, a reason and an audit entry. Not explicit-only.
    "tax_certification.backfill": set(),
    # R2-2: the tax publisher's (Tax Lead) signature on a grandfather exception. Explicit-only.
    "tax_certification.grandfather_publish": {PlatformRole.TAX_PUBLISHER},
    # Rollout controls (17 Dec 2026): the platform administrator (implicit) changes modes; the release signatory and the
    # auditor can read them. Not explicit-only, so the platform administrator holds both.
    "rollout.read": {PlatformRole.RELEASE_SIGNATORY, PlatformRole.AUDITOR},
    "rollout.manage": set(),
    # T4 (22 Dec 2026): accept thresholds proposed from the operations baseline. Platform administrator (implicit), MFA, audited.
    "ops_health.accept_thresholds": set(),
    # Invite Zoiko staff (22 Dec 2026): request, approve (a different administrator, MFA), reject or withdraw an invitation.
    "platform_staff.manage": set(),
    # Email templates page (24 Dec 2026): switch a ZB-* email template on or off (reason required, audited; ZB-SEC-* never off).
    "email_template.manage": set(),
}

CAPABILITIES = set(_CAPABILITY_ROLE_MAP.keys())

# Capabilities the implicit PLATFORM_ADMINISTRATOR grant does NOT cover: they
# are held only by the roles listed for them in _CAPABILITY_ROLE_MAP.
EXPLICIT_ONLY_CAPABILITIES: frozenset[str] = frozenset({
    "tenant_support.break_glass",
    "tax_registry.read",
    "tax_registry.write",
    "tax_registry.approve",
    "webhook_inbox.read",
    "webhook_inbox.replay",
    "ops_health.read",
    "tenant_tax.read",
    "tenant_tax.decide",
    "tax_compliance.read",
    "tax_certification.read",
    "tax_certification.sign",
    "tax_certification.evidence",
    "tax_certification.manage",
    "tax_certification.grandfather_publish",
})


def _held_platform_roles(user) -> frozenset:
    """Every platform role the user holds: the rows in user_platform_roles plus the single column (an older user has
    only the column). Empty when unset (nothing granted)."""
    roles = getattr(user, "platform_roles", None)
    if roles is None:                       # a stand-in object that only carries the single attribute
        single = getattr(user, "platform_role", None)
        return frozenset([single]) if single else frozenset()
    return frozenset(roles)


def _effective_platform_role(user) -> PlatformRole | None:
    """The user's primary platform role, or None when unset (NULL grants nothing)."""
    return user.platform_role or None


def _describe_role(user) -> str:
    roles = sorted(r.value for r in _held_platform_roles(user))
    return ", ".join(roles) if roles else "none assigned"


def has_capability(user, capability: str) -> bool:
    if capability not in _CAPABILITY_ROLE_MAP:
        raise ValueError(f"Unknown capability: {capability!r}. Add it to _CAPABILITY_ROLE_MAP first.")
    held = _held_platform_roles(user)
    if not held:
        logger.warning(
            "Super admin %s has no platform_role; denying capability %r. "
            "Assign an explicit platform role.",
            getattr(user, "email", getattr(user, "id", "?")), capability,
        )
        return False
    # Any held role that grants the capability is enough (roles add up; the conflict matrix keeps the dangerous
    # pairs from ever being held together).
    if PlatformRole.PLATFORM_ADMINISTRATOR in held and capability not in EXPLICIT_ONLY_CAPABILITIES:
        return True
    return bool(held & _CAPABILITY_ROLE_MAP[capability])


_denial_cache: dict[tuple, float] = {}
_DENIAL_DEDUP_SECONDS = 60


def _should_audit_denial(actor_id: Any, capability: str) -> bool:
    """Rate-limit denial audit events to one per (actor, capability) per minute window."""
    key = (str(actor_id), capability)
    now = time.time()
    last = _denial_cache.get(key, 0.0)
    if now - last < _DENIAL_DEDUP_SECONDS:
        return False
    _denial_cache[key] = now
    if len(_denial_cache) > 2000:
        cutoff = now - _DENIAL_DEDUP_SECONDS
        to_del = [k for k, v in _denial_cache.items() if v <= cutoff]
        for k in to_del:
            _denial_cache.pop(k, None)
    return True


def _deny(request, db, current_user, capability: str):
    """Audit (rate-limited) and raise the 403 for a missing capability."""
    actor_id = getattr(current_user, "id", None)
    if actor_id and _should_audit_denial(actor_id, capability):
        try:
            from app.modules.super_admin.audit_service import PlatformAuditService
            from app.modules.super_admin.models import PlatformAuditAction

            path = request.url.path if request and hasattr(request, "url") else None
            corr_id = getattr(request.state, "correlation_id", None) if request and hasattr(request, "state") else None
            audit_svc = PlatformAuditService(db)
            audit_svc.log_no_commit(
                actor_id=actor_id,
                action=PlatformAuditAction.PLATFORM_ACCESS_DENIED,
                entity_type="capability",
                entity_id=None,
                metadata={"capability": capability, "request_path": path},
                correlation_id=corr_id,
                reason=f"Missing required capability: {capability}",
            )
            db.commit()
        except Exception as audit_err:
            logger.warning("Failed to record PLATFORM_ACCESS_DENIED audit: %s", audit_err)
            try:
                db.rollback()
            except Exception:
                pass

    raise ForbiddenException(
        f"Your platform role ({_describe_role(current_user)}) "
        f"does not include the '{capability}' capability."
    )


def require_capability(capability: str):
    """Dependency factory. Raises ValueError at import time (not at
    request time) for an undeclared capability name."""
    if capability not in _CAPABILITY_ROLE_MAP:
        raise ValueError(f"Unknown capability: {capability!r}. Add it to _CAPABILITY_ROLE_MAP first.")

    def _dependency(
        request: Request = None,
        db: Session = Depends(get_db),
        current_user=Depends(get_current_super_admin),
    ):
        if not has_capability(current_user, capability):
            _deny(request, db, current_user, capability)
        return current_user

    return _dependency


def require_any_capability(*capabilities: str):
    """Like require_capability, but passes when the caller holds ANY of the
    listed capabilities. Used where two roles legitimately reach the same
    owner-scoped endpoint by different paths (e.g. a break-glass opener and
    a normal requester both need to view and exit their own grant)."""
    for capability in capabilities:
        if capability not in _CAPABILITY_ROLE_MAP:
            raise ValueError(f"Unknown capability: {capability!r}. Add it to _CAPABILITY_ROLE_MAP first.")

    def _dependency(
        request: Request = None,
        db: Session = Depends(get_db),
        current_user=Depends(get_current_super_admin),
    ):
        if not any(has_capability(current_user, c) for c in capabilities):
            _deny(request, db, current_user, " or ".join(capabilities))
        return current_user

    return _dependency


#: P0-9: the dependency the tenant tax decision routes use (guide name). It is a
#: Super Admin with the explicit tenant_tax_approver platform role; the
#: tenant's organization is read from the proposal record, never from the login.
get_current_tenant_tax_approver = require_capability("tenant_tax.decide")
