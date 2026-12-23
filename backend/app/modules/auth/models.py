"""
modules/auth/models.py
----------------------
User + single-use security action tokens.

User is the login-user record for the whole platform. It replaces the old
platform's `employees` table as the target of every created_by/approved_by
style FK in the Billing module (those FK strings are remapped from
"employees.id" to "users.id").

Roles:
    super_admin    → platform-level, organization_id is NULL
    org_admin      → owns an organization
    billing_admin  → runs billing day-to-day inside an org
"""

from app.core.time_utils import utc_now_naive
import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import func, text
from sqlalchemy.orm import relationship, validates

from app.core.db_types import CaseInsensitiveEnum

from app.database import Base


class UserRole(str, enum.Enum):
    SUPER_ADMIN = "super_admin"
    ORG_ADMIN = "org_admin"
    BILLING_ADMIN = "billing_admin"
    # §25 Segregation-of-Duties Doctrine: distinct approver/read-only roles so
    # maker-checker gates (refunds/write-offs/credit-notes/discounts) have a
    # role to require that isn't the same one that can create the request.
    FINANCE_APPROVER = "finance_approver"
    AUDITOR = "auditor"


class PlatformRole(str, enum.Enum):
    """ZB-SA-CMD-003 §26 — a second, ORTHOGONAL dimension applying only to
    users with UserRole.SUPER_ADMIN. `role=super_admin` remains the floor
    every Command Center endpoint checks first (unchanged); `platform_role`
    narrows WHICH capabilities that specific super_admin account holds
    within the Command Center surface — see app/core/capabilities.py.

    NULL (unset) is treated as PLATFORM_ADMINISTRATOR (full access) for
    backward compatibility — every super_admin account that existed before
    this column was added keeps exactly the access it had before, with no
    data migration required.
    """
    PLATFORM_ADMINISTRATOR = "platform_administrator"
    SUPPORT_OPERATOR = "support_operator"
    SECURITY_OPERATOR = "security_operator"
    RELIABILITY_OPERATOR = "reliability_operator"
    AUDITOR = "auditor"
    FINANCE_READONLY = "finance_readonly"
    # ZB-TAX-ARCH-001 Phase 1 — Global Tax Reference Registry maker / checker.
    # Deliberately separate roles so one account cannot both propose and
    # approve a published rate; neither is implied by PLATFORM_ADMINISTRATOR
    # (see EXPLICIT_ONLY_CAPABILITIES).
    TAX_REVIEWER = "tax_reviewer"
    TAX_PUBLISHER = "tax_publisher"
    # P0-9: Zoiko-side approver of tenant tax activations and regime changes
    # (replaces the tenant Finance Approver for those two actions). Explicit-only.
    TENANT_TAX_APPROVER = "tenant_tax_approver"
    # P0-10: signs the certification gates (G1-G8) assigned to that user only.
    # Explicit-only; the per-user gate list lives in tax_release_signatory_gates.
    RELEASE_SIGNATORY = "release_signatory"


