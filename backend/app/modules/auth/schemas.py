"""
modules/auth/schemas.py
-----------------------
"""
import re
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.credential_rules import validate_new_password, validate_public_email
from app.core.organization_name import validate_organization_name
from app.core.person_name import validate_person_name
from app.core.phone_rules import validate_phone
from app.modules.auth.country_currency import is_valid_currency_code
from app.modules.auth.models import UserRole


# ── Auth ────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email_whitespace(cls, v):
        # Autofill/password managers can deliver a padded email; strip it so
        # the credential check sees the address the user meant. The password
        # is deliberately NOT normalized — its exact bytes are the credential.
        return v.strip() if isinstance(v, str) else v


class LoginChoiceRequest(BaseModel):
    choice_token: str = Field(..., min_length=1, max_length=200)
    account_type: str = Field(..., pattern="^(staff|tenant)$")


class LoginChoiceResponse(BaseModel):
    choice_required: bool = True
    choice_token: str
    options: list[str]
    expires_in: int


class RegisterRequest(BaseModel):
    organization: str = Field(..., min_length=1, max_length=200)
    legal_name: Optional[str] = Field(None, min_length=1, max_length=255)
    name: str = Field(..., min_length=1, max_length=200)
    email: EmailStr
    # Optional only when google_ticket is supplied (Google-verified signup).
    password: Optional[str] = Field(None, min_length=8, max_length=128)
    # Signed ticket from /auth/google/callback proving the email is Google-
    # verified. When present the server uses the ticket's email, not `email`.
    google_ticket: Optional[str] = Field(None, max_length=4096)
    industry: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = Field(None, max_length=100)
    state: Optional[str] = Field(None, max_length=100)
    country: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    website: Optional[str] = Field(None, max_length=500)
    timezone: Optional[str] = "UTC"
    phone: Optional[str] = None
    currency: Optional[str] = None
    tax_no: Optional[str] = Field(None, max_length=50)
    registration_number: Optional[str] = Field(None, max_length=100)
    fiscal_year_start: Optional[str] = "01-01"
    fiscal_year_end: Optional[str] = "12-31"
    # Enterprise is contract/quote-based only (§2) and must be structurally
    # unreachable through self-serve registration — excluding it from this
    # Literal makes an "enterprise" submission a 422 at the schema layer,
    # before any org/user/account row is created.
    intended_plan: Literal["essentials", "professional", "business"] = Field(
        ...,
        description="Which plan the registrant intends to use. Recorded for "
        "Sales/onboarding visibility only — it does not provision a "
        "CommercialSubscription (see CommercialSubscriptionService."
        "provision_default_subscription).",
    )

    # How the registrant wants to start. "trial" (default) = the standard 14-day
    # Essentials trial, no payment up front (intended_plan is ignored and
    # Essentials is provisioned). "paid" = skip the trial: provision
    # intended_plan as PENDING and return a pay link; the plan activates when
    # the first payment clears.
    start_mode: Literal["trial", "paid"] = "trial"

    @field_validator("organization", "legal_name")
    @classmethod
    def _check_names(cls, v: Optional[str], info) -> Optional[str]:
        return validate_organization_name(v, "Legal name" if info.field_name == "legal_name" else "Organization name")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)

    @model_validator(mode="after")
    def _password_or_google_ticket(self):
        if not self.password and not self.google_ticket:
            raise ValueError("password is required")
        return self

    @model_validator(mode="after")
    def _check_email_domain(self):
        # With a Google ticket the verified Google address is used instead.
        if not self.google_ticket:
            validate_public_email(self.email)
        return self

    @model_validator(mode="after")
    def _check_numbers(self):
        """Item 381: checked before anything is sent, so the answer never depends on the email. A sign-up is a real organization."""
        from app.core import company_numbers

        country = company_numbers.country_code(self.country)
        if self.tax_no:
            self.tax_no, problem = company_numbers.tax_number(self.tax_no, country, state=self.state)
            if problem:
                raise ValueError(problem)
        if self.registration_number:
            self.registration_number, problem = company_numbers.company_number(self.registration_number, country)
            if problem:
                raise ValueError(problem)
        return self

    @field_validator("password")
    @classmethod
    def _check_password(cls, v):
        return validate_new_password(v)

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = v.strip().upper()
            if not re.match(r"^[A-Z]{3}$", v):
                raise ValueError("currency must be a 3-letter ISO-4217 code")
            if not is_valid_currency_code(v):
                raise ValueError("currency must be a supported ISO-4217 currency code")
        return v

    @field_validator("fiscal_year_start", "fiscal_year_end")
    @classmethod
    def _validate_fiscal_year(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = v.strip()
            if not re.match(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$", v):
                raise ValueError("fiscal year must be in MM-DD format")
        return v


class RefreshRequest(BaseModel):
    refresh_token: str


# ── Registration country → currency intelligence ────────────────────────────

class CountryCurrencyDefault(BaseModel):
    name: str
    code: str
    currency: str
    timezone: str
    fiscal_year_start: str
    fiscal_year_end: str
    date_format: str


class CountryDefaultsResponse(BaseModel):
    # No fallback_currency: the platform has NO silent USD fallback
    # (ZB-SA-CMD-003 v3.0). Countries absent from this map require an
    # explicit supported currency at registration or creation time.
    countries: list[CountryCurrencyDefault]


class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def _check_email_domain(cls, v):
        return validate_public_email(v)


class TokenPasswordRequest(BaseModel):
    token: str
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def _check_password(cls, v):
        return validate_new_password(v)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _check_password(cls, v):
        return validate_new_password(v)


# ── Responses ───────────────────────────────────────────────────────────────

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    role: UserRole
    organization_id: Optional[int] = None
    organization_code: Optional[str] = None
    first_name: str
    last_name: str
    phone: Optional[str] = None
    is_active: bool
    is_verified: bool = False
    mfa_enrolment_required: bool = False   # invited Zoiko staff only: must enrol MFA before any page works
    last_login_at: Optional[datetime] = None
    invite_sent_at: Optional[datetime] = None  # the users list only: when the newest invitation link was made (item 337)
    created_at: datetime
    platform_role: Optional[str] = None  # only meaningful for role == super_admin; None means no platform role assigned (grants no capabilities)
    # Every platform role the user holds (a user may hold several; platform_role above is the primary one).
    platform_roles: list[str] = []

    @field_validator("email", mode="before")
    @classmethod
    def _the_email_that_was_typed(cls, v):
        from app.modules.auth.held_invites import shown_email       # item 317
        return shown_email(v)

    @field_validator("platform_roles", mode="before")
    @classmethod
    def _roles_as_sorted_values(cls, v):
        if v is None:
            return []
        return sorted(getattr(r, "value", r) for r in v)
    # P14: truthful invite-email outcome — None = no email was attempted
    # (send_invite=False on creation), True/False = the actual SMTP result.
    # Callers must not infer "invitation sent" from a 2xx response alone.
    invite_email_sent: Optional[bool] = None


class SignupConfirmRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=8000)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse
    # Registration only: set for start_mode="paid" so the client can send the
    # new org straight to checkout (/platform-invoice/<token>/checkout).
    payment_token: Optional[str] = None
    start_mode: Optional[str] = None
    # Registration only (item 279): the trial that was really attached; None when none was.
    trial_ends_at: Optional[datetime] = None
    organization_name: Optional[str] = None


class SuccessResponse(BaseModel):
    message: str


# ── Super Admin MFA ─────────────────────────────────────────────────────────
# ZB-SA-CMD-003 v3.0 master directive: normal login NEVER requires MFA (no
# mfa_status/mfa_token in the login response — /auth/login returns
# TokenResponse for every role). MFA exists purely as a server-enforced
# STEP-UP factor for privileged operations, managed from an authenticated
# session via the endpoints below. There is no fallback that bypasses it.

class MFASetupStartResponse(BaseModel):
    secret: str
    otpauth_url: str
    issuer: str
    # True when an unconfirmed enrollment was replayed rather than replaced, so
    # the client can tell the operator their existing key is still good.
    reused_pending: bool = False


class MFASetupVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class MFASetupVerifyResponse(BaseModel):
    """Confirmed enrollment: MFA is now enabled for step-up verification.
    Recovery codes are returned exactly once — only their SHA-256 hashes are
    stored server-side."""
    recovery_codes: list[str]


class MFAStatusResponse(BaseModel):
    # Real enrolment (Phase 1 finding 8, fixed in Phase 5d): no longer forced
    # true while step-up is retired. `enrolled` is the explicit name.
    enabled: bool
    enrolled: bool = False
    # True only under the dev-only MFA_STEP_UP_BYPASS flag, so the UI can stop
    # demanding a code the server is not going to check.
    bypassed: bool = False
    step_up_required: bool = False            # platform privileged actions (MFA_STEP_UP_ENABLED)
    tenant_mfa_enabled: bool = True           # server switch TENANT_MFA_ENABLED
    staff_mfa_required: bool = True           # server switch SUPER_ADMIN_MFA_REQUIRED
    tax_registry_step_up_required: bool = True
    tax_tenant_step_up_required: bool = True
    tax_step_up_usable_at: Optional[str] = None
    tax_step_up_new_factor_delay_hours: int = 24


class MFADisableRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    # Phase 5d-F: a current factor as well as the password.
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


# ── Org Admin manages users ────────────────────────────────────────────────

class UserCreateRequest(BaseModel):
    email: EmailStr
    first_name: str = Field(..., min_length=1, max_length=120)
    last_name: str = Field(..., min_length=1, max_length=120)
    role: UserRole
    phone: Optional[str] = None
    send_invite: bool = True

    @field_validator("first_name", "last_name")
    @classmethod
    def _check_name(cls, v: Optional[str], info) -> Optional[str]:
        return validate_person_name(v, "First name" if info.field_name == "first_name" else "Last name")

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return validate_public_email(v)

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)


