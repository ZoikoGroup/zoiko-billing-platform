"""
modules/super_admin/user_admin_service.py
-----------------------------------------
ZB-SA-P3 (Phase 3B) — Administrators & Users: Super-Admin-scoped mutations.

All mutations performed here:
  - are authorized upstream by get_current_super_admin (router dependency);
  - require a documented human reason (role changes, membership moves,
    status flips) that is stored verbatim in the platform audit trail;
  - write an append-only PlatformAuditLog event transactionally with the
    change (log_no_commit → caller commits; rollback discards both);
  - never allow a Super Admin to mutate their own role or deactivate
    their own account;
  - keep platform accounts (role=SUPER_ADMIN) out of tenant-scoped
    operations: tenant roles are managed here, super-admin PlatformRole
    assignments stay with the existing /users/{id}/platform-role endpoint.

Derived status is evidence-based ONLY:
  active     — is_active and verified
  suspended  — is_active False (Super Admin action)
  invited    — active but not yet verified (invite outstanding)
  locked     — SuperAdminMFA.locked_until in the future
Users who never logged in simply carry last_login_at=None and are shown as
"never logged in" — never a fabricated recency.
"""

from app.core.time_utils import utc_now_naive
import secrets
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.modules.auth.models import SecurityActionPurpose, SuperAdminMFA, User, UserRole
from app.modules.organizations.models import Organization
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction

# Roles that belong to a TENANT. Super admins are platform staff — their
# role/membership is never managed through this service.
_TENANT_ROLES = {
    UserRole.ORG_ADMIN,
    UserRole.BILLING_ADMIN,
    UserRole.FINANCE_APPROVER,
    UserRole.AUDITOR,
}

STATUS_ACTIVE = "active"
STATUS_SUSPENDED = "suspended"
STATUS_INVITED = "invited"
STATUS_LOCKED = "locked"


RELEASED_ACCOUNT = "This account's email was released, so the account stays closed. Invite the person again instead."


def released_email(user_id: int) -> str:
    """Where a released account's own email goes (item 293). `.invalid` is reserved (RFC 2606): mail to it can never be delivered."""
    return f"released+{user_id}@zoikobilling.invalid"


def is_released(user: User) -> bool:
    return user.email == released_email(user.id)