class User(Base):
    __tablename__ = "users"

    # Two accounts may share one email: ONE Zoiko staff account (role super_admin) and ONE tenant account (any other role).
    # Uniqueness is case-insensitive inside each group (22 Dec 2026, migration e7b3d9f1a4c8). Emails are stored lower-case.
    __table_args__ = (
        Index("uq_users_staff_email_lower", func.lower(text("email")), unique=True,
              postgresql_where=text("role = 'SUPER_ADMIN'"), sqlite_where=text("role = 'SUPER_ADMIN'")),
        Index("uq_users_tenant_email_lower", func.lower(text("email")), unique=True,
              postgresql_where=text("role <> 'SUPER_ADMIN'"), sqlite_where=text("role <> 'SUPER_ADMIN'")),
    )

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(200), index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)

    role = Column(Enum(UserRole), nullable=False, default=UserRole.BILLING_ADMIN)
    # Only meaningful when role=SUPER_ADMIN (ZB-SA-CMD-003 §26 capability
    # scaffolding — see PlatformRole docstring). CaseInsensitiveEnum
    # (VARCHAR-backed), matching every other enum column added to this
    # schema after initial table creation, so no native Postgres ENUM TYPE
    # DDL is needed from the self-healing _add_missing_columns() path.
    platform_role = Column(CaseInsensitiveEnum(PlatformRole), nullable=True)
    # NULL for super_admin; required for every org-scoped role.
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )

    first_name = Column(String(120), nullable=False)
    last_name = Column(String(120), nullable=False)
    phone = Column(String(40), nullable=True)

    is_active = Column(Boolean, default=True, nullable=False)
    is_verified = Column(Boolean, default=False, nullable=False)

    @validates("email")
    def _normalise_email(self, _key, value):
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def account_type(self) -> str:
        """"staff" for a Zoiko staff account (role super_admin), otherwise "tenant"."""
        return "staff" if getattr(self.role, "value", self.role) == "super_admin" else "tenant"

    @property
    def mfa_enrolment_required(self) -> bool:
        """Invited Zoiko staff who have not enrolled in MFA yet (see core.dependencies.get_current_user). Never true for
        super admins that existed before the staff-invite feature."""
        if self.is_verified or getattr(self.role, "value", self.role) != "super_admin":
            return False
        from app.config import settings
        if not settings.SUPER_ADMIN_MFA_REQUIRED:           # staff MFA switched off by the server: no first-login hold
            return False
        from sqlalchemy.orm import object_session
        db = object_session(self)
        if db is None:
            return False
        from app.modules.super_admin.staff_invite_models import is_invited_staff
        return is_invited_staff(db, self.id)

    # ZB-SA-P3 (Phase 3B): real evidence of the last successful login,
    # stamped by auth/service.login(). NULL means "never logged in" and is
    # reported honestly as UNKNOWN — never inferred or fabricated.
    last_login_at = Column(DateTime, nullable=True)

    # Account-level brute-force protection complements the IP-based SlowAPI
    # limit. The counter is persisted so rotating source IPs cannot bypass a
    # lockout for one account.
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    login_locked_until = Column(DateTime, nullable=True)

    # Temporary support-access accounts only: the moment the account stops
    # working. Login, refresh and every authenticated request enforce it.
    access_expires_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=utc_now_naive, nullable=False)
    updated_at = Column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    organization = relationship(
        "Organization",
        back_populates="users",
        foreign_keys=[organization_id],
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    # A Zoiko user may hold several platform roles (21 Dec 2026). The rows live in user_platform_roles; the single
    # `platform_role` column stays as the primary role and as the fallback for a user who has no rows (every user that
    # existed before the table). What the user holds is the UNION of both.
    platform_role_links = relationship("UserPlatformRole", foreign_keys="UserPlatformRole.user_id",
                                       cascade="all, delete-orphan", lazy="select")

    @property
    def platform_roles(self) -> frozenset:
        held = {link.platform_role for link in (self.platform_role_links or [])}
        if self.platform_role is not None:
            held.add(self.platform_role)
        return frozenset(held)

    def has_platform_role(self, role: "PlatformRole") -> bool:
        return role in self.platform_roles

    @classmethod
    def holds_platform_role(cls, role: "PlatformRole"):
        """SQL condition: the user holds `role` (column or link row). Use in queries instead of `platform_role == role`."""
        from sqlalchemy import exists, or_

        return or_(cls.platform_role == role,
                   exists().where(UserPlatformRole.user_id == cls.id).where(UserPlatformRole.platform_role == role))

    def __repr__(self):
        return f"<User id={self.id} email={self.email!r} role={self.role}>"


class UserPlatformRole(Base):
    """One platform role held by one Zoiko user (several per user are allowed; the server's conflict matrix in
    platform_role_service decides which combinations are refused)."""

    __tablename__ = "user_platform_roles"
    __table_args__ = (UniqueConstraint("user_id", "platform_role", name="uq_user_platform_role"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    platform_role = Column(CaseInsensitiveEnum(PlatformRole), nullable=False)
    assigned_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)


class SecurityActionPurpose(str, enum.Enum):
    INVITE = "invite"
    RESET = "reset"


class SecurityActionToken(Base):
    """Single-use action token (invite / password reset). Only the SHA-256
    hash is stored; the raw token goes in the emailed link."""

    __tablename__ = "security_action_tokens"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(200), index=True, nullable=False)
    # The one account (id) this link belongs to. A link for the tenant account never opens the staff account that shares its
    # email, and vice versa. NULL only on links issued before 22 Dec 2026.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
    )
    purpose = Column(Enum(SecurityActionPurpose), nullable=False)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)


