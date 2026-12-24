"""
modules/auth/mfa_service.py
---------------------------
Server-enforced TOTP MFA for Super Admin accounts — STEP-UP ONLY
(ZB-SA-CMD-003 v3.0 master directive).

Normal login NEVER involves MFA: login_user() issues a real access/refresh
token pair to every role on a plain password check, with no mfa_status /
mfa_token side-channel and no enrollment redirect. There is deliberately no
fallback around this.

What MFA still guards — and the ONLY thing it guards — is privileged
actions taken from an already-authenticated session:

  * privileged tenant access activation (privileged_access_service)
  * circuit-breaker engage/lift, proposal and decision (§9)
  * any other operation routed through verify_step_up()

verify_step_up() reuses the same SuperAdminMFA row, TOTP secret and
account-level lockout counter that enrollment set up, never mints tokens,
and requires a FRESH code on every call (replay protection). A frontend
"MFA passed" flag has no bearing on any of this: enforcement is always a
server-side database check inside this module at the moment of the action.

Enrollment is self-service from an authenticated Super Admin session via
start_enrollment()/verify_enrollment() (exposed at /auth/mfa/setup/*) —
NOT at login. Secrets are encrypted at rest (core/mfa_crypto.py, a key
separate from the JWT signing key). Recovery codes: only their SHA-256
hash is ever stored (same pattern as SecurityActionToken). Neither is ever
logged.
"""

from app.core.time_utils import utc_now_naive
import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional

import pyotp
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from fastapi import BackgroundTasks

from app.config import settings
from app.core.exceptions import BadRequestException, UnauthorizedException
from app.core.mfa_crypto import decrypt_secret, encrypt_secret
from app.core.security import verify_password
from app.modules.auth.models import SuperAdminMFA, SuperAdminMFARecoveryCode, User, UserRole

logger = logging.getLogger("zoiko_billing.auth.mfa")

RECOVERY_CODE_COUNT = 10


class MfaAudit:
    """Where an MFA event is recorded (Phase 5d). A Super Admin's events go
    to the platform audit log as before. A tenant user's go to their own
    organization's billing audit log, so tenant activity never enters the
    platform log."""

    def __init__(self, db: Session, user: User):
        self.db, self.user = db, user

    def log_no_commit(self, *, action, entity_type: str, entity_id, metadata: Optional[dict] = None,
                      reason: Optional[str] = None) -> None:
        if self.user.role == UserRole.SUPER_ADMIN or self.user.organization_id is None:
            from app.modules.super_admin.audit_service import PlatformAuditService

            PlatformAuditService(self.db).log_no_commit(actor_id=self.user.id, actor_role="super_admin", action=action,
                                                        entity_type=entity_type, entity_id=entity_id,
                                                        metadata=metadata, reason=reason)
            return
        from app.modules.billing.models import BillingAuditAction
        from app.modules.billing.services.audit_service import BillingAuditService

        event = getattr(action, "value", str(action))
        BillingAuditService(self.db).log_no_commit(
            self.user.organization_id, self.user.id,
            BillingAuditAction.CREATE if event == "mfa_enrolled" else BillingAuditAction.UPDATE,
            "UserMFA", (metadata or {}).get("target_user_id", self.user.id),
            new_values={"mfa_event": event, **(metadata or {}),
                                                 **({"reason": reason} if reason else {})})


def _hash_code(raw_code: str) -> str:
    return hashlib.sha256(raw_code.encode("utf-8")).hexdigest()


# TOTP replay window: matches pyotp's valid_window=1 (±1 step of 30s = up
# to ~90s a code stays verifiable). Anything shorter would under-protect;
# anything much longer risks rejecting a legitimately-reused-looking but
# actually-new code from a resynced client clock — 120s gives a safety
# margin without meaningfully widening the attack window.
TOTP_REPLAY_WINDOW_SECONDS = 120


def _totp_code_is_replay(row: "SuperAdminMFA", code: str) -> bool:
    if not row.last_used_code_hash or not row.last_used_code_at:
        return False
    if row.last_used_code_at < utc_now_naive() - timedelta(seconds=TOTP_REPLAY_WINDOW_SECONDS):
        return False
    return row.last_used_code_hash == _hash_code(code)


def _record_totp_code_used(row: "SuperAdminMFA", code: str) -> None:
    row.last_used_code_hash = _hash_code(code)
    row.last_used_code_at = utc_now_naive()


