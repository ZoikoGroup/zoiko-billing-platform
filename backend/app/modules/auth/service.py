"""
modules/auth/service.py
-----------------------
Auth business logic: login, org registration, action tokens (invite /
reset), change password, and org-admin user management.
"""

from app.core.time_utils import utc_now_naive
import hashlib
import logging
import secrets
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from fastapi import BackgroundTasks

from sqlalchemy import exc as sa_exc, func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.code_generation import generate_organization_code
from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from app.modules.auth.country_currency import (
    resolve_currency,
    resolve_fiscal_year,
    resolve_timezone,
)
from app.modules.auth.models import LoginChoiceToken, SecurityActionPurpose, SecurityActionToken, User, UserRole
from app.modules.auth.schemas import RegisterRequest
from app.modules.commercial.enums import (
    BillingClassification,
    BillingSource,
    CommercialSubscriptionStatus,
)
from app.modules.organizations.models import Organization, TenantLifecycleState

logger = logging.getLogger("zoiko_billing.auth")

TOKEN_TTL_HOURS = 24
INVALID_TOKEN_MESSAGE = "This link is no longer valid. Please request a new one."
INITIAL_QUOTE_VALID_DAYS = 14


# ── Action tokens (invite / password reset) ────────────────────────────────

def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _action_link(purpose: SecurityActionPurpose, raw_token: str) -> str:
    # Phase 6 production-readiness finding: os.environ.get("FRONTEND_URL")
    # only sees a value if it's a real exported shell/container env var --
    # pydantic-settings reads .env into its own internal source without
    # writing it back into os.environ, so a FRONTEND_URL set only in .env
    # (this app's documented configuration mechanism) was silently ignored
    # here, and every invite/password-reset email linked to localhost
    # regardless of the configured production frontend URL.
    base = settings.FRONTEND_URL.rstrip("/")
    path = "accept-invite" if purpose == SecurityActionPurpose.INVITE else "reset-password"
    return f"{base}/auth/{path}?token={raw_token}"