# ── Super Admin MFA (TOTP) — Release-Blocker Pass, Blocker 4 ────────────────
# Backend-enforced: the full-privilege access/refresh token pair is only
# minted after a real TOTP (or recovery-code) verification server-side (see
# auth/service.py's login/mfa_* functions). A frontend flag can never
# substitute for this — there is no code path that hands out a real access
# token for a super_admin without going through here first.
#
# Scoped to role=SUPER_ADMIN only, matching this entire engagement's
# boundary (org_admin/billing_admin authentication is explicitly untouched).

class SuperAdminMFA(Base):
    """One row per Super Admin user. `secret_encrypted` is a Fernet-encrypted
    TOTP secret (core/mfa_crypto.py) — the raw secret is never persisted and
    is only ever shown to the user once, at enrollment time."""

    __tablename__ = "super_admin_mfa"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    secret_encrypted = Column(Text, nullable=False)
    is_enabled = Column(Boolean, default=False, nullable=False)

    # Brute-force protection independent of the IP-based slowapi rate limit
    # on the endpoint — this blocks a distributed attempt against one
    # account regardless of source IP.
    failed_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)

    # TOTP replay protection (session 5 security hardening): a bare
    # window-based `pyotp.verify()` accepts the SAME code again for its
    # whole validity window (~90s with valid_window=1) — a code observed
    # once (shoulder-surfed, logged, intercepted) could otherwise be
    # replayed to complete a second login or step-up within that window.
    # Only the SHA-256 hash is stored, matching the recovery-code pattern.
    last_used_code_hash = Column(String(64), nullable=True)
    last_used_code_at = Column(DateTime, nullable=True)

    enrolled_at = Column(DateTime, default=utc_now_naive, nullable=False)
    enabled_at = Column(DateTime, nullable=True)
    disabled_at = Column(DateTime, nullable=True)

    # ZB-TAX-ARCH-001 Phase 5d: a tenant user's MFA is reset by two org
    # admins of the same organization (never the target). The first one's
    # request waits here for a different admin's approval.
    reset_requested_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reset_requested_at = Column(DateTime, nullable=True)
    reset_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)
    updated_at = Column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    user = relationship("User", foreign_keys=[user_id])


class SuperAdminMFARecoveryCode(Base):
    """Single-use recovery codes, stored only as a SHA-256 hash (same
    never-store-the-raw-value pattern as SecurityActionToken above). The raw
    code is shown to the user exactly once, at generation time."""

    __tablename__ = "super_admin_mfa_recovery_codes"

    id = Column(Integer, primary_key=True, index=True)
    mfa_id = Column(Integer, ForeignKey("super_admin_mfa.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = Column(String(64), unique=True, index=True, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)

    mfa = relationship("SuperAdminMFA", foreign_keys=[mfa_id])


class LoginChoiceToken(Base):
    """Short-lived, single-use token issued when ONE email has both a Zoiko staff account and a customer account and the password
    matched BOTH. It holds no session; it only lets the person say which account to continue as. Only the SHA-256 hash is stored."""

    __tablename__ = "login_choice_tokens"

    id = Column(Integer, primary_key=True, index=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    staff_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tenant_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)