def _generate_recovery_codes() -> list[str]:
    return [secrets.token_hex(5) for _ in range(RECOVERY_CODE_COUNT)]


def get_or_create_mfa_row(db: Session, user: User) -> SuperAdminMFA:
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user.id).first()
    if row is None:
        row = SuperAdminMFA(user_id=user.id, secret_encrypted="", is_enabled=False)
        db.add(row)
        db.flush()
    return row


class MfaNotEnrolled(BadRequestException):
    """400 with its own code (MFA_NOT_ENROLLED) instead of a generic BAD_REQUEST: the owner needs to set MFA up first."""
    def __init__(self):
        from app.core.exceptions import ZoikoException

        ZoikoException.__init__(self, status_code=400, error_code="MFA_NOT_ENROLLED",
                                message="MFA is not enabled on this account. Step-up verification requires MFA. Set up MFA first.")


def is_mfa_enabled(db: Session, user_id: int) -> bool:
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user_id).first()
    return bool(row and row.is_enabled)


def step_up_is_bypassed() -> bool:
    """True when the dev-only MFA_STEP_UP_BYPASS flag is on.

    Delegates to config.step_up_bypass_active so the request schemas and this
    service can never disagree about whether the control is active.
    """
    from app.config import step_up_bypass_active

    return step_up_bypass_active()


# ── Enrollment (self-service from an authenticated session) ──────────────────

def start_enrollment(db: Session, user: User, regenerate: bool = False) -> dict:
    """Returns the secret to enroll with, generating one only if needed.

    IDEMPOTENT BY DEFAULT. Regenerating on every call silently invalidated a
    key the operator had already typed into their authenticator, so the codes
    that app produced could never verify and the only symptom was an
    "Incorrect verification code" with no way to tell that the key had been
    swapped out from under them. An unconfirmed enrollment now survives
    re-opening the setup screen; a new key is issued only when the caller asks
    for one explicitly (regenerate=True) or when nothing is pending.

    Only verify_enrollment ever flips is_enabled to True.
    """
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    row = get_or_create_mfa_row(db, user)
    if row.is_enabled:
        raise BadRequestException("MFA is already enabled on this account.")

    if not regenerate and row.secret_encrypted:
        # Replay the pending enrollment rather than replacing it. Decryption
        # also proves the stored secret is still readable under the current
        # MFA_ENCRYPTION_KEY; if it is not, fall through and issue a new one.
        try:
            raw_secret = decrypt_secret(row.secret_encrypted)
        except Exception:
            raw_secret = None
        if raw_secret:
            totp = pyotp.TOTP(raw_secret)
            return {
                "secret": raw_secret,
                "otpauth_url": totp.provisioning_uri(
                    name=user.email, issuer_name=settings.MFA_ISSUER_NAME
                ),
                "issuer": settings.MFA_ISSUER_NAME,
                "reused_pending": True,
            }

    raw_secret = pyotp.random_base32()
    row.secret_encrypted = encrypt_secret(raw_secret)
    row.enrolled_at = utc_now_naive()
    row.failed_attempts = 0
    row.locked_until = None

    MfaAudit(db, user).log_no_commit(
        action=PlatformAuditAction.MFA_ENROLLED,
        entity_type="SuperAdminMFA",
        entity_id=row.id,
        metadata={"stage": "secret_generated"},
    )
    db.commit()

    totp = pyotp.TOTP(raw_secret)
    otpauth_url = totp.provisioning_uri(name=user.email, issuer_name=settings.MFA_ISSUER_NAME)
    return {
        "secret": raw_secret,
        "otpauth_url": otpauth_url,
        "issuer": settings.MFA_ISSUER_NAME,
        "reused_pending": False,
    }


