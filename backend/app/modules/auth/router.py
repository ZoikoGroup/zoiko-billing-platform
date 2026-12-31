"""
modules/auth/router.py
----------------------
Authentication + user management endpoints.

Public:    /auth/register, /auth/login, /auth/refresh, /auth/forgot-password,
           /auth/reset-password (GET form + POST), /auth/accept-invite
           (GET form + POST)
Any user:  /auth/me, /auth/logout, /auth/change-password
Org admin: /auth/admin/users (list/create/update/deactivate/reset)
"""

from app.core.time_utils import utc_now_naive
import json
import logging
from typing import Union

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.dependencies import get_current_org_admin, get_current_user, get_current_user_for_enrolment
from app.core.exceptions import BadRequestException
from app.core.rate_limiter import limit_route, limiter
from app.database import get_db
from app.modules.auth import mfa_switch, service
from app.modules.auth.country_currency import country_defaults
from app.modules.auth.models import SecurityActionPurpose, User, UserRole
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    CountryDefaultsResponse,
    ForgotPasswordRequest,
    LoginChoiceRequest,
    LoginChoiceResponse,
    LoginRequest,
    MFADisableRequest,
    MFASetupStartResponse,
    MFASetupVerifyRequest,
    MFASetupVerifyResponse,
    MFAStatusResponse,
    MyProfileRequest,
    RefreshRequest,
    RegisterRequest,
    ResendInviteResponse,
    SignupConfirmRequest,
    SuccessResponse,
    TokenPasswordRequest,
    TokenResponse,
    UserCreateRequest,
    UserListResponse,
    UserResponse,
    UserSummaryResponse,
    UserUpdateRequest,
)

logger = logging.getLogger("zoiko_billing.auth")

router = APIRouter(prefix="/auth", tags=["Authentication"])
user_router = APIRouter(prefix="/auth/admin", tags=["User Management"])


def _invalid_token_page() -> HTMLResponse:
    return HTMLResponse(
        status_code=400,
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;"
            "padding:32px;text-align:center;\">"
            "<h1 style=\"color:#FF7A00;\">Zoiko Billing</h1>"
            "<p style=\"color:#374151;line-height:1.6;\">This link is no longer valid. Please request a new one.</p>"
            "</div></body></html>"
        ),
    )


def _action_form_page(title: str, token: str, action_path: str) -> HTMLResponse:
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;\">"
            f"<h1 style=\"color:#FF7A00;\">{title}</h1>"
            "<p style=\"color:#6B7280;font-size:13px;\">Choose a strong password you have not used for this account before.</p>"
            "<input id=\"password\" type=\"password\" placeholder=\"New password (min 8 characters)\" "
            "style=\"width:100%;padding:12px;margin:12px 0;border:1px solid #D1D5DB;border-radius:8px;box-sizing:border-box;\"/>"
            "<p id=\"error\" style=\"color:#DC2626;font-size:13px;display:none;\"></p>"
            "<button onclick=\"submitForm()\" "
            "style=\"width:100%;background:#FF7A00;color:#ffffff;padding:12px;border:none;border-radius:24px;"
            "font-size:15px;font-weight:bold;cursor:pointer;\">Continue</button>"
            "<script>"
            f"var TOKEN={json.dumps(token)};"
            f"var PATH={json.dumps(action_path)};"
            "var busy=false;"
            "function submitForm(){"
            "if(busy)return;"
            "var p=document.getElementById('password').value;"
            "var e=document.getElementById('error');"
            "if(!p||p.length<8){e.textContent='Password must be at least 8 characters.';e.style.display='block';return;}"
            "if(/\\s/.test(p)||!/[A-Z]/.test(p)||!/[a-z]/.test(p)||!/[0-9]/.test(p)){"
            "e.textContent='Use an uppercase letter, a lowercase letter and a number, with no spaces.';"
            "e.style.display='block';return;}"
            "busy=true;"
            "document.querySelector('button').disabled=true;"
            "document.querySelector('button').textContent='Submitting…';"
            "fetch(PATH,{method:'POST',headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({token:TOKEN,password:p})})"
            ".then(function(r){return r.json().then(function(j){return {ok:r.ok,json:j};});})"
            ".then(function(res){"
            "if(res.ok){document.body.innerHTML="
            "'<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;text-align:center;\">"
            "<h1 style=\"color:#059669;\">All set</h1><p style=\"color:#374151;\">Your password has been set. "
            "<a href=\"" + settings.FRONTEND_URL + "/login\">Sign in to Zoiko Billing</a>.</p></div>';}"
            "else{busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent=res.json.detail||'Something went wrong.';e.style.display='block';}"
            "})"
            ".catch(function(){busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent='Network error. Please try again.';e.style.display='block';});}"
            "</script>"
            "</div></body></html>"
        ),
    )