def _issue_action_token_row(db: Session, email: str, organization_id, purpose, user_id=None):
    """Like _issue_action_token, but also returns the token row (its id identifies this one occurrence)."""
    raw_token = secrets.token_urlsafe(32)
    expires_at = utc_now_naive() + timedelta(hours=TOKEN_TTL_HOURS)
    row = SecurityActionToken(
        email=email,
        user_id=user_id,
        organization_id=organization_id,
        purpose=purpose,
        token_hash=_token_hash(raw_token),
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    return raw_token, expires_at, row


def _issue_action_token(db: Session, email: str, organization_id, purpose, user_id=None) -> tuple[str, datetime]:
    raw_token, expires_at, _row = _issue_action_token_row(db, email, organization_id, purpose, user_id=user_id)
    return raw_token, expires_at


def _consume_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    """Atomically consume a single-use token (UPDATE ... RETURNING). Returns
    {"email":..., "organization_id":...} or None for every invalid state."""
    from sqlalchemy import text

    row = db.execute(
        text(
            """
            UPDATE security_action_tokens
            SET used_at = CURRENT_TIMESTAMP
            WHERE token_hash = :hash
              AND purpose = :purpose
              AND used_at IS NULL
              AND expires_at > :now
            RETURNING email, organization_id, user_id
            """
        ),
        {"hash": _token_hash(raw_token), "purpose": purpose.name, "now": utc_now_naive()},
    ).fetchone()
    if row is None:
        return None
    return {"email": row[0], "organization_id": row[1], "user_id": row[2]}


def validate_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    from sqlalchemy import text

    # P14 fix: the expiry check runs INSIDE SQL (matches
    # _consume_action_token's WHERE expires_at > :now above) instead of
    # comparing a fetched `expires_at` against utc_now_naive() in Python.
    # A raw text() SELECT returns the column as whatever the driver hands
    # back for a DateTime — on SQLite (this platform's local-dev/test
    # fallback DB per README) that's a plain string, not a datetime, so the
    # old `expires_at <= utc_now_naive()` raised TypeError on every call
    # once the dev DB was SQLite. Postgres was unaffected, which is why this
    # was not caught by earlier Postgres-only manual testing.
    row = db.execute(
        text(
            """
            SELECT email, organization_id, used_at, purpose,
                   CASE WHEN expires_at > :now THEN 1 ELSE 0 END AS unexpired, user_id
            FROM security_action_tokens WHERE token_hash = :hash
            """
        ),
        {"hash": _token_hash(raw_token), "now": utc_now_naive()},
    ).fetchone()
    if row is None:
        return None
    email, organization_id, used_at, purpose_stored, unexpired, user_id = row
    if used_at is not None or purpose_stored != purpose.name or not unexpired:
        return None
    return {"token": raw_token, "email": email, "organization_id": organization_id, "user_id": user_id}


def _account_for_action_token(db: Session, consumed: dict):
    """The ONE account a link belongs to (22 Dec 2026). A link names an account id; a Zoiko staff account and a tenant account
    may share an email, so the email alone never decides. A link issued before that change has no id: it is honoured only while
    the email still identifies exactly one account."""
    if consumed.get("user_id") is not None:
        return db.query(User).filter(User.id == consumed["user_id"]).first()
    matches = db.query(User).filter(func.lower(User.email) == func.lower(consumed["email"])).all()
    return matches[0] if len(matches) == 1 else None


def complete_action_token(db: Session, raw_token: str, purpose, new_password: str) -> dict:
    consumed = _consume_action_token(db, raw_token, purpose)
    if consumed is None:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    user = _account_for_action_token(db, consumed)
    if user is None:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    # P15 fix: the token is already single-use-consumed above regardless of
    # outcome, so a deactivated account cannot retry this either — a fresh
    # invite/reset is required once an Organization/Super Admin reactivates
    # them. Previously this unconditionally set is_active=True, which meant
    # accepting an invite (or completing a reset) silently undid a
    # deactivation an admin had applied in the meantime. A normal invite
    # already starts is_active=True (set in invite_user) and
    # request_password_reset only ever issues a RESET token for an
    # already-active user, so this check changes nothing for the ordinary
    # path — it only closes the deactivation-bypass gap.
    if not user.is_active:
        raise BadRequestException("This account has been deactivated. Contact your administrator.")

    user.hashed_password = hash_password(new_password)
    from app.modules.super_admin.staff_invite_models import is_invited_staff
    if user.role != UserRole.SUPER_ADMIN or not is_invited_staff(db, user.id):
        user.is_verified = True
    # Zoiko staff (super_admin) stay is_verified=False after setting a password, by design (22 Dec 2026): the flag turns
    # True only when they complete MFA enrolment (mfa_service.verify_enrollment), and until then no Super Admin page works.
    db.commit()
    db.refresh(user)
    return {"message": "Password set successfully. You can now sign in."}


def _invalidate_pending_action_tokens(db: Session, email: str, purpose, user_id=None) -> int:
    """Marks every currently-unused, unexpired token of this purpose for
    this email as consumed, so a resend supersedes rather than merely
    supplements the previous invitation. Reuses the existing
    used_at-IS-NULL single-use gate (`_consume_action_token`,
    `validate_action_token`) instead of adding a new column/status — nothing
    in this codebase reads `used_at` as "accepted specifically" (it is only
    ever tested for NULL-ness), so "consumed by acceptance" and "superseded
    by a resend" are indistinguishable on purpose: both simply mean the
    token instance is no longer usable. Flush-only (part of the caller's
    transaction) and purpose-scoped, so invalidating pending INVITE tokens
    never touches a RESET token for the same email, or vice versa.
    Returns the number of tokens invalidated (informational, for audit
    metadata only)."""
    from sqlalchemy import text

    # With a user_id only THAT account's links (plus legacy links that have no id) are superseded: a staff resend never cancels the
    # tenant account's pending link that shares the email, and vice versa.
    where = "email = :email" if user_id is None else "(user_id = :uid OR (user_id IS NULL AND email = :email))"
    result = db.execute(
        text(
            f"""
            UPDATE security_action_tokens
            SET used_at = CURRENT_TIMESTAMP
            WHERE {where} AND purpose = :purpose AND used_at IS NULL
            """
        ),
        {"email": email, "purpose": purpose.name, "uid": user_id},
    )
    db.flush()
    return result.rowcount or 0


# ── Login ───────────────────────────────────────────────────────────────────

TEMPORARY_ACCESS_ENDED = "This temporary support access has ended."


def _ensure_temporary_access_live(user, now: Optional[datetime] = None) -> None:
    """Temporary support-access accounts stop working at access_expires_at,
    whatever the background deactivation job has or hasn't done yet."""
    expires_at = getattr(user, "access_expires_at", None)
    if expires_at is not None and (now or utc_now_naive()) >= expires_at:
        raise UnauthorizedException(TEMPORARY_ACCESS_ENDED)


def _access_token_lifetime(user, now: Optional[datetime] = None) -> Optional[timedelta]:
    """Cap a temporary account's access token at its remaining lifetime."""
    expires_at = getattr(user, "access_expires_at", None)
    if expires_at is None:
        return None
    default = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return max(timedelta(seconds=1), min(default, expires_at - (now or utc_now_naive())))

def _account_by_email(db: Session, email: str, account_type: str):
    """The ONE account of this kind for an email. "staff" = Zoiko staff (role super_admin); "tenant" = every other role.
    A staff account and a tenant account may share an email, so every sign-in and reset names the kind it wants."""
    q = db.query(User).filter(func.lower(User.email) == (email or "").strip().lower())
    q = q.filter(User.role == UserRole.SUPER_ADMIN) if account_type == "staff" else q.filter(User.role != UserRole.SUPER_ADMIN)
    return q.first()


def _token_claims(user) -> dict:
    return {
        "sub": user.email,
        "role": user.role.value,
        "user_id": user.id,
        "organization_id": user.organization_id,
        "account_type": user.account_type,      # "staff" or "tenant": the API refuses a token on the wrong side
    }


def login_user(
    db: Session, email: str, password: str, background_tasks: Optional["BackgroundTasks"] = None,
    account_type: str = "tenant",
) -> dict:
    try:
        user = _account_by_email(db, email, account_type)
    except sa_exc.OperationalError:
        logger.error("Database connection failed during login for %s", email)
        raise BadRequestException("The database is temporarily unavailable. Please try again in a moment.")

    now = utc_now_naive()
    if user is not None and user.login_locked_until is not None:
        if user.login_locked_until > now:
            # Keep the response indistinguishable from a bad credential so a
            # caller cannot use the lockout state to enumerate accounts.
            raise UnauthorizedException("Invalid email or password.")
        user.failed_login_attempts = 0
        user.login_locked_until = None

    if user is None or not verify_password(password, user.hashed_password):
        if user is not None:
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            max_attempts = max(1, settings.LOGIN_MAX_FAILED_ATTEMPTS)
            just_locked = False
            if user.failed_login_attempts >= max_attempts:
                # Reaching here means the account was NOT already locked (an
                # active lock returns earlier, at the login_locked_until
                # check above) — so this is always a fresh lock transition,
                # never a refire on a subsequent attempt while still locked.
                user.login_locked_until = now + timedelta(
                    minutes=max(1, settings.LOGIN_LOCKOUT_MINUTES)
                )
                just_locked = True
            db.commit()
            if just_locked:
                _dispatch_account_locked_email(db, user, background_tasks=background_tasks)
        raise UnauthorizedException("Invalid email or password.")

    return _finish_login(db, user, now)


def _finish_login(db: Session, user, now) -> dict:
    """Everything after the credentials are known to be right: organization / deactivation checks, last-login stamp, tokens."""
    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            raise UnauthorizedException(
                "Your organization has been suspended. Please contact support."
            )

    _ensure_temporary_access_live(user, now)
    if not user.is_active:
        raise UnauthorizedException("Your account has been deactivated.")

    # ZB-SA-P3 (Phase 3B): real last-login evidence. Stamped only on a
    # successful credential check; committed with the request so the
    # Administrators & Users directory can show genuine recency (NULL =
    # never logged in, surfaced as UNKNOWN — never inferred).
    user.failed_login_attempts = 0
    user.login_locked_until = None
    user.last_login_at = now
    db.commit()

    token_payload = _token_claims(user)

    # ZB-SA-CMD-003 v3.0 master directive: normal Super Admin login is a
    # plain password check — NO login-time MFA challenge/enrollment gate.
    # MFA is still enforced server-side at the moment of privileged access
    # via mfa_service.verify_step_up() (grant activation, circuit-breaker
    # toggles/proposals/decisions). There is deliberately no fallback that
    # bypasses that step-up.
    access_token = create_access_token(data=token_payload, expires_delta=_access_token_lifetime(user, now))
    refresh_token = create_refresh_token(data=token_payload)

    logger.info("User %s (%s) logged in", user.email, user.role.value)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": user,
    }