def verify_enrollment(
    db: Session, user: User, code: str, background_tasks: Optional["BackgroundTasks"] = None,
    *, ip: Optional[str] = None,
) -> dict:
    """Confirms enrollment with a real TOTP code from the authenticator app
    and enables MFA for step-up verification. Called from an already-
    authenticated session — it NEVER mints tokens (login does not involve
    MFA). Issues one-time recovery codes, returned exactly once."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user.id).first()
    if row is None or not row.secret_encrypted or row.is_enabled:
        raise BadRequestException("No pending MFA enrollment found for this account.")

    raw_secret = decrypt_secret(row.secret_encrypted)
    # Authenticator apps and password managers hand back "123 456" about as
    # often as "123456". Normalise before handing it to pyotp, which does a
    # strict string compare and would otherwise reject a valid code.
    candidate = (code or "").strip().replace(" ", "").replace("-", "")
    if not pyotp.TOTP(raw_secret).verify(candidate, valid_window=1):
        MfaAudit(db, user).log_no_commit(
            action=PlatformAuditAction.MFA_CHALLENGE_FAILURE,
            entity_type="SuperAdminMFA",
            entity_id=row.id,
            metadata={"stage": "enroll_verify"},
        )
        db.commit()
        raise BadRequestException("Incorrect verification code.")

    re_enrolled = row.disabled_at is not None
    row.is_enabled = True
    row.enabled_at = utc_now_naive()
    row.failed_attempts = 0
    row.locked_until = None

    # Replace any leftover unused codes from a prior aborted enrollment.
    db.query(SuperAdminMFARecoveryCode).filter(SuperAdminMFARecoveryCode.mfa_id == row.id).delete()
    raw_codes = _generate_recovery_codes()
    for raw_code in raw_codes:
        db.add(SuperAdminMFARecoveryCode(mfa_id=row.id, code_hash=_hash_code(raw_code)))

    MfaAudit(db, user).log_no_commit(
        action=PlatformAuditAction.MFA_ENABLED,
        entity_type="SuperAdminMFA",
        entity_id=row.id,
    )
    if user.role == UserRole.SUPER_ADMIN and not user.is_verified:
        # Invited Zoiko staff are verified only now, by completing MFA enrolment (22 Dec 2026).
        user.is_verified = True
        MfaAudit(db, user).log_no_commit(
            action=PlatformAuditAction.UPDATE, entity_type="User", entity_id=user.id,
            metadata={"event": "staff_verified_after_mfa_enrolment"},
        )
    db.commit()
    db.refresh(user)

    _dispatch_mfa_state_email(
        db, user, "ZB-SEC-005", "identity.mfa_enabled", background_tasks=background_tasks, ip=ip
    )
    notify_mfa_change(db, user, "MFA was set up again (re-enrolled)" if re_enrolled else "MFA was set up",
                      ip=ip, background_tasks=background_tasks)
    logger.info("Super Admin %s completed MFA enrollment", user.email)
    return {"recovery_codes": raw_codes}


# ── Step-up (re-)verification for an already-authenticated session ──────────
# ZB-SA-CMD-003 §7: privileged tenant access requires "MFA step-up" at the
# moment of activation. This is now the SOLE enforcement point of MFA in the
# system (there is no login-time gate anymore). Reuses the exact same
# SuperAdminMFA row, TOTP secret and account-level lockout counter as every
# other flow (one shared brute-force budget per account), but never mints
# tokens — the caller already holds a valid access token; this only proves
# fresh possession of the factor for one sensitive action.

def verify_step_up(
    db: Session, user: User, code: str | None, recovery_code: str | None, *, enforce_when_retired: bool = False,
) -> None:
    """Raises BadRequestException/UnauthorizedException on failure. Returns
    None (no tokens) on success.

    enforce_when_retired: verify even while MFA_STEP_UP_ENABLED is off, for
    controls that must keep step-up regardless (tax registry approve/publish).
    The dev-only bypass still applies."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if not settings.MFA_STEP_UP_ENABLED and not enforce_when_retired:
        # MFA step-up is retired (see config.MFA_STEP_UP_ENABLED).
        return

    from app.modules.auth import mfa_switch

    if mfa_switch.record_skip(db, user):              # a server setting turns this kind of MFA off: audited, then no code is asked
        return

    if step_up_is_bypassed():
        # Deliberately NOT silent. A bypassed privileged action must be visible
        # in the logs, because the whole point of the flag is that the operator
        # knows they are running without the control.
        logger.warning(
            "MFA_STEP_UP_BYPASS active: skipping step-up verification for %s (user_id=%s). "
            "This must never happen outside local development.",
            getattr(user, "email", "?"), getattr(user, "id", "?"),
        )
        return

    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user.id).first()
    if row is None or not row.is_enabled:
        raise MfaNotEnrolled()
    _check_factor(db, user, row, code, recovery_code, stage="step_up")