class UserAdminService:
    def __init__(self, db: Session):
        self.db = db
        self._audit = PlatformAuditService(db)

    # ── Derived status (honest, evidence-based) ──────────────────────────────

    def derived_status(self, user: User) -> str:
        if user.is_active is False:
            return STATUS_SUSPENDED
        if user.role == UserRole.SUPER_ADMIN:
            locked_until = (
                self.db.query(SuperAdminMFA.locked_until)
                .filter(SuperAdminMFA.user_id == user.id)
                .scalar()
            )
            if locked_until is not None and locked_until > utc_now_naive():
                return STATUS_LOCKED
        if not user.is_verified:
            return STATUS_INVITED
        return STATUS_ACTIVE

    def password_states(self, users: list) -> dict:
        """{user id: "never_set" | "reset_pending" | "set"} (28 Dec 2026, item 54). Facts only: an account that was never
        verified and never signed in has not chosen a password; an unused, unexpired reset link means one is pending."""
        from app.modules.auth.models import SecurityActionPurpose, SecurityActionToken

        ids = [u.id for u in users]
        if not ids:
            return {}
        pending = {uid for (uid,) in self.db.query(SecurityActionToken.user_id).filter(
            SecurityActionToken.user_id.in_(ids), SecurityActionToken.purpose == SecurityActionPurpose.RESET,
            SecurityActionToken.used_at.is_(None), SecurityActionToken.expires_at > utc_now_naive())}
        return {u.id: "never_set" if not u.is_verified and u.last_login_at is None
                else "reset_pending" if u.id in pending else "set" for u in users}

    def get_user(self, user_id: int) -> User:
        user = self.db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise NotFoundException("User", "id")
        return user

    def get_organization(self, organization_id: int) -> Organization:
        org = self.db.query(Organization).filter(Organization.id == organization_id).first()
        if org is None:
            raise NotFoundException("Organization", "id")
        return org

    # ── Invite (create tenant user) ──────────────────────────────────────────

    def invite_user(
        self,
        *,
        actor: User,
        organization_id: int,
        email: str,
        role: UserRole,
        first_name: str = "",
        last_name: str = "",
        phone: str = "",
        send_invite: bool = True,
        handover_from: list[int] | None = None,
    ) -> User:
        if role not in _TENANT_ROLES:
            raise BadRequestException(
                f"Role '{getattr(role, 'value', role)}' cannot be invited through tenant administration "
                f"(allowed: {[r.value for r in _TENANT_ROLES]})."
            )
        org = self.get_organization(organization_id)

        from app.core.dependencies import can_create_role
        from app.core.security import hash_password

        if not can_create_role("super_admin", role.value):
            raise ForbiddenException(f"Role 'super_admin' cannot create users with role '{role.value}'.")

        email = (email or "").strip().lower()
        existing = self.db.query(User).filter(func.lower(User.email) == email, User.role != UserRole.SUPER_ADMIN).first()
        if existing:
            from app.modules.super_admin.org_admins import email_use

            raise ConflictException(email_use(self.db, email, org.id)["message"], error_code="ALREADY_EXISTS")
        from app.modules.super_admin.org_admins import HANDOVER, handover_ids

        takes_over = handover_ids(self.db, org.id, handover_from) if role == UserRole.ORG_ADMIN else []

        user = User(
            email=email,
            hashed_password=hash_password(secrets.token_urlsafe(24)),
            role=role,
            organization_id=org.id,
            first_name=first_name or "",
            last_name=last_name or "",
            phone=phone or "",
            is_active=True,
            is_verified=False,
        )
        self.db.add(user)
        self.db.flush()

        invite_link = None
        invite_email_sent = None
        if send_invite:
            from app.modules.auth import service as auth_service

            raw_token, _ = auth_service._issue_action_token(
                self.db, user.email, org.id, SecurityActionPurpose.INVITE, user_id=user.id
            )
            invite_link = auth_service._action_link(SecurityActionPurpose.INVITE, raw_token)
            invite_email_sent = auth_service._send_invite_email(self.db, user, actor, invite_link)

        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.CREATE,
            entity_type="User",
            entity_id=user.id,
            organization_id=org.id,
            new_values={
                "email": user.email,
                "role": role.value,
                "organization_id": org.id,
                "send_invite": bool(send_invite),
            },
            metadata={"field": "user_created", "plane": "TENANT", **({HANDOVER: takes_over} if takes_over else {})},
        )
        # P14: plain (non-mapped) attribute — survives the router's later
        # db.commit()/db.refresh() since refresh only reloads mapped columns.
        # None = no email attempted (send_invite=False); True/False = the
        # actual SMTP outcome. The router must report this, not assume success.
        user.invite_email_sent = invite_email_sent
        return user

    # ── Resend (Organization Admin invitations only) ─────────────────────────

    def resend_invite(self, *, actor: User, user_id: int) -> tuple[User, bool]:
        """P15: closes the Phase 14 gap where a Super-Admin-created
        Organization Admin whose invite email failed had no way to retry.

        Deliberately narrower than the Organization Admin's own
        resend-invite endpoint: this service only ever CREATES org_admin
        accounts (invite_user above is already gated to
        can_create_role('super_admin', ...) == {org_admin}), so this must
        only ever resend for a role == ORG_ADMIN target — resending for a
        billing_admin/finance_approver/auditor row (created by that org's
        own Organization Admin, not by Super Admin) would let a platform
        account reach into tenant-role invitation management, which is
        exactly the authority boundary this system is built to keep.
        Operates on the existing user row — never creates a second account.
        """
        user = self.get_user(user_id)
        if user.role != UserRole.ORG_ADMIN:
            raise ForbiddenException(
                "Super Admin may only resend invitations for Organization Admin accounts "
                "— tenant-role invitations (billing_admin/finance_approver/auditor) are "
                "resent by that organization's own Organization Admin."
            )
        if user.is_verified:
            raise BadRequestException("This user has already set up their account.")

        from app.modules.auth import service as auth_service

        invalidated = auth_service._invalidate_pending_action_tokens(
            self.db, user.email, SecurityActionPurpose.INVITE, user_id=user.id
        )
        raw_token, _ = auth_service._issue_action_token(
            self.db, user.email, user.organization_id, SecurityActionPurpose.INVITE, user_id=user.id
        )
        invite_link = auth_service._action_link(SecurityActionPurpose.INVITE, raw_token)
        email_sent = auth_service._send_invite_email(self.db, user, actor, invite_link)

        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.UPDATE,
            entity_type="User",
            entity_id=user.id,
            organization_id=user.organization_id,
            new_values={"invite_email_sent": email_sent, "prior_tokens_invalidated": invalidated},
            metadata={"field": "invitation_resent", "plane": "TENANT", "source": "super_admin"},
        )
        return user, email_sent

    # ── Role change ──────────────────────────────────────────────────────────

    def set_role(self, *, actor: User, user_id: int, new_role: UserRole, reason: str) -> User:
        self._require_reason(reason)
        target = self.get_user(user_id)

        if target.role == UserRole.SUPER_ADMIN:
            raise BadRequestException(
                "Tenant role management does not apply to super admin accounts "
                "(use the platform-role endpoint for those)."
            )
        if target.id == actor.id:
            raise ForbiddenException("You cannot change your own role.")
        if new_role not in _TENANT_ROLES:
            raise BadRequestException(
                f"Target role must be a tenant role (allowed: {[r.value for r in _TENANT_ROLES]})."
            )

        from app.core.dependencies import can_create_role

        if not can_create_role("super_admin", new_role.value):
            raise ForbiddenException(
                f"Role 'super_admin' cannot assign the tenant role '{new_role.value}'."
            )

        old_role = target.role
        was_fa = old_role == UserRole.FINANCE_APPROVER and target.is_active
        target.role = new_role
        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.UPDATE,
            entity_type="User",
            entity_id=target.id,
            organization_id=target.organization_id,
            old_values={"role": old_role.value},
            new_values={"role": new_role.value},
            metadata={"field": "role", "plane": "TENANT"},
            reason=self._clean(reason),
        )

        from app.modules.tax.approval_fallback import after_user_change

        after_user_change(self.db, target.organization_id, getattr(actor, "id", None), was_fa)

        # ZB-GAP-007: Notify the affected user of their new role
        try:
            from app.services.email_service import send_user_role_changed_email
            if target.email:
                send_user_role_changed_email(
                    email=target.email,
                    recipient_first_name=getattr(target, "first_name", None) or "there",
                    user_email=target.email,
                    new_role=new_role.value,
                    organization_id=target.organization_id,
                    db=self.db,
                )
        except Exception as mail_exc:
            import logging as _logging
            _logging.getLogger("zoiko_billing").warning("Failed to send role changed email: %s", mail_exc)

        return target

    # ── Membership move ──────────────────────────────────────────────────────

    def set_membership(
        self, *, actor: User, user_id: int, organization_id: int | None, reason: str
    ) -> User:
        self._require_reason(reason)
        target = self.get_user(user_id)

        if target.role == UserRole.SUPER_ADMIN:
            raise ForbiddenException(
                "Platform accounts (super admins) can never be moved into, or stripped of, "
                "a tenant membership."
            )
        if target.organization_id == organization_id:
            raise BadRequestException("User already belongs to this organization scope.")

        if organization_id is not None:
            self.get_organization(organization_id)

        old_org = target.organization_id
        target.organization_id = organization_id
        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.UPDATE,
            entity_type="User",
            entity_id=target.id,
            organization_id=organization_id,
            old_values={"organization_id": old_org},
            new_values={"organization_id": organization_id},
            metadata={"field": "membership", "plane": "TENANT"},
            reason=self._clean(reason),
        )
        return target

    # ── Status flip ──────────────────────────────────────────────────────────

    def set_status(self, *, actor: User, user_id: int, is_active: bool, reason: str) -> User:
        self._require_reason(reason)
        target = self.get_user(user_id)

        if target.id == actor.id and not is_active:
            raise BadRequestException("You cannot deactivate your own account.")
        if target.is_active == is_active:
            raise BadRequestException(
                f"User is already {'active' if is_active else 'inactive'}."
            )

        if is_active and is_released(target):
            raise BadRequestException(RELEASED_ACCOUNT)
        if not is_active:
            from app.modules.super_admin.platform_role_service import guard_last_holder

            guard_last_holder(self.db, target)          # R2-8: never strand a pending proposal or sign-off
            from app.modules.super_admin.org_admins import refuse_last_org_admin

            refuse_last_org_admin(self.db, target)
        was_fa = target.role == UserRole.FINANCE_APPROVER and target.is_active and not is_active
        target.is_active = is_active
        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.ACTIVATE if is_active else PlatformAuditAction.DEACTIVATE,
            entity_type="User",
            entity_id=target.id,
            organization_id=target.organization_id,
            old_values={"is_active": not is_active},
            new_values={"is_active": is_active},
            metadata={"field": "status", "plane": "TENANT"},
            reason=self._clean(reason),
        )

        from app.modules.tax.approval_fallback import after_user_change

        after_user_change(self.db, target.organization_id, getattr(actor, "id", None), was_fa)

        # ZB-GAP-008: Security notice — notify the affected user of their account status change
        try:
            from app.services.email_service import send_user_status_changed_email
            if target.email:
                send_user_status_changed_email(
                    email=target.email,
                    recipient_first_name=getattr(target, "first_name", None) or "there",
                    user_email=target.email,
                    status="active" if is_active else "deactivated",
                    reason=self._clean(reason),
                    organization_id=target.organization_id,
                    db=self.db,
                )
        except Exception as mail_exc:
            import logging as _logging
            _logging.getLogger("zoiko_billing").warning("Failed to send user status changed email: %s", mail_exc)

        return target

    # ── Release the email of a closed account (item 293) ─────────────────────

    def release_email(self, *, actor: User, user_id: int, reason: str) -> tuple[User, str]:
        """Free the email a deactivated tenant account still holds, so the person can be invited anywhere. The account stays as
        history under a placeholder address and can't be opened again. Returns (account, the email that is now free)."""
        self._require_reason(reason)
        target = self.db.query(User).filter(User.id == user_id).with_for_update().first()
        if target is None:
            raise NotFoundException("User", "id")
        if target.role == UserRole.SUPER_ADMIN:
            raise ForbiddenException("The email of a Zoiko staff account can't be released.")
        if target.is_active:
            raise BadRequestException("This account is still active. Deactivate it before you release its email.")
        if is_released(target):
            raise BadRequestException("This account's email was already released.")
        from app.modules.auth.held_invites import is_held

        if is_held(target.email):
            raise BadRequestException("This invitation doesn't hold the email. Release it on the person's other account.")
        if target.role == UserRole.ORG_ADMIN and target.organization_id is not None and not self.db.query(User.id).filter(
                User.organization_id == target.organization_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True),
                User.id != target.id).first():
            raise BadRequestException("This is the organization's only Org Admin. Add another Org Admin before you release this email.")

        from app.core.security import hash_password
        from app.modules.auth import service as auth_service

        old = target.email
        # The links go first, while the email still names this account: that also ends links from before links carried an account id.
        ended = sum(auth_service._invalidate_pending_action_tokens(self.db, old, purpose, user_id=target.id)
                    for purpose in (SecurityActionPurpose.INVITE, SecurityActionPurpose.RESET))
        # Sessions: every request and every refresh already refuses an inactive account, and a released one can't be reactivated.
        target.email = released_email(target.id)
        target.hashed_password = hash_password(secrets.token_urlsafe(24))
        self._audit.log_no_commit(
            actor_id=getattr(actor, "id", None), actor_role="super_admin", action=PlatformAuditAction.UPDATE, entity_type="User",
            entity_id=target.id, organization_id=target.organization_id, old_values={"email": old},
            new_values={"email": target.email, "links_ended": ended}, metadata={"field": "email_released", "plane": "TENANT"},
            reason=self._clean(reason),
        )
        return target, old

    # ── helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _require_reason(reason: str) -> None:
        if not reason or not reason.strip():
            raise BadRequestException("A documented reason is required for every administrator/user mutation.")

    @staticmethod
    def _clean(reason: str) -> str:
        return reason.strip()