def login_user_via_google(db: Session, email: str) -> dict:
    """Issue a session for a Google-verified email. Never creates accounts:
    the email must already belong to an active user (and active org)."""
    try:
        user = _account_by_email(db, email, "tenant")             # Google sign-in is for tenant accounts; staff use the staff login
    except sa_exc.OperationalError:
        logger.error("Database connection failed during Google login")
        raise BadRequestException("The database is temporarily unavailable. Please try again in a moment.")

    if user is None:
        raise UnauthorizedException("No Zoiko account exists for this Google email.")
    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            raise UnauthorizedException("Your organization has been suspended. Please contact support.")
    _ensure_temporary_access_live(user)
    if not user.is_active:
        raise UnauthorizedException("Your account has been deactivated.")

    user.last_login_at = utc_now_naive()
    db.commit()

    token_payload = _token_claims(user)
    logger.info("User %s (%s) logged in via Google", user.email, user.role.value)
    return {
        "access_token": create_access_token(data=token_payload, expires_delta=_access_token_lifetime(user)),
        "refresh_token": create_refresh_token(data=token_payload),
        "token_type": "bearer",
        "user": user,
    }


def refresh_user_token(db: Session, refresh_token: str) -> dict:
    from app.core.security import decode_refresh_token

    payload = decode_refresh_token(refresh_token)
    if payload is None:
        raise UnauthorizedException("Invalid or expired refresh token.")

    try:
        user = db.query(User).filter(User.id == payload.get("user_id")).first()
    except sa_exc.OperationalError:
        logger.error("Database connection failed during token refresh")
        raise BadRequestException("The database is temporarily unavailable. Please try again in a moment.")
    if user is None or not user.is_active:
        raise UnauthorizedException("User not found or inactive.")
    _ensure_temporary_access_live(user)
    claimed = payload.get("account_type")
    if claimed is not None and claimed != user.account_type:
        raise UnauthorizedException("Invalid or expired refresh token.")

    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            raise UnauthorizedException("Your organization has been suspended.")

    new_access = create_access_token(data=_token_claims(user), expires_delta=_access_token_lifetime(user))
    return {
        "access_token": new_access,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": user,
    }


# ── Registration (public self-serve onboarding) ─────────────────────────────

def _dispatch_registration_emails(db: Session, org, admin) -> None:
    """ZB-ORG-001 + ZB-ONB-001 email dispatch — the actual sends, against
    WHATEVER session/objects the caller gives it. Exceptions are caught: a
    transient SMTP failure must never surface anywhere the user can see,
    registration has already succeeded and committed."""
    try:
        from datetime import datetime as _dt, timezone as _tz
        from app.services.email_service import (
            notify_super_admins_org_created,
            send_org_created_email,
            send_product_welcome_email,
        )

        effective_time = _dt.now(_tz.utc).strftime("%Y-%m-%d %H:%M UTC")
        send_org_created_email(
            db=db,
            email=admin.email,
            first_name=admin.first_name,
            organization_name=org.organization_name,
            recipient_role="Owner",
            actor_display_name=admin.full_name,
            effective_time=effective_time,
            organization_id=org.id,
        )
        send_product_welcome_email(
            db=db,
            email=admin.email,
            first_name=admin.first_name,
            organization_name=org.organization_name,
            organization_id=org.id,
        )
        # Master directive (ZB-SA-CMD-003 v3.0): every successful organization
        # creation notifies all active Super Admins via real email.
        notify_super_admins_org_created(db=db, organization=org, actor_email=admin.email)
    except Exception as exc:
        logger.warning("[email] Org lifecycle emails failed for org %s: %s", getattr(org, "id", None), exc)


def _send_registration_emails(org_id: int, admin_id: int) -> None:
    """FastAPI BackgroundTasks entry point — run OUTSIDE the request/response
    cycle. Each of the three sends is a real outbound SMTP connection; run
    inline and sequentially they previously added tens of seconds to the
    register response, past the frontend's fetch timeout, so the browser
    reported a failure even though the account was created successfully.

    Opens its OWN DB session: the request's session is already closed by the
    time a background task runs, and by then org/admin are guaranteed
    committed (register_enterprise commits before scheduling this) — same
    pattern as the scheduled job tasks in commercial/tasks/. NOT suitable for
    a caller with an uncommitted/test-transactional session (e.g. direct
    calls, tests) — those must go through _dispatch_registration_emails with
    their own session instead (see register_enterprise's sync fallback).
    """
    from app.database import SessionLocal
    from app.modules.organizations.models import Organization

    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        admin = db.query(User).filter(User.id == admin_id).first()
        if org is None or admin is None:
            logger.warning(
                "[email] Registration email dispatch skipped — org_id=%s/admin_id=%s not found.",
                org_id, admin_id,
            )
            return
        _dispatch_registration_emails(db, org, admin)
    finally:
        db.close()