class UserUpdateRequest(BaseModel):
    first_name: Optional[str] = Field(None, min_length=1, max_length=120)
    last_name: Optional[str] = Field(None, min_length=1, max_length=120)
    role: Optional[UserRole] = None
    phone: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("first_name", "last_name")
    @classmethod
    def _check_name(cls, v: Optional[str], info) -> Optional[str]:
        return validate_person_name(v, "First name" if info.field_name == "first_name" else "Last name")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)


class MyProfileRequest(BaseModel):
    """What a person may change about themselves. `forbid`: a role or email sent along is refused, never silently dropped."""
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(None, min_length=1, max_length=120)
    last_name: str = Field(None, min_length=1, max_length=120)
    phone: Optional[str] = None

    @field_validator("first_name", "last_name")
    @classmethod
    def _check_name(cls, v: str, info) -> str:
        return validate_person_name(v, "First name" if info.field_name == "first_name" else "Last name")

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)


class UserListResponse(BaseModel):
    users: list[UserResponse]
    total: int


class ResendInviteResponse(BaseModel):
    message: str
    # Item 317: None on the page, where the email goes out after the reply (an outcome would tell which invitations are held).
    email_sent: Optional[bool] = None


class UserSummaryResponse(BaseModel):
    total: int = 0
    active: int = 0
    pending: int = 0
    suspended: int = 0
    invited: int = 0