# ── Public auth ─────────────────────────────────────────────────────────────

@router.post("/login", response_model=Union[TokenResponse, LoginChoiceResponse], summary="Sign in (one form for every account)")
@limiter.limit("10/minute")
def login(request: Request, data: LoginRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    # ZB-SA-CMD-003 v3.0 master directive: a valid password yields tokens for
    # EVERY role, including super_admin. There is no login-time MFA challenge
    # and no enrollment redirect; MFA is enforced only as a step-up at the
    # moment of privileged actions (see /auth/mfa/* below).
    # 23 Dec 2026: ONE form. The server works out which account the credentials open (staff, customer, or ask the person to choose
    # when the password matches both); see service.login_any_account.
    return service.login_any_account(db, data.email, data.password, background_tasks=background_tasks)


@router.post("/login/choose", response_model=TokenResponse, summary="Finish a sign-in that matched both a staff and a customer account")
@limiter.limit("10/minute")
def login_choose(request: Request, data: LoginChoiceRequest, db: Session = Depends(get_db)):
    return service.complete_login_choice(db, data.choice_token, data.account_type)


@router.post("/staff/login", response_model=TokenResponse, summary="Zoiko staff sign-in (staff accounts only)")
@limiter.limit("10/minute")
def staff_login(request: Request, data: LoginRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Authenticates ONLY the Zoiko staff account (role super_admin) for this email. The same email may also have a tenant
    account; that one signs in at /auth/login and its password does not open this one. Lockout counters are per account."""
    return service.login_user(db, data.email, data.password, background_tasks=background_tasks, account_type="staff")


# ── Super Admin MFA (step-up factor management) ─────────────────────────────
# ZB-SA-CMD-003 v3.0: MFA is NOT part of login. These endpoints let an
# already-authenticated Super Admin manage the TOTP factor that
# mfa_service.verify_step_up() enforces at the moment of privileged actions
# (tenant-access activation, circuit-breaker changes, approval decisions).
# Every endpoint requires a real access token via get_current_user.

@router.post(
    "/mfa/setup/start", response_model=MFASetupStartResponse,
    summary="Begin MFA enrollment for step-up (issues a TOTP secret)",
)
@limiter.limit("10/minute")
def mfa_setup_start(
    request: Request,
    regenerate: bool = False,
    current_user=Depends(get_current_user_for_enrolment),
    db: Session = Depends(get_db),
):
    from app.modules.auth import mfa_service

    _require_mfa_user(current_user)
    mfa_switch.refuse_if_tenant_mfa_off(current_user)             # TENANT_MFA_ENABLED=false: MFA_DISABLED, data kept
    # regenerate=False replays an unconfirmed enrollment instead of replacing
    # it; only regenerate=True mints a new secret.
    return mfa_service.start_enrollment(db, current_user, regenerate=regenerate)


@router.post(
    "/mfa/setup/verify", response_model=MFASetupVerifyResponse,
    summary="Confirm MFA enrollment with a TOTP code",
)
@limiter.limit("10/minute")
def mfa_setup_verify(
    request: Request,
    data: MFASetupVerifyRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(get_current_user_for_enrolment),
    db: Session = Depends(get_db),
):
    from app.modules.auth import mfa_service

    _require_mfa_user(current_user)
    mfa_switch.refuse_if_tenant_mfa_off(current_user)
    return mfa_service.verify_enrollment(db, current_user, data.code, background_tasks=background_tasks,
                                         ip=mfa_service.request_ip(request))


@router.get(
    "/mfa/status", response_model=MFAStatusResponse,
    summary="Whether the caller is enrolled in MFA, and which controls ask for a factor",
)
def mfa_status(current_user=Depends(get_current_user_for_enrolment), db: Session = Depends(get_db)):
    from app.modules.auth import mfa_service

    _require_mfa_user(current_user)
    from app.config import step_up_required

    # When step-up is not required (retired, or the dev bypass), privileged
    # actions are accepted without a factor, so reporting enabled=False would
    # make a UI block a control that is in fact open. Report what will
    # actually happen.
    # Phase 1 finding 8 (fixed in Phase 5d): `enabled` used to be forced to
    # true while step-up was retired, whether or not the account had a
    # factor. It now reports real enrolment; whether a factor is asked for is
    # reported separately, per control.
    from app.config import step_up_bypass_active

    enrolled = mfa_service.is_mfa_enabled(db, current_user.id)
    return {
        "enabled": enrolled,
        "enrolled": enrolled,
        "bypassed": step_up_bypass_active(),
        "step_up_required": step_up_required(),
        # Server MFA switches (reported so the UI can hide MFA items and show the staff banner; a switch is never settable here).
        "tenant_mfa_enabled": mfa_switch.tenant_mfa_enabled(),
        "staff_mfa_required": mfa_switch.staff_mfa_required(),
        "tax_registry_step_up_required": bool(settings.TAX_REGISTRY_STEP_UP_REQUIRED),
        "tax_tenant_step_up_required": bool(settings.TAX_TENANT_STEP_UP_REQUIRED),
        # Phase 5d-F: a new factor can't approve tax changes until this time (UTC); null when usable.
        "tax_step_up_usable_at": (lambda t: t.isoformat() + "Z" if t else None)(
            mfa_service.tax_step_up_usable_at(db, current_user.id)),
        "tax_step_up_new_factor_delay_hours": int(settings.TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS),
    }


@router.post(
    "/mfa/disable", response_model=SuccessResponse,
    summary="Disable MFA on your own account (requires current password)",
)
@limiter.limit("3/minute")
def mfa_disable(
    request: Request,
    data: MFADisableRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.modules.auth import mfa_service

    _require_mfa_user(current_user)
    mfa_switch.refuse_if_tenant_mfa_off(current_user)             # nothing is deleted while a setting has MFA off
    return mfa_service.disable_mfa_self(db, current_user, data.current_password, background_tasks=background_tasks,
                                        code=data.code, recovery_code=data.recovery_code,
                                        ip=mfa_service.request_ip(request))


def _require_mfa_user(user) -> None:
    """Phase 5d: MFA enrolment is opt-in for any signed-in user (Super Admin
    or tenant). It is used only for step-up on privileged actions; login
    never involves MFA."""
    if user is None or getattr(user, "id", None) is None:
        raise BadRequestException("Sign in to manage MFA.")


def _require_super_admin(user) -> None:
    if user.role != UserRole.SUPER_ADMIN:
        raise BadRequestException("MFA is only available for Super Admin accounts.")


@router.post("/register", response_model=Union[TokenResponse, SuccessResponse], summary="Register a new organization: sends a link to the email")
@limiter.limit("5/minute")
def register(
    request: Request,
    data: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """The same reply, after the same work, whether or not the email has an account (item 316). A Google ticket already proves the
    email, so that sign-up is completed at once."""
    from app.modules.auth import signup

    if data.google_ticket:
        signup.refuse_a_withdrawn_trial(db, data)
        return service.register_enterprise(db, data, background_tasks=background_tasks)

    return signup.start(db, data, background_tasks)


@router.post("/register/confirm", response_model=TokenResponse, summary="Create the organization from the emailed link")
@limiter.limit("10/minute")
def confirm_registration(request: Request, data: SignupConfirmRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    from app.modules.auth import signup

    return signup.confirm(db, data.token, background_tasks=background_tasks)


@router.get(
    "/country-defaults",
    response_model=CountryDefaultsResponse,
    summary="Authoritative country → default currency map for registration UX",
)
def get_registration_country_defaults():
    """Public, unauthenticated map consumed by the registration form so its
    currency auto-suggest comes from the same authoritative definition the
    backend persists (auth/country_currency.py)."""
    return country_defaults()


@router.post("/refresh", response_model=TokenResponse, summary="Refresh access token")
@limiter.limit("30/minute")
def refresh_token(request: Request, data: RefreshRequest, db: Session = Depends(get_db)):
    return service.refresh_user_token(db, data.refresh_token)


@router.get("/me", response_model=UserResponse, summary="Get current logged-in user")
def get_me(current_user=Depends(get_current_user_for_enrolment)):
    return current_user


class DisplayNameRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field("", max_length=100)

    @field_validator("first_name", "last_name")
    @classmethod
    def _plain(cls, v: str) -> str:
        v = " ".join((v or "").split())                           # trim and collapse whitespace
        if any(ord(ch) < 32 or ch in "<>" for ch in v):
            raise ValueError("Use letters, spaces and ordinary punctuation only.")
        return v


@router.patch("/me/display-name", response_model=UserResponse, summary="Zoiko staff: set your own display name (audited)")
@limiter.limit("10/minute")
def set_my_display_name(request: Request, data: DisplayNameRequest, db: Session = Depends(get_db),
                        current_user=Depends(get_current_user)):
    """Zoiko staff only (Super Admin without an organization): changes the caller's own first and last name, nothing else and
    nobody else. Recorded on the platform audit trail with the old and new name. Tenant users are refused (their names are
    managed by their Org Admin)."""
    from app.core.exceptions import ForbiddenException
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if current_user.role != UserRole.SUPER_ADMIN or current_user.organization_id is not None:
        raise ForbiddenException("Only Zoiko staff can change their display name here.")
    if not data.first_name:
        raise BadRequestException("Enter a first name.")
    old = {"first_name": current_user.first_name or "", "last_name": current_user.last_name or ""}
    new = {"first_name": data.first_name, "last_name": data.last_name}
    if old != new:
        current_user.first_name, current_user.last_name = data.first_name, data.last_name
        PlatformAuditService(db).log_no_commit(
            actor_id=current_user.id, actor_role="super_admin", action=PlatformAuditAction.UPDATE,
            entity_type="User", entity_id=current_user.id, old_values=old, new_values=new,
            metadata={"event": "display_name_changed", "self_service": True},
        )
        db.commit()
        db.refresh(current_user)
    return current_user


@router.patch("/me/profile", response_model=UserResponse, summary="Your own name and phone (audited)")
@limiter.limit("10/minute")
def set_my_profile(request: Request, data: MyProfileRequest, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """A person in an organization edits their own name and phone (item 282). Nothing else can be sent: a role, an email or
    an organization in the request is refused. Zoiko staff use /me/display-name."""
    from app.core.exceptions import ForbiddenException
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if current_user.role == UserRole.SUPER_ADMIN:
        raise ForbiddenException("Zoiko staff change their display name instead.")
    user = db.query(User).filter(User.id == current_user.id).with_for_update().one()
    changed = {k: v for k, v in data.model_dump(exclude_unset=True).items() if (v or "") != (getattr(user, k) or "")}
    if changed:
        old = {k: getattr(user, k) for k in changed}
        for k, v in changed.items():
            setattr(user, k, v)
        PlatformAuditService(db).log_no_commit(
            actor_id=user.id, actor_role=user.role.value, action=PlatformAuditAction.UPDATE, entity_type="User", entity_id=user.id,
            organization_id=user.organization_id, old_values=old, new_values=changed,
            metadata={"field": "own_profile", "plane": "TENANT", "self_service": True},
        )
        db.commit()
        db.refresh(user)
    return user


@router.post("/logout", response_model=SuccessResponse, summary="Logout")
def logout(current_user=Depends(get_current_user_for_enrolment), request: Request = None, db: Session = Depends(get_db)):
    logger.info("User %s logged out", current_user.email)
    # ZB-SEC-PRIV-001 (IAM-06): If super admin with an active grant, exit it on logout
    if current_user.role == UserRole.SUPER_ADMIN:
        try:
            from app.modules.super_admin.privileged_access_service import PrivilegedAccessService
            PrivilegedAccessService(db).exit_all_active_for(current_user)
        except Exception as exc:
            logger.warning("Failed to exit active privileged grants on logout for %s: %s", current_user.email, exc)
    return {"message": "Logged out successfully."}


@router.post("/change-password", response_model=SuccessResponse, summary="Change current user password")
@limiter.limit("5/minute")
def change_password(
    request: Request,
    data: ChangePasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.change_password(
        db, current_user.id, data.current_password, data.new_password, background_tasks=background_tasks
    )


@router.post("/forgot-password", response_model=SuccessResponse, summary="Request password reset link")
@limiter.limit("5/minute")
def forgot_password(request: Request, data: ForgotPasswordRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    # One form: a reset link goes to EACH account for this email, every link bound to its own account id.
    return service.request_password_reset(db, data.email, background_tasks=background_tasks, account_type=None)


@router.post("/staff/forgot-password", response_model=SuccessResponse, summary="Request a password reset for a Zoiko staff account")
@limiter.limit("5/minute")
def staff_forgot_password(request: Request, data: ForgotPasswordRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    return service.request_password_reset(db, data.email, background_tasks=background_tasks, account_type="staff")


@router.get("/accept-invite", response_class=HTMLResponse, summary="Account-setup form from invite link", include_in_schema=False)
def accept_invite_form(token: str = Query(...), db: Session = Depends(get_db)):
    ctx = service.validate_action_token(db, token, SecurityActionPurpose.INVITE)
    if ctx is None:
        return _invalid_token_page()
    return _action_form_page("Set up your account", ctx["token"], "/auth/accept-invite")


@router.get("/validate-invite", summary="Validate an invitation token and return metadata (JSON)")
def validate_invite_token(token: str = Query(...), db: Session = Depends(get_db)):
    from sqlalchemy import text as sql_text
    import hashlib
    from app.modules.auth.service import _token_hash
    from app.modules.auth.models import SecurityActionPurpose
    from app.modules.organizations.models import Organization

    from datetime import datetime

    token_hash = _token_hash(token)
    # P14 fix: expiry compared inside SQL, not against a raw-fetched
    # `expires_at` in Python — see service.validate_action_token's comment
    # for why the Python-side comparison raised TypeError under SQLite.
    row = db.execute(
        sql_text(
            """
            SELECT email, organization_id, used_at, purpose,
                   CASE WHEN expires_at > :now THEN 1 ELSE 0 END AS unexpired
            FROM security_action_tokens WHERE token_hash = :hash
            """
        ),
        {"hash": token_hash, "now": utc_now_naive()},
    ).fetchone()
    if row is None:
        return {"valid": False, "error": "invalid_token"}
    email, organization_id, used_at, purpose_stored, unexpired = row
    if purpose_stored != SecurityActionPurpose.INVITE.name:
        return {"valid": False, "error": "invalid_token"}
    if used_at is not None:
        return {"valid": False, "error": "already_accepted"}
    if not unexpired:
        return {"valid": False, "error": "expired"}
    org_name = ""
    if organization_id:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        org_name = org.organization_name if org else ""
    return {"valid": True, "email": email, "organization_name": org_name}


@router.post("/accept-invite", summary="Complete account setup from invitation link")
@limiter.limit("10/minute")
def accept_invite(request: Request, data: TokenPasswordRequest, db: Session = Depends(get_db)):
    return service.complete_action_token(db, data.token, SecurityActionPurpose.INVITE, data.password)


@router.get("/reset-password", response_class=HTMLResponse, summary="Password-reset form from reset link", include_in_schema=False)
def reset_password_form(token: str = Query(...), db: Session = Depends(get_db)):
    ctx = service.validate_action_token(db, token, SecurityActionPurpose.RESET)
    if ctx is None:
        return _invalid_token_page()
    return _action_form_page("Reset your password", ctx["token"], "/auth/reset-password")


@router.get("/validate-reset", summary="Validate a password-reset token and return metadata (JSON)")
def validate_reset_token(token: str = Query(...), db: Session = Depends(get_db)):
    from sqlalchemy import text as sql_text
    from app.modules.auth.service import _token_hash
    from app.modules.auth.models import SecurityActionPurpose

    from datetime import datetime

    token_hash = _token_hash(token)
    # P14 fix: same SQL-side expiry comparison as validate_invite_token above.
    row = db.execute(
        sql_text(
            """
            SELECT email, organization_id, used_at, purpose,
                   CASE WHEN expires_at > :now THEN 1 ELSE 0 END AS unexpired
            FROM security_action_tokens WHERE token_hash = :hash
            """
        ),
        {"hash": token_hash, "now": utc_now_naive()},
    ).fetchone()
    if row is None:
        return {"valid": False, "error": "invalid_token"}
    email, organization_id, used_at, purpose_stored, unexpired = row
    if purpose_stored != SecurityActionPurpose.RESET.name:
        return {"valid": False, "error": "invalid_token"}
    if used_at is not None:
        return {"valid": False, "error": "already_used"}
    if not unexpired:
        return {"valid": False, "error": "expired"}
    return {"valid": True, "email": email}


@router.post("/reset-password", summary="Set a new password from a reset link")
@limiter.limit("10/minute")
def reset_password(request: Request, data: TokenPasswordRequest, db: Session = Depends(get_db)):
    return service.complete_action_token(db, data.token, SecurityActionPurpose.RESET, data.password)


# ── Org admin user management ───────────────────────────────────────────────

@user_router.get("/users", response_model=UserListResponse, summary="List users in your organization")
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query(""),
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id

    org_id = get_organization_id(current_user)
    query = db.query(User).filter(User.organization_id == org_id)
    if search:
        from app.modules.auth.held_invites import email_matches

        like = f"%{search}%"
        query = query.filter(
            email_matches(db, org_id, search) | (User.first_name.ilike(like)) | (User.last_name.ilike(like))
        )
    total = query.count()
    users = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()
    from app.modules.super_admin.org_admins import invites_sent_at

    sent = invites_sent_at(db, users)
    shown = [UserResponse.model_validate(u) for u in users]
    for u in shown:
        u.invite_sent_at = sent.get(u.id)
    return UserListResponse(users=shown, total=total)


@user_router.get("/users/summary", response_model=UserSummaryResponse, summary="User status summary counts")
def get_user_summary(
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func
    from app.core.dependencies import get_organization_id

    org_id = get_organization_id(current_user)
    base = db.query(User).filter(User.organization_id == org_id)

    total = base.count() or 0
    active = base.filter(User.is_active == True, User.is_verified == True).count() or 0
    invited = base.filter(User.is_active == True, User.is_verified == False).count() or 0
    suspended = base.filter(User.is_active == False).count() or 0
    pending = total - active - invited - suspended

    return UserSummaryResponse(
        total=total,
        active=active,
        pending=max(pending, 0),
        suspended=suspended,
        invited=invited,
    )


ROLE_DESCRIPTIONS = {
    "org_admin": "Runs the organization: users, settings, tax setup and payments. Makes changes that a Finance Approver checks.",
    "billing_admin": "Day-to-day invoicing: customers, products, quotes, invoices, credit and debit notes. Cannot approve.",
    "finance_approver": "The organization's second pair of eyes: approves credit notes, refunds, write-offs, tax changes, debit notes, "
                        "export setup and period close. Cannot create or edit billing documents.",
    "auditor": "Read-only access for review. Cannot change or approve anything.",
}


def own_email_domains(db, user) -> list:
    """The domains this organization itself uses: the Org Admin's and the organization's own email. Public mail providers say
    nothing about the organization, so they are left out."""
    from app.core.credential_rules import _PROVIDERS
    from app.modules.organizations.models import Organization

    org_email = db.query(Organization.email).filter(Organization.id == user.organization_id).scalar()
    found = [(e or "").rpartition("@")[2].strip().lower() for e in (user.email, org_email)]
    return [d for d in dict.fromkeys(found) if "." in d and d not in _PROVIDERS]


@user_router.get("/users/approver-status", summary="Roles you can assign, and whether approvals will go to Zoiko")
def approver_status(current_user=Depends(get_current_org_admin), db: Session = Depends(get_db)):
    """Role descriptions for the picker, and the warning shown when the organization has only one admin and no Finance
    Approver (its approvals then go to Zoiko's platform approver). Counts active users of this organization only."""
    from app.core.dependencies import ROLE_CREATION_RULES, get_organization_id
    from app.modules.tax import approval_fallback

    org_id = get_organization_id(current_user)
    active = db.query(User).filter(User.organization_id == org_id, User.is_active == True)  # noqa: E712
    admins = active.filter(User.role == UserRole.ORG_ADMIN).count()
    approvers = active.filter(User.role == UserRole.FINANCE_APPROVER).count()
    warn = admins <= 1 and approvers == 0
    # One source of truth for every "who approves my changes" message (User Management, Approvals, Tax governance).
    if approvers > 0:
        situation, message = "finance_approver", None
    elif admins <= 1:
        situation, message = "sole_admin", approval_fallback.MESSAGES["sole_admin"]
    else:
        situation, message = "org_admins", approval_fallback.MESSAGES["org_admins"]
    return {
        "roles": [{"role": r, "description": ROLE_DESCRIPTIONS[r]}
                  for r in ["org_admin", *ROLE_CREATION_RULES[current_user.role.value]]],
        "assignable_roles": list(ROLE_CREATION_RULES[current_user.role.value]),   # what this user may give to someone
        "active_org_admins": admins, "active_finance_approvers": approvers, "warn_no_finance_approver": warn,
        "approval_situation": situation, "message": message,
        "email_domains": own_email_domains(db, current_user),                     # item 284: a look-alike of one of these gets a warning
    }


@user_router.post("/users", response_model=UserResponse, summary="Invite a user into your organization")
@limit_route("20/minute")
def create_user(
    data: UserCreateRequest,
    background_tasks: BackgroundTasks = None,
    request: Request = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    EntitlementEnforcementService(db).assert_seat_available(organization_id=current_user.organization_id)
    return service.invite_user(db, current_user, data, background_tasks=background_tasks)


def refuse_last_org_admin(db, user) -> None:
    """Item 332: always on for a deactivation; the per-action mode below still covers a change of role."""
    from app.modules.super_admin.org_admins import refuse_last_org_admin as refuse

    refuse(db, user)


def _refuse_released(user) -> None:
    from app.modules.super_admin.user_admin_service import RELEASED_ACCOUNT, is_released

    if is_released(user):
        raise BadRequestException(RELEASED_ACCOUNT)


def _guard_last_org_admin(db, user, org_id, leaving: bool) -> None:
    """Never leave an organization with no active Org Admin (per-action mode `org_users.last_admin_guard`)."""
    if not leaving or user.role != UserRole.ORG_ADMIN or not user.is_active:
        return
    from app.core.role_alignment import guard

    others = db.query(User).filter(User.organization_id == org_id, User.role == UserRole.ORG_ADMIN,
                                   User.is_active == True, User.id != user.id).count()  # noqa: E712
    guard(db, "org_users.last_admin_guard", org_id, others == 0,
          "This is the organization's only active Org Admin. Add another Org Admin before changing or deactivating this one.",
          role="org_admin")


@user_router.put("/users/{user_id}", response_model=UserResponse, summary="Update a user in your organization")
@limit_route("30/minute")
def update_user(
    user_id: int,
    data: UserUpdateRequest,
    request: Request = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id, can_create_role

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("User", "id")

    if data.is_active is True and not user.is_active:
        # Reactivating a suspended user takes a seat back.
        from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

        EntitlementEnforcementService(db).assert_seat_available(organization_id=org_id)

        _refuse_released(user)

    if data.role is not None and data.role != user.role:
        if not can_create_role(current_user.role.value, data.role.value):
            from app.core.exceptions import ForbiddenException
            raise ForbiddenException(f"Cannot assign role {data.role.value}.")
        _guard_last_org_admin(db, user, org_id, leaving=True)        # the clearest refusal first, before any entitlement check

        # AC-01 (ZB-COM-ENT-001 Part 2): security.custom_roles (HIGH_RISK) —
        # gates any role elevation already permitted by can_create_role, on
        # top of that existing RBAC check. Substituted for the spec's
        # "SSO configuration" route (no such feature exists in this
        # codebase) as the highest-leverage real HIGH_RISK write route.
        # Finance Approver is a standard role (the checker the specs require), not a custom role: moving a user to or
        # from it never needs the custom-roles entitlement. Every other change keeps the gate.
        if UserRole.FINANCE_APPROVER not in (data.role, user.role):
            from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

            EntitlementEnforcementService(db).assert_boolean(
                organization_id=org_id, key="security.custom_roles", actor_id=current_user.id,
            )

    if data.is_active is False and user.is_active:
        from app.modules.super_admin.platform_role_service import guard_last_holder

        guard_last_holder(db, user)                     # R2-8 (no-op for tenant users)
        refuse_last_org_admin(db, user)

    _guard_last_org_admin(db, user, org_id, leaving=(data.is_active is False and user.is_active))

    was_fa = user.role == UserRole.FINANCE_APPROVER and user.is_active
    old_values = {}
    new_values = {}
    for field, value in data.model_dump(exclude_unset=True).items():
        before = user.role.value if field == "role" else getattr(user, field, None)
        if field == "role" and value is not None:
            after = value.value if hasattr(value, "value") else value
            user.role = value
        elif value is not None or field in {"phone", "is_active"}:
            after = value
            setattr(user, field, value)
        else:
            continue
        if before != after:
            old_values[field] = before
            new_values[field] = after

    # P15: audit every field this Organization Admin actually changed.
    # organization_id/user_id come from the tenant-scoped query above, never
    # from the request body, so this can't be pointed at another org.
    if new_values:
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        if "is_active" in new_values and new_values["is_active"] is True:
            audit_action = PlatformAuditAction.ACTIVATE
        elif "is_active" in new_values and new_values["is_active"] is False:
            audit_action = PlatformAuditAction.DEACTIVATE
        else:
            audit_action = PlatformAuditAction.UPDATE
        PlatformAuditService(db).log_no_commit(
            actor_id=current_user.id,
            actor_role=current_user.role.value,
            action=audit_action,
            entity_type="User",
            entity_id=user.id,
            organization_id=org_id,
            old_values=old_values,
            new_values=new_values,
            metadata={
                "field": "role_change" if "role" in new_values else "profile_modification",
                "plane": "TENANT",
                "source": "org_admin",
            },
        )

    from app.modules.tax.approval_fallback import after_user_change

    after_user_change(db, org_id, current_user.id, was_fa)      # last Finance Approver gone: re-route what is waiting
    db.commit()
    db.refresh(user)
    return user


@user_router.delete("/users/{user_id}", response_model=SuccessResponse, summary="Deactivate a user")
@limit_route("20/minute")
def deactivate_user(
    user_id: int,
    request: Request = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.core.exceptions import NotFoundException, BadRequestException

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if user.id == current_user.id:
        raise BadRequestException("You cannot deactivate your own account.")
    from app.modules.super_admin.platform_role_service import guard_last_holder

    guard_last_holder(db, user)                         # R2-8 (no-op for tenant users)
    refuse_last_org_admin(db, user)
    _guard_last_org_admin(db, user, org_id, leaving=True)
    was_fa = user.role == UserRole.FINANCE_APPROVER and user.is_active
    user.is_active = False

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role=current_user.role.value,
        action=PlatformAuditAction.DEACTIVATE,
        entity_type="User",
        entity_id=user.id,
        organization_id=org_id,
        old_values={"is_active": True},
        new_values={"is_active": False},
        metadata={"field": "status", "plane": "TENANT", "source": "org_admin"},
    )

    from app.modules.tax.approval_fallback import after_user_change

    after_user_change(db, org_id, current_user.id, was_fa)
    db.commit()
    return {"message": "User deactivated successfully."}


@user_router.post("/users/{user_id}/revoke-invite", response_model=UserResponse, summary="Take back an invitation nobody accepted yet")
@limit_route("20/minute")
def revoke_invite(
    user_id: int,
    request: Request = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.core.exceptions import NotFoundException

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).with_for_update().first()
    if user is None:
        raise NotFoundException("User", "id")
    _guard_last_org_admin(db, user, org_id, leaving=True)
    was_fa = user.role == UserRole.FINANCE_APPROVER and user.is_active
    service.revoke_invite(db, current_user, user)

    from app.modules.tax.approval_fallback import after_user_change

    after_user_change(db, org_id, current_user.id, was_fa)
    db.commit()
    db.refresh(user)
    return user


@user_router.post("/users/{user_id}/resend-invite", response_model=ResendInviteResponse, summary="Resend invite email")
@limit_route("5/minute")
def resend_invite(
    user_id: int,
    background_tasks: BackgroundTasks = None,
    request: Request = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.core.exceptions import NotFoundException

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if user.is_verified:
        raise BadRequestException("This user has already set up their account.")
    if not user.is_active:
        raise BadRequestException("This invitation was revoked. Invite the person again.")

    # P15: supersede every still-unused prior invitation for this email
    # before issuing the new one, so an old link found in an inbox after a
    # resend no longer works (Phase 14's documented remaining gap). Atomic
    # single UPDATE — see _invalidate_pending_action_tokens's docstring for
    # why this doesn't need distributed locking for the rare
    # concurrent-double-click case.
    invalidated = service._invalidate_pending_action_tokens(db, user.email, SecurityActionPurpose.INVITE, user_id=user.id)
    # Item 317: an email that had an account elsewhere may be free now; the same lookup runs for every invitation.
    from app.modules.auth.held_invites import INVITE_RECORDED, is_held, shown_email

    typed = shown_email(user.email)
    taken = db.query(User.id).filter(func.lower(User.email) == typed, User.id != user.id).first() is not None
    if is_held(user.email) and not taken:
        user.email = typed
        db.flush()
    raw_token, _ = service._issue_action_token(db, user.email, user.organization_id, SecurityActionPurpose.INVITE, user_id=user.id)
    link = service._action_link(SecurityActionPurpose.INVITE, raw_token)
    email_sent = None
    if background_tasks is None:
        email_sent = service._send_invite_email(db, user, current_user, link)
    else:
        background_tasks.add_task(service.send_invite_later, user.email, user.first_name, link, current_user.full_name, org_id)

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role=current_user.role.value,
        action=PlatformAuditAction.UPDATE,
        entity_type="User",
        entity_id=user.id,
        organization_id=org_id,
        new_values={"invite_email_sent": email_sent, "prior_tokens_invalidated": invalidated},
        metadata={"field": "invitation_resent", "plane": "TENANT", "source": "org_admin"},
    )

    db.commit()
    # The reply is the same for every invitation (item 317). Whether the email went out is on Zoiko's Email delivery page.
    return {"message": INVITE_RECORDED, "email_sent": email_sent}