def register_enterprise(
    db: Session, data: RegisterRequest, background_tasks: Optional["BackgroundTasks"] = None,
    password_hash: Optional[str] = None,
) -> dict:
    """Creates the organization and its first admin. The public form reaches this only with a proven email: a Google ticket, or the
    link of auth/signup.py (item 316), which passes the password already hashed."""
    if data.google_ticket:
        from app.modules.auth.google_oauth import read_signup_ticket

        ticket = read_signup_ticket(data.google_ticket)
        if ticket is None:
            raise BadRequestException("Your Google sign-in has expired. Please sign in with Google again.")
        # The Google-verified email always wins over whatever the client sent.
        data.email = ticket["email"]
        if not data.password:
            data.password = secrets.token_urlsafe(32)  # unusable; user can reset later

    existing = _account_by_email(db, data.email, "tenant")        # a Zoiko staff account with this email does not block a tenant sign-up
    if existing:
        raise AlreadyExistsException("User", "email")

    org_code = generate_organization_code(data.organization, db)

    # Country → default currency intelligence (single authoritative mapping in
    # auth/country_currency.py). Precedence: explicit currency > country-derived
    # default > safe fallback. model_fields_set distinguishes "user chose USD"
    # from "client did not send currency at all", so an India registration
    # without an explicit currency correctly derives INR instead of USD.
    explicit_currency = data.currency if "currency" in data.model_fields_set else None
    currency = resolve_currency(explicit_currency, data.country)

    # Same explicit > country-derived > safe-fallback precedence as currency
    # above, applied to timezone and fiscal year -- so a direct API caller
    # (bypassing RegisterPage's own client-side country defaults) still gets
    # a country-appropriate value instead of a hardcoded UTC/Jan-Dec default.
    explicit_timezone = data.timezone if "timezone" in data.model_fields_set else None
    timezone = resolve_timezone(explicit_timezone, data.country)
    explicit_fy_start = data.fiscal_year_start if "fiscal_year_start" in data.model_fields_set else None
    explicit_fy_end = data.fiscal_year_end if "fiscal_year_end" in data.model_fields_set else None
    fiscal_year_start, fiscal_year_end = resolve_fiscal_year(explicit_fy_start, explicit_fy_end, data.country)

    org = Organization(
        organization_name=data.organization,
        organization_code=org_code,
        legal_name=data.legal_name,
        industry=data.industry,
        address=data.address,
        city=data.city,
        state=data.state,
        country=data.country,
        postal_code=data.postal_code,
        email=data.email,
        phone=data.phone,
        website=data.website,
        tax_no=data.tax_no,
        registration_number=data.registration_number,
        currency=currency,
        timezone=timezone,
        fiscal_year_start=fiscal_year_start,
        fiscal_year_end=fiscal_year_end,
        # Stamped server-side — never accepted from the client, so a tenant
        # cannot self-attribute a Zoiko One source to skip a charge.
        billing_classification=BillingClassification.COMMERCIAL_STANDALONE,
        billing_source=BillingSource.REGISTERED_VIA_STANDALONE,
        is_active=True,
        # ZB-SA-P3 (Phase 3C): new tenants start ONBOARDING — registered and
        # usable, but setup (approved subscription, configuration) is not yet
        # complete. Activation to ACTIVE is a governed lifecycle transition.
        lifecycle_state=TenantLifecycleState.ONBOARDING,
    )
    db.add(org)
    db.flush()

    name_parts = data.name.strip().split(" ", 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else "Admin"

    admin = User(
        email=data.email,
        hashed_password=password_hash or hash_password(data.password),
        role=UserRole.ORG_ADMIN,
        organization_id=org.id,
        first_name=first_name,
        last_name=last_name,
        phone=data.phone or "",
        is_active=True,
        is_verified=True,
    )
    db.add(admin)
    db.flush()

    # CommercialAccount is created inside the same transaction (PHASE 6):
    # organization + user + commercial account + billing configuration commit
    # together, so any failure rolls back the whole registration instead of
    # leaving a partially initialized tenant. ensure_commercial_account() is
    # idempotent and flush-only (does not commit). billing_source and
    # billing_classification come from the Organization's Phase 1 server-side
    # stamps — the account does not accept them from the client.
    from app.modules.commercial.service import (
        CommercialAccountService,
        CommercialSubscriptionService,
    )
    account = CommercialAccountService(db).ensure_commercial_account(org.id)

    # Captured before provisioning so provision_default_subscription() can
    # resolve it to the matching CommercialPlan (§B3). Recorded regardless of
    # whether it resolves, for Sales/onboarding visibility.
    # The free trial is always the Essentials trial; a "buy now" signup gets the
    # plan it picked, with no trial.
    pay_now = data.start_mode == "paid"
    plan_code = data.intended_plan if pay_now else "essentials"
    account.intended_plan_code = plan_code
    db.add(account)

    # CommercialSubscription (PHASE 7): provisioned against the registrant's
    # selected plan when it resolves to an ACTIVE, non-quote-only
    # CommercialPlan; falls back to the approved default plan otherwise; a
    # safe no-op (account left without a subscription) if neither resolves.
    # A free/paid plan is never invented merely to satisfy the flow. The
    # resulting subscription starts PENDING — checkout/payment (not
    # registration) is what activates it. Same transaction, flush-only.
    subscription = CommercialSubscriptionService(db).provision_default_subscription(
        account.id, intended_plan_code=plan_code, start_trial=not pay_now,
    )

    # First quote (§B4/§F1): any open subscription needs something the org can
    # review and accept before it's billed — nothing else in the system
    # invents one otherwise (renewal invoicing only fires for already-ACTIVE
    # subscriptions). The org admin must accept the quote before an invoice
    # is ever generated/emailed (see accept_public_quote / approve_quote in
    # commercial_billing_router.py, which convert+finalize+send the invoice
    # at acceptance time). Created in the same transaction; never invents a
    # price — a no-op if the plan has none resolvable.
    #
    # Condition is any OPEN status, not just PENDING: a fresh org's subscription
    # is provisioned as TRIALING (start_trial_if_eligible moves it out of
    # PENDING), so gating on PENDING left every trial-eligible new org without a
    # quote and therefore without an invoice path. TRIALING / TRIAL_RECOVERY /
    # SUSPENDED are all still-billable states that must show the first-period
    # price.
    initial_quote_id: Optional[int] = None
    payment_token: Optional[str] = None
    if subscription is not None and subscription.status in (
        CommercialSubscriptionStatus.PENDING,
        CommercialSubscriptionStatus.TRIALING,
        CommercialSubscriptionStatus.TRIAL_RECOVERY,
        CommercialSubscriptionStatus.SUSPENDED,
    ):
        from app.modules.commercial.quote_service import CommercialQuoteService

        priced = CommercialSubscriptionService(db).resolve_price(subscription)
        if priced is not None:
            price_amount, currency, _interval = priced
            plan_name = subscription.plan.plan_name if subscription.plan else "Subscription"

            quote_svc = CommercialQuoteService(db)
            quote = quote_svc.create_quote(
                account_id=account.id,
                actor_id=admin.id,
                subject=f"{plan_name} subscription quote",
                notes=f"{plan_name} - subscription (first period). Accept to activate your subscription.",
                valid_until=date.today() + timedelta(days=INITIAL_QUOTE_VALID_DAYS),
                currency=currency or "USD",
                subscription_id=subscription.id,
            )
            quote_svc.add_item(
                quote_id=quote.id,
                actor_id=admin.id,
                line_number=1,
                description=f"{plan_name} - subscription (first period)",
                unit_price=price_amount,
            )
            initial_quote_id = quote.id

            # "Buy now": the registrant is paying for the first period up
            # front, so the quote is converted to a finalized invoice right
            # here (their act of registering with start_mode="paid" is the
            # acceptance) and its public pay link goes back to the client.
            if pay_now and subscription.status == CommercialSubscriptionStatus.PENDING:
                import secrets

                from app.modules.commercial.platform_invoice_service import PlatformInvoiceService

                invoice = quote_svc.convert_to_invoice(quote_id=quote.id, actor_id=admin.id, allow_draft=True)
                invoice = PlatformInvoiceService(db).finalize(invoice_id=invoice.id, actor_id=admin.id)
                if invoice.public_token is None:
                    invoice.public_token = secrets.token_urlsafe(32)
                    db.flush()
                payment_token = invoice.public_token
                # The quote is superseded by the invoice; no separate quote email.
                initial_quote_id = None

    # BillingConfiguration is initialized inside the same transaction (PHASE 4):
    # organization + user + config commit together, so a failure rolls back the
    # whole registration instead of leaving a partially initialized tenant.
    # seed_billing_configuration() is idempotent and does not commit; the lazy
    # GET /billing/settings/config backstop still covers any org without a config.
    from app.modules.billing.services.settings_service import BillingConfigurationService
    BillingConfigurationService(db).seed_billing_configuration(org.id)

    # Starter tax catalogue seed for the org's billing currency (Phase 5.7),
    # inside the same transaction as org + user + config: a fresh org's
    # currency is derived from country (explicit > country-derived > USD
    # fallback), so a currency with a real catalogue entry (e.g. India → INR)
    # seeds its starter rates here; a currency without a catalogue entry (e.g.
    # USD) is a deliberate no-op, not an error. commit=False keeps this
    # flush-only so a failure here rolls back org+user+config too instead of
    # leaving a partially initialized tenant -- the same all-or-nothing
    # guarantee PHASE 4/6 already give BillingConfiguration/CommercialAccount.
    from app.modules.billing.services.tax_service import TaxService
    TaxService(db).seed_starter_tax_rates(org.id, org.currency, created_by=admin.id, commit=False, country_code=org.country)

    # ZB-TAX-ARCH-001 Phase 0: every tenant gets its default issuing seller
    # legal entity from the registration profile, in the same transaction.
    from app.modules.tax.legal_entity_service import LegalEntityService
    LegalEntityService(db).ensure_default_entity(org.id, created_by=admin.id)

    db.commit()
    db.refresh(admin)
    db.refresh(org)

    logger.info("New organization %s registered by %s", org.organization_code, data.email)

    if subscription is None:
        # No plan could be provisioned (e.g. the chosen plan is archived). The
        # org still registers, but would otherwise sit with no subscription and
        # nobody would know — raise it for an admin (the org can also start its
        # trial itself from Zoiko Subscription).
        logger.error("Registration for %s provisioned no subscription (plan %r).", org.organization_code, plan_code)
        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity

            AttentionService(db).report_or_update(
                source="registration",
                source_key=f"registration:no_subscription:{org.id}",
                title="New organization registered without a subscription",
                description=(
                    f"{org.organization_name} registered for plan '{plan_code}' but no subscription "
                    "could be provisioned. Check that the plan is ACTIVE with a published version."
                ),
                base_severity=AttentionSeverity.P1,
                organization_id=org.id,
            )
            db.commit()
        except Exception:  # noqa: BLE001 - alerting must never fail a registration
            db.rollback()
            logger.warning("Could not raise attention item for org %s", org.id, exc_info=True)

    # ── ZB-ORG-001 + ZB-ONB-001 email dispatch ────────────────────────────
    # Run OUTSIDE the request/response cycle: three real outbound SMTP sends
    # run synchronously here used to add tens of seconds to the response
    # (past the frontend's fetch timeout), reporting failure to the user even
    # though registration had already succeeded. When called from the HTTP
    # route, background_tasks is provided and this returns immediately;
    # direct/test callers with no BackgroundTasks fall back to sending inline.
    if background_tasks is not None:
        background_tasks.add_task(_send_registration_emails, org.id, admin.id)
    else:
        # Sync fallback (direct/test callers): reuse THIS session/objects —
        # org.id/admin.id may not be visible to a fresh SessionLocal() yet
        # (e.g. a test's transactional fixture that never truly commits).
        _dispatch_registration_emails(db, org, admin)

    # Same rule applies to the initial quote email (if one was generated
    # above): a real SMTP send must never run inline in this response.
    if initial_quote_id is not None:
        from app.modules.commercial.quote_service import (
            send_quote_email_with_session,
            send_quote_in_background,
        )

        if background_tasks is not None:
            background_tasks.add_task(send_quote_in_background, initial_quote_id)
        else:
            send_quote_email_with_session(db, initial_quote_id)

    token_payload = _token_claims(admin)
    return {
        "access_token": create_access_token(data=token_payload),
        "refresh_token": create_refresh_token(data=token_payload),
        "token_type": "bearer",
        "user": admin,
        "payment_token": payment_token,
        "start_mode": "paid" if pay_now else "trial",
        "trial_ends_at": subscription.trial_ends_at if subscription is not None and subscription.status == CommercialSubscriptionStatus.TRIALING else None,
    }


# ── Password flows ──────────────────────────────────────────────────────────

def request_password_reset(
    db: Session, email: str, background_tasks: Optional["BackgroundTasks"] = None, account_type: Optional[str] = "tenant"
) -> dict:
    """account_type "staff" / "tenant" = that one account; None = every account for the email (the one forgot-password form):
    each gets its own link, bound to its own account id."""
    users = _accounts_for_email(db, email) if account_type is None else [u for u in [_account_by_email(db, email, account_type)] if u]
    # Same token-hash work whatever the email has (0, 1 or 2 accounts, active or not): one per account slot the form covers,
    # a throwaway hash for a slot with no account (no timing tell). The emails themselves go out in the background.
    slots = ACCOUNT_SLOTS if account_type is None else 1
    active = [u for u in users if u.is_active]
    for _ in range(max(0, slots - len(active))):
        _token_hash(secrets.token_urlsafe(32))
    sent = False
    for user in active:
        raw_token, _, token_row = _issue_action_token_row(db, user.email, user.organization_id, SecurityActionPurpose.RESET, user_id=user.id)
        link = _action_link(SecurityActionPurpose.RESET, raw_token)
        token_id = token_row.id
        db.commit()
        _send_reset_email(db, user, link, background_tasks=background_tasks, token_id=token_id)
        sent = True
    if not sent:
        db.rollback()
    # Always return the same message to avoid email enumeration.
    return {"message": "If that email is registered, a password reset link has been sent."}


def change_password(
    db: Session,
    user_id: int,
    current_password: str,
    new_password: str,
    background_tasks: Optional["BackgroundTasks"] = None,
) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if not verify_password(current_password, user.hashed_password):
        raise BadRequestException("Current password is incorrect.")
    user.hashed_password = hash_password(new_password)
    db.commit()
    _dispatch_password_changed_email(db, user, background_tasks=background_tasks)
    return {"message": "Password changed successfully."}


ALREADY_IN_YOUR_ORG = "This person is already in your organization."


def invite_revoked(user) -> bool:
    """An invitation that was taken back before the person ever set a password (item 285). The row stays as history."""
    return not user.is_active and not user.is_verified and user.last_login_at is None


def _place_for_invite(db: Session, email: str, organization_id: int):
    """(the organization's own revoked invitation or None, the address to store). Refuses only somebody of this organization.

    An Org Admin must not learn who else uses the platform (items 286 and 317): an email of another organization or of Zoiko
    staff is stored as a held address, after the same single query, and everything after this is the same code."""
    from app.modules.auth.held_invites import held_email

    held = held_email(organization_id, email)
    accounts = db.query(User).filter(func.lower(User.email).in_([email, held])).all()
    own = [u for u in accounts if u.organization_id == organization_id and u.role != UserRole.SUPER_ADMIN]
    if any(not invite_revoked(u) for u in own):
        raise BadRequestException(ALREADY_IN_YOUR_ORG)
    elsewhere = any(u not in own for u in accounts)
    return (own[0] if own else None), (held if elsewhere else email)


def revoke_invite(db: Session, actor, user: User) -> User:
    """Take back an invitation nobody accepted yet: the link stops working in this transaction, the row stays as history."""
    if user.is_verified:
        raise BadRequestException("This person has already set up their account. Deactivate them instead.")
    if not user.is_active:
        raise BadRequestException("This invitation was already revoked.")
    invalidated = _invalidate_pending_action_tokens(db, user.email, SecurityActionPurpose.INVITE, user_id=user.id)
    user.is_active = False

    from app.modules.auth.held_invites import shown_email
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role=actor.role.value, action=PlatformAuditAction.DEACTIVATE, entity_type="User", entity_id=user.id,
        organization_id=user.organization_id, old_values={"email": shown_email(user.email), "is_active": True},
        new_values={"email": shown_email(user.email), "is_active": False, "links_ended": invalidated},
        metadata={"field": "invitation_revoked", "plane": "TENANT", "source": "org_admin"},
    )
    return user