def _check_factor(db: Session, user: User, row: SuperAdminMFA, code: Optional[str], recovery_code: Optional[str],
                  *, stage: str) -> None:
    """Verify a TOTP or recovery code against the account's factor: lockout,
    replay protection and the shared failure counter. Used by step-up and by
    disabling MFA (Phase 5d-F), so both go through one code path."""
    from app.modules.super_admin.models import PlatformAuditAction

    if row.locked_until and row.locked_until > utc_now_naive():
        raise UnauthorizedException(
            f"Too many failed MFA attempts. Try again after {row.locked_until.isoformat()}Z."
        )

    verified = False
    used_recovery = False
    if recovery_code:
        candidate_hash = _hash_code(recovery_code.strip().replace("-", "").lower())
        recovery_row = (
            db.query(SuperAdminMFARecoveryCode)
            .filter(
                SuperAdminMFARecoveryCode.mfa_id == row.id,
                SuperAdminMFARecoveryCode.code_hash == candidate_hash,
                SuperAdminMFARecoveryCode.used_at.is_(None),
            )
            .first()
        )
        if recovery_row is not None:
            recovery_row.used_at = utc_now_naive()
            verified = True
            used_recovery = True
    elif code:
        raw_secret = decrypt_secret(row.secret_encrypted)
        # Replay protection: a code consumed by an earlier step-up cannot be
        # reused — each privileged action needs a FRESH authentication event
        # (ZB-SA-CMD-003 §19).
        verified = pyotp.TOTP(raw_secret).verify(code, valid_window=1) and not _totp_code_is_replay(row, code)

    if not verified:
        row.failed_attempts += 1
        locked = row.failed_attempts >= settings.MFA_MAX_FAILED_ATTEMPTS
        if locked:
            row.locked_until = utc_now_naive() + timedelta(minutes=settings.MFA_LOCKOUT_MINUTES)
        MfaAudit(db, user).log_no_commit(
            action=PlatformAuditAction.MFA_CHALLENGE_FAILURE,
            entity_type="SuperAdminMFA",
            entity_id=row.id,
            metadata={"stage": stage, "locked": locked, "failed_attempts": row.failed_attempts},
        )
        db.commit()
        raise UnauthorizedException("Incorrect verification code.")

    if code and not used_recovery:
        _record_totp_code_used(row, code)
    row.failed_attempts = 0
    row.locked_until = None
    MfaAudit(db, user).log_no_commit(
        action=PlatformAuditAction.MFA_CHALLENGE_SUCCESS,
        entity_type="SuperAdminMFA",
        entity_id=row.id,
        metadata={"stage": stage, "via": "recovery_code" if used_recovery else "totp"},
    )
    db.commit()


# ── Self-service disable + administrative reset ─────────────────────────────