def invite_user(db: Session, actor, data, background_tasks=None) -> User:
    """Org admin invites a billing_admin into their own org."""
    from app.modules.auth.schemas import UserCreateRequest
    from app.core.dependencies import can_create_role

    if not can_create_role(actor.role.value, data.role.value):
        raise ForbiddenException(
            f"Role {actor.role.value} cannot create users with role {data.role.value}."
        )
    if actor.organization_id is None:
        raise ForbiddenException("Super Admin must create users via the super-admin API.")

    from app.modules.auth.held_invites import MAX_INVITE_EMAIL, is_held

    email = str(data.email).strip().lower()
    if len(email) > MAX_INVITE_EMAIL:
        raise BadRequestException(f"The email can have at most {MAX_INVITE_EMAIL} characters.")
    hashed = hash_password(secrets.token_urlsafe(24))
    for attempt in range(2):
        user, address = _place_for_invite(db, email, actor.organization_id)
        invited_again = user is not None
        try:
            with db.begin_nested():
                if user is None:
                    user = User(organization_id=actor.organization_id, is_verified=False)
                    db.add(user)
                user.email, user.hashed_password, user.role = address, hashed, data.role
                user.first_name, user.last_name, user.phone = data.first_name, data.last_name, data.phone or ""
                user.is_active = True
            break
        except sa_exc.IntegrityError:                   # somebody took the email between the check and here: look again
            if attempt:
                raise

    # P14: invite_email_sent is None when no email was even attempted
    # (send_invite=False), True/False when one was. Attached as a plain
    # (non-mapped) attribute — survives the db.refresh() below since refresh
    # only reloads mapped columns — so the router/response layer can report
    # the real outcome instead of always claiming "invitation sent."
    invite_email_sent = None
    if data.send_invite:
        raw_token, _ = _issue_action_token(db, user.email, user.organization_id, SecurityActionPurpose.INVITE, user_id=user.id)
        link = _action_link(SecurityActionPurpose.INVITE, raw_token)
        if background_tasks is None:
            invite_email_sent = _send_invite_email(db, user, actor, link)
        else:
            # Item 317: after the response, so the time of a reply doesn't show whether an email went out.
            background_tasks.add_task(send_invite_later, user.email, user.first_name, link, actor.full_name, user.organization_id)

    # P15: Organization-Admin-driven user mutations previously wrote no
    # audit record at all (only the Super-Admin-facing UserAdminService did).
    # Reuses the same platform-plane audit trail/service — flushed into THIS
    # transaction so a rollback discards the audit row along with the user
    # it describes, never a stray audit entry for a user that doesn't exist.
    # organization_id is always the actor's own (never client input), which
    # is what keeps this tenant-safe. Never includes the raw token/link.
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id,
        actor_role=actor.role.value,
        action=PlatformAuditAction.CREATE,
        entity_type="User",
        entity_id=user.id,
        organization_id=actor.organization_id,
        new_values={
            "email": email,
            "role": user.role.value,
            "send_invite": bool(data.send_invite),
            "invite_email_sent": invite_email_sent,
        },
        metadata={"field": "invited_again" if invited_again else "user_created", "plane": "TENANT", "source": "org_admin",
                  "held": is_held(user.email)},             # only Zoiko reads this trail: the email has an account elsewhere
    )

    db.commit()
    db.refresh(user)
    user.invite_email_sent = invite_email_sent
    return user


# ── Email notifications ─────────────────────────────────────────────────────

def _send_reset_email(
    db: Session, user: User, link: str, background_tasks: Optional["BackgroundTasks"] = None,
    *, token_id: Optional[int] = None,
) -> None:
    """ZB-SEC-003 (Password reset requested) — dark T0 shell.

    Every reset request is its own occurrence: the de-duplication key is built from that request's token row, so a second
    request for the same user sends a second email, while a retry of the SAME token is still de-duplicated. (Without a
    per-occurrence key the default key was one per user, and every reset after the first was silently dropped.)"""
    from app.modules.notifications.service import dispatch_email

    key = f"identity.password_reset_requested:SecurityActionToken:{token_id}" if token_id is not None else \
        f"identity.password_reset_requested:User:{user.id}:{utc_now_naive().isoformat()}"

    dispatch_email(
        template_id="ZB-SEC-003",
        recipient_email=user.email,
        context={
            "recipient_first_name": user.first_name or "there",
            "reset_url": link,
        },
        event_name="identity.password_reset_requested",
        entity_type="User",
        entity_id=user.id,
        organization_id=user.organization_id,
        db=db,
        background_tasks=background_tasks,
        idempotency_key=key,
    )


def _dispatch_password_changed_email(
    db: Session, user: User, background_tasks: Optional["BackgroundTasks"] = None
) -> None:
    """ZB-SEC-004 (Password changed) — dark T0 shell."""
    from app.modules.notifications.service import dispatch_email

    dispatch_email(
        template_id="ZB-SEC-004",
        recipient_email=user.email,
        context={"recipient_first_name": user.first_name or "there"},
        event_name="identity.password_changed",
        entity_type="User",
        entity_id=user.id,
        organization_id=user.organization_id,
        db=db,
        background_tasks=background_tasks,
        # A password change is a distinct occurrence each time — dedupe on
        # a fresh key per call so a legitimate second change isn't
        # suppressed as a "duplicate" of the first.
        idempotency_key=f"identity.password_changed:User:{user.id}:{utc_now_naive().isoformat()}",
    )