def disable_mfa_self(
    db: Session,
    user: User,
    current_password: str,
    background_tasks: Optional["BackgroundTasks"] = None,
    *,
    code: Optional[str] = None,
    recovery_code: Optional[str] = None,
    ip: Optional[str] = None,
) -> dict:
    """A fully-authenticated Super Admin may disable their own MFA —
    confirmed by re-entering their current password, since this reduces
    their own account's security posture (step-up will then fail until they
    re-enroll, which is surfaced honestly rather than papered over)."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if not verify_password(current_password, user.hashed_password):
        raise BadRequestException("Current password is incorrect.")

    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user.id).first()
    if row is None or not row.is_enabled:
        raise BadRequestException("MFA is not enabled on this account.")
    # Phase 5d-F: the password alone is not enough. Login has no MFA, so a
    # stolen password could otherwise swap the factor for the attacker's own.
    if not (code or recovery_code):
        raise BadRequestException("Enter a current code from your authenticator app, or a recovery code, to turn off MFA.")
    _check_factor(db, user, row, code, recovery_code, stage="disable")

    row.is_enabled = False
    row.disabled_at = utc_now_naive()
    row.secret_encrypted = ""
    db.query(SuperAdminMFARecoveryCode).filter(SuperAdminMFARecoveryCode.mfa_id == row.id).delete()

    MfaAudit(db, user).log_no_commit(
        action=PlatformAuditAction.MFA_DISABLED,
        entity_type="SuperAdminMFA",
        entity_id=row.id,
        metadata={"initiated_by": "self"},
    )
    db.commit()
    _dispatch_mfa_state_email(
        db, user, "ZB-SEC-006", "identity.mfa_disabled", background_tasks=background_tasks, ip=ip
    )
    notify_mfa_change(db, user, "MFA was turned off", ip=ip, background_tasks=background_tasks)
    return {"message": "MFA has been disabled on your account. Privileged actions will require re-enrolling first."}


def admin_reset_mfa(
    db: Session,
    actor: User,
    target_user_id: int,
    background_tasks: Optional["BackgroundTasks"] = None,
    *,
    ip: Optional[str] = None,
) -> dict:
    """Disaster-recovery path: another Super Admin resets a locked-out
    colleague's MFA (lost device + lost recovery codes) so they can
    re-enroll from Settings. Strongly authorized (caller must already hold
    a real, fully-privileged Super Admin session -- see
    get_current_super_admin) and always audited with both actor and target
    identity."""
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction
    from app.core.exceptions import NotFoundException

    target = db.query(User).filter(User.id == target_user_id).first()
    if target is None:
        raise NotFoundException("User", "id")
    from app.modules.auth import mfa_switch

    mfa_switch.refuse_if_tenant_mfa_off(target)                   # a customer account's MFA is not reset while TENANT_MFA_ENABLED is false

    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == target_user_id).first()
    if row is None or not row.is_enabled:
        raise BadRequestException("MFA is not currently enabled on that account.")

    row.is_enabled = False
    row.disabled_at = utc_now_naive()
    row.secret_encrypted = ""
    row.failed_attempts = 0
    row.locked_until = None
    db.query(SuperAdminMFARecoveryCode).filter(SuperAdminMFARecoveryCode.mfa_id == row.id).delete()

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id,
        actor_role="super_admin",
        action=PlatformAuditAction.MFA_ADMIN_RESET,
        entity_type="SuperAdminMFA",
        entity_id=row.id,
        metadata={"target_user_id": target_user_id, "target_email": target.email},
        reason=f"Administrative MFA reset for {target.email} by {actor.email}",
    )
    db.commit()
    logger.warning("Super Admin %s administratively reset MFA for %s", actor.email, target.email)

    from app.modules.notifications.service import dispatch_email

    dispatch_email(
        template_id="ZB-SEC-017",
        recipient_email=target.email,
        context={
            "recipient_first_name": target.first_name or "there",
            "settings_url": settings.FRONTEND_URL.rstrip("/") + "/settings",
            **_change_context(ip),
        },
        event_name="identity.mfa_reset_by_admin",
        entity_type="User",
        entity_id=target.id,
        organization_id=target.organization_id,
        db=db,
        background_tasks=background_tasks,
        # Each administrative reset is its own occurrence (a second reset for the same user must be sent too).
        idempotency_key=f"identity.mfa_reset_by_admin:User:{target.id}:{utc_now_naive().isoformat()}",
    )
    notify_mfa_change(db, target, f"MFA was reset by an administrator ({actor.email})", ip=ip,
                      background_tasks=background_tasks)
    return {"message": f"MFA has been reset for {target.email}. They can re-enroll from Settings."}


def _dispatch_mfa_state_email(
    db: Session,
    user: User,
    template_id: str,
    event_name: str,
    background_tasks: Optional["BackgroundTasks"] = None,
    ip: Optional[str] = None,
) -> None:
    from app.modules.notifications.service import dispatch_email

    dispatch_email(
        template_id=template_id,
        recipient_email=user.email,
        context={"recipient_first_name": user.first_name or "there", **_change_context(ip)},
        event_name=event_name,
        entity_type="User",
        entity_id=user.id,
        organization_id=user.organization_id,
        db=db,
        background_tasks=background_tasks,
        idempotency_key=f"{event_name}:User:{user.id}:{utc_now_naive().isoformat()}",
    )


# ── Tenant MFA administration (ZB-TAX-ARCH-001 Phase 5d) ────────────────────
# Org admins see who is enrolled and reset a colleague's MFA with a second
# org admin. Never their own, never another organization's user.

TENANT_MFA_ADMIN_ROLES = (UserRole.ORG_ADMIN,)


def _tenant_target(db: Session, actor: User, target_user_id: int) -> User:
    from app.core.exceptions import ForbiddenException, NotFoundException

    if actor.role not in TENANT_MFA_ADMIN_ROLES or actor.organization_id is None:
        raise ForbiddenException("Only an organization admin can reset another user's MFA.")
    target = db.query(User).filter(User.id == target_user_id,
                                   User.organization_id == actor.organization_id).first()
    if target is None or target.role == UserRole.SUPER_ADMIN:
        raise NotFoundException("User", target_user_id)
    if target.id == actor.id:
        raise ForbiddenException("You can't reset your own MFA; ask another organization admin.")
    return target


def tenant_mfa_overview(db: Session, organization_id: int) -> list:
    users = (db.query(User).filter(User.organization_id == organization_id, User.is_active.is_(True))
             .order_by(User.id).all())
    rows = {r.user_id: r for r in db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id.in_([u.id for u in users] or [-1]))}
    out = []
    for u in users:
        row = rows.get(u.id)
        out.append({
            "user_id": u.id, "name": " ".join(x for x in (u.first_name, u.last_name) if x) or f"user #{u.id}",
            "role": getattr(u.role, "name", str(u.role)), "enrolled": bool(row and row.is_enabled),
            "reset_requested_by": row.reset_requested_by if row else None,
            "reset_requested_at": row.reset_requested_at if row else None,
        })
    return out


def request_tenant_mfa_reset(db: Session, actor: User, target_user_id: int, reason: str) -> dict:
    target = _tenant_target(db, actor, target_user_id)
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == target.id).first()
    if row is None or not (row.is_enabled or row.secret_encrypted):
        raise BadRequestException("That user has no MFA to reset.")
    if row.reset_requested_by is not None:
        raise BadRequestException("A reset for that user is already waiting for a second admin.")
    row.reset_requested_by, row.reset_requested_at, row.reset_reason = actor.id, utc_now_naive(), reason.strip()
    MfaAudit(db, actor).log_no_commit(action="mfa_reset_requested", entity_type="UserMFA", entity_id=target.id,
                                      metadata={"target_user_id": target.id}, reason=reason.strip())
    db.commit()
    return {"user_id": target.id, "reset_requested_by": actor.id}


def cancel_tenant_mfa_reset(db: Session, actor: User, target_user_id: int) -> dict:
    target = _tenant_target(db, actor, target_user_id)
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == target.id).first()
    if row is None or row.reset_requested_by is None:
        raise BadRequestException("There is no reset waiting for that user.")
    row.reset_requested_by = row.reset_requested_at = row.reset_reason = None
    MfaAudit(db, actor).log_no_commit(action="mfa_reset_cancelled", entity_type="UserMFA", entity_id=target.id,
                                      metadata={"target_user_id": target.id})
    db.commit()
    return {"user_id": target.id, "reset_requested_by": None}


def approve_tenant_mfa_reset(db: Session, actor: User, target_user_id: int,
                             background_tasks: Optional["BackgroundTasks"] = None, *, ip: Optional[str] = None) -> dict:
    from app.core.exceptions import ForbiddenException

    target = _tenant_target(db, actor, target_user_id)
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == target.id).first()
    if row is None or row.reset_requested_by is None:
        raise BadRequestException("There is no reset waiting for that user.")
    if row.reset_requested_by == actor.id:
        raise ForbiddenException("You requested this reset; a different organization admin must approve it.")
    requested_by, reason = row.reset_requested_by, row.reset_reason
    row.is_enabled = False
    row.disabled_at = utc_now_naive()
    row.secret_encrypted = ""
    row.failed_attempts = 0
    row.locked_until = None
    row.reset_requested_by = row.reset_requested_at = row.reset_reason = None
    db.query(SuperAdminMFARecoveryCode).filter(SuperAdminMFARecoveryCode.mfa_id == row.id).delete()
    MfaAudit(db, actor).log_no_commit(action="mfa_reset_approved", entity_type="UserMFA", entity_id=target.id,
                                      metadata={"target_user_id": target.id, "requested_by": requested_by},
                                      reason=reason)
    db.commit()
    _dispatch_mfa_state_email(db, target, "ZB-SEC-006", "identity.mfa_disabled", background_tasks=background_tasks,
                              ip=ip)
    notify_mfa_change(db, target, "MFA was reset by two organization admins", ip=ip, background_tasks=background_tasks)
    return {"user_id": target.id, "enrolled": False}


# ── Phase 5d-F: change notices and the new-factor cooling-off ───────────────

def request_ip(request) -> Optional[str]:
    """Best-effort client IP behind the reverse proxy (leftmost X-Forwarded-For)."""
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or None
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()
    return getattr(getattr(request, "client", None), "host", None)


def mask_ip(ip: Optional[str]) -> str:
    """Security emails never carry a complete IP address (T0 control rule):
    203.0.113.7 -> 203.0.113.x; IPv6 keeps the first three groups."""
    if not ip:
        return "unknown"
    if ":" in ip:
        groups = [g for g in ip.split(":") if g][:3]
        return ":".join(groups) + "::x" if groups else "unknown"
    parts = ip.split(".")
    return ".".join(parts[:3] + ["x"]) if len(parts) == 4 else "unknown"


def _change_context(ip: Optional[str]) -> dict:
    return {"changed_at": utc_now_naive().strftime("%Y-%m-%d %H:%M UTC"), "ip_hint": mask_ip(ip)}


def mfa_change_recipients(db: Session, subject: User) -> list:
    """Who besides the user hears about an MFA change: the organization's
    admins (tenant users), or the security contact (platform accounts)."""
    if subject.role == UserRole.SUPER_ADMIN or subject.organization_id is None:
        contact = (settings.SECURITY_CONTACT_EMAIL or "").strip()
        return [(contact, "Security team")] if contact else []
    admins = db.query(User).filter(User.organization_id == subject.organization_id, User.role == UserRole.ORG_ADMIN,
                                   User.is_active.is_(True), User.id != subject.id).all()
    return [(a.email, a.first_name or "there") for a in admins]


def notify_mfa_change(db: Session, subject: User, change: str, *, ip: Optional[str] = None,
                      background_tasks: Optional["BackgroundTasks"] = None) -> int:
    """ZB-SEC-019 to the org admins / security contact: what changed, on whose
    account, when and from which (masked) IP. Never blocks the change itself."""
    from app.modules.notifications.service import dispatch_email

    sent, ctx = 0, _change_context(ip)
    account = " ".join(x for x in (subject.first_name, subject.last_name) if x) or subject.email
    for email, first_name in mfa_change_recipients(db, subject):
        try:
            dispatch_email(
                template_id="ZB-SEC-019", recipient_email=email,
                context={"recipient_first_name": first_name, "account_label": f"{account} ({subject.email})",
                         "change_description": change, **ctx},
                event_name="identity.mfa_changed", entity_type="User", entity_id=subject.id,
                organization_id=subject.organization_id, db=db, background_tasks=background_tasks,
                idempotency_key=f"identity.mfa_changed:User:{subject.id}:{email}:{utc_now_naive().isoformat()}",
            )
            sent += 1
        except Exception:                               # a notice failure never undoes the change
            logger.exception("MFA change notice to an admin failed for user %s", subject.id)
    return sent


def tax_step_up_usable_at(db: Session, user_id: int) -> Optional[datetime]:
    """When the account's factor may satisfy tax step-up, if still in its
    cooling-off period; None when usable now (or not enrolled). Factors
    enabled before Phase 5d-F carry no enabled_at and are treated as past it."""
    row = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id == user_id).first()
    if row is None or not row.is_enabled or row.enabled_at is None:
        return None
    usable = row.enabled_at + timedelta(hours=max(0, int(settings.TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS)))
    return usable if usable > utc_now_naive() else None


def refuse_new_factor_for_tax(db: Session, user: User, control: str) -> None:
    """Raise TaxMfaFactorCoolingOff (audited) while the factor is new."""
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.tax.tenant_step_up import TaxMfaFactorCoolingOff

    usable = tax_step_up_usable_at(db, user.id)
    if usable is None:
        return
    MfaAudit(db, user).log_no_commit(action=PlatformAuditAction.MFA_STEP_UP_REFUSED_NEW_FACTOR,
                                     entity_type="SuperAdminMFA", entity_id=user.id,
                                     metadata={"control": control, "usable_at": usable.isoformat() + "Z"})
    db.commit()
    raise TaxMfaFactorCoolingOff(
        f"Your MFA was set up recently. For safety it can approve tax changes from "
        f"{usable.strftime('%Y-%m-%d %H:%M')} UTC ({settings.TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS} hours after setup).",
        usable)