def _dispatch_account_locked_email(
    db: Session, user: User, background_tasks: Optional["BackgroundTasks"] = None
) -> None:
    """ZB-SEC-010 (Account temporarily locked) — dark T0 shell."""
    from app.modules.notifications.service import dispatch_email

    dispatch_email(
        template_id="ZB-SEC-010",
        recipient_email=user.email,
        context={"recipient_first_name": user.first_name or "there"},
        event_name="identity.account_locked",
        entity_type="User",
        entity_id=user.id,
        organization_id=user.organization_id,
        db=db,
        background_tasks=background_tasks,
        # Each lockout is a distinct occurrence — dedupe per-call, not
        # per-user, so a later relock after the previous one expired isn't
        # suppressed as a duplicate of the first.
        idempotency_key=f"identity.account_locked:User:{user.id}:{utc_now_naive().isoformat()}",
    )


def _send_invite_email(db: Session, user: User, actor, link: str) -> bool:
    """Returns whether the SMTP send actually succeeded (send_approval_email's
    own bool) — callers must not report "invitation sent" without checking
    this; a failed send is logged (email_service) but never raises."""
    from app.modules.notifications.service import record_direct_send
    from app.services.email_service import send_user_invite_email

    error_class = None
    try:
        ok = bool(send_user_invite_email(
            db=db,
            email=user.email,
            first_name=user.first_name,
            invite_link=link,
            invited_by=actor.full_name,
            organization_id=user.organization_id,
        ))
    except Exception as exc:                                       # noqa: BLE001 - recorded below, then re-raised
        record_direct_send(db, template_id="ZB-ORG-002", event_name="identity.invite_sent", organization_id=user.organization_id,
                           recipient_email=user.email, ok=False, error_class=type(exc).__name__)
        raise
    record_direct_send(db, template_id="ZB-ORG-002", event_name="identity.invite_sent", organization_id=user.organization_id,
                       recipient_email=user.email, ok=ok, error_class=error_class)
    return ok


def send_invite_later(email: str, first_name: str, link: str, invited_by: str, organization_id: int) -> None:
    """The invitation email, after the response and in its own session. Zoiko sees the outcome on the Email delivery page. A held
    address (item 317) gets nothing."""
    from app.database import email_session
    from app.modules.auth.held_invites import undeliverable
    from app.modules.notifications.service import record_direct_send
    from app.services.email_service import send_user_invite_email

    if undeliverable(email):
        return
    db = email_session()
    try:
        ok, error_class = False, None
        try:
            ok = bool(send_user_invite_email(db=db, email=email, first_name=first_name, invite_link=link, invited_by=invited_by,
                                             organization_id=organization_id))
        except Exception as exc:                                   # noqa: BLE001 - recorded below
            db.rollback()
            error_class = type(exc).__name__
        record_direct_send(db, template_id="ZB-ORG-002", event_name="identity.invite_sent", organization_id=organization_id,
                           recipient_email=email, ok=ok, error_class=error_class)
    except Exception:                                              # noqa: BLE001 - after the response: nobody to tell
        db.rollback()
        logger.warning("The outcome of an invitation email could not be recorded.", exc_info=True)
    finally:
        db.close()


# ── One sign-in for every account (23 Dec 2026) ─────────────────────────────

CHOICE_TOKEN_MINUTES = 5
ACCOUNT_SLOTS = 2              # an email has at most one staff and one customer account
_DUMMY = []


def _dummy_hash() -> str:
    if not _DUMMY:
        from app.core.security import hash_password
        _DUMMY.append(hash_password("not-a-real-password"))
    return _DUMMY[0]

_INVALID = "Invalid email or password."


def _accounts_for_email(db: Session, email: str) -> list:
    """Every account for this email: the Zoiko staff one (if any) first, then the customer one (if any)."""
    out = []
    for kind in ("staff", "tenant"):
        u = _account_by_email(db, email, kind)
        if u is not None:
            out.append(u)
    return out


def _count_failure(db: Session, user, now, background_tasks) -> None:
    user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
    just_locked = False
    if user.failed_login_attempts >= max(1, settings.LOGIN_MAX_FAILED_ATTEMPTS):
        user.login_locked_until = now + timedelta(minutes=max(1, settings.LOGIN_LOCKOUT_MINUTES))
        just_locked = True
    db.commit()
    if just_locked:
        _dispatch_account_locked_email(db, user, background_tasks=background_tasks)


def login_any_account(db: Session, email: str, password: str, background_tasks: Optional["BackgroundTasks"] = None) -> dict:
    """The one sign-in form. The server works out which account the credentials open:
      - one account matches the password  -> sign in to that account;
      - the staff AND the customer account both match -> no session yet: a short-lived single-use choice token (see
        complete_login_choice);
      - nothing matches (unknown email, wrong password, locked account) -> the same "Invalid email or password.".
    A failed attempt counts against every account that exists for the email; a locked account never matches and answers exactly
    like a wrong password."""
    try:
        accounts = _accounts_for_email(db, email)
    except sa_exc.OperationalError:
        logger.error("Database connection failed during login")
        raise BadRequestException("The database is temporarily unavailable. Please try again in a moment.")

    now = utc_now_naive()
    open_accounts, matches = [], []
    # Exactly ACCOUNT_SLOTS password-hash checks whatever the email has (0, 1 or 2 accounts, locked or not): a locked account
    # and a missing slot are checked against a throwaway hash, so the response time says nothing about the email.
    for user in accounts:
        if user.login_locked_until is not None:
            if user.login_locked_until > now:
                verify_password(password, _dummy_hash())    # locked: cannot match, and the attempt is not counted again
                continue
            user.failed_login_attempts = 0
            user.login_locked_until = None
        open_accounts.append(user)
        if verify_password(password, user.hashed_password):
            matches.append(user)
    for _ in range(max(0, ACCOUNT_SLOTS - len(accounts))):
        verify_password(password, _dummy_hash())

    if not matches:
        for user in open_accounts:
            _count_failure(db, user, now, background_tasks)
        if not open_accounts:
            db.commit()
        raise UnauthorizedException(_INVALID)

    if len(matches) == 1:
        return _finish_login(db, matches[0], now)

    staff = next(u for u in matches if u.account_type == "staff")
    tenant = next(u for u in matches if u.account_type != "staff")
    for u in matches:
        u.failed_login_attempts = 0
        u.login_locked_until = None
    raw = secrets.token_urlsafe(32)
    db.add(LoginChoiceToken(
        token_hash=_token_hash(raw), staff_user_id=staff.id, tenant_user_id=tenant.id,
        expires_at=now + timedelta(minutes=CHOICE_TOKEN_MINUTES),
    ))
    db.commit()
    return {"choice_required": True, "choice_token": raw, "options": ["staff", "tenant"], "expires_in": CHOICE_TOKEN_MINUTES * 60}


def complete_login_choice(db: Session, choice_token: str, account_type: str) -> dict:
    """Finish a sign-in the person paused at the choice step. The token is consumed on the first use, right or wrong choice
    value; a second use, an expired or an unknown token all answer the same way."""
    from sqlalchemy import text

    if account_type not in ("staff", "tenant"):
        raise UnauthorizedException("This sign-in choice is no longer valid. Please sign in again.")
    now = utc_now_naive()
    row = db.execute(
        text(
            """
            UPDATE login_choice_tokens SET used_at = :now
            WHERE token_hash = :h AND used_at IS NULL AND expires_at > :now
            RETURNING staff_user_id, tenant_user_id
            """
        ),
        {"h": _token_hash(choice_token or ""), "now": now},
    ).fetchone()
    db.commit()
    if row is None:
        raise UnauthorizedException("This sign-in choice is no longer valid. Please sign in again.")
    user = db.query(User).filter(User.id == (row[0] if account_type == "staff" else row[1])).first()
    if user is None or (user.login_locked_until is not None and user.login_locked_until > now):
        raise UnauthorizedException("This sign-in choice is no longer valid. Please sign in again.")
    return _finish_login(db, user, now)
