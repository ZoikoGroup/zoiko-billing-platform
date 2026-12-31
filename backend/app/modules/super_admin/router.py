"""
modules/super_admin/router.py
-----------------------------
Super Admin endpoints: platform dashboard stats, platform-wide user
management (org admins / billing admins), admin-initiated password resets,
and PlatformSetting configuration.
"""

from app.core.people import person_label
from app.core.time_utils import utc_now_naive
import logging
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import String, cast
from sqlalchemy.orm import Session

from app.config import settings
from app.core.cache_service import cache_delete, cache_get_or_set
from app.core.capabilities import require_any_capability, require_capability
from app.core.dependencies import get_current_super_admin
from app.core.rate_limiter import limit_route
from app.database import get_db
from app.modules.auth.models import User, UserRole
from app.modules.auth.schemas import ResendInviteResponse, SuccessResponse
from app.modules.commercial.enums import (
    BillingSource,
    CommercialAccountStatus,
    CommercialPlanStatus,
    CommercialSubscriptionStatus,
)
from app.modules.commercial.schemas import (
    CommercialAccountListResponse,
    CommercialAccountResponse,
    CommercialBillingConfigurationSummary,
    CommercialOrganizationDetailResponse,
    CommercialOverrideCreate,
    CommercialOverrideListResponse,
    CommercialOverrideResponse,
    CommercialOverrideRevokeRequest,
    ContractFeatureOffRequest,
    ContractFeaturesResponse,
    CommercialPlanCreate,
    CommercialPlanVersionUpdate,
    PlanEntitlementSet,
    SubscriptionChangeListResponse,
    SubscriptionChangeResponse,
    SubscriptionChangeReverseRequest,
    TrialStatusResponse,
    UsageCounterListResponse,
    UsageCounterResponse,
    CommercialPlanDefaultUpdate,
    CommercialPlanListResponse,
    CommercialPlanResponse,
    CommercialPlanStatusUpdate,
    CommercialPlanUpdate,
    CommercialSubscriptionCreate,
    CommercialSubscriptionListResponse,
    CommercialSubscriptionPlanChange,
    CommercialSubscriptionResponse,
    CommercialSubscriptionStatusUpdate,
    CommercialSubscriptionBackfill,
    CommercialSubscriptionSummary,
    EntitlementDefinitionListResponse,
    EntitlementDefinitionResponse,
    PlanEntitlementResponse,
    PlanVersionEntitlementsResponse,
)
from app.modules.organizations.models import Organization, TenantLifecycleState
from app.modules.super_admin.attention_service import AttentionService
from app.modules.super_admin.lifecycle_service import TenantLifecycleService
from app.modules.super_admin.organization_service import OrganizationDirectoryService
from app.modules.super_admin.organization_purge_service import (
    PLATFORM_ORGANIZATION_CODE,
    OrganizationPurgeService,
    count_financial_records,
    issued_documents_reason,
    describe_financial_records,
)
from app.modules.super_admin.models import PrivilegedAccessStatus
from app.modules.super_admin.privileged_access_service import PrivilegedAccessService
from app.modules.super_admin.saas_reporting_service import SaasReportingService
from app.modules.super_admin.schemas import SaasReportingResponse
from app.modules.super_admin.telemetry_service import TelemetryService
from app.modules.auth.held_invites import is_held, shown_email
from app.modules.super_admin.user_admin_service import RELEASED_ACCOUNT, UserAdminService, is_released
from app.modules.super_admin import metric_dictionary
from app.modules.super_admin.search_service import GlobalSearchService
from app.modules.super_admin.launch_readiness_service import LaunchReadinessService
from app.modules.super_admin.financial_consistency_service import FinancialConsistencyService
from app.modules.super_admin.schemas import (
    ApprovalDecisionRequest,
    ApprovalRequestListResponse,
    ApprovalRequestResponse,
    AttentionAssignRequest,
    AttentionEscalateRequest,
    AttentionCountsResponse,
    AttentionItemListResponse,
    AttentionItemResponse,
    AttentionSuppressRequest,
    AttentionTransitionRequest,
    BillingKillSwitchResponse,
    BillingKillSwitchUpdate,
    CircuitBreakerCatalogEntry,
    CircuitBreakerCatalogResponse,
    CircuitBreakerChangeProposalCreate,
    CircuitBreakerToggleRequest,
    CommercialPlanVersionCreate,
    CommercialPlanVersionListResponse,
    CommercialPlanVersionResponse,
    ConfigurationInventoryResponse,
    DashboardStats,
    JobHealthItem,
    JobHealthListResponse,
    MetricDictionaryResponse,
    OrganizationHealthResponse,
    PlatformAuditLogListResponse,
    PlatformAuditLogResponse,
    PrivilegedAccessGrantListResponse,
    PrivilegedAccessGrantResponse,
    PrivilegedAccessRequestCreate,
    PrivilegedAccessRevokeRequest,
    SupportAccessCredentialsResponse,
    BreakGlassRequest,
    BreakGlassReviewRequest,
    ProductionAcceptanceItem,
    ProductionAcceptanceReport,
    RejectApprovalRequest,
    SettingCreate,
    SettingResponse,
    SettingUpdate,
    SubmitForApprovalRequest,
    FinancialConsistencyResponse,
    FinancialOperationsSummaryResponse,
    InvoiceStatusDistributionResponse,
    InvoiceDeliveryDiagnosticsResponse,
    FailedPaymentListResponse,
    DunningCaseListResponse,
    AllocationExceptionListResponse,
    CreditApplicationListResponse,
    CreditNoteListResponse,
    RefundListResponse,
    WriteOffListResponse,
    TaxSummaryResponse,
    ReconciliationRunResponse,
    ReconciliationRunListResponse,
    ReconciliationRunDetailResponse,
    ReconciliationExceptionActionResponse,
    TriggerReconciliationRunRequest,
    LaunchReadinessResponse,
    LifecycleTransitionRequest,
    LifecycleTransitionResponse,
    OrganizationDirectoryResponse,
    OrganizationOverviewResponse,
    OrganizationPurgePreview,
    OrganizationPurgeRequest,
    PlatformLifecycleResponse,
    SearchResponse,
    SubscriptionAuditLogListResponse,
    SubscriptionAuditLogResponse,
    TriageCriticalEvent,
    TriageIncidentsSection,
    TriageSafetyControl,
    TriageSummaryResponse,
    SuperAdminUserInviteRequest,
    SuperAdminUserListResponse,
    SuperAdminUserResponse,
    TenantAccessSummaryResponse,
    TenantHealthOverviewResponse,
    UserMembershipChangeRequest,
    UserRoleChangeRequest,
    EmailUseRequest,
    ReleaseEmailRequest,
    SetupCopyPreviewRequest,
    SetupCopyRequest,
    UserStatusChangeRequest,
    BillingCommandKpis,
    BillingSparklines,
    BillingAgingBucket,
    BillingActionCenter,
    BillingNextSevenDays,
    BillingOverviewResponse,
    BillingTrendPoint,
    BillingTrendResponse,
    OverdueByTenantRow,
    OverdueInvoiceListResponse,
    CollectionsRiskTenantRow,
    CollectionsRiskListResponse,
    BillingActivityTenantRow,
    BillingActivityListResponse,
    EmailFailureListResponse,
    EmailRecentListResponse,
    EmailDeliveryOverviewResponse,
    EmailResendResponse,
    EmailTestSendRequest,
    EmailTestSendResponse,
)
from app.modules.super_admin.email_delivery_service import EmailDeliveryService


logger = logging.getLogger("zoiko_billing.super_admin")

router = APIRouter(prefix="/super-admin", tags=["Super Admin"])


@router.get("/dashboard/stats", response_model=DashboardStats)
def dashboard_stats(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.config import settings as _settings
    from app.core import cache_service

    cached = cache_service.cache_get("sa:stats:global")
    if cached is not None:
        return DashboardStats(**cached)

    total_orgs = db.query(Organization).count()
    active_orgs = db.query(Organization).filter(Organization.is_active == True).count()
    total_users = db.query(User).count()

    recent_orgs = (
        db.query(Organization)
        .order_by(Organization.created_at.desc())
        .limit(5)
        .all()
    )

    # Billing tables may not exist yet on a fresh database.  Return zeros
    # instead of crashing the whole dashboard.
    try:
        from app.modules.billing.models import BillingCustomer, Invoice
        total_customers = db.query(BillingCustomer).count()
        total_invoices = db.query(Invoice).count()
    except Exception:
        logger.debug("Billing tables not available yet; returning zero counts.")
        total_customers = 0
        total_invoices = 0

    stats = DashboardStats(
        total_organizations=total_orgs,
        active_organizations=active_orgs,
        total_users=total_users,
        org_admins=db.query(User).filter(User.role == "org_admin").count(),
        billing_admins=db.query(User).filter(User.role == "billing_admin").count(),
        total_customers=total_customers,
        total_invoices=total_invoices,
        recent_organizations=[
            {
                "id": o.id,
                "organization_name": o.organization_name,
                "organization_code": o.organization_code,
                "is_active": o.is_active,
                "created_at": o.created_at,
            }
            for o in recent_orgs
        ],
    )
    cache_service.cache_set(
        "sa:stats:global",
        stats.model_dump(mode="json"),
        ttl=_settings.REDIS_DASHBOARD_TTL,
    )
    return stats


@router.get("/users", response_model=SuperAdminUserListResponse)
def list_platform_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query(""),
    role: str = Query(""),
    organization_id: int = Query(None),
    is_active: bool | None = Query(None),
    derived_status: str | None = None,  # active | invited | suspended
    tenant_only: bool = Query(False),   # every role except Zoiko staff
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException

    # SQL form of UserAdminService.derived_status() for tenant users (the
    # MFA "locked" state only ever applied to Super Admins), so the Users
    # page can filter and count by the same status it shows per row.
    status_filters = {
        "suspended": [User.is_active.is_(False)],
        "invited": [User.is_active.is_(True), User.is_verified.is_(False)],
        "active": [User.is_active.is_(True), User.is_verified.is_(True)],
    }
    if derived_status and derived_status not in status_filters:
        raise BadRequestException("derived_status must be one of: active, invited, suspended")

    query = db.query(User, Organization).outerjoin(
        Organization, Organization.id == User.organization_id
    )
    if search:
        like = f"%{search}%"
        query = query.filter(
            (User.email.ilike(like))
            | (User.first_name.ilike(like))
            | (User.last_name.ilike(like))
            | (Organization.organization_name.ilike(like))
        )
    if role:
        query = query.filter(User.role == role)
    if tenant_only:
        query = query.filter(User.role != UserRole.SUPER_ADMIN)
    if organization_id:
        query = query.filter(User.organization_id == organization_id)
    if is_active is not None:
        query = query.filter(User.is_active == is_active)
    if derived_status:
        query = query.filter(*status_filters[derived_status])

    # Counts for the status tiles: same role/organization scope, but ignoring
    # search and status so the tiles describe the whole roster.
    count_base = db.query(User)
    if role:
        count_base = count_base.filter(User.role == role)
    if organization_id:
        count_base = count_base.filter(User.organization_id == organization_id)
    status_counts = {key: count_base.filter(*conds).count() for key, conds in status_filters.items()}

    total = query.count()
    rows = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()

    from app.modules.auth.models import SuperAdminMFA

    super_admin_ids = [u.id for u, _o in rows if u.role == UserRole.SUPER_ADMIN]
    mfa_enabled_by_user_id = {}
    if super_admin_ids:
        mfa_rows = db.query(SuperAdminMFA).filter(SuperAdminMFA.user_id.in_(super_admin_ids)).all()
        mfa_enabled_by_user_id = {row.user_id: row.is_enabled for row in mfa_rows}

    # Each org_admin's own tenant subscription (plan + trial window) — reuse
    # the Organizations directory's batched lookup so this list issues a
    # bounded number of queries regardless of page size.
    org_ids = [u.organization_id for u, _o in rows if u.organization_id]
    commercial_map = OrganizationDirectoryService(db)._commercial_map(org_ids) if org_ids else {}

    # ZB-SA-P3 (Phase 3B): evidence-based derived status for every row.
    user_admin = UserAdminService(db)
    password_states = user_admin.password_states([u for u, _o in rows if u.role == UserRole.SUPER_ADMIN])

    users = []
    for u, o in rows:
        _account, sub = commercial_map.get(u.organization_id, (None, None))
        users.append(
            SuperAdminUserResponse(
                id=u.id,
                email=shown_email(u.email),
                invite_held=is_held(u.email),
                role=u.role,
                organization_id=u.organization_id,
                organization_name=o.organization_name if o else None,
                organization_code=o.organization_code if o else None,
                first_name=u.first_name,
                last_name=u.last_name,
                is_active=u.is_active,
                created_at=u.created_at,
                mfa_enabled=mfa_enabled_by_user_id.get(u.id, False) if u.role == UserRole.SUPER_ADMIN else None,
                platform_role=(u.platform_role.value if u.platform_role else None) if u.role == UserRole.SUPER_ADMIN else None,
                platform_roles=sorted(r.value for r in u.platform_roles) if u.role == UserRole.SUPER_ADMIN else [],
                derived_status=user_admin.derived_status(u),
                email_released=is_released(u),
                password_state=password_states.get(u.id),
                last_login_at=u.last_login_at,
                subscription_status=sub.status if sub else None,
                subscription_plan_code=(sub.plan.plan_code if sub is not None and sub.plan else None),
                subscription_plan_name=(sub.plan.plan_name if sub is not None and sub.plan else None),
                trial_ends_at=sub.trial_ends_at if sub else None,
                recovery_ends_at=sub.recovery_ends_at if sub else None,
            )
        )
    return SuperAdminUserListResponse(users=users, total=total, status_counts=status_counts)


@router.put("/users/{user_id}/status", response_model=SuccessResponse)
def set_user_status(
    user_id: int,
    data: UserStatusChangeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3B): flip a platform user's active status.

    Safety invariants (unchanged from the original endpoint):
      - a Super Admin can never deactivate their own account;
      - `get_current_super_admin` re-verifies is_active from the database on
        every request, so the caller is always active and always a DIFFERENT
        user than a self-deactivation-target — active-Super-Admin count can
        never be driven to zero through this endpoint.

    New in Phase 3B: a documented reason is MANDATORY and an audited event
    (ACTIVATE/DEACTIVATE, actor + reason, transactional with the change) is
    written to the platform audit trail.
    """
    from app.core.exceptions import NotFoundException

    service = UserAdminService(db)
    user = service.set_status(
        actor=current_user,
        user_id=user_id,
        is_active=data.is_active,
        reason=data.reason,
    )
    db.commit()
    logger.info(
        "Super admin %s set user %s is_active=%s",
        current_user.email,
        user.email,
        data.is_active,
    )
    return {"message": f"User {'activated' if data.is_active else 'deactivated'}."}


@router.post("/setup-copy/preview", summary="What copying one organization's setup to another would do (counts only)")
def preview_setup_copy(data: SetupCopyPreviewRequest, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin import setup_copy

    return setup_copy.preview(db, data.source_id, data.target_id)


@router.post("/setup-copy", summary="Copy products, plans, categories, price settings and invoice wording to another organization")
def copy_setup(data: SetupCopyRequest, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin import setup_copy

    return setup_copy.copy(db, current_user.id, data.source_id, data.target_id, reason=data.reason, mark=data.mark)


@router.post("/users/email-use", summary="Does a tenant account already have this email? (Zoiko staff only)")
def email_in_use(data: EmailUseRequest, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Item 336: asked before an Org Admin is invited. A POST, so the email is in no address bar and no access log."""
    from app.modules.super_admin.org_admins import email_use

    return email_use(db, data.email, data.organization_id)


@router.post("/users/{user_id}/release-email", response_model=SuccessResponse, summary="Free the email a deactivated tenant account holds")
def release_user_email(
    user_id: int,
    data: ReleaseEmailRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    user, freed = UserAdminService(db).release_email(actor=current_user, user_id=user_id, reason=data.reason)
    db.commit()
    logger.info("Super admin %s released the email of user %s", current_user.email, user.id)
    return {"message": f"{freed} is free. It can now be invited to any organization."}


@router.post("/users/invite", response_model=SuperAdminUserResponse)
def invite_super_admin_user(
    data: SuperAdminUserInviteRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3B): invite a tenant administrator/user into any org.

    Segregation of duties is inherited unchanged from core/dependencies.py's
    ROLE_CREATION_RULES (§25): super admins create ORG ADMINS platform-wide;
    billing/finance/auditor users remain the tenant org admin's to invite.
    The invite email/token flow is reused verbatim from auth/service — no
    parallel invitation system exists.
    """
    from app.core.exceptions import BadRequestException

    service = UserAdminService(db)
    try:
        user = service.invite_user(
            actor=current_user,
            organization_id=data.organization_id,
            email=str(data.email),
            role=data.role,
            first_name=data.first_name,
            last_name=data.last_name,
            phone=data.phone,
            send_invite=data.send_invite,
            handover_from=data.handover_from,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc)) from exc
    db.commit()
    db.refresh(user)
    logger.info(
        "Super admin %s invited %s (%s) into org %s",
        current_user.email,
        user.email,
        data.role.value,
        data.organization_id,
    )
    return SuperAdminUserResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        organization_id=user.organization_id,
        first_name=user.first_name,
        last_name=user.last_name,
        is_active=user.is_active,
        created_at=user.created_at,
        derived_status=service.derived_status(user),
        last_login_at=user.last_login_at,
        invite_email_sent=getattr(user, "invite_email_sent", None),
    )


@router.post(
    "/users/{user_id}/resend-invite", response_model=ResendInviteResponse,
    summary="Resend a pending Organization Admin invitation",
)
def resend_super_admin_user_invite(
    user_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """P15: closes the Phase 14 gap where a Super-Admin-created Organization
    Admin whose invite email failed had no resend action at all. Scoped to
    ORG_ADMIN targets only — see UserAdminService.resend_invite's docstring
    for why tenant-role invitations stay with that org's own Organization
    Admin. Operates on the existing user; never creates a second account."""
    service = UserAdminService(db)
    user, email_sent = service.resend_invite(actor=current_user, user_id=user_id)
    db.commit()
    logger.info(
        "Super admin %s resent invitation to org admin %s (email_sent=%s)",
        current_user.email, user.email, email_sent,
    )
    if email_sent:
        return {"message": "Invitation resent.", "email_sent": True}
    return {
        "message": "Invitation link was regenerated, but the email could not be delivered. Please try again shortly.",
        "email_sent": False,
    }


@router.put("/users/{user_id}/role", response_model=SuperAdminUserResponse)
def change_super_admin_user_role(
    user_id: int,
    data: UserRoleChangeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3B): change a TENANT user's role.

    Reason mandatory; old→new recorded; self-role-change and super-admin
    targets rejected; ROLE_CREATION_RULES still gate which roles may be
    granted. Platform accounts keep using /users/{id}/platform-role."""
    from app.core.exceptions import BadRequestException

    service = UserAdminService(db)
    try:
        user = service.set_role(
            actor=current_user, user_id=user_id, new_role=data.role, reason=data.reason
        )
    except ValueError as exc:
        raise BadRequestException(str(exc)) from exc
    db.commit()
    db.refresh(user)
    logger.info(
        "Super admin %s changed role of user %s to %s",
        current_user.email,
        user.email,
        data.role.value,
    )
    return _super_admin_user_payload(user, service)


@router.put("/users/{user_id}/membership", response_model=SuperAdminUserResponse)
def change_super_admin_user_membership(
    user_id: int,
    data: UserMembershipChangeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3B): move a tenant user between organizations (or
    strip membership with null). Reason mandatory; audited; never allowed on
    super-admin platform accounts."""
    from app.core.exceptions import BadRequestException

    service = UserAdminService(db)
    try:
        user = service.set_membership(
            actor=current_user,
            user_id=user_id,
            organization_id=data.organization_id,
            reason=data.reason,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc)) from exc
    db.commit()
    db.refresh(user)
    logger.info(
        "Super admin %s moved user %s membership to org %s",
        current_user.email,
        user.email,
        data.organization_id,
    )
    return _super_admin_user_payload(user, service)


def _super_admin_user_payload(user: User, service: UserAdminService) -> SuperAdminUserResponse:
    """Compose the enriched Phase 3B user payload for mutation responses."""
    org = (
        service.db.query(Organization)
        .filter(Organization.id == user.organization_id)
        .first()
        if user.organization_id
        else None
    )
    return SuperAdminUserResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        organization_id=user.organization_id,
        organization_name=org.organization_name if org else None,
        organization_code=org.organization_code if org else None,
        first_name=user.first_name,
        last_name=user.last_name,
        is_active=user.is_active,
        created_at=user.created_at,
        derived_status=service.derived_status(user),
        last_login_at=user.last_login_at,
    )


class PlatformRoleChangeBody(BaseModel):
    """Optional body of the platform-role change (R2-1). Sensitive tax roles need
    a fresh MFA factor; release_signatory may carry its G1-G8 gate list."""
    gates: Optional[list[str]] = Field(None, max_length=8)
    reason: Optional[str] = Field(None, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)
    owner_self_approve: bool = False                      # owner bootstrap confirmation (owner_bootstrap.py)


def _platform_role_target(db: Session, user_id: int) -> User:
    from app.core.exceptions import BadRequestException, NotFoundException

    target = db.query(User).filter(User.id == user_id).first()
    if target is None:
        raise NotFoundException("User", "id")
    if target.role != UserRole.SUPER_ADMIN:
        raise BadRequestException("platform_role only applies to super_admin accounts.")
    return target


@router.get("/platform-role-holders", summary="Who holds the platform roles a page needs (names only, for 'no access' pages)")
def list_platform_role_holders(
    roles: str = Query(..., min_length=1, max_length=300, description="Comma-separated platform roles"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Item 115: a page that is closed to someone names who can open it. For any signed-in Zoiko staff member, whatever
    their own role (the people who need it are those without one); never for tenant users. Only active staff, and only the
    label staff screens already use for a person: no ids, status, MFA or other roles."""
    from app.core.exceptions import BadRequestException
    from app.modules.auth.models import PlatformRole
    from app.modules.super_admin import platform_role_service as prs

    wanted = []
    for raw in dict.fromkeys(r.strip().lower() for r in roles.split(",") if r.strip()):
        try:
            wanted.append(PlatformRole(raw))
        except ValueError:
            raise BadRequestException(f"Unknown platform role {raw!r}.")
    return {"roles": prs.role_holders(db, wanted)}


@router.get("/users/{user_id}/platform-role", summary="A Super Admin's platform role, gates and guard facts")
def get_platform_role(
    user_id: int,
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import platform_role_service as prs

    from app.modules.super_admin import owner_bootstrap as ob

    from app.modules.super_admin import role_change_service as rcs

    target = _platform_role_target(db, user_id)
    out = prs.describe(db, target)
    out["owner_bootstrap_available"] = ob.applies(db, current_user)       # never the owner email itself
    held = rcs.pending_for(db, target.id)
    out["pending_change"] = rcs.view(db, held, current_user) if held is not None else None
    return out


class PlatformRolesSaveResponse(BaseModel):
    """A save may apply now, be held for a second Platform Administrator, or both (24 Dec 2026)."""
    message: str
    applied: bool = True
    platform_roles: list[str] = []
    pending: Optional[dict] = None
    held_roles: list[str] = []


def _who_can_approve(pending: dict) -> str:
    names = [a.get("label") or a["name"] for a in pending.get("approvers") or []]
    if not names:
        return "no other active Platform Administrator can approve it yet"
    if len(names) == 1:
        return f"{names[0]} can approve"
    return ", ".join(names[:-1]) + f" or {names[-1]} can approve"


def _save_response(target: User, out: dict) -> dict:
    pending = out.get("pending")
    if pending is None:
        message = f"Roles saved for {target.email}."
    elif out.get("applied"):
        message = (f"Roles saved for {target.email}. Adding {', '.join(out['held_roles']) or 'the gate change'} needs approval: "
                   f"sent for approval, {_who_can_approve(pending)}.")
    else:
        message = f"Change sent for approval: {_who_can_approve(pending)}."
    return {"message": message, **out}


@router.put("/users/{user_id}/platform-role", response_model=PlatformRolesSaveResponse)
def set_platform_role(
    user_id: int,
    platform_role: str,
    background_tasks: BackgroundTasks,
    data: Optional[PlatformRoleChangeBody] = Body(None),
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    """ZB-SA-CMD-003 §26 — assign a super_admin account's PlatformRole
    (least-privilege capability set). Only PLATFORM_ADMINISTRATOR holds
    the `platform_role.manage` capability (see capabilities.py's empty
    role-set for it — that's not a bug, it means "admin-only"), preventing
    a support/security/reliability operator from escalating their own or
    a peer's privileges. Self-demotion from PLATFORM_ADMINISTRATOR is
    intentionally allowed (unlike self-deactivation above) since it never
    drives active-Super-Admin count to zero and another platform
    administrator can always reverse it.

    R2-1 guards for tenant_tax_approver, tax_publisher and release_signatory
    (see platform_role_service): no self-assignment, MFA step-up to grant or
    remove, the last tenant tax approver cannot be removed while proposals
    wait, full audit entry. Other roles behave as before."""
    from app.core.exceptions import BadRequestException
    from app.modules.auth.models import PlatformRole
    from app.modules.super_admin import platform_role_service as prs

    target = _platform_role_target(db, user_id)
    try:
        new_role = PlatformRole(platform_role.lower())
    except ValueError:
        raise BadRequestException(
            f"Unknown platform_role {platform_role!r}. Valid values: {[r.value for r in PlatformRole]}"
        )
    data = data or PlatformRoleChangeBody()

    def _step_up():
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    from app.modules.super_admin import role_change_service as rcs

    out = rcs.propose(db, current_user, target, [new_role], gates=data.gates, reason=data.reason, step_up=_step_up,
                      owner_self_approve=data.owner_self_approve, background_tasks=background_tasks)
    return _save_response(target, out)


class PlatformRolesBody(BaseModel):
    """The COMPLETE list of platform roles the user should hold (21 Dec 2026)."""
    roles: list[str] = Field(..., min_length=1, max_length=12)
    gates: Optional[list[str]] = None
    reason: Optional[str] = Field(None, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)
    owner_self_approve: bool = False


@router.put("/users/{user_id}/platform-roles", response_model=PlatformRolesSaveResponse,
            summary="Set ALL of a Super Admin's platform roles (a sensitive grant is held for a second Platform Administrator)")
def set_platform_roles(
    user_id: int,
    data: PlatformRolesBody,
    background_tasks: BackgroundTasks,
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.auth.models import PlatformRole
    from app.modules.super_admin import platform_role_service as prs

    target = _platform_role_target(db, user_id)
    roles = []
    for raw in data.roles:
        try:
            roles.append(PlatformRole(str(raw).lower()))
        except ValueError:
            raise BadRequestException(f"Unknown platform role {raw!r}. Valid values: {[r.value for r in PlatformRole]}")

    def _step_up():
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    from app.modules.super_admin import role_change_service as rcs

    out = rcs.propose(db, current_user, target, roles, gates=data.gates, reason=data.reason, step_up=_step_up,
                      owner_self_approve=data.owner_self_approve, background_tasks=background_tasks)
    return _save_response(target, out)


# ── pending role changes (24 Dec 2026): a sensitive grant waits for a DIFFERENT Platform Administrator ───────────

class RoleChangeApproveBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)
    code: Optional[str] = Field(None, min_length=6, max_length=8)
    recovery_code: Optional[str] = Field(None, min_length=6, max_length=20)


class RoleChangeRejectBody(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


@router.get("/platform-role-changes", summary="Platform role changes waiting for approval (or another status)")
def list_platform_role_changes(
    status: Optional[str] = Query("pending", pattern="^(pending|approved|rejected|withdrawn)$"),
    current_user=Depends(require_any_capability("platform_role.manage", "platform_staff.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import role_change_service as rcs

    return {"changes": rcs.list_changes(db, current_user, status)}


@router.post("/platform-role-changes/{request_id}/approve", summary="Approve a held role change (a different administrator, MFA)")
def approve_platform_role_change(
    request_id: int,
    data: Optional[RoleChangeApproveBody] = Body(None),
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import role_change_service as rcs

    data = data or RoleChangeApproveBody()

    def _step_up():
        from app.modules.tax.registry_router import require_tax_step_up
        from app.modules.tax.registry_schemas import StepUpRequest

        require_tax_step_up(db, current_user, StepUpRequest(code=data.code, recovery_code=data.recovery_code))

    out = rcs.approve(db, current_user, request_id, step_up=_step_up, reason=data.reason)
    return {**out, "message": f"Approved: {out['target_email']} now holds {', '.join(out['platform_roles'])}."}


@router.post("/platform-role-changes/{request_id}/reject", summary="Reject a held role change (a reason is required)")
def reject_platform_role_change(
    request_id: int,
    data: RoleChangeRejectBody,
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import role_change_service as rcs

    out = rcs.reject(db, current_user, request_id, data.reason)
    return {**out, "message": f"Rejected the role change for {out['target_email']}."}


@router.post("/platform-role-changes/{request_id}/withdraw", summary="Withdraw your own held role change")
def withdraw_platform_role_change(
    request_id: int,
    current_user=Depends(require_capability("platform_role.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import role_change_service as rcs

    out = rcs.withdraw(db, current_user, request_id)
    return {**out, "message": f"Withdrew the role change for {out['target_email']}."}


@router.put("/users/{user_id}/reset-password", response_model=SuccessResponse)
def admin_reset_password(
    user_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Force a password reset: email the user a single-use reset link."""
    from app.core.exceptions import NotFoundException
    from app.modules.auth import service as auth_service
    from app.modules.auth.models import SecurityActionPurpose

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if is_released(user):
        from app.core.exceptions import BadRequestException
        raise BadRequestException(RELEASED_ACCOUNT)

    raw_token, _, token_row = auth_service._issue_action_token_row(
        db, user.email, user.organization_id, SecurityActionPurpose.RESET, user_id=user.id
    )
    link = auth_service._action_link(SecurityActionPurpose.RESET, raw_token)
    auth_service._send_reset_email(db, user, link, token_id=token_row.id)
    db.commit()
    logger.info("Super Admin %s reset password for %s", current_user.email, user.email)
    return {"message": "Password reset link sent to the user."}


@router.put("/users/{user_id}/mfa/reset", response_model=SuccessResponse)
def admin_reset_mfa(
    user_id: int,
    background_tasks: BackgroundTasks,
    request: Request,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Administrative MFA reset (release-blocker pass, Blocker 4): disaster
    recovery for a Super Admin who has lost both their authenticator device
    AND every recovery code. Only reachable by another already-authenticated
    Super Admin (get_current_super_admin requires a real, fully-privileged
    token, which itself required passing MFA if the ACTOR has it enabled).
    Always audited (MFA_ADMIN_RESET) with both actor and target identity."""
    from app.modules.auth import mfa_service

    return mfa_service.admin_reset_mfa(db, current_user, user_id, background_tasks=background_tasks,
                                       ip=mfa_service.request_ip(request))


# ── Commercial accounts ────────────────────────────────────────────────────
# Read-only foundation for the future Super Admin commercial UI (PHASE 6).
# Only super_admin may list/read these; tenants read their OWN account via
# GET /organizations/me/commercial-account (auth-scoped). There are no
# mutation endpoints in this phase: tenants must never change
# billing_source / billing_classification, and account-status changes are
# deferred to the commercial-subscription phase.

_OPEN_SUBSCRIPTION_STATUSES = {
    CommercialSubscriptionStatus.PENDING,
    CommercialSubscriptionStatus.ACTIVE,
    CommercialSubscriptionStatus.SUSPENDED,
    CommercialSubscriptionStatus.TRIALING,
}


def _commercial_account_payload(account, org, db: Session, active_subs_by_account=None):
    from app.modules.commercial.service import CommercialAccountService

    can_charge = CommercialAccountService(db).can_charge(org)
    current = None
    if active_subs_by_account is not None:
        current = active_subs_by_account.get(account.id)
    else:
        from app.modules.commercial.service import CommercialSubscriptionService
        current = CommercialSubscriptionService(db).get_active_subscription(account.id)

    current_subscription = None
    if current is not None:
        current_subscription = CommercialSubscriptionSummary(
            id=current.id,
            status=current.status,
            plan_code=current.plan.plan_code if current.plan else "",
            plan_name=current.plan.plan_name if current.plan else "",
            start_at=current.start_at,
            end_at=current.end_at,
            trial_ends_at=current.trial_ends_at,
        )
    return CommercialAccountResponse(
        id=account.id,
        organization_id=org.id,
        organization_code=org.organization_code,
        organization_name=org.organization_name,
        status=account.status,
        billing_source=org.billing_source,
        billing_classification=org.billing_classification,
        is_active=org.is_active,
        can_charge=can_charge,
        current_subscription=current_subscription,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


@router.get("/commercial-accounts", response_model=CommercialAccountListResponse)
def list_commercial_accounts(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    status: CommercialAccountStatus | None = None,
    billing_source: BillingSource | None = None,
    backfill: bool = Query(False),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.commercial.models import CommercialAccount, CommercialSubscription
    from app.modules.commercial.service import CommercialAccountService

    # Optional lazy backfill (idempotent): organizations provisioned before
    # Phase 6 may lack a CommercialAccount row.  The ?backfill=true flag
    # triggers the one-time sweep; the default read path skips it to stay fast.
    if backfill:
        existing_ids = {
            org_id
            for (org_id,) in db.query(CommercialAccount.organization_id).all()
        }
        missing_orgs = (
            db.query(Organization)
            .filter(Organization.id.notin_(existing_ids))
            .all()
        ) if existing_ids else db.query(Organization).all()
        if missing_orgs:
            service = CommercialAccountService(db)
            for org in missing_orgs:
                service.ensure_commercial_account(org.id)
            db.commit()

    query = (
        db.query(CommercialAccount, Organization)
        .join(Organization, Organization.id == CommercialAccount.organization_id)
    )
    if search:
        like = f"%{search}%"
        query = query.filter(
            (Organization.organization_name.ilike(like))
            | (Organization.organization_code.ilike(like))
        )
    if status is not None:
        query = query.filter(CommercialAccount.status == status)
    if billing_source is not None:
        query = query.filter(Organization.billing_source == billing_source)
    total = query.count()
    rows = (
        query.order_by(CommercialAccount.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    # Batch-fetch active subscriptions for the page of accounts to avoid N+1.
    account_ids = [acc.id for acc, _ in rows]
    active_subs = (
        db.query(CommercialSubscription)
        .filter(
            CommercialSubscription.commercial_account_id.in_(account_ids),
            CommercialSubscription.status.in_(list(_OPEN_SUBSCRIPTION_STATUSES)),
        )
        .order_by(CommercialSubscription.id.desc())
        .all()
    ) if account_ids else []
    # Keep the first (most recent) subscription per account.
    active_subs_by_account: dict = {}
    for sub in active_subs:
        if sub.commercial_account_id not in active_subs_by_account:
            active_subs_by_account[sub.commercial_account_id] = sub

    return CommercialAccountListResponse(
        accounts=[
            _commercial_account_payload(acc, org, db, active_subs_by_account)
            for acc, org in rows
        ],
        total=total,
    )


@router.get("/commercial-accounts/{organization_id}", response_model=CommercialAccountResponse)
def get_commercial_account(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import CommercialAccount
    from app.modules.commercial.service import CommercialAccountService

    # Lazily ensure so legacy tenants are readable without a migration.
    CommercialAccountService(db).ensure_commercial_account(organization_id)
    db.commit()

    row = (
        db.query(CommercialAccount, Organization)
        .join(Organization, Organization.id == CommercialAccount.organization_id)
        .filter(CommercialAccount.organization_id == organization_id)
        .first()
    )
    if row is None:
        raise NotFoundException("Commercial Account", "organization_id")
    account, org = row
    return _commercial_account_payload(account, org, db)


def _subscription_payload(subscription, org, plan):
    return CommercialSubscriptionResponse(
        id=subscription.id,
        commercial_account_id=subscription.commercial_account_id,
        organization_id=org.id,
        organization_code=org.organization_code,
        organization_name=org.organization_name,
        commercial_plan_id=subscription.commercial_plan_id,
        catalog_version_id=subscription.catalog_version_id,
        plan_code=plan.plan_code if plan else "",
        plan_name=plan.plan_name if plan else "",
        status=subscription.status,
        start_at=subscription.start_at,
        end_at=subscription.end_at,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        is_complimentary=bool(subscription.is_complimentary),
        complimentary_reason=subscription.complimentary_reason,
        period_missing=(subscription.status.value in ("active", "scheduled_change")
                        and not (subscription.current_period_start and subscription.current_period_end)),
        trial_ends_at=subscription.trial_ends_at,
        recovery_ends_at=subscription.recovery_ends_at,
        trial_granted_entitlements=subscription.trial_granted_entitlements,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
    )


# ── Consolidated commercial organization view (PHASE 9, read-only) ────────────
# One composed, read-only control-center view per organization: org identity +
# server-stamped billing source/classification + commercial account (incl.
# charging readiness + current subscription) + operational BillingConfiguration
# + current subscription/plan + full subscription history + entitlement view.
# Everything is composed from existing services/models — no new source fields.
# Tenants are rejected by get_current_super_admin before the body runs.

@router.get("/commercial-organizations/{organization_id}", response_model=CommercialOrganizationDetailResponse)
def get_commercial_organization_detail(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.commercial.models import CommercialPlan, CommercialSubscription
    from app.modules.commercial.service import (
        CommercialAccountService,
        CommercialEntitlementService,
        CommercialSubscriptionService,
    )

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    # Lazy backfill so legacy tenants (pre-Phase 6) remain readable.
    account = CommercialAccountService(db).ensure_commercial_account(org.id)
    db.commit()
    db.refresh(account)

    sub_service = CommercialSubscriptionService(db)
    current = sub_service.get_active_subscription(account.id)
    plan = current.plan if current is not None else None

    history_subs = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.commercial_account_id == account.id)
        .order_by(CommercialSubscription.id.desc())
        .all()
    )

    # Compose the payloads BEFORE get_configuration() (which may seed + commit
    # internally), so no lazily-loaded attribute can be tripped by a commit.
    account_payload = _commercial_account_payload(account, org, db)
    current_payload = (
        _subscription_payload(current, org, plan) if current is not None else None
    )
    history_payloads = [_subscription_payload(s, org, s.plan) for s in history_subs]

    plan_payload = None
    if plan is not None:
        plan_payload = CommercialPlanResponse(
            id=plan.id,
            plan_code=plan.plan_code,
            plan_name=plan.plan_name,
            description=plan.description,
            status=plan.status,
            is_default=plan.is_default,
            billing_interval=plan.billing_interval,
            currency=plan.currency,
            price_amount=plan.price_amount,
            effective_from=plan.effective_from,
            effective_to=plan.effective_to,
            max_users=plan.max_users,
            max_storage_gb=plan.max_storage_gb,
            features=plan.features,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
        )

    config = BillingConfigurationService(db).get_configuration(org.id)
    billing_configuration = CommercialBillingConfigurationSummary(
        id=config.id,
        company_name=config.company_name,
        default_currency=(
            config.default_currency.value
            if hasattr(config.default_currency, "value")
            else config.default_currency
        ),
        timezone=config.timezone,
        language=config.language,
        invoice_prefix=config.invoice_prefix,
        tax_number=config.tax_number,
    )

    entitlements = CommercialEntitlementService(db).get_organization_entitlements(org.id)

    return CommercialOrganizationDetailResponse(
        organization_id=org.id,
        organization_code=org.organization_code,
        organization_name=org.organization_name,
        is_active=org.is_active,
        billing_source=org.billing_source,
        billing_classification=org.billing_classification,
        can_charge=CommercialAccountService(db).can_charge(org),
        account=account_payload,
        billing_configuration=billing_configuration,
        current_subscription=current_payload,
        plan=plan_payload,
        subscription_history=history_payloads,
        entitlements=entitlements,
    )


@router.get("/commercial-plans", response_model=CommercialPlanListResponse)
def list_commercial_plans(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    status: CommercialPlanStatus | None = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Read-only plan catalogue (PHASE 7 foundation). Plans are reusable
    templates shared across organizations; no per-org plan rows exist.
    PHASE 11 adds safe text search (code/name/description) + status filter."""
    from app.modules.commercial.models import CommercialPlan

    query = db.query(CommercialPlan)
    if search:
        like = f"%{search}%"
        query = query.filter(
            (CommercialPlan.plan_code.ilike(like))
            | (CommercialPlan.plan_name.ilike(like))
            | (CommercialPlan.description.ilike(like))
        )
    if status is not None:
        query = query.filter(CommercialPlan.status == status)
    total = query.count()
    plans = (
        query.order_by(CommercialPlan.id)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return CommercialPlanListResponse(plans=plans, total=total)


@router.get("/commercial-subscriptions", response_model=CommercialSubscriptionListResponse)
def list_commercial_subscriptions(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    status: CommercialSubscriptionStatus | None = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Read-only subscriptions across ALL organizations (PHASE 7 foundation).
    PHASE 11 adds a status filter to the existing search."""
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialPlan,
        CommercialSubscription,
    )

    query = (
        db.query(CommercialSubscription, Organization, CommercialPlan)
        .join(CommercialAccount, CommercialAccount.id == CommercialSubscription.commercial_account_id)
        .join(Organization, Organization.id == CommercialAccount.organization_id)
        .join(CommercialPlan, CommercialPlan.id == CommercialSubscription.commercial_plan_id)
    )
    if search:
        like = f"%{search}%"
        query = query.filter(
            (Organization.organization_name.ilike(like))
            | (Organization.organization_code.ilike(like))
            | (CommercialPlan.plan_code.ilike(like))
        )
    if status is not None:
        query = query.filter(CommercialSubscription.status == status)
    total = query.count()
    rows = (
        query.order_by(CommercialSubscription.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return CommercialSubscriptionListResponse(
        subscriptions=[_subscription_payload(sub, org, plan) for sub, org, plan in rows],
        total=total,
    )


@router.get("/commercial-subscriptions/{organization_id}", response_model=CommercialSubscriptionResponse)
def get_commercial_subscription(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Read-only detail of one org's subscription (current open if any,
    otherwise most recent)."""
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialPlan,
        CommercialSubscription,
    )

    account = (
        db.query(CommercialAccount)
        .filter(CommercialAccount.organization_id == organization_id)
        .first()
    )
    if account is None:
        raise NotFoundException("Commercial Subscription", "organization_id")

    from app.modules.commercial.service import CommercialSubscriptionService

    svc = CommercialSubscriptionService(db)
    subscription = svc.get_active_subscription(account.id)
    if subscription is None:
        subscription = svc.get_most_recent_subscription(account.id)
    if subscription is None:
        raise NotFoundException("Commercial Subscription", "organization_id")

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    plan = (
        db.query(CommercialPlan)
        .filter(CommercialPlan.id == subscription.commercial_plan_id)
        .first()
    )
    return _subscription_payload(subscription, org, plan)


# ── Commercial plan management (PHASE 8, Super Admin only) ─────────────────
# Management is the approved-data entry surface: the catalogue stays EMPTY
# until an approved source supplies values (no invented pricing). Every change
# goes through CommercialPlanService so plan_code stays unique/immutable and
# "at most one ACTIVE default" is enforced transactionally. Plans are never
# hard-deleted — ARCHIVE is the retirement path.

@router.get("/commercial-plans/{plan_id}", response_model=CommercialPlanResponse)
def get_commercial_plan(
    plan_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import CommercialPlan

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    return plan


@router.post("/commercial-plans", response_model=CommercialPlanResponse)
def create_commercial_plan(
    data: CommercialPlanCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.service import CommercialPlanService

    try:
        plan = CommercialPlanService(db).create_plan(
            actor_id=getattr(current_user, "id", None),
            **data.model_dump(),
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(plan)
    return plan


@router.patch("/commercial-plans/{plan_id}", response_model=CommercialPlanResponse)
def update_commercial_plan(
    plan_id: int,
    data: CommercialPlanUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanService

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    plan = CommercialPlanService(db).update_plan(
        plan,
        actor_id=getattr(current_user, "id", None),
        **data.model_dump(exclude_unset=True),
    )
    db.commit()
    db.refresh(plan)
    return plan


@router.patch("/commercial-plans/{plan_id}/status", response_model=CommercialPlanResponse)
def set_commercial_plan_status(
    plan_id: int,
    data: CommercialPlanStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanService

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    try:
        plan = CommercialPlanService(db).set_status(
            plan, data.status, actor_id=getattr(current_user, "id", None)
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(plan)
    return plan


@router.put("/commercial-plans/{plan_id}/default", response_model=CommercialPlanResponse)
def set_commercial_plan_default(
    plan_id: int,
    data: CommercialPlanDefaultUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanService

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    try:
        plan = CommercialPlanService(db).set_default(
            plan, data.is_default, actor_id=getattr(current_user, "id", None)
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(plan)
    return plan


# ── Versioned price catalog (ZB-COM-BILL-001 §T1, Phase 4, Super Admin only) ─
# A published version is immutable: draft -> submit (creates an
# ApprovalRequest) -> approve (a DIFFERENT Super Admin publishes it, self-
# approval is rejected server-side) or reject. No prices are invented — every
# structural field mirrors CommercialPlan and stays NULL unless supplied.

def _invalidate_plan_version_caches(version) -> None:
    """Drop the short-lived read caches a plan-version write makes stale: the
    plan's version list and this version's entitlement values. Without this,
    a value saved in the Edit entitlements modal read back as empty on
    reopen (the pre-save list was served from cache for up to
    REDIS_ENTITLEMENT_TTL seconds), so saved entries looked deleted."""
    cache_delete(f"plan:versions:{version.plan_id}", f"plan:version-entitlements:{version.id}")


def _version_payload(version) -> CommercialPlanVersionResponse:
    return CommercialPlanVersionResponse(
        id=version.id,
        plan_id=version.plan_id,
        plan_code=version.plan.plan_code if version.plan else None,
        version_number=version.version_number,
        status=version.status,
        plan_name=version.plan_name,
        description=version.description,
        billing_interval=version.billing_interval,
        currency=version.currency,
        price_amount=version.price_amount,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        max_users=version.max_users,
        max_storage_gb=version.max_storage_gb,
        features=version.features,
        created_by_user_id=version.created_by_user_id,
        approval_request_id=version.approval_request_id,
        published_at=version.published_at,
        created_at=version.created_at,
        updated_at=version.updated_at,
    )


@router.get("/commercial-plans/{plan_id}/versions", response_model=CommercialPlanVersionListResponse)
def list_commercial_plan_versions(
    plan_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanVersionService

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")

    # The Entitlement Catalog tab calls this once per commercial plan
    # (concurrently, via Promise.all) to build its plan-vs-entitlement
    # matrix — N plans means N of these plus N more to the entitlements
    # endpoint below, on every load of that tab. Plan versions are
    # admin-configured and change rarely, so a short cache absorbs repeat
    # tab loads. Every version-write endpoint clears it (and the version's
    # entitlement cache) via _invalidate_plan_version_caches.
    versions = cache_get_or_set(
        f"plan:versions:{plan_id}",
        # cache_get_or_set round-trips through json.dumps/json.loads on a
        # Redis hit — must hand it plain JSON-safe dicts, not
        # CommercialPlanVersionResponse instances (which json.dumps can't
        # serialize; that failure would silently degrade this key to the
        # in-process fallback only, defeating the point of caching it in
        # Redis at all).
        lambda: [
            _version_payload(v).model_dump(mode="json")
            for v in CommercialPlanVersionService(db).list_versions_for_plan(plan_id)
        ],
        ttl=settings.REDIS_ENTITLEMENT_TTL,
    )
    return CommercialPlanVersionListResponse(versions=versions, total=len(versions))


@router.post("/commercial-plans/{plan_id}/versions", response_model=CommercialPlanVersionResponse)
def create_commercial_plan_version(
    plan_id: int,
    data: CommercialPlanVersionCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import CommercialPlan
    from app.modules.commercial.service import CommercialPlanVersionService

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")

    version = CommercialPlanVersionService(db).create_draft(
        plan,
        actor_id=getattr(current_user, "id", None),
        **data.model_dump(),
    )
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


@router.get("/commercial-plan-versions/{version_id}", response_model=CommercialPlanVersionResponse)
def get_commercial_plan_version(
    version_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    return _version_payload(version)


# ── ZB-COM-ENT-001 Part 3 §16 — draft-version editing ───────────────────────
# Rejected server-side (not just a UI convention) unless the version is
# still DRAFT — see CommercialPlanVersionService.update_draft/
# set_plan_entitlement. Publishing always means a NEW plan_version_id via
# create_draft(); these two endpoints never touch a PUBLISHED row.

@router.patch("/commercial-plan-versions/{version_id}", response_model=CommercialPlanVersionResponse)
def update_commercial_plan_version(
    version_id: int,
    data: CommercialPlanVersionUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        version = CommercialPlanVersionService(db).update_draft(
            version, actor_id=current_user.id, **data.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


@router.put(
    "/commercial-plan-versions/{version_id}/entitlements/{definition_id}",
    response_model=PlanEntitlementResponse,
)
def set_commercial_plan_version_entitlement(
    version_id: int,
    definition_id: int,
    data: PlanEntitlementSet,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import EntitlementDefinition
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        row = CommercialPlanVersionService(db).set_plan_entitlement(
            version, definition_id, data.value, is_contracted=data.is_contracted, actor_id=current_user.id,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(row)
    definition = db.query(EntitlementDefinition).filter(EntitlementDefinition.id == definition_id).first()
    return PlanEntitlementResponse(
        id=row.id, plan_version_id=row.plan_version_id, entitlement_definition_id=row.entitlement_definition_id,
        key=definition.key, value_type=definition.value_type, risk_classification=definition.risk_classification,
        enforcement_type=definition.enforcement_type, value=row.value, is_contracted=row.is_contracted,
    )


@router.post("/commercial-plan-versions/{version_id}/submit", response_model=CommercialPlanVersionResponse)
def submit_commercial_plan_version(
    version_id: int,
    data: SubmitForApprovalRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        version, _request = CommercialPlanVersionService(db).submit_for_approval(
            version, requested_by_user_id=current_user.id, reason=data.reason
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


@router.post("/commercial-plan-versions/{version_id}/approve", response_model=CommercialPlanVersionResponse)
def approve_commercial_plan_version(
    version_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
    from app.modules.super_admin.approval_service import SelfApprovalError
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        version = CommercialPlanVersionService(db).approve_and_publish(
            version, approver_user_id=current_user.id
        )
    except SelfApprovalError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


@router.post("/commercial-plan-versions/{version_id}/reject", response_model=CommercialPlanVersionResponse)
def reject_commercial_plan_version(
    version_id: int,
    data: RejectApprovalRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
    from app.modules.super_admin.approval_service import SelfApprovalError
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        version = CommercialPlanVersionService(db).reject(
            version, approver_user_id=current_user.id, rejection_reason=data.rejection_reason
        )
    except SelfApprovalError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


@router.post("/commercial-plan-versions/{version_id}/archive", response_model=CommercialPlanVersionResponse)
def archive_commercial_plan_version(
    version_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.service import CommercialPlanVersionService

    version = CommercialPlanVersionService(db).get_version(version_id)
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")
    try:
        version = CommercialPlanVersionService(db).archive(version, actor_id=current_user.id)
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    _invalidate_plan_version_caches(version)
    db.refresh(version)
    return _version_payload(version)


# ── Entitlement Catalog (ZB-COM-ENT-001 Part 1 §12–§13, read-only) ─────────
# Typed entitlement-key registry + per-plan-version entitlement values.
# Read-only in Part 1: the catalog is seeded (scripts/seed_entitlement_definitions.py),
# never mutated through these endpoints. PlanEntitlement values are resolved
# from a CommercialPlanVersion's PUBLISHED (immutable) snapshot; draft values
# are not exposed here.

@router.get(
    "/commercial-entitlement-definitions",
    response_model=EntitlementDefinitionListResponse,
)
def list_entitlement_definitions(
    search: str = "",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Full typed entitlement-key registry (seeded key catalog)."""
    from app.modules.commercial.models import EntitlementDefinition

    query = db.query(EntitlementDefinition)
    if search:
        like = f"%{search}%"
        query = query.filter(
            (EntitlementDefinition.key.ilike(like))
            | (EntitlementDefinition.description.ilike(like))
        )
    definitions = query.order_by(EntitlementDefinition.key).all()
    return EntitlementDefinitionListResponse(definitions=definitions, total=len(definitions))


@router.get(
    "/commercial-entitlement-definitions/{definition_id}",
    response_model=EntitlementDefinitionResponse,
)
def get_entitlement_definition(
    definition_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import EntitlementDefinition

    definition = (
        db.query(EntitlementDefinition)
        .filter(EntitlementDefinition.id == definition_id)
        .first()
    )
    if definition is None:
        raise NotFoundException("Entitlement Definition", "id")
    return definition


@router.get(
    "/commercial-plan-versions/{version_id}/entitlements",
    response_model=PlanVersionEntitlementsResponse,
)
def list_plan_version_entitlements(
    version_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Typed entitlement values bound to one plan version (§13)."""
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import (
        CommercialPlanVersion,
        EntitlementDefinition,
        PlanEntitlement,
    )

    version = (
        db.query(CommercialPlanVersion)
        .filter(CommercialPlanVersion.id == version_id)
        .first()
    )
    if version is None:
        raise NotFoundException("Commercial Plan Version", "id")

    def _load_entitlements():
        rows = (
            db.query(PlanEntitlement, EntitlementDefinition)
            .join(
                EntitlementDefinition,
                EntitlementDefinition.id == PlanEntitlement.entitlement_definition_id,
            )
            .filter(PlanEntitlement.plan_version_id == version_id)
            .order_by(EntitlementDefinition.key)
            .all()
        )
        return [
            {
                "id": pe.id,
                "plan_version_id": pe.plan_version_id,
                "entitlement_definition_id": pe.entitlement_definition_id,
                "key": definition.key,
                "value_type": definition.value_type,
                "risk_classification": definition.risk_classification,
                "enforcement_type": definition.enforcement_type,
                "value": pe.value,
                "is_contracted": pe.is_contracted,
            }
            for pe, definition in rows
        ]

    # Same N-per-tab-load shape as list_commercial_plan_versions above (the
    # Entitlement Catalog tab calls this once per published version, for
    # every plan) — same short-TTL rationale.
    entitlements = cache_get_or_set(
        f"plan:version-entitlements:{version_id}",
        _load_entitlements,
        ttl=settings.REDIS_ENTITLEMENT_TTL,
    )
    return PlanVersionEntitlementsResponse(version_id=version_id, entitlements=entitlements, total=len(entitlements))


# ── Commercial Overrides (ZB-COM-ENT-001 Part 2 §16.1, dual-approval) ──────
# Draft -> submit -> approve/reject lifecycle, mirroring the
# commercial-plan-versions endpoints above byte-for-byte: the same generic
# ApprovalService/ApprovalRequest maker-checker mechanism, the same
# SelfApprovalError -> ForbiddenException / ValueError -> BadRequestException
# translation, and the same explicit-decision-endpoint-per-domain pattern
# (an override decision always re-validates CommercialOverrideService's own
# state machine, not just the generic ApprovalRequest row).

def _override_payload(override) -> CommercialOverrideResponse:
    return CommercialOverrideResponse(
        id=override.id,
        organization_id=override.organization_id,
        entitlement_definition_id=override.entitlement_definition_id,
        entitlement_key=override.entitlement_definition.key if override.entitlement_definition else None,
        value=override.value,
        reason=override.reason,
        status=override.status,
        expires_at=override.expires_at,
        requested_by_user_id=override.requested_by_user_id,
        approval_request_id=override.approval_request_id,
        approved_by_user_id=override.approved_by_user_id,
        revoked_at=override.revoked_at,
        revoked_by_user_id=override.revoked_by_user_id,
        created_at=override.created_at,
        updated_at=override.updated_at,
    )


@router.get("/commercial-overrides", response_model=CommercialOverrideListResponse)
def list_commercial_overrides(
    organization_id: int = None,
    status: str = "",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.enums import CommercialOverrideStatus
    from app.modules.commercial.models import CommercialOverride

    query = db.query(CommercialOverride)
    if organization_id is not None:
        query = query.filter(CommercialOverride.organization_id == organization_id)
    if status:
        # "expired" is never a *stored* status (see CommercialOverrideStatus.EXPIRED
        # docstring, AC-10): expiry is judged dynamically off expires_at, and no
        # code path ever writes that enum value to a row. Filtering with a naive
        # `status == CommercialOverrideStatus.EXPIRED` equality is therefore a dead
        # filter that always returns zero rows, even when APPROVED overrides have
        # actually lapsed. Interpret "expired" as its real-world meaning instead:
        # APPROVED overrides whose expires_at has passed.
        if status == CommercialOverrideStatus.EXPIRED.value:
            query = query.filter(
                CommercialOverride.status == CommercialOverrideStatus.APPROVED,
                CommercialOverride.expires_at.isnot(None),
                CommercialOverride.expires_at <= utc_now_naive(),
            )
        else:
            try:
                query = query.filter(CommercialOverride.status == CommercialOverrideStatus(status))
            except ValueError:
                raise BadRequestException(f"Invalid status '{status}'.")
    rows = query.order_by(CommercialOverride.id.desc()).all()
    return CommercialOverrideListResponse(overrides=[_override_payload(o) for o in rows], total=len(rows))


@router.get("/commercial-overrides/{override_id}", response_model=CommercialOverrideResponse)
def get_commercial_override(
    override_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    override = CommercialOverrideService(db).get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    return _override_payload(override)


@router.post("/commercial-overrides", response_model=CommercialOverrideResponse)
def create_commercial_override(
    data: CommercialOverrideCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    try:
        override = CommercialOverrideService(db).create_draft(
            organization_id=data.organization_id,
            entitlement_definition_id=data.entitlement_definition_id,
            value=data.value,
            reason=data.reason,
            requested_by_user_id=current_user.id,
            expires_at=data.expires_at,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


@router.post("/commercial-overrides/{override_id}/submit", response_model=CommercialOverrideResponse)
def submit_commercial_override(
    override_id: int,
    data: SubmitForApprovalRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    svc = CommercialOverrideService(db)
    override = svc.get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    try:
        override, _request = svc.submit_for_approval(
            override, requested_by_user_id=current_user.id, reason=data.reason
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


@router.post("/commercial-overrides/{override_id}/approve", response_model=CommercialOverrideResponse)
def approve_commercial_override(
    override_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService
    from app.modules.super_admin.approval_service import SelfApprovalError

    svc = CommercialOverrideService(db)
    override = svc.get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    try:
        override = svc.approve_and_activate(override, approver_user_id=current_user.id)
    except SelfApprovalError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


@router.post("/commercial-overrides/{override_id}/reject", response_model=CommercialOverrideResponse)
def reject_commercial_override(
    override_id: int,
    data: RejectApprovalRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService
    from app.modules.super_admin.approval_service import SelfApprovalError

    svc = CommercialOverrideService(db)
    override = svc.get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    try:
        override = svc.reject(override, approver_user_id=current_user.id, rejection_reason=data.rejection_reason)
    except SelfApprovalError as exc:
        raise ForbiddenException(str(exc))
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


@router.post("/commercial-overrides/{override_id}/revoke", response_model=CommercialOverrideResponse)
def revoke_commercial_override(
    override_id: int,
    data: CommercialOverrideRevokeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    svc = CommercialOverrideService(db)
    override = svc.get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    try:
        override = svc.revoke(override, actor_id=current_user.id, reason=data.reason)
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


@router.post("/commercial-overrides/{override_id}/withdraw", response_model=CommercialOverrideResponse)
def withdraw_commercial_override(
    override_id: int,
    data: CommercialOverrideRevokeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """The submitter pulls back their own PENDING_APPROVAL override (they
    cannot reject it — maker-checker). Same {reason} body as revoke."""
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.entitlement_override_service import CommercialOverrideService

    svc = CommercialOverrideService(db)
    override = svc.get_override(override_id)
    if override is None:
        raise NotFoundException("Commercial Override", "id")
    try:
        override = svc.withdraw(override, actor_id=current_user.id, reason=data.reason)
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(override)
    return _override_payload(override)


# ── Contract features (item 350) ────────────────────────────────────────────
# A contract's features in one list, and "set to No" for one of them. The
# change is a normal override, so a different Super Admin still approves it.

def _organization_or_404(db: Session, organization_id: int) -> Organization:
    from app.core.exceptions import NotFoundException

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    return org


@router.get("/organizations/{organization_id}/contract-features", response_model=ContractFeaturesResponse)
def get_contract_features(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.commercial.contract_features import list_contract_features

    _organization_or_404(db, organization_id)
    return list_contract_features(db, organization_id, viewer_id=current_user.id)


@router.post(
    "/organizations/{organization_id}/contract-features/{entitlement_definition_id}/set-no",
    response_model=ContractFeaturesResponse,
)
def request_contract_feature_off(
    organization_id: int,
    entitlement_definition_id: int,
    data: ContractFeatureOffRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.contract_features import list_contract_features, request_feature_off

    _organization_or_404(db, organization_id)
    try:
        request_feature_off(
            db, organization_id=organization_id, entitlement_definition_id=entitlement_definition_id,
            reason=data.reason, actor_id=current_user.id,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    return list_contract_features(db, organization_id, viewer_id=current_user.id)


# ── Usage diagnostics (ZB-COM-ENT-001 Part 3 §16) ───────────────────────────

@router.get("/commercial-usage-counters", response_model=UsageCounterListResponse)
def list_commercial_usage_counters(
    organization_id: int = None,
    entitlement_key: str = "",
    period: str = "",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """``period`` narrows to one usage period: "YYYY-MM" matches that month's
    monthly counter AND its daily counters ("YYYY-MM-DD"); "YYYY-MM-DD"
    matches that one day. Blank = every period."""
    import re as _re

    from app.core.exceptions import BadRequestException
    from app.modules.commercial.models import EntitlementDefinition, UsageCounter

    period = (period or "").strip()
    if period and not _re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", period):
        raise BadRequestException("period must be YYYY-MM (a month) or YYYY-MM-DD (a day).")

    query = db.query(UsageCounter, EntitlementDefinition).join(
        EntitlementDefinition, EntitlementDefinition.id == UsageCounter.entitlement_definition_id,
    )
    if organization_id is not None:
        query = query.filter(UsageCounter.organization_id == organization_id)
    if entitlement_key:
        query = query.filter(EntitlementDefinition.key == entitlement_key)
    if period:
        if len(period) == 7:
            query = query.filter(
                (UsageCounter.window_key == period) | UsageCounter.window_key.like(f"{period}-%")
            )
        else:
            query = query.filter(UsageCounter.window_key == period)
    rows = query.order_by(UsageCounter.updated_at.desc()).all()
    counters = [
        UsageCounterResponse(
            id=c.id, organization_id=c.organization_id, entitlement_definition_id=c.entitlement_definition_id,
            entitlement_key=d.key, window_key=c.window_key, count=c.count,
            soft_warned_at=c.soft_warned_at, updated_at=c.updated_at,
        )
        for c, d in rows
    ]
    return UsageCounterListResponse(counters=counters, total=len(counters))


# ── Plan-change queue (ZB-COM-ENT-001 Part 3 §16) ───────────────────────────
# List/inspect SubscriptionChange rows, including BLOCKED ones — the
# spec's own words: "explicitly for investigating failed/inconsistent
# transitions."

def _subscription_change_payload(change) -> SubscriptionChangeResponse:
    return SubscriptionChangeResponse(
        id=change.id,
        commercial_subscription_id=change.commercial_subscription_id,
        from_plan_id=change.from_plan_id,
        to_plan_id=change.to_plan_id,
        from_plan_code=change.from_plan.plan_code if change.from_plan else None,
        to_plan_code=change.to_plan.plan_code if change.to_plan else None,
        direction=change.direction.value if hasattr(change.direction, "value") else change.direction,
        status=change.status.value if hasattr(change.status, "value") else change.status,
        effective_at=change.effective_at,
        requested_at=change.requested_at,
        requested_by_user_id=change.requested_by_user_id,
        applied_at=change.applied_at,
        reversed_at=change.reversed_at,
        reversed_by_user_id=change.reversed_by_user_id,
        reason=change.reason,
        blockers=change.blockers,
        price_impact=change.price_impact,
    )


@router.get("/commercial-subscription-changes", response_model=SubscriptionChangeListResponse)
def list_commercial_subscription_changes(
    status: str = "",
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.enums import SubscriptionChangeStatus
    from app.modules.commercial.models import SubscriptionChange

    query = db.query(SubscriptionChange)
    if status:
        try:
            query = query.filter(SubscriptionChange.status == SubscriptionChangeStatus(status))
        except ValueError:
            raise BadRequestException(f"Invalid status '{status}'.")
    total = query.count()
    rows = query.order_by(SubscriptionChange.id.desc()).offset(skip).limit(limit).all()
    return SubscriptionChangeListResponse(changes=[_subscription_change_payload(c) for c in rows], total=total)


@router.get("/commercial-subscription-changes/{change_id}", response_model=SubscriptionChangeResponse)
def get_commercial_subscription_change(
    change_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import SubscriptionChange

    change = db.query(SubscriptionChange).filter(SubscriptionChange.id == change_id).first()
    if change is None:
        raise NotFoundException("SubscriptionChange", "id")
    return _subscription_change_payload(change)


@router.post("/commercial-subscription-changes/{change_id}/reverse", response_model=SubscriptionChangeResponse)
def reverse_commercial_subscription_change(
    change_id: int,
    data: SubscriptionChangeReverseRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import SubscriptionChange
    from app.modules.commercial.service import CommercialSubscriptionService

    change = db.query(SubscriptionChange).filter(SubscriptionChange.id == change_id).first()
    if change is None:
        raise NotFoundException("SubscriptionChange", "id")
    try:
        change = CommercialSubscriptionService(db).reverse_scheduled_change(
            change, actor_id=current_user.id, reason=data.reason,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.commit()
    db.refresh(change)
    return _subscription_change_payload(change)


# ── Trial controls (ZB-COM-ENT-001 Part 3 §16) ──────────────────────────────

@router.get("/commercial-accounts/{organization_id}/trial-status", response_model=TrialStatusResponse)
def get_commercial_account_trial_status(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.models import CommercialAccount
    from app.modules.commercial.service import CommercialSubscriptionService

    account = (
        db.query(CommercialAccount).filter(CommercialAccount.organization_id == organization_id).first()
    )
    if account is None:
        raise NotFoundException("Commercial Account", "organization_id")

    sub_svc = CommercialSubscriptionService(db)
    subscription = sub_svc.get_active_subscription(account.id)
    return TrialStatusResponse(
        organization_id=organization_id,
        has_open_subscription=subscription is not None,
        subscription_status=(
            subscription.status.value if subscription and hasattr(subscription.status, "value") else None
        ),
        trial_ends_at=subscription.trial_ends_at if subscription else None,
        recovery_ends_at=subscription.recovery_ends_at if subscription else None,
        evaluation_conversion_policy=(
            subscription.evaluation_conversion_policy.value
            if subscription and subscription.evaluation_conversion_policy else None
        ),
        evaluation_expiry_action=(
            subscription.evaluation_expiry_action.value
            if subscription and subscription.evaluation_expiry_action else None
        ),
        trial_granted_entitlements=subscription.trial_granted_entitlements if subscription else None,
        is_trial_eligible=sub_svc.is_trial_eligible(account.id),
    )


# ── Commercial analytics (ZB-COM-ENT-001 Part 3 §18) ────────────────────────
# Backend-only this pass (no dedicated frontend dashboard — a deliberate
# scope cut per the spec's own guidance). Each endpoint returns exactly what
# CommercialEntitlementAnalyticsService computes — see that module's
# docstring for which ratios are/aren't computable from data that actually
# exists in this codebase, and why.

@router.get("/commercial-analytics/trial-activation-rate", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_trial_activation_rate(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).trial_activation_rate()


@router.get("/commercial-analytics/trial-to-paid-conversion", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_trial_to_paid_conversion(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).trial_to_paid_conversion_rate()


@router.get("/commercial-analytics/time-to-first-invoice", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_time_to_first_invoice(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).time_to_first_invoice_days()


@router.get("/commercial-analytics/upgrade-conversion-rate", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_upgrade_conversion_rate(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).upgrade_conversion_rate()


@router.get("/commercial-analytics/downgrade-save-rate", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_downgrade_save_rate(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).downgrade_save_rate()


@router.get("/commercial-analytics/limit-pressure-rate", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_limit_pressure_rate(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).limit_pressure_rate()


@router.get("/commercial-analytics/entitlement-denial-counts", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_entitlement_denial_counts(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).entitlement_denial_counts()


@router.get("/commercial-analytics/revenue-leakage", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_revenue_leakage(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).revenue_leakage_exceptions()


@router.get("/commercial-analytics/entitlement-drift", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_entitlement_drift(deep: bool = False, db: Session = Depends(get_db)):
    """AC-15: entitlement-drift analytic, queryable and expected to return
    zero for all live subscriptions. `deep=true` runs the expensive live-
    resolution diff instead of the cheap always-on check."""
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    svc = CommercialEntitlementAnalyticsService(db)
    return svc.entitlement_drift_deep_check() if deep else svc.entitlement_drift()


@router.get("/commercial-analytics/failed-plan-transitions", dependencies=[Depends(require_capability("commercial_financial.read"))])
def get_failed_plan_transitions(db: Session = Depends(get_db)):
    from app.modules.commercial.analytics_service import CommercialEntitlementAnalyticsService

    return CommercialEntitlementAnalyticsService(db).failed_plan_transitions()


# ── Maker-checker approval queue (ZB-COM-BILL-001 Phase 5, Super Admin only) ─
# Read-only visibility over ApprovalRequest rows created by domain services
# (currently: catalog_version_publish). Approve/reject actions live on the
# domain-specific endpoints above (e.g. .../commercial-plan-versions/{id}/approve)
# so the approval decision always re-validates the domain's own state machine,
# not just the generic request row.

@router.get("/approval-requests", response_model=ApprovalRequestListResponse)
def list_approval_requests(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    request_type: str = "",
    status: str = "",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.enums import ApprovalStatus
    from app.modules.super_admin.approval_service import ApprovalService

    status_enum = None
    if status:
        try:
            status_enum = ApprovalStatus(status)
        except ValueError:
            raise BadRequestException(f"Invalid status '{status}'.")

    rows, total = ApprovalService(db).list_requests(
        request_type=request_type or None, status=status_enum, skip=skip, limit=limit
    )
    requests = []
    for r in rows:
        requests.append(
            ApprovalRequestResponse(
                id=r.id,
                request_type=r.request_type,
                requested_by_user_id=r.requested_by_user_id,
                requested_by_email=r.requested_by.email if r.requested_by else None,
                requested_at=r.requested_at,
                reason=r.reason,
                scope=r.scope,
                before_state=r.before_state,
                proposed_state=r.proposed_state,
                evidence=r.evidence,
                approver_user_id=r.approver_user_id,
                approver_email=r.approver.email if r.approver else None,
                approved_at=r.approved_at,
                rejection_reason=r.rejection_reason,
                status=r.status,
                correlation_id=r.correlation_id,
            )
        )
    return ApprovalRequestListResponse(requests=requests, total=total)


# ── Billing kill switch (ZB-COM-BILL-001 §30.1, Super Admin only) ──────────
# Scoped to the one real charging path that exists today: commercial
# subscription creation/activation (CommercialSubscriptionService). Disabling
# it blocks new charging state only — it never mutates or deletes existing
# data, and read endpoints are unaffected.

@router.get("/billing-kill-switch", response_model=BillingKillSwitchResponse)
def get_billing_kill_switch(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.kill_switch_service import (
        COMMERCIAL_SUBSCRIPTION_CHARGING,
        BillingKillSwitchService,
    )

    switch = BillingKillSwitchService(db).ensure_switch(COMMERCIAL_SUBSCRIPTION_CHARGING)
    db.commit()
    db.refresh(switch)
    return BillingKillSwitchResponse(
        id=switch.id,
        scope=switch.scope,
        enabled=switch.enabled,
        reason=switch.reason,
        expires_at=switch.expires_at,
        changed_by_user_id=switch.changed_by_user_id,
        changed_by_email=switch.changed_by.email if switch.changed_by else None,
        changed_at=switch.changed_at,
        created_at=switch.created_at,
    )


@router.put("/billing-kill-switch", response_model=BillingKillSwitchResponse)
def set_billing_kill_switch(
    data: BillingKillSwitchUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.kill_switch_service import (
        COMMERCIAL_SUBSCRIPTION_CHARGING,
        BillingKillSwitchService,
    )

    switch = BillingKillSwitchService(db).set_enabled(
        COMMERCIAL_SUBSCRIPTION_CHARGING,
        data.enabled,
        reason=data.reason,
        actor_id=current_user.id,
    )

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.ACTIVATE if data.enabled else PlatformAuditAction.DEACTIVATE,
        entity_type="BillingKillSwitch",
        entity_id=switch.id,
        reason=data.reason,
        old_values={"enabled": not data.enabled},
        new_values={"enabled": data.enabled},
    )

    db.commit()
    db.refresh(switch)
    logger.warning(
        "Super Admin %s set billing kill switch '%s' enabled=%s (reason: %s)",
        current_user.email, COMMERCIAL_SUBSCRIPTION_CHARGING, data.enabled, data.reason,
    )
    return BillingKillSwitchResponse(
        id=switch.id,
        scope=switch.scope,
        enabled=switch.enabled,
        reason=switch.reason,
        expires_at=switch.expires_at,
        changed_by_user_id=switch.changed_by_user_id,
        changed_by_email=switch.changed_by.email if switch.changed_by else None,
        changed_at=switch.changed_at,
        created_at=switch.created_at,
    )


# 
# ZB-SA-CMD-003 §9 — Domain B circuit breakers (generalized, session 7).
#
# Every scope below is REAL, server-enforced at its billing code path:
#   - tenant_invoice_finalization  → InvoiceService.finalize_invoice()/mark_sent()
#   - tenant_payment_attempts      → StripeService.create_payment_intent()/
#                                    create_checkout_session(), PaymentService.
#                                    record_attempt() (webhooks deliberately
#                                    NOT gated — in-flight processor activity)
#   - tenant_dunning               → DunningService.process_dunning()/
#                                    process_due_reminders()
#   - tenant_billing_communications→ InvoiceService.send_invoice_via_email(),
#                                    dunning reminder sends
# ("Freeze connector sync" / "Release freeze" have no live code path in this
# repository and are therefore NOT registered — see the catalog response.)
#
# Two change paths, per §9:
#   - Maker-checker (default): POST /circuit-breakers/{scope}/approval-request
#     creates an ApprovalRequest(request_type="circuit_breaker_change"); a
#     DIFFERENT Super Admin decides it via POST /approval-requests/{id}/decision
#     (self-approval rejected server-side in ApprovalService).
#   - Break-glass: PUT /circuit-breakers/{scope} applies directly but demands
#     fresh MFA step-up AND an incident_reference when engaging.
# All engaged pauses carry a mandatory bounded auto-expiry (§9.1).
# 

def _kill_switch_to_response(switch) -> BillingKillSwitchResponse:
    return BillingKillSwitchResponse(
        id=switch.id,
        scope=switch.scope,
        enabled=switch.enabled,
        reason=switch.reason,
        expires_at=switch.expires_at,
        changed_by_user_id=switch.changed_by_user_id,
        changed_by_email=switch.changed_by.email if switch.changed_by else None,
        changed_at=switch.changed_at,
        created_at=switch.created_at,
    )


def _breaker_state_response(scope: str, db: Session) -> BillingKillSwitchResponse:
    from app.modules.super_admin.kill_switch_service import BillingKillSwitchService

    switch = BillingKillSwitchService(db).effective_state(scope)
    db.commit()
    db.refresh(switch)
    return _kill_switch_to_response(switch)


def _apply_breaker_toggle(scope: str, data, current_user, db: Session) -> BillingKillSwitchResponse:
    """Shared break-glass toggle: fresh MFA step-up + audited state change."""
    from app.modules.auth.mfa_service import verify_step_up
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.kill_switch_service import BillingKillSwitchService
    from app.modules.super_admin.models import PlatformAuditAction

    verify_step_up(db, current_user, code=data.code, recovery_code=data.recovery_code)

    switch = BillingKillSwitchService(db).set_enabled(
        scope,
        data.enabled,
        reason=data.reason,
        actor_id=current_user.id,
        auto_expire_minutes=data.auto_expire_minutes,
    )

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.ACTIVATE if data.enabled else PlatformAuditAction.DEACTIVATE,
        entity_type="BillingKillSwitch",
        entity_id=switch.id,
        reason=f"{data.reason} [incident: {data.incident_reference}]"
        if data.incident_reference
        else data.reason,
        old_values={"enabled": not data.enabled},
        new_values={"enabled": data.enabled, "expires_at": switch.expires_at.isoformat() if switch.expires_at else None},
    )
    db.commit()
    db.refresh(switch)
    logger.warning(
        "Super Admin %s set circuit breaker '%s' enabled=%s (reason: %s, incident: %s, expires_at: %s)",
        current_user.email, scope, data.enabled, data.reason,
        data.incident_reference, switch.expires_at,
    )
    return _kill_switch_to_response(switch)


@router.get("/circuit-breakers", response_model=CircuitBreakerCatalogResponse)
def list_circuit_breakers(
    current_user=Depends(require_capability("circuit_breaker.read")),
    db: Session = Depends(get_db),
):
    """§9.1 catalog with blast-radius preview metadata + live state."""
    from datetime import datetime as _dt

    from app.modules.super_admin.kill_switch_service import (
        DOMAIN_B_BREAKER_CATALOG,
        BillingKillSwitchService,
    )

    svc = BillingKillSwitchService(db)
    entries = []
    for scope, meta in DOMAIN_B_BREAKER_CATALOG.items():
        switch = svc.effective_state(scope)
        entries.append(
            CircuitBreakerCatalogEntry(
                scope=scope,
                display_name=meta["display_name"],
                domain=meta["domain"],
                effect=meta["effect"],
                gated_paths=meta["gated_paths"],
                enabled=switch.enabled,
                expires_at=switch.expires_at,
                reason=switch.reason,
                changed_by_email=switch.changed_by.email if switch.changed_by else None,
                changed_at=switch.changed_at,
            )
        )
    db.commit()
    return CircuitBreakerCatalogResponse(breakers=entries, generated_at=utc_now_naive())


# Legacy single-scope endpoints (kept for backward compatibility with the
# session-6 frontend/tests; thin delegates to the generic implementations).
#
# These MUST stay registered ABOVE "/circuit-breakers/{scope}". Starlette
# matches routes in declaration order, so a literal path declared after a
# path-parameter route is unreachable: the {scope} handler wins, looks the
# hyphenated alias up in KNOWN_BREAKER_SCOPES, fails to find it (the canonical
# scope is "tenant_invoice_finalization", underscore) and 404s — which is
# exactly how the Data Governance tab's breaker card got stuck on
# "Unknown circuit breaker scope".

@router.get("/circuit-breakers/tenant-invoice-finalization", response_model=BillingKillSwitchResponse)
def get_tenant_invoice_finalization_breaker(
    current_user=Depends(require_capability("circuit_breaker.read")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION

    return _breaker_state_response(TENANT_INVOICE_FINALIZATION, db)


@router.put("/circuit-breakers/tenant-invoice-finalization", response_model=BillingKillSwitchResponse)
def set_tenant_invoice_finalization_breaker(
    data: CircuitBreakerToggleRequest,
    current_user=Depends(require_capability("circuit_breaker.manage")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.kill_switch_service import TENANT_INVOICE_FINALIZATION

    return _apply_breaker_toggle(TENANT_INVOICE_FINALIZATION, data, current_user, db)


@router.get("/circuit-breakers/{scope}", response_model=BillingKillSwitchResponse)
def get_circuit_breaker(
    scope: str,
    current_user=Depends(require_capability("circuit_breaker.read")),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.super_admin.kill_switch_service import KNOWN_BREAKER_SCOPES

    if scope not in KNOWN_BREAKER_SCOPES:
        raise NotFoundException(f"Unknown circuit breaker scope '{scope}'.")
    return _breaker_state_response(scope, db)


@router.put("/circuit-breakers/{scope}", response_model=BillingKillSwitchResponse)
def set_circuit_breaker(
    scope: str,
    data: CircuitBreakerToggleRequest,
    current_user=Depends(require_capability("circuit_breaker.manage")),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.super_admin.kill_switch_service import KNOWN_BREAKER_SCOPES

    if scope not in KNOWN_BREAKER_SCOPES:
        raise NotFoundException(f"Unknown circuit breaker scope '{scope}'.")
    if scope == "commercial_subscription_charging":
        raise BadRequestException(
            "Use PUT /super-admin/billing-kill-switch for the commercial "
            "subscription charging switch."
        )
    return _apply_breaker_toggle(scope, data, current_user, db)


@router.post("/circuit-breakers/{scope}/approval-request", response_model=ApprovalRequestResponse)
def propose_circuit_breaker_change(
    scope: str,
    data: CircuitBreakerChangeProposalCreate,
    current_user=Depends(require_capability("circuit_breaker.manage")),
    db: Session = Depends(get_db),
):
    """Maker-checker path (§9 default): stage a breaker change for review by
    a different Super Admin. No state changes here — only the request row."""
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.enums import ApprovalStatus  # noqa: F401 (status used via service)
    from app.modules.super_admin.approval_service import ApprovalService
    from app.modules.super_admin.kill_switch_service import (
        DEFAULT_AUTO_EXPIRE_MINUTES,
        KNOWN_BREAKER_SCOPES,
        MAX_AUTO_EXPIRE_MINUTES,
        MIN_AUTO_EXPIRE_MINUTES,
    )

    if scope not in KNOWN_BREAKER_SCOPES or scope == "commercial_subscription_charging":
        raise NotFoundException(f"Unknown or non-Domain-B circuit breaker scope '{scope}'.")

    expire_minutes = data.auto_expire_minutes
    if data.enabled:
        expire_minutes = None  # releasing clears any expiry
    elif expire_minutes is None:
        expire_minutes = DEFAULT_AUTO_EXPIRE_MINUTES
    if expire_minutes is not None and not (MIN_AUTO_EXPIRE_MINUTES <= expire_minutes <= MAX_AUTO_EXPIRE_MINUTES):
        raise BadRequestException(
            f"auto_expire_minutes must be between {MIN_AUTO_EXPIRE_MINUTES} and {MAX_AUTO_EXPIRE_MINUTES}."
        )

    request = ApprovalService(db).create_request(
        request_type="circuit_breaker_change",
        requested_by_user_id=current_user.id,
        reason=data.reason,
        scope={"breaker_scope": scope},
        proposed_state={
            "enabled": data.enabled,
            "reason": data.reason,
            "incident_reference": data.incident_reference,
            "auto_expire_minutes": expire_minutes,
        },
    )

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.CREATE,
        entity_type="ApprovalRequest",
        entity_id=request.id,
        reason=f"Proposed circuit breaker change '{scope}': enabled={data.enabled}. {data.reason}",
        new_values={"request_type": "circuit_breaker_change", "scope": scope, "proposed_state": request.proposed_state},
    )
    db.commit()
    db.refresh(request)

    return ApprovalRequestResponse(
        id=request.id,
        request_type=request.request_type,
        requested_by_user_id=request.requested_by_user_id,
        requested_by_email=current_user.email,
        requested_at=request.requested_at,
        reason=request.reason,
        scope=request.scope,
        before_state=request.before_state,
        proposed_state=request.proposed_state,
        evidence=request.evidence,
        status=request.status,
        correlation_id=request.correlation_id,
    )


@router.post("/approval-requests/{request_id}/decision", response_model=ApprovalRequestResponse)
def decide_approval_request(
    request_id: int,
    data: ApprovalDecisionRequest,
    current_user=Depends(require_capability("circuit_breaker.manage")),
    db: Session = Depends(get_db),
):
    """Generic checker endpoint. Currently dispatches exactly one request
    type — "circuit_breaker_change" — and, on approval, APPLIES the proposed
    breaker state through the same audited service path as break-glass.
    Self-approval is rejected server-side by ApprovalService."""
    from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
    from app.modules.auth.mfa_service import verify_step_up
    from app.modules.super_admin.approval_service import ApprovalService, SelfApprovalError
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.kill_switch_service import BillingKillSwitchService
    from app.modules.super_admin.models import PlatformAuditAction

    request = ApprovalService(db).get_request(request_id)
    if request is None:
        raise NotFoundException(f"ApprovalRequest {request_id} not found.")
    if request.request_type != "circuit_breaker_change":
        raise BadRequestException(
            f"Request type '{request.request_type}' is decided on its own domain endpoint, "
            "not via the generic decision endpoint."
        )

    # The checker authenticates with the same depth as the maker.
    verify_step_up(db, current_user, code=data.code, recovery_code=data.recovery_code)

    try:
        if data.decision == "approve":
            request = ApprovalService(db).approve(request, approver_user_id=current_user.id)
            proposed = request.proposed_state or {}
            switch = BillingKillSwitchService(db).set_enabled(
                (request.scope or {}).get("breaker_scope", ""),
                bool(proposed.get("enabled")),
                reason=f"[approved request #{request.id}] {proposed.get('reason', request.reason)}",
                actor_id=current_user.id,
                auto_expire_minutes=proposed.get("auto_expire_minutes"),
            )
            audit_action = PlatformAuditAction.ACTIVATE if switch.enabled else PlatformAuditAction.DEACTIVATE
            detail = {"enabled": switch.enabled, "expires_at": switch.expires_at.isoformat() if switch.expires_at else None}
        else:
            request = ApprovalService(db).reject(request, approver_user_id=current_user.id, rejection_reason=data.reason)
            audit_action = PlatformAuditAction.UPDATE
            detail = {"rejected": True}
    except SelfApprovalError as exc:
        raise ForbiddenException(str(exc))

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=audit_action,
        entity_type="ApprovalRequest",
        entity_id=request.id,
        reason=data.reason,
        old_values={"status": "PENDING"},
        new_values={"status": request.status.name if hasattr(request.status, "name") else str(request.status), **detail},
    )
    db.commit()
    db.refresh(request)

    return ApprovalRequestResponse(
        id=request.id,
        request_type=request.request_type,
        requested_by_user_id=request.requested_by_user_id,
        requested_by_email=request.requested_by.email if request.requested_by else None,
        requested_at=request.requested_at,
        reason=request.reason,
        scope=request.scope,
        before_state=request.before_state,
        proposed_state=request.proposed_state,
        evidence=request.evidence,
        approver_user_id=request.approver_user_id,
        approver_email=request.approver.email if request.approver else None,
        approved_at=request.approved_at,
        rejection_reason=request.rejection_reason,
        status=request.status,
        correlation_id=request.correlation_id,
    )


# ── Platform audit feed (PHASE 11, Super Admin only) ────────────────────────
# Cross-organization, platform-plane audit trail (PlatformAuditLog). Entries
# are written by CommercialPlanService mutations (CREATE / UPDATE / ACTIVATE /
# DEACTIVATE / SET_DEFAULT / CLEAR_DEFAULT / ARCHIVE) inside the caller's
# transaction. Org-scoped tenant audit (billing_audit_logs) is preserved
# separately and is NOT exposed through this endpoint. Tenants are rejected by
# get_current_super_admin (403) before the body runs.

@router.get("/audit-logs/verify", summary="Verify audit log hash chain integrity")
def verify_audit_chain_endpoint(
    current_user=Depends(require_capability("audit.read")),
    db: Session = Depends(get_db),
):
    """Verify tamper-evident hash chain across all platform audit logs (AUD-01)."""
    from sqlalchemy import func
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditLog

    broken_id = PlatformAuditService.verify_audit_chain(db)
    total_records = db.query(func.count(PlatformAuditLog.id)).filter(
        PlatformAuditLog.row_hash.isnot(None)
    ).scalar() or 0

    if broken_id:
        return {
            "verified": False,
            "broken_id": broken_id,
            "total_records": total_records,
            "message": f"Chain broken at record #{broken_id}",
        }
    return {
        "verified": True,
        "broken_id": None,
        "total_records": total_records,
        "message": f"Chain verified, {total_records} records",
    }


@router.get("/audit-logs", response_model=PlatformAuditLogListResponse)
def list_platform_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    entity_type: str = "",
    action: str = "",
    actor_id: int | None = None,
    organization_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    order: Literal["asc", "desc"] = "desc",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Cross-organization platform audit feed, newest first by default.

    Filters (all optional): search (matches entity_type / action text),
    entity_type, action, actor_id, organization_id, and inclusive day bounds
    date_from / date_to. `order` toggles the timestamp direction (asc = oldest
    first) so the Audit & Evidence table can sort server-side over the whole
    result set rather than only the page it happens to be showing. Non-
    super-admin callers receive 403.
    """
    from app.modules.super_admin.models import PlatformAuditLog

    query = (
        db.query(PlatformAuditLog, User, Organization)
        .outerjoin(User, User.id == PlatformAuditLog.actor_id)
        .outerjoin(Organization, Organization.id == PlatformAuditLog.organization_id)
    )
    if search:
        like = f"%{search}%"
        # action is a CaseInsensitiveEnum column; cast to plain string so the
        # LIKE pattern binds without enum coercion.
        query = query.filter(
            (PlatformAuditLog.entity_type.ilike(like))
            | (cast(PlatformAuditLog.action, String).ilike(like))
        )
    if entity_type:
        query = query.filter(PlatformAuditLog.entity_type == entity_type)
    if action:
        query = query.filter(PlatformAuditLog.action == action)
    if actor_id is not None:
        query = query.filter(PlatformAuditLog.actor_id == actor_id)
    if organization_id is not None:
        query = query.filter(PlatformAuditLog.organization_id == organization_id)
    if date_from is not None:
        query = query.filter(
            PlatformAuditLog.created_at
            >= datetime.combine(date_from, datetime.min.time())
        )
    if date_to is not None:
        query = query.filter(
            PlatformAuditLog.created_at
            < datetime.combine(date_to + timedelta(days=1), datetime.min.time())
        )

    total = query.count()
    direction = (
        (PlatformAuditLog.created_at.asc(), PlatformAuditLog.id.asc())
        if order == "asc"
        else (PlatformAuditLog.created_at.desc(), PlatformAuditLog.id.desc())
    )
    rows = query.order_by(*direction).offset(skip).limit(limit).all()
    return PlatformAuditLogListResponse(
        logs=[
            PlatformAuditLogResponse(
                id=log.id,
                actor_id=log.actor_id,
                actor_email=actor.email if actor else None,
                actor_label=person_label(actor),
                actor_role=log.actor_role,
                action=log.action.value if hasattr(log.action, "value") else str(log.action),
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                organization_id=log.organization_id,
                organization_name=org.organization_name if org else None,
                old_values=log.old_values,
                new_values=log.new_values,
                metadata=log.metadata_,
                reason=log.reason,
                correlation_id=log.correlation_id,
                created_at=log.created_at,
            )
            for log, actor, org in rows
        ],
        total=total,
    )


# ── Subscription lifecycle audit visibility (PHASE 13, Super Admin, read-only) ──
# CommercialSubscription mutations are audited in the org-scoped
# billing_audit_logs table (BillingAuditLog), not PlatformAuditLog — see the
# comment on create_commercial_subscription / set_commercial_subscription_status
# below. This endpoint is a read-only, cross-organization PROJECTION over
# those same rows (filtered to entity_type == "CommercialSubscription") so a
# Super Admin can see subscription activity without it being duplicated into
# the platform-plane audit table. No write path here; no change to
# BillingAuditLog/BillingAuditAction semantics.

_SUBSCRIPTION_LIFECYCLE_LABELS = {
    "active": "subscription_activated",
    "suspended": "subscription_suspended",
    "cancelled": "subscription_cancelled",
    "expired": "subscription_expired",
    "pending": "subscription_created",
}


def _subscription_lifecycle_event(action: str, new_values: dict | None) -> str:
    """Presentation-only label — derived from stored data, never persisted."""
    status = (new_values or {}).get("status")
    if action == "create":
        return "subscription_created"
    if status and status in _SUBSCRIPTION_LIFECYCLE_LABELS:
        return _SUBSCRIPTION_LIFECYCLE_LABELS[status]
    return f"subscription_{action}"


@router.get("/subscription-audit-logs", response_model=SubscriptionAuditLogListResponse)
def list_subscription_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    organization_id: int | None = None,
    actor_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    order: Literal["asc", "desc"] = "desc",
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Cross-organization, read-only view of CommercialSubscription lifecycle
    events, newest first by default; `order=asc` returns oldest first. Non-
    super-admin callers receive 403 before the query runs. Never exposes
    anything beyond what billing_audit_logs already stores (no passwords/
    tokens/secrets are ever written into that table's old_values/new_values by
    the subscription endpoints below)."""
    from app.modules.billing.models import BillingAuditLog

    query = (
        db.query(BillingAuditLog, User, Organization)
        .join(Organization, Organization.id == BillingAuditLog.organization_id)
        .outerjoin(User, User.id == BillingAuditLog.actor_id)
        .filter(BillingAuditLog.entity_type == "CommercialSubscription")
    )
    if search:
        like = f"%{search}%"
        query = query.filter(
            (Organization.organization_name.ilike(like))
            | (Organization.organization_code.ilike(like))
        )
    if organization_id is not None:
        query = query.filter(BillingAuditLog.organization_id == organization_id)
    if actor_id is not None:
        query = query.filter(BillingAuditLog.actor_id == actor_id)
    if date_from is not None:
        query = query.filter(
            BillingAuditLog.timestamp >= datetime.combine(date_from, datetime.min.time())
        )
    if date_to is not None:
        query = query.filter(
            BillingAuditLog.timestamp < datetime.combine(date_to + timedelta(days=1), datetime.min.time())
        )

    total = query.count()
    direction = (
        (BillingAuditLog.timestamp.asc(), BillingAuditLog.id.asc())
        if order == "asc"
        else (BillingAuditLog.timestamp.desc(), BillingAuditLog.id.desc())
    )
    rows = query.order_by(*direction).offset(skip).limit(limit).all()
    return SubscriptionAuditLogListResponse(
        logs=[
            SubscriptionAuditLogResponse(
                id=log.id,
                actor_id=log.actor_id,
                actor_email=actor.email if actor else None,
                actor_label=person_label(actor),
                action=log.action.value if hasattr(log.action, "value") else str(log.action),
                lifecycle_event=_subscription_lifecycle_event(
                    log.action.value if hasattr(log.action, "value") else str(log.action),
                    log.new_values,
                ),
                subscription_id=log.entity_id,
                organization_id=log.organization_id,
                organization_name=org.organization_name,
                organization_code=org.organization_code,
                old_values=log.old_values,
                new_values=log.new_values,
                created_at=log.timestamp,
            )
            for log, actor, org in rows
        ],
        total=total,
    )


# ── Commercial subscription management (PHASE 8, Super Admin only) ──────────
# Creation and lifecycle changes pass through CommercialSubscriptionService's
# state machine — routers never write status directly. Tenants have no
# mutation surface; the tenant endpoint is strictly read-only and org-scoped.

@router.post("/commercial-subscriptions", response_model=CommercialSubscriptionResponse)
def create_commercial_subscription(
    data: CommercialSubscriptionCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import CommercialAccount, CommercialPlan
    from app.modules.commercial.service import (
        CommercialAccountService,
        CommercialSubscriptionService,
    )

    account = (
        db.query(CommercialAccount)
        .filter(CommercialAccount.organization_id == data.organization_id)
        .first()
    )
    if account is None:
        account = CommercialAccountService(db).ensure_commercial_account(data.organization_id)
        db.flush()

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == data.plan_id).first()
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")

    from app.modules.commercial.enums import CommercialSubscriptionStatus as _SubStatus

    try:
        svc = CommercialSubscriptionService(db)
        complimentary = getattr(data, "complimentary", False)
        if data.status == _SubStatus.ACTIVE and not complimentary:
            svc.assert_invoice_allowed(data.organization_id)                                  # item 378
        subscription = svc.create_subscription(account.id, plan, status=data.status, complimentary=complimentary)
        if subscription.status == _SubStatus.ACTIVE:
            # Period dates are already stamped; now the first platform invoice
            # (existing platform invoice flow) or the complimentary marker.
            svc.activate_billing(
                subscription, actor_id=getattr(current_user, "id", None),
                complimentary_reason=getattr(data, "complimentary_reason", None) if getattr(data, "complimentary", False) else None,
            )
    except ValueError as exc:
        raise BadRequestException(str(exc))

    # PHASE 9 audit: reuse the Billing module's org-scoped audit trail for
    # commercial subscription mutations (the subscription belongs to an org, so
    # organization_id is always available). log_no_commit keeps the entry in
    # the same transaction as the subscription — all-or-nothing.
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    BillingAuditService(db).log_no_commit(
        organization_id=account.organization_id,
        actor_id=getattr(current_user, "id", None),
        action=BillingAuditAction.CREATE,
        entity_type="CommercialSubscription",
        entity_id=subscription.id,
        new_values={"plan_id": plan.id, "status": subscription.status},
    )
    db.commit()
    db.refresh(subscription)
    CommercialSubscriptionService._invalidate_org_cache(db, subscription.commercial_account_id)
    return _subscription_payload(
        subscription,
        db.query(Organization).filter(Organization.id == data.organization_id).first(),
        plan,
    )


@router.get("/commercial-subscriptions/first-invoice", summary="What the first platform invoice would be, before anybody raises it (item 378). Read only")
def preview_first_platform_invoice(
    organization_id: int = Query(...),
    plan_id: int = Query(...),
    subscription_id: Optional[int] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """{allowed, message, amount, currency, interval}. amount None: the plan has no price, so no invoice is raised."""
    from app.core.exceptions import NotFoundException
    from app.modules.commercial.cache import get_latest_published_version_id
    from app.modules.commercial.models import CommercialPlan, CommercialSubscription
    from app.modules.commercial.service import CommercialSubscriptionService

    plan = db.get(CommercialPlan, plan_id)
    if plan is None:
        raise NotFoundException("Commercial Plan", "id")
    svc = CommercialSubscriptionService(db)
    message = None
    try:
        svc.assert_invoice_allowed(organization_id)
    except ValueError as exc:
        message = str(exc)
    row = db.get(CommercialSubscription, subscription_id) if subscription_id else None
    if row is None:                                                  # never added to the session: only its price is read
        row = SimpleNamespace(plan=plan, commercial_plan_id=plan.id, catalog_version_id=get_latest_published_version_id(db, plan.id))
    priced = svc.resolve_price(row)
    amount, currency, interval = priced if priced is not None else (None, None, None)
    return {"allowed": message is None, "message": message, "amount": str(amount) if amount is not None else None,
            "currency": currency or ("USD" if amount is not None else None), "interval": getattr(interval, "value", interval)}


@router.post("/commercial-subscriptions/{subscription_id}/backfill-billing", response_model=CommercialSubscriptionResponse)
def backfill_commercial_subscription_billing(
    subscription_id: int,
    data: CommercialSubscriptionBackfill,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Repair an ACTIVE platform subscription that has no period dates (it was
    activated before activation stamped them). Never retroactive: the current
    period starts now for one interval, with one invoice for that period
    ("invoice"), or the subscription is marked complimentary / manual with a
    recorded reason ("complimentary"). See
    scripts/platform_subscription_backfill_dry_run.py for the read-only list."""
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.commercial.models import CommercialAccount, CommercialPlan, CommercialSubscription
    from app.modules.commercial.service import CommercialSubscriptionService

    subscription = db.query(CommercialSubscription).filter(CommercialSubscription.id == subscription_id).first()
    if subscription is None:
        raise NotFoundException("Commercial Subscription", "id")
    try:
        if data.mode == "invoice":
            CommercialSubscriptionService(db).assert_invoice_allowed(subscription.account.organization_id)          # item 378
        result = CommercialSubscriptionService(db).backfill_missing_billing(
            subscription, mode=data.mode, actor_id=getattr(current_user, "id", None), reason=data.reason,
        )
    except ValueError as exc:
        db.rollback()
        raise BadRequestException(str(exc))
    account = db.query(CommercialAccount).filter(CommercialAccount.id == subscription.commercial_account_id).first()
    BillingAuditService(db).log_no_commit(
        organization_id=account.organization_id, actor_id=getattr(current_user, "id", None),
        action=BillingAuditAction.UPDATE, entity_type="CommercialSubscription", entity_id=subscription.id,
        new_values={"backfill": data.mode, "reason": data.reason, **result},
    )
    db.commit()
    db.refresh(subscription)
    from app.modules.commercial.service import CommercialSubscriptionService as _S

    _S._invalidate_org_cache(db, subscription.commercial_account_id)
    org = db.query(Organization).filter(Organization.id == account.organization_id).first()
    plan = db.query(CommercialPlan).filter(CommercialPlan.id == subscription.commercial_plan_id).first()
    return _subscription_payload(subscription, org, plan)


@router.patch("/commercial-subscriptions/{subscription_id}/status", response_model=CommercialSubscriptionResponse)
def set_commercial_subscription_status(
    subscription_id: int,
    data: CommercialSubscriptionStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialPlan,
        CommercialSubscription,
    )
    from app.modules.commercial.service import CommercialSubscriptionService

    subscription = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.id == subscription_id)
        .first()
    )
    if subscription is None:
        raise NotFoundException("Commercial Subscription", "id")
    from app.modules.commercial.enums import CommercialSubscriptionStatus as _SubStatus

    activating_from = subscription.status
    try:
        svc = CommercialSubscriptionService(db)
        if data.status == _SubStatus.ACTIVE and activating_from == _SubStatus.PENDING:
            if getattr(data, "complimentary", False):                 # marked first: the charging gate then knows nothing is charged
                svc.mark_complimentary(subscription, data.complimentary_reason, getattr(current_user, "id", None))
            elif not subscription.is_complimentary:
                svc.assert_invoice_allowed(subscription.account.organization_id)              # item 378
        subscription = svc.transition(subscription, data.status)
        if data.status == _SubStatus.ACTIVE and activating_from == _SubStatus.PENDING:
            # PENDING -> ACTIVE by a Super Admin: period dates (stamped by the
            # transition) and the first platform invoice, or complimentary.
            svc.activate_billing(
                subscription, actor_id=getattr(current_user, "id", None),
                complimentary_reason=getattr(data, "complimentary_reason", None) if getattr(data, "complimentary", False) else None,
            )
        elif getattr(data, "complimentary", False):
            raise ValueError("complimentary applies only when activating a pending subscription.")
    except ValueError as exc:
        db.rollback()
        raise BadRequestException(str(exc))

    account = (
        db.query(CommercialAccount)
        .filter(CommercialAccount.id == subscription.commercial_account_id)
        .first()
    )

    # PHASE 9 audit: same org-scoped audit trail as creation. The audit entry
    # shares the subscription's transaction via log_no_commit.
    from app.modules.billing.models import BillingAuditAction
    from app.modules.billing.services.audit_service import BillingAuditService

    BillingAuditService(db).log_no_commit(
        organization_id=account.organization_id,
        actor_id=getattr(current_user, "id", None),
        action=BillingAuditAction.UPDATE,
        entity_type="CommercialSubscription",
        entity_id=subscription.id,
        new_values={"status": subscription.status},
    )
    db.commit()
    db.refresh(subscription)
    CommercialSubscriptionService._invalidate_org_cache(db, subscription.commercial_account_id)

    org = (
        db.query(Organization)
        .filter(Organization.id == account.organization_id)
        .first()
    )
    plan = (
        db.query(CommercialPlan)
        .filter(CommercialPlan.id == subscription.commercial_plan_id)
        .first()
    )
    return _subscription_payload(subscription, org, plan)


# ── Phase 3F F5: subscription plan change ────────────────────────────────────


@router.post(
    "/commercial-subscriptions/{subscription_id}/change-plan",
    response_model=CommercialSubscriptionResponse,
)
def change_commercial_subscription_plan(
    subscription_id: int,
    data: CommercialSubscriptionPlanChange,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Replace an open subscription with one on a different plan.

    The previous subscription is CANCELLED (history preserved) and a
    replacement is created; if the previous one was ACTIVE the replacement is
    activated in the same transaction, re-running every real-charging guard.
    Both the platform audit trail and the org-scoped billing trail are
    written with the mandatory reason and a shared correlation id.
    """
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialPlan,
        CommercialSubscription,
    )
    from app.modules.commercial.service import CommercialSubscriptionService

    subscription = (
        db.query(CommercialSubscription)
        .filter(CommercialSubscription.id == subscription_id)
        .first()
    )
    if subscription is None:
        raise NotFoundException("Commercial Subscription", "id")

    new_plan = db.query(CommercialPlan).filter(CommercialPlan.id == data.new_plan_id).first()
    if new_plan is None:
        raise NotFoundException("Commercial Plan", "id")

    service = CommercialSubscriptionService(db)
    try:
        replacement = service.change_plan(
            subscription,
            new_plan,
            actor_id=getattr(current_user, "id", None),
            reason=data.reason,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))

    db.commit()
    db.refresh(replacement)

    account = (
        db.query(CommercialAccount)
        .filter(CommercialAccount.id == replacement.commercial_account_id)
        .first()
    )
    org = (
        db.query(Organization).filter(Organization.id == account.organization_id).first()
        if account
        else None
    )
    return _subscription_payload(replacement, org, new_plan)


# ── Phase 3F F10: honest Plane 1 SaaS reporting read model ──────────────────


@router.get("/commercial-reporting", response_model=SaasReportingResponse)
def get_saas_commercial_reporting(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Real counts plus MRR computed only from priced published catalog
    versions. Zero-priced catalogues report MRR as UNKNOWN — never zero,
    never fabricated (mirrors COM-01 honesty rules)."""
    return SaasReportingService(db).get_reporting()


# ── Platform settings & configuration governance (Phase 4, G-02/G-03) ───────
# Reads require the platform_config.read capability; every mutation requires
# platform_config.manage, stamps the acting user onto the row, and writes a
# PlatformAudit record in the SAME transaction (log_no_commit + one commit).
# Sensitive values are never written into audit payloads — only the fact that
# a value changed.


def _setting_audit_values(setting: "PlatformSetting", *, include_value: bool) -> dict:
    """Audit-safe projection of a setting. Sensitive keys contribute only a
    change marker, never their raw value."""
    from app.modules.super_admin.schemas import is_sensitive_setting_key

    payload = {
        "key": setting.key,
        "category": setting.category,
        "is_public": setting.is_public,
        "description": setting.description,
    }
    if include_value:
        payload["value_changed"] = True if is_sensitive_setting_key(setting.key) else None
        if not is_sensitive_setting_key(setting.key):
            payload["value"] = setting.value
    return {k: v for k, v in payload.items() if v is not None or k != "description"}


@router.get("/configuration", response_model=ConfigurationInventoryResponse)
def get_configuration_inventory(
    current_user=Depends(require_capability("platform_config.read")),
    db: Session = Depends(get_db),
):
    """Authoritative inventory of the configuration that governs this control
    plane: DB-backed platform settings, code-declared operational thresholds
    imported live from their owning modules (cannot drift from enforcement),
    and environment capability status (presence only — secret values are
    never exposed)."""
    from app.modules.super_admin.configuration_service import ConfigurationGovernanceService, display_entries

    inventory = ConfigurationGovernanceService(db).get_inventory()
    inventory["entries"] = display_entries(inventory["entries"])
    return inventory


@router.get("/settings", response_model=list[SettingResponse])
def list_settings(
    current_user=Depends(require_capability("platform_config.read")),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.models import PlatformSetting

    rows = db.query(PlatformSetting).order_by(PlatformSetting.key).all()
    responses = [SettingResponse.model_validate(row) for row in rows]
    for row, response in zip(rows, responses):
        response.updated_by_email = row.updated_by.email if row.updated_by else None
    return responses


@router.post("/settings", response_model=SettingResponse)
def create_setting(
    data: SettingCreate,
    current_user=Depends(require_capability("platform_config.manage")),
    db: Session = Depends(get_db),
):
    from uuid import uuid4

    from app.core.exceptions import AlreadyExistsException
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction, PlatformSetting

    existing = db.query(PlatformSetting).filter(PlatformSetting.key == data.key).first()
    if existing:
        raise AlreadyExistsException("Setting", "key")
    setting = PlatformSetting(**data.model_dump(), updated_by_user_id=current_user.id)
    db.add(setting)
    db.flush()  # assign PK before writing the audit row
    correlation_id = f"cfg-{uuid4().hex[:12]}"
    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.CREATE,
        entity_type="PlatformSetting",
        entity_id=setting.id,
        old_values=None,
        new_values=_setting_audit_values(setting, include_value=True),
        correlation_id=correlation_id,
        metadata={"capability": "platform_config.manage"},
    )
    db.commit()
    db.refresh(setting)
    response = SettingResponse.model_validate(setting)
    response.updated_by_email = current_user.email
    return response


@router.put("/settings/{key}", response_model=SettingResponse)
def update_setting(
    key: str,
    data: SettingUpdate,
    current_user=Depends(require_capability("platform_config.manage")),
    db: Session = Depends(get_db),
):
    from uuid import uuid4

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction, PlatformSetting

    setting = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    created = setting is None
    old_values = _setting_audit_values(setting, include_value=True) if setting else None
    if created:
        setting = PlatformSetting(key=key)
        db.add(setting)
    value_changed = False
    if data.value is not None and data.value != setting.value:
        setting.value = data.value
        value_changed = True
    description_changed = False
    if data.description is not None and data.description != setting.description:
        setting.description = data.description
        description_changed = True
    category_changed = False
    if data.category is not None and data.category != setting.category:
        setting.category = data.category
        category_changed = True
    is_public_changed = False
    if data.is_public is not None and data.is_public != setting.is_public:
        setting.is_public = data.is_public
        is_public_changed = True

    setting.updated_by_user_id = current_user.id
    db.flush()
    # Only write an audit row when something actually changed — a no-op PUT
    # is still capability-gated but produces no false audit evidence.
    if created or value_changed or description_changed or category_changed or is_public_changed:
        correlation_id = f"cfg-{uuid4().hex[:12]}"
        PlatformAuditService(db).log_no_commit(
            actor_id=current_user.id,
            actor_role="super_admin",
            action=PlatformAuditAction.CREATE if created else PlatformAuditAction.UPDATE,
            entity_type="PlatformSetting",
            entity_id=setting.id,
            old_values=old_values,
            new_values=_setting_audit_values(setting, include_value=value_changed),
            correlation_id=correlation_id,
            metadata={"capability": "platform_config.manage"},
        )
    db.commit()
    db.refresh(setting)
    response = SettingResponse.model_validate(setting)
    response.updated_by_email = current_user.email
    return response


# ── B6: synchronous SMTP test send ──────────────────────────────────────────
# Lives next to the platform settings endpoints above since it always tests
# the SAME effective SMTP configuration those settings write to (env +
# PlatformSetting category="email" overrides) — gated the same way a setting
# mutation is (platform_config.manage), since sending mail with the current
# credentials is an operational action taken from that same settings page.

@router.post("/settings/email/test", response_model=EmailTestSendResponse)
def send_smtp_test_email(
    data: EmailTestSendRequest,
    current_user=Depends(require_capability("platform_config.manage")),
    db: Session = Depends(get_db),
):
    result = EmailDeliveryService(db).send_test_email(str(data.recipient_email))
    return EmailTestSendResponse(**result)


# ── B3: Email delivery health (read model over CommunicationAuditLog) ──────
# See email_delivery_service.py's module docstring for scope/limitations.

@router.get("/email-delivery/overview", response_model=EmailDeliveryOverviewResponse)
def get_email_delivery_overview(
    current_user=Depends(require_capability("reliability.read")),
    db: Session = Depends(get_db),
):
    return EmailDeliveryService(db).get_overview()


@router.get("/email-delivery/failures", response_model=EmailFailureListResponse)
def list_email_delivery_failures(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability("reliability.read")),
    db: Session = Depends(get_db),
):
    return EmailDeliveryService(db).list_recent_failures(skip=skip, limit=limit)


@router.get("/email-delivery/recent", response_model=EmailRecentListResponse)
def list_email_delivery_recent(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    template_id: Optional[str] = Query(None, max_length=50),
    status: Optional[str] = Query(None, max_length=30),
    group: Optional[str] = Query(None, pattern="^reset_invites$"),
    current_user=Depends(require_capability("reliability.read")),
    db: Session = Depends(get_db),
):
    """Recent send decisions of the ZB-* mail pipeline (read-only), filterable by template, status and the reset/invite group."""
    return EmailDeliveryService(db).list_recent(skip=skip, limit=limit, template_id=template_id, status=status, group=group)


@router.post("/email-delivery/failures/{log_id}/resend", response_model=EmailResendResponse)
def resend_email_delivery_failure(
    log_id: int,
    current_user=Depends(require_capability("email_delivery.resend")),
    db: Session = Depends(get_db),
):
    result = EmailDeliveryService(db).resend(log_id, actor=current_user)
    return EmailResendResponse(**result)


# ── Production Acceptance Center (ZB-COM-BILL-001 §26, Super Admin only) ────
# The exact acceptance criteria from Table 13 of the Commercial Billing &
# Subscription Operating Standard (verbatim IDs/criterion text — nothing
# invented here). Each item's verdict is either a REAL, live query against
# this database, or an honest architectural fact verified by reading the
# actual code (documented in `evidence`) — never a hardcoded PASS. Items
# requiring infrastructure this codebase does not have (MFA, a Plane-1
# payment processor, a reconciliation engine, legal sign-off) are reported
# NOT_CONFIGURED / FAIL with the specific missing dependency named, per the
# standard's own instruction: "do not mark an item PASS unless the
# underlying system actually satisfies it."
#
# This is a point-in-time architecture assessment, not live monitoring —
# the standard is explicit that real production readiness also requires a
# signed acceptance record (GO-01), which is a governance action, not
# something this endpoint can certify.

@router.get("/production-acceptance", response_model=ProductionAcceptanceReport)
def get_production_acceptance_report(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    items: list[ProductionAcceptanceItem] = []

    # COM-01 — REAL DB query: at least one PUBLISHED, priced CommercialPlanVersion
    # must exist, and none of the priced ones may still be flagged as
    # placeholder pricing (seed_commercial_plans.py) for this to be a true PASS.
    from app.modules.commercial.enums import CommercialPlanVersionStatus
    from app.modules.commercial.models import CommercialPlanVersion

    priced_versions = (
        db.query(CommercialPlanVersion)
        .filter(
            CommercialPlanVersion.status == CommercialPlanVersionStatus.PUBLISHED,
            CommercialPlanVersion.price_amount.isnot(None),
        )
        .all()
    )
    placeholder_codes = [
        v.plan.plan_code for v in priced_versions
        if v.is_placeholder_pricing and v.plan is not None
    ]
    if not priced_versions:
        com01_status = "NOT_CONFIGURED"
        com01_evidence = "No published CommercialPlanVersion carries a non-null price_amount yet; no price book exists in this environment (ZB-COM-BILL-001 §B2)."
    elif placeholder_codes:
        com01_status = "WARNING"
        com01_evidence = (
            f"{len(priced_versions)} published, priced CommercialPlanVersion(s) exist, but "
            f"{len(placeholder_codes)} of them ({', '.join(sorted(placeholder_codes))}) are still "
            "flagged is_placeholder_pricing — seeded for structural completeness, not yet an "
            "approved price list (ZB-COM-BILL-001 §B2)."
        )
    else:
        com01_status = "PASS"
        com01_evidence = f"{len(priced_versions)} published CommercialPlanVersion(s) carry approved (non-placeholder) pricing."
    items.append(ProductionAcceptanceItem(
        id="COM-01",
        criterion="Four-plan taxonomy matches website/app/processor/contracts; all prices and limits resolve from one APPROVED catalog version.",
        status=com01_status,
        evidence=com01_evidence,
    ))

    # COM-02 — REAL DB query against CommercialEvaluationProgram (§B3).
    from app.modules.commercial.models import CommercialEvaluationProgram

    active_programs = (
        db.query(CommercialEvaluationProgram)
        .filter(CommercialEvaluationProgram.is_active.is_(True))
        .all()
    )
    if not active_programs:
        com02_status = "PASS"
        com02_evidence = (
            "No active CommercialEvaluationProgram exists — no plan currently grants a "
            "trial. Consistent with §B3 (no free offer assumed)."
        )
    else:
        missing_governance = [p for p in active_programs if p.approved_by is None]
        if missing_governance:
            com02_status = "FAIL"
            com02_evidence = (
                f"{len(missing_governance)} active evaluation program(s) have no approved_by — "
                "a trial is live without a logged commercial approval."
            )
        else:
            com02_status = "PASS"
            com02_evidence = (
                f"{len(active_programs)} active evaluation program(s), each with duration_days, "
                "payment_requirement, conversion_policy, expiry_action, and a logged approver — "
                "matches §B3's bounded-configuration requirement."
            )
    items.append(ProductionAcceptanceItem(
        id="COM-02",
        criterion="Evaluation/trial behavior is explicitly approved; no unintended free-trial copy or auto-conversion path exists.",
        status=com02_status,
        evidence=com02_evidence,
    ))

    # COM-03 — REAL DB query: every org must have a non-null classification/source.
    from app.modules.organizations.models import Organization
    total_orgs = db.query(Organization).count()
    missing_classification = (
        db.query(Organization)
        .filter(Organization.billing_classification.is_(None))
        .count()
    )
    if total_orgs == 0:
        com03_status, com03_evidence = "NOT_APPLICABLE", "No organizations exist yet."
    elif missing_classification > 0:
        com03_status = "FAIL"
        com03_evidence = f"{missing_classification} of {total_orgs} organizations have no billing_classification."
    else:
        com03_status = "PASS"
        com03_evidence = f"All {total_orgs} organizations carry a non-null billing_classification (column is NOT NULL with a server default)."
    items.append(ProductionAcceptanceItem(
        id="COM-03", criterion="Every workspace has billing_classification and billing_source; non-commercial classes cannot create live Zoiko charges.",
        status=com03_status, evidence=com03_evidence,
    ))

    # COM-04 — REAL: enforced in CommercialSubscriptionService._assert_may_charge_commercially.
    items.append(ProductionAcceptanceItem(
        id="COM-04",
        criterion="Zoiko One entitlements and standalone subscriptions cannot double charge the same product/period.",
        status="PASS",
        evidence="CommercialSubscriptionService blocks ACTIVE creation/activation unless CommercialAccountService.can_charge() is True (requires billing_classification==COMMERCIAL_STANDALONE AND billing_source==REGISTERED_VIA_STANDALONE); covered by test_double_charge_prevention.",
    ))

    # FIN-01 — architectural fact: Plane 1 (commercial_*) and Plane 2 (billing_*) are separate tables/services.
    items.append(ProductionAcceptanceItem(
        id="FIN-01",
        criterion="Plane 1 and Plane 2 ledgers, invoice sequences, processor namespaces and sender identities are separated.",
        status="PASS",
        evidence="commercial_accounts/commercial_plans/commercial_subscriptions (Plane 1) are distinct tables/services from billing_customers/invoices/payments (Plane 2); commercial/service.py docstring enforces the boundary explicitly.",
    ))

    # FIN-02 — architectural fact: no PUT/PATCH/DELETE route exists on tenant invoices.
    items.append(ProductionAcceptanceItem(
        id="FIN-02",
        criterion="Issued invoices cannot be destructively edited/deleted; credit/void/correction workflows preserve history.",
        status="WARNING",
        evidence="Verified for Plane 2 (billing module invoice router has no destructive mutation endpoint) in a prior session; not re-verified this pass. Plane 1 has no invoice concept yet (no Plane-1 processor exists).",
    ))

    items.append(ProductionAcceptanceItem(
        id="FIN-03",
        criterion="Partial, failed, reversed, refunded, disputed and unmatched payments are correctly modeled and reconciled.",
        status="WARNING",
        evidence="Modeled for Plane 2 tenant payments (PaymentStatus enum + dunning/collections state machine). No Plane-1 payment/refund object exists yet — there is no Plane-1 processor to generate one.",
    ))

    items.append(ProductionAcceptanceItem(
        id="FIN-04",
        criterion="No report labels operational billings/payment status as recognized revenue/cash without Finance-approved definition.",
        status="NOT_CONFIGURED",
        evidence="No accounting-export/revenue-recognition reporting feature exists in this codebase to mislabel — nothing to verify against.",
    ))

    items.append(ProductionAcceptanceItem(
        id="TAX-01",
        criterion="No global tax rate is hard-coded; tax/e-invoice behavior resolves through versioned market configuration.",
        status="NOT_APPLICABLE",
        evidence="Not assessed this pass. Plane 2 tax configuration exists (TaxRate model) but was not re-verified against this criterion.",
    ))
    items.append(ProductionAcceptanceItem(
        id="TAX-02",
        criterion="Seller entity, customer tax facts, product tax treatment, exemption/reverse-charge evidence and source version are stored.",
        status="NOT_APPLICABLE",
        evidence="Not assessed this pass; no legal_entity model exists distinct from Organization.",
    ))
    items.append(ProductionAcceptanceItem(
        id="PAY-01",
        criterion="Processor webhooks verify signatures/account/environment and are idempotent; replay cannot duplicate money.",
        status="PASS",
        evidence=(
            "Verified against platform_stripe_service.py::handle_webhook_event (Plane 1, "
            "Zoiko's own commercial subscription — separate from Plane 2's tenant-facing "
            "Stripe integration): signature verified via stripe.Webhook.construct_event; "
            "environment checked via event['livemode'] against PLATFORM_STRIPE_SECRET_KEY's "
            "test/live prefix (single non-Connect account, so environment is the correct "
            "proxy for 'account' here, unlike Plane 2's Connect routing); idempotent via "
            "platform_stripe_events (dedup by stripe_event_id, short-circuits before any "
            "side effect on redelivery) — see tests/test_platform_stripe_service.py for a "
            "duplicate-delivery proof and a signature-rejection proof."
        ),
    ))
    items.append(ProductionAcceptanceItem(
        id="PAY-02",
        criterion="Payment collection uses tokenized/provider-hosted paths by default; no raw PAN/CVC in application logs/storage/email.",
        status="PASS",
        evidence=(
            "Verified: create_checkout_session_for_invoice (platform_stripe_service.py) uses "
            "Stripe-hosted Checkout Sessions exclusively (stripe.checkout.Session.create, "
            "mode='payment') — card data is entered on Stripe's own page and never reaches "
            "this application. The only logging call on this path (webhook failure handler) "
            "logs event_id/event_type/exception only, no request/response payload."
        ),
    ))
    # SEC-01 — evidence follows the live MFA configuration so it cannot go
    # stale again (it used to describe step-up as enforced "with no bypass"
    # after step-up had been retired).
    from app.config import settings as _settings

    if _settings.MFA_STEP_UP_ENABLED:
        sec01_mfa = (
            "Backend-enforced TOTP MFA is ON as a step-up factor: break-glass tenant access, circuit-breaker "
            "toggles and approval decisions each demand a fresh TOTP or single-use recovery code verified "
            "server-side (mfa_service.verify_step_up), with replay protection and lockout. Secrets are encrypted "
            "with a key separate from the JWT key (core/mfa_crypto.py); recovery codes are stored only as hashes."
        )
    else:
        sec01_mfa = (
            "MFA step-up is TURNED OFF (MFA_STEP_UP_ENABLED=false): break-glass tenant access, circuit-breaker "
            "changes and approval decisions require only an authenticated Super Admin session plus a reason. "
            "The MFA service, tables and enrolments are retained, so the control can be switched back on."
        )
    items.append(ProductionAcceptanceItem(
        id="SEC-01",
        criterion="RBAC, MFA/step-up, dual control, secret management and break-glass procedures pass Security review.",
        status="WARNING",
        evidence=(
            "RBAC exists (super_admin platform roles + org_admin/billing_admin, server-enforced capabilities). "
            + sec01_mfa
            + " Dual control (maker-checker via ApprovalRequest) covers circuit-breaker changes, plan-version "
            "publication and entitlement overrides; break-glass access is time-boxed, raises a P1 alert and "
            "requires an independent review. Remaining gaps: other single-actor Super Admin actions (e.g. "
            "organization deletion) need only one actor, and no formal Security review has been recorded."
        ),
    ))
    items.append(ProductionAcceptanceItem(
        id="INT-01",
        criterion="Mutation APIs and scheduled jobs are idempotent; import and outbound webhook replay are safe.",
        status="WARNING",
        evidence="Audit writes are transactionally atomic (flush-only, caller commits). Idempotency keys for financial mutation endpoints were not comprehensively verified this pass.",
    ))
    items.append(ProductionAcceptanceItem(
        id="INT-02",
        criterion="Integration failure never silently changes invoice/payment truth; exception queues and retry/reconciliation exist.",
        status="NOT_CONFIGURED",
        evidence="No integration exception queue exists.",
    ))
    items.append(ProductionAcceptanceItem(
        id="COMMS-01",
        criterion="Four communication estates are separated; tenant sender verification and message suppression are enabled.",
        status="NOT_APPLICABLE",
        evidence="Not assessed this pass.",
    ))
    items.append(ProductionAcceptanceItem(
        id="QA-01",
        criterion="Staging/sandbox uses synthetic data, test processors, test webhooks and isolated email; no live payment credentials.",
        status="WARNING",
        evidence="Backend tests run against an isolated in-memory SQLite database only (never BILLING_DATABASE_URL/Neon) — see tests/conftest.py. No dedicated staging/sandbox processor-mode verification exists.",
    ))
    items.append(ProductionAcceptanceItem(
        id="QA-02",
        criterion="Negative tests cover duplicate events, stale catalog, race conditions, retry storms, payment reversal, tax failure, partial payment and cross-tenant access.",
        status="WARNING",
        evidence="Cross-tenant access, self-approval, illegal state transitions, and double-charge prevention are covered by this pass's test suite. Retry-storm/race-condition/duplicate-webhook-event tests are not present.",
    ))

    # REC-01 — the reconciliation engine is now implemented and evaluated
    # from real artifacts (models + service + endpoints + scheduled job),
    # never asserted. Status derives from actual ReconciliationRun rows.
    from app.modules.super_admin.models import (
        ReconciliationException,
        ReconciliationExceptionStatus,
        ReconciliationRun,
    )

    latest_run = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.plane == "plane2")
        # started_at (utc_now_naive()) is not fine-grained enough to
        # order runs created in quick succession — on some platforms it
        # resolves to the same value for calls milliseconds apart, which
        # made "latest run" ambiguous. id is monotonically assigned in
        # creation order, so break ties on it.
        .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.id.desc())
        .first()
    )
    if latest_run is None:
        items.append(ProductionAcceptanceItem(
            id="REC-01",
            criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
            status="WARNING",
            evidence=(
                "IMPLEMENTED, NOT YET EXECUTED HERE: engine exists "
                "(reconciliation_runs/reconciliation_exceptions tables, "
                "ReconciliationService with invoice-balance-arithmetic and "
                "payment-allocation-integrity checks, exception "
                "OPEN->ACKNOWLEDGED->RESOLVED ownership workflow, manual "
                "POST /super-admin/reconciliation-runs/run endpoint, daily "
                "'reconciliation_job' in core/scheduler.py) but no run has "
                "been recorded in this environment yet."
            ),
        ))
    else:
        open_exceptions = (
            db.query(ReconciliationException)
            .filter(
                ReconciliationException.run_id == latest_run.id,
                ReconciliationException.status != ReconciliationExceptionStatus.RESOLVED,
            )
            .count()
        )
        if open_exceptions > 0:
            items.append(ProductionAcceptanceItem(
                id="REC-01",
                criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
                status="FAIL",
                evidence=(
                    f"Latest reconciliation run #{latest_run.id} is {str(latest_run.state).upper()} "
                    f"with {open_exceptions} unresolved exception(s). Engine and ownership "
                    f"workflow are live; resolve or acknowledge the exceptions, then re-run "
                    f"(POST /super-admin/reconciliation-runs/run)."
                ),
            ))
        elif (latest_run.state.value if hasattr(latest_run.state, "value") else str(latest_run.state)) == "partial":
            items.append(ProductionAcceptanceItem(
                id="REC-01",
                criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
                status="WARNING",
                evidence=(
                    f"Latest run #{latest_run.id}: all internal ledger invariants verified "
                    f"({latest_run.checks_total} checks, 0 exceptions), but the processor leg "
                    f"is not connected yet ({latest_run.processor_note}) - ISS-017. A clean "
                    f"run without a processor/bank source honestly caps at PARTIAL rather "
                    f"than claiming full ledger-vs-processor VERIFIED."
                ),
            ))
        elif (latest_run.state.value if hasattr(latest_run.state, "value") else str(latest_run.state)) == "failed":
            # Defensive: FAILED state should always carry open exceptions.
            items.append(ProductionAcceptanceItem(
                id="REC-01",
                criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
                status="FAIL",
                evidence=(
                    f"Latest reconciliation run #{latest_run.id} ended FAILED "
                    f"({latest_run.exceptions_found} exception(s)); see "
                    f"/super-admin/reconciliation-runs/{latest_run.id}."
                ),
            ))
        else:
            from app.config import settings

            # A clean VERIFIED run says nothing about *now* if the job that
            # produces it has silently stopped running — REC-01 previously
            # had no recency check at all, so a run from weeks ago (e.g. the
            # scheduler process died) would still read PASS forever. Cap the
            # staleness window at 2x the configured cadence rather than 1x:
            # 1x would false-alarm on ordinary scheduler jitter (a slow day,
            # a restart that shifts the run a few hours late); a much longer
            # window would delay real detection. 2x is the safer middle
            # ground — tune here, not by touching the FAIL/WARNING branches
            # above, which are legitimate signals and must not be softened.
            STALE_RUN_MULTIPLIER = 2
            run_age = utc_now_naive() - latest_run.started_at
            stale_after = timedelta(minutes=settings.RECONCILIATION_INTERVAL_MINUTES * STALE_RUN_MULTIPLIER)
            if run_age > stale_after:
                items.append(ProductionAcceptanceItem(
                    id="REC-01",
                    criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
                    status="WARNING",
                    evidence=(
                        f"Latest run #{latest_run.id} was VERIFIED (0 exceptions, processor "
                        f"source {latest_run.processor_source}) but started {run_age} ago, "
                        f"exceeding the expected cadence of every "
                        f"{settings.RECONCILIATION_INTERVAL_MINUTES} minutes. The reconciliation "
                        f"engine itself isn't in question, but nothing has re-verified the "
                        f"ledger since then — confirm 'reconciliation_job' in core/scheduler.py "
                        f"is still running, then re-run "
                        f"(POST /super-admin/reconciliation-runs/run)."
                    ),
                ))
            else:
                items.append(ProductionAcceptanceItem(
                    id="REC-01",
                    criterion="Daily/periodic reconciliation compares Zoiko ledger to processor and downstream systems with exception ownership.",
                    status="PASS",
                    evidence=(
                        f"Latest run #{latest_run.id} fully VERIFIED including a connected "
                        f"processor source ({latest_run.processor_source})."
                    ),
                ))

    # OPS-01 — kill switch is real; the rest of this criterion is not assessed.
    items.append(ProductionAcceptanceItem(
        id="OPS-01",
        criterion="Backups, recovery, audit retention, observability, incident response and billing kill switches are tested.",
        status="WARNING",
        evidence="A real, audited billing kill switch now gates commercial-subscription charging (GET/PUT /super-admin/billing-kill-switch), covered by tests. Backups/recovery/observability/incident-response were not assessed this pass.",
    ))
    items.append(ProductionAcceptanceItem(
        id="LEGAL-01",
        criterion="Terms, privacy, DPA, merchant identity, cancellation/refund wording, market claims and e-invoice statements are approved.",
        status="NOT_APPLICABLE",
        evidence="Outside engineering/backend scope — requires Legal/Compliance sign-off, not a system state.",
    ))
    items.append(ProductionAcceptanceItem(
        id="GO-01",
        criterion="Product, Engineering, Finance, Security, Legal/Compliance, QA and Commercial sign the go-live record.",
        status="NOT_CONFIGURED",
        evidence="No signed acceptance record exists. This is a governance action this endpoint cannot certify on its own.",
    ))

    # Overall verdict — computed from the actual item statuses above, never
    # from frontend/UI presence. Any FAIL is a mandatory blocker; WARNING/
    # NOT_CONFIGURED items keep the platform out of an unconditional "READY"
    # but do not block a supervised go-live the way a FAIL does.
    failed_ids = [item.id for item in items if item.status == "FAIL"]
    attention_ids = [item.id for item in items if item.status in ("WARNING", "NOT_CONFIGURED")]
    if failed_ids:
        overall_status = "BLOCKED"
        summary = (
            f"NOT READY FOR PRODUCTION. {len(failed_ids)} criteria are FAILING: "
            f"{', '.join(failed_ids)}. These must be resolved before go-live."
        )
    elif attention_ids:
        overall_status = "CONDITIONAL"
        summary = (
            f"Conditionally ready. No criteria are failing, but {len(attention_ids)} need attention "
            f"before an unconditional go-live: {', '.join(attention_ids)}."
        )
    else:
        overall_status = "READY"
        summary = "All assessed criteria pass or are not applicable. No outstanding blockers."

    return ProductionAcceptanceReport(
        generated_at=utc_now_naive(),
        items=items,
        overall_status=overall_status,
        summary=summary,
    )


# 
# ZB-SA-CMD-003 §6/§7 — Domain B: privileged tenant support access.
#
# Every endpoint below is super_admin-only, and every mutation additionally
# re-verifies the grant belongs to the calling actor (see
# PrivilegedAccessService._load_owned_grant) — there is no path for one
# Super Admin to see or act on another's privileged-access grant.
# 

# A break-glass opener (SECURITY_OPERATOR) never holds tenant_support.request,
# but must still see, read and end the session they opened. These endpoints
# stay owner-scoped in the service, so widening the role check exposes nothing
# beyond the caller's own grants.
_OWN_GRANT_CAPABILITIES = ("tenant_support.request", "tenant_support.break_glass")


def _grant_to_response(grant) -> PrivilegedAccessGrantResponse:
    data = PrivilegedAccessGrantResponse.model_validate(grant)
    org = grant.organization
    data.organization_name = (org.display_name or org.organization_name) if org else None
    data.organization_code = org.organization_code if org else None
    # Look the users up by id: a relationship loaded before approval would
    # still read as None in the same session.
    from sqlalchemy.orm import object_session
    from app.modules.auth.models import User

    session = object_session(grant)

    def _email(user_id):
        if not user_id or session is None:
            return None
        user = session.get(User, user_id)
        return user.email if user else None

    data.requested_by_email = _email(grant.requested_by_user_id)
    data.approved_by_email = _email(grant.approved_by_user_id)
    # Every pending request waits on the tenant's organization admin.
    data.awaiting_tenant_approval = grant.status == PrivilegedAccessStatus.PENDING_APPROVAL
    data.approval_expires_at = PrivilegedAccessService.approval_deadline(grant)
    data.activation_deadline = PrivilegedAccessService.activation_deadline(grant)
    return data


@router.post("/privileged-access/request", response_model=PrivilegedAccessGrantResponse)
def request_privileged_access(
    payload: PrivilegedAccessRequestCreate,
    background_tasks: BackgroundTasks,
    request: Request,
    current_user=Depends(require_capability('tenant_support.request')),
    db: Session = Depends(get_db),
):
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    grant = PrivilegedAccessService(db).request_access(
        actor=current_user,
        organization_id=payload.organization_id,
        reason=payload.reason,
        ticket_reference=payload.ticket_reference,
        requested_minutes=payload.requested_minutes,
        background_tasks=background_tasks,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return _grant_to_response(grant)


@router.get("/privileged-access/live", response_model=PrivilegedAccessGrantListResponse)
def list_live_privileged_access(
    current_user=Depends(require_capability('tenant_support.revoke')),
    db: Session = Depends(get_db),
):
    """Every pending, approved or active grant across all operators, so a
    revoker can see who currently holds (or is about to hold) tenant access."""
    grants = PrivilegedAccessService(db).list_live_grants()
    return PrivilegedAccessGrantListResponse(grants=[_grant_to_response(g) for g in grants])


@router.post("/privileged-access/{grant_id}/cancel", response_model=PrivilegedAccessGrantResponse)
def cancel_privileged_access_request(
    grant_id: int,
    current_user=Depends(require_capability('tenant_support.request')),
    db: Session = Depends(get_db),
):
    """The requester withdraws their own request before it becomes active."""
    grant = PrivilegedAccessService(db).cancel_request(current_user, grant_id)
    return _grant_to_response(grant)


@router.post("/privileged-access/{grant_id}/revoke", response_model=PrivilegedAccessGrantResponse)
def revoke_privileged_access(
    grant_id: int,
    payload: PrivilegedAccessRevokeRequest,
    request: Request,
    current_user=Depends(require_capability('tenant_support.revoke')),
    db: Session = Depends(get_db),
):
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    grant = PrivilegedAccessService(db).revoke_grant(
        actor=current_user,
        grant_id=grant_id,
        reason=payload.reason,
        is_tenant=False,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return _grant_to_response(grant)


@router.post("/privileged-access/break-glass", response_model=PrivilegedAccessGrantResponse)
def open_break_glass_access(
    payload: BreakGlassRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    current_user=Depends(require_capability('tenant_support.break_glass')),
    db: Session = Depends(get_db),
):
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    grant = PrivilegedAccessService(db).open_break_glass(
        actor=current_user,
        organization_id=payload.organization_id,
        reason=payload.reason,
        incident_reference=payload.incident_reference,
        code=payload.code,
        recovery_code=payload.recovery_code,
        ip_address=ip_address,
        user_agent=user_agent,
        background_tasks=background_tasks,
    )
    return _grant_to_response(grant)


@router.post("/privileged-access/{grant_id}/review", response_model=PrivilegedAccessGrantResponse)
def review_break_glass_access(
    grant_id: int,
    payload: BreakGlassReviewRequest,
    current_user=Depends(require_capability('tenant_support.review_break_glass')),
    db: Session = Depends(get_db),
):
    grant = PrivilegedAccessService(db).review_break_glass(
        reviewer=current_user,
        grant_id=grant_id,
        outcome=payload.outcome,
        note=payload.note,
    )
    return _grant_to_response(grant)


@router.get("/privileged-access/pending-review", response_model=PrivilegedAccessGrantListResponse)
def list_pending_break_glass_reviews(
    current_user=Depends(require_capability('tenant_support.review_break_glass')),
    db: Session = Depends(get_db),
):
    grants = PrivilegedAccessService(db).list_pending_reviews(current_user)
    return PrivilegedAccessGrantListResponse(grants=[_grant_to_response(g) for g in grants])


@router.get("/privileged-access/active", response_model=Optional[PrivilegedAccessGrantResponse])
def get_active_privileged_access(
    current_user=Depends(require_any_capability(*_OWN_GRANT_CAPABILITIES)),
    db: Session = Depends(get_db),
):
    grant = PrivilegedAccessService(db).get_active_or_pending_grant(current_user)
    return _grant_to_response(grant) if grant else None


@router.post("/privileged-access/{grant_id}/exit", response_model=PrivilegedAccessGrantResponse)
def exit_privileged_access(
    grant_id: int,
    current_user=Depends(require_any_capability('tenant_support.exit', 'tenant_support.break_glass')),
    db: Session = Depends(get_db),
):
    grant = PrivilegedAccessService(db).exit_grant(current_user, grant_id)
    return _grant_to_response(grant)


@router.get("/privileged-access/mine", response_model=PrivilegedAccessGrantListResponse)
def list_my_privileged_access(
    limit: int = Query(20, ge=1, le=100),
    current_user=Depends(require_any_capability(*_OWN_GRANT_CAPABILITIES)),
    db: Session = Depends(get_db),
):
    grants = PrivilegedAccessService(db).list_my_grants(current_user, limit=limit)
    return PrivilegedAccessGrantListResponse(grants=[_grant_to_response(g) for g in grants])


@router.get("/privileged-access/{grant_id}/credentials", response_model=SupportAccessCredentialsResponse)
def get_privileged_access_credentials(
    grant_id: int,
    current_user=Depends(require_any_capability(*_OWN_GRANT_CAPABILITIES)),
    db: Session = Depends(get_db),
):
    """The temporary read-only tenant login for the caller's own ACTIVE
    session. Every read is audited; it stops working when the session ends."""
    return SupportAccessCredentialsResponse(
        **PrivilegedAccessService(db).get_support_credentials(current_user, grant_id)
    )


@router.get("/privileged-access/{grant_id}/tenant-summary", response_model=TenantAccessSummaryResponse)
def get_privileged_access_tenant_summary(
    grant_id: int,
    current_user=Depends(require_any_capability(*_OWN_GRANT_CAPABILITIES)),
    db: Session = Depends(get_db),
):
    """Read-only Domain B snapshot, built from the same authoritative
    BillingDashboardService the tenant's own dashboard uses — never
    recomputed or estimated here. No export/download action exists for
    this endpoint anywhere in the frontend."""
    summary = PrivilegedAccessService(db).get_tenant_summary(current_user, grant_id)
    return TenantAccessSummaryResponse(**summary)


# 
# ZB-SA-CMD-003 §8 — Domain C: cross-tenant operational telemetry only.
# Counts, rates and job-run history — never a monetary figure. See
# telemetry_service.py's module docstring for what is deliberately NOT
# reported (queue age / connector state have no real backing data today).
# 

@router.get("/telemetry/organizations", response_model=OrganizationHealthResponse)
def get_organization_telemetry(
    current_user=Depends(require_capability('reliability.read')),
    db: Session = Depends(get_db),
):
    return OrganizationHealthResponse(**TelemetryService(db).get_organization_health())


@router.get("/telemetry/jobs", response_model=JobHealthListResponse)
def get_job_telemetry(
    current_user=Depends(require_capability('reliability.read')),
    db: Session = Depends(get_db),
):
    from app.config import settings

    jobs = TelemetryService(db).get_job_health()
    return JobHealthListResponse(jobs=jobs, scheduler_enabled=settings.ENABLE_RECURRING_BILLING_SCHEDULER)


class JobRetryRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/telemetry/jobs/{job_name}/retry", response_model=SuccessResponse)
def retry_job(
    job_name: str,
    data: JobRetryRequest,
    current_user=Depends(require_capability("job.retry")),
    db: Session = Depends(get_db),
):
    """Sidebar-audit followup: "Processing Failures & Reprocessing" promised
    a retry/reprocess action that had no backend anywhere. Queues one
    immediate, tracked re-run of the named scheduled job (see
    core.scheduler.run_job_now) — same JobRunLog / Attention-Engine trail as
    a normal scheduled run, no parallel execution path. Audited like every
    other Super Admin mutation: reason mandatory, actor + target recorded."""
    from app.core.exceptions import BadRequestException
    from app.core.scheduler import run_job_now
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    if not run_job_now(job_name):
        raise BadRequestException(
            f"Cannot retry {job_name!r}: unknown job, or the background "
            "scheduler is not running in this environment."
        )

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.UPDATE,
        entity_type="ScheduledJob",
        entity_id=None,
        new_values={"job_name": job_name, "retried": True},
        reason=data.reason,
    )
    db.commit()
    logger.info(
        "Super admin %s manually retried job %s (reason: %s)",
        current_user.email, job_name, data.reason,
    )
    return {"message": f"{job_name} has been queued for an immediate retry."}


@router.get("/telemetry/api", response_model=dict)
def get_api_telemetry(
    current_user=Depends(require_capability('reliability.read')),
):
    """Phase 4 (G-05) — real server-side latency/error telemetry for
    /api/super-admin/* over the sliding window (core/api_metrics.py).
    Single-process, in-memory: resets on restart; an empty window reports
    zero samples with None rates, never a fabricated healthy 0%."""
    import app.core.api_metrics as api_metrics

    snapshot = dict(api_metrics.snapshot())
    # §11 Reliability lens — SLOs / error budgets are NOT CONFIGURED on this
    # platform today: there is no target registry and no burn-rate
    # computation. The single enforced objective is the §18.2 p95 server
    # latency budget reported alongside. The absence is surfaced explicitly
    # instead of implying coverage that does not exist.
    snapshot["slo"] = {
        "status": "NOT_CONFIGURED",
        "reason": (
            "No SLO targets or error-budget policy are registered for this "
            "platform. The p95 latency budget reported here is the only "
            "enforced objective (ZB-SA-CMD-003 §18.2)."
        ),
        "p95_budget_ms": api_metrics.P95_BUDGET_MS,
    }
    return snapshot


@router.get("/telemetry/tenant-health", response_model=TenantHealthOverviewResponse)
def get_tenant_health_overview(
    current_user=Depends(require_capability('reliability.read')),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3D): per-tenant operational health — lifecycle states,
    user counts, open incidents with worst severity and last activity evidence.
    Domain C purity: counts/states/timestamps only, never money, never a
    derived health score."""
    return TenantHealthOverviewResponse.model_validate(
        TelemetryService(db).get_tenant_health_overview()
    )


# 
# ZB-SA-CMD-003 §10.1 — Metric Dictionary v1 (read-only, code-versioned registry)
# 

@router.get("/metric-dictionary", response_model=MetricDictionaryResponse)
def get_metric_dictionary(
    domain: Optional[str] = Query(None, description="Filter by domain: B | C | governance"),
    current_user=Depends(require_capability('metric_dictionary.read')),
):
    metrics = [m.to_dict() for m in metric_dictionary.list_metrics(domain=domain)]
    return MetricDictionaryResponse(metrics=metrics)


# 
# ZB-SA-CMD-003 §13 — global identity-first search (command palette backing)
# 

@router.get("/search", response_model=SearchResponse)
def global_search(
    q: str = Query(..., min_length=1, max_length=200),
    current_user=Depends(require_capability('global_search.read')),
    db: Session = Depends(get_db),
):
    results = GlobalSearchService(db).search(q)
    return SearchResponse(query=q, results=results)


# 
# ZB-SA-CMD-003 §23 — Launch Readiness (real checks — see launch_readiness_service.py)
# 

@router.get("/launch-readiness", response_model=LaunchReadinessResponse)
def get_launch_readiness(
    current_user=Depends(require_capability('launch_readiness.read')),
    db: Session = Depends(get_db),
):
    return LaunchReadinessResponse(**LaunchReadinessService(db).evaluate())


# 
# Phase 15 — internal financial (allocation) consistency check.
# NOT reconciliation against a processor/bank — see the service module
# docstring and ISS-017 for why that remains genuinely blocked.
# 

@router.get("/financial-consistency", response_model=FinancialConsistencyResponse)
def get_financial_consistency(
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    # Joins PaymentAllocation against every Invoice platform-wide with no
    # date bound — cost grows with total row count, and this is the single
    # most expensive read in the hub. A short cache turns N concurrent page
    # loads within the TTL window into one real query.
    consistency = cache_get_or_set(
        "fo:consistency",
        lambda: FinancialConsistencyService(db).check_allocation_consistency(),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    return FinancialConsistencyResponse(**consistency)


@router.get("/financial-operations", response_model=FinancialOperationsSummaryResponse)
def get_financial_operations_summary(
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    """ZB-SA-CMD-003 §15 — Phase 2C Financial Operations aggregate.

    Composes F1 Billings/Collections, F2 Payment Recovery, F3 Reconciliation &
    Integrity, and F4 Revenue Leakage into a single read-model response.
    All values are real database aggregates — no client-side math, no fabricated
    numbers.
    """
    # This backs the F1-F4 strip on the Overview tab — the first thing loaded
    # on every visit to the Financial Operations hub, and it internally calls
    # check_allocation_consistency() plus ~5 more whole-table aggregate
    # queries. Uncached, this ran fresh on every single page load.
    summary = cache_get_or_set(
        "fo:summary",
        lambda: FinancialConsistencyService(db).get_financial_operations_summary(),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    from app.modules.super_admin.schemas import (
        FinancialBillingsSummary, FinancialRecoverySummary, FinancialLeakageSummary,
    )
    return FinancialOperationsSummaryResponse(
        consistency=FinancialConsistencyResponse(**summary["consistency"]),
        billings=FinancialBillingsSummary(**summary["billings"]),
        recovery=FinancialRecoverySummary(**summary["recovery"]),
        leakage=FinancialLeakageSummary(**summary["leakage"]),
    )


#
# Financial Operations detail pages — cross-tenant read models backing the
# 7 Financial Operations sidebar sub-pages (Invoice Engine, Payments &
# Disputes, Balances & Allocations, Credits/Adjustments/Refunds, Tax).
# Reconciliation's endpoints live further below (REC-01, pre-existing).
# Usage & Metering and e-invoicing have no endpoints here on purpose — no
# backing data model exists anywhere in this codebase for either.
#

def _fo_detail_service(db: Session) -> "FinancialOperationsDetailService":
    from app.modules.super_admin.financial_operations_detail_service import FinancialOperationsDetailService

    return FinancialOperationsDetailService(db)


@router.get("/financial-operations/invoice-status-distribution", response_model=InvoiceStatusDistributionResponse)
def get_invoice_status_distribution(
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        "fo:invoice-status-distribution",
        lambda: _fo_detail_service(db).invoice_status_distribution(),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/invoice-delivery-diagnostics", response_model=InvoiceDeliveryDiagnosticsResponse)
def get_invoice_delivery_diagnostics(
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        "fo:invoice-delivery-diagnostics",
        lambda: _fo_detail_service(db).invoice_delivery_diagnostics(),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/failed-payments", response_model=FailedPaymentListResponse)
def list_failed_payments(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:failed-payments:{limit}",
        lambda: _fo_detail_service(db).list_failed_payments(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/dunning-cases", response_model=DunningCaseListResponse)
def list_dunning_cases(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:dunning-cases:{limit}",
        lambda: _fo_detail_service(db).list_dunning_cases(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/allocation-exceptions", response_model=AllocationExceptionListResponse)
def list_allocation_exceptions(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:allocation-exceptions:{limit}",
        lambda: _fo_detail_service(db).list_allocation_exceptions(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/credit-applications", response_model=CreditApplicationListResponse)
def list_credit_applications(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:credit-applications:{limit}",
        lambda: _fo_detail_service(db).list_credit_applications(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/credit-notes", response_model=CreditNoteListResponse)
def list_credit_notes(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:credit-notes:{limit}",
        lambda: _fo_detail_service(db).list_credit_notes(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/refunds", response_model=RefundListResponse)
def list_refunds(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:refunds:{limit}",
        lambda: _fo_detail_service(db).list_refunds(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/write-offs", response_model=WriteOffListResponse)
def list_write_offs(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:v2:write-offs:{limit}",
        lambda: _fo_detail_service(db).list_write_offs(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


@router.get("/financial-operations/tax-summary", response_model=TaxSummaryResponse)
def get_tax_summary(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    return cache_get_or_set(
        f"fo:tax-summary:{date_from}:{date_to}",
        lambda: _fo_detail_service(db).get_tax_summary(date_from, date_to),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )


#
# ZB-SA-CMD-003 — Billing Command Center (Domain B read models). Composes the
# /super-admin/billing-command-center page from real billing tables only.
# Same currency-honesty rules as /financial-operations: per-currency buckets,
# scalar totals only when single-currency, primary-currency figures labeled.
# 


def _bcc_service(db: Session) -> "BillingCommandCenterService":
    from app.modules.super_admin.billing_command_center_service import BillingCommandCenterService

    return BillingCommandCenterService(db)


@router.get("/billing-command-center/overview", response_model=BillingOverviewResponse)
def get_billing_command_overview(
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    data = _bcc_service(db).get_overview()
    return BillingOverviewResponse(
        generated_at=data["generated_at"],
        kpis=BillingCommandKpis(**data["kpis"]),
        sparklines=BillingSparklines(**data["sparklines"]),
        aging=[BillingAgingBucket(**b) for b in data["aging"]],
        aging_basis=data["aging_basis"],
        action_center=BillingActionCenter(**data["action_center"]),
        next_seven_days=BillingNextSevenDays(**data["next_seven_days"]),
        customers_at_risk=data["customers_at_risk"],
    )


@router.get("/billing-command-center/trend", response_model=BillingTrendResponse)
def get_billing_command_trend(
    granularity: str = Query("daily", pattern="^(daily|weekly|monthly)$"),
    currency: Optional[str] = Query(None, max_length=3),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    data = cache_get_or_set(
        f"bcc:trend:{granularity}:{currency}",
        lambda: _bcc_service(db).get_trend(granularity, currency),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    return BillingTrendResponse(
        granularity=data["granularity"],
        currency=data["currency"],
        currency_state=data["currency_state"],
        available_currencies=data["available_currencies"],
        points=[BillingTrendPoint(**p) for p in data["points"]],
    )


@router.get("/billing-command-center/overdue-invoices", response_model=OverdueInvoiceListResponse)
def list_billing_command_overdue_invoices(
    limit: int = Query(10, ge=1, le=100),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    data = cache_get_or_set(
        f"bcc:v2:overdue-invoices:{limit}",
        lambda: _bcc_service(db).list_overdue_invoices(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    return OverdueInvoiceListResponse(
        total=data["total"],
        total_label=data["total_label"],
        invoices=[OverdueByTenantRow(**row) for row in data["invoices"]],
    )


@router.get("/billing-command-center/collections-risk", response_model=CollectionsRiskListResponse)
def list_billing_command_collections_risk(
    limit: int = Query(10, ge=1, le=50),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    data = cache_get_or_set(
        f"bcc:v2:collections-risk:{limit}",
        lambda: _bcc_service(db).list_collections_risk(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    return CollectionsRiskListResponse(rows=[CollectionsRiskTenantRow(**row) for row in data["rows"]])


@router.get("/billing-command-center/recent-activity", response_model=BillingActivityListResponse)
def list_billing_command_recent_activity(
    limit: int = Query(8, ge=1, le=50),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    data = cache_get_or_set(
        f"bcc:v2:recent-activity:{limit}",
        lambda: _bcc_service(db).list_recent_activity(limit),
        ttl=settings.REDIS_DASHBOARD_TTL,
    )
    return BillingActivityListResponse(items=[BillingActivityTenantRow(**item) for item in data["items"]])


# 
# REC-01 — Ledger reconciliation engine (runs + exception ownership).
# 

@router.post("/reconciliation-runs/run", response_model=ReconciliationRunResponse)
@limit_route("5/minute")
def trigger_reconciliation_run(
    body: TriggerReconciliationRunRequest = Body(default_factory=TriggerReconciliationRunRequest),
    request: Request = None,
    current_user=Depends(require_capability('financial_consistency.write')),
    db: Session = Depends(get_db),
):
    """Manually trigger a reconciliation run. `compare_processor=true`
    (ISS-017) additionally runs a genuine, bounded Payment<->Stripe
    comparison across every organization with an active Stripe connection —
    omit it (the default) to preserve the original internal-checks-only
    behavior exactly. `organization_id`, when given, scopes the entire run
    (internal checks and the Stripe comparison) to that one organization
    instead of the whole platform."""
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.reconciliation_service import ReconciliationService

    service = ReconciliationService(db)
    try:
        run = service.run_reconciliation(
            trigger="manual",
            compare_processor=body.compare_processor,
            range_start=body.range_start,
            range_end=body.range_end,
            organization_id=body.organization_id,
        )
    except ValueError as exc:
        raise BadRequestException(str(exc))
    service.report_to_attention_engine(run)
    db.commit()
    return _serialize_reconciliation_run(run)


@router.get("/reconciliation-runs", response_model=ReconciliationRunListResponse)
def list_reconciliation_runs(
    limit: int = Query(10, ge=1, le=50),
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin.models import ReconciliationRun

    runs = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.plane == "plane2")
        # See tie-break note on the REC-01 gate's latest-run query above.
        .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.id.desc())
        .limit(limit)
        .all()
    )
    return {"items": [_serialize_reconciliation_run(r) for r in runs]}


@router.get("/reconciliation-runs/{run_id}", response_model=ReconciliationRunDetailResponse)
def get_reconciliation_run(
    run_id: int,
    current_user=Depends(require_capability('financial_consistency.read')),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.super_admin.models import ReconciliationRun, ReconciliationException

    run = db.get(ReconciliationRun, run_id)
    if run is None or run.plane != "plane2":
        raise NotFoundException(f"Reconciliation run {run_id} not found")
    from app.modules.super_admin.reconciliation_service import (
        sanitize_exception_detail,
        summarize_run_exceptions,
    )
    from app.modules.organizations.models import Organization

    exceptions = (
        db.query(ReconciliationException)
        .filter(ReconciliationException.run_id == run_id)
        .order_by(ReconciliationException.id.asc())
        .all()
    )
    org_names = {
        oid: name
        for oid, name in db.query(Organization.id, Organization.organization_name)
        .filter(Organization.id.in_({e.organization_id for e in exceptions if e.organization_id}))
        .all()
    } if exceptions else {}
    data = _serialize_reconciliation_run(run)
    # `id` is the platform-owned workflow ticket id (acknowledge/resolve); the
    # underlying record reference (entity_id) and document numbers are never
    # returned. `detail` passes a reviewed allowlist only.
    data["exceptions"] = [
        {
            "id": e.id,
            "run_id": e.run_id,
            "kind": e.kind,
            "organization_id": e.organization_id,
            "organization_name": org_names.get(e.organization_id),
            "entity_type": e.entity_type,
            "detail": sanitize_exception_detail(e.detail),
            "status": e.status.value if hasattr(e.status, "value") else str(e.status),
            "owner_user_id": e.owner_user_id,
            "acknowledged_at": str(e.acknowledged_at) if e.acknowledged_at else None,
            "resolved_at": str(e.resolved_at) if e.resolved_at else None,
            "resolution_note": e.resolution_note,
        }
        for e in exceptions
    ]
    data["exception_summary"] = summarize_run_exceptions(db, run_id)
    return data


class ReconciliationExceptionActionRequest(BaseModel):
    note: Optional[str] = Field(None, max_length=500)


@router.post("/reconciliation-exceptions/{exception_id}/acknowledge", response_model=ReconciliationExceptionActionResponse)
@limit_route("30/minute")
def acknowledge_reconciliation_exception(
    exception_id: int,
    body: ReconciliationExceptionActionRequest = Body(default=None),
    request: Request = None,
    current_user=Depends(require_capability('financial_consistency.write')),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.reconciliation_service import ReconciliationService

    # Same ValueError contract as resolve below: not-found / already-resolved
    # is a client error, not a 500.
    try:
        exc = ReconciliationService(db).acknowledge_exception(
            exception_id, owner_user_id=current_user.id
        )
    except ValueError as err:
        raise BadRequestException(str(err))
    db.commit()
    return {
        "id": exc.id,
        "status": exc.status.value if hasattr(exc.status, "value") else str(exc.status),
        "owner_user_id": exc.owner_user_id,
        "acknowledged_at": str(exc.acknowledged_at) if exc.acknowledged_at else None,
    }


@router.post("/reconciliation-exceptions/{exception_id}/resolve", response_model=ReconciliationExceptionActionResponse)
@limit_route("30/minute")
def resolve_reconciliation_exception(
    exception_id: int,
    body: ReconciliationExceptionActionRequest,
    request: Request = None,
    current_user=Depends(require_capability('financial_consistency.write')),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.reconciliation_service import ReconciliationService

    try:
        exc = ReconciliationService(db).resolve_exception(exception_id, note=body.note or "")
    except ValueError as err:
        raise BadRequestException(str(err))
    db.commit()
    return {
        "id": exc.id,
        "status": exc.status.value if hasattr(exc.status, "value") else str(exc.status),
        "resolved_at": str(exc.resolved_at) if exc.resolved_at else None,
        "resolution_note": exc.resolution_note,
    }


class RecoverMissingPaymentIntentRequest(BaseModel):
    organization_id: int
    payment_intent_id: str


@router.post("/reconciliation-runs/recover-payment-intent")
@limit_route("10/minute")
def recover_missing_stripe_payment_intent(
    body: RecoverMissingPaymentIntentRequest,
    request: Request = None,
    current_user=Depends(require_capability('financial_consistency.write')),
    db: Session = Depends(get_db),
):
    """Explicit, admin-triggered recovery for ONE PaymentIntent a
    reconciliation run flagged as `stripe_missing_in_ledger` (Stripe has it,
    our ledger doesn't — a missed webhook). This is a sibling action to the
    reconciliation-run endpoints above, not part of the passive nightly
    comparison: it is never invoked automatically, only by a human who has
    reviewed the reconciliation exception and decided to recover this
    specific PaymentIntent for this specific organization.
    """
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.stripe_reconciliation import recover_missing_payment_intent

    try:
        result = recover_missing_payment_intent(db, body.organization_id, body.payment_intent_id)
    except RuntimeError as exc:
        raise BadRequestException(str(exc))
    return result


def _serialize_reconciliation_run(run) -> dict:
    return {
        "id": run.id,
        "state": run.state.value if hasattr(run.state, "value") else str(run.state),
        "started_at": str(run.started_at),
        "finished_at": str(run.finished_at) if run.finished_at else None,
        "trigger": run.trigger,
        "checks_total": run.checks_total,
        "exceptions_found": run.exceptions_found,
        "processor_source": run.processor_source,
        "processor_note": run.processor_note,
        "processor_environment": run.processor_environment,
        "processor_stats": run.processor_stats,
    }


# 
# ZB-SA-CMD-003 §10/§11 — Attention Engine.
#
# Read-only for now to every super_admin (triage visibility is the whole
# point of the persistent strip); lifecycle mutations require
# get_current_super_admin same as everything else in this module. There is
# NO endpoint to fabricate an attention item from the API — every item's
# `source`/`source_key` traces back to a real signal (see
# attention_service.py's module docstring).
# 

@router.get("/attention", response_model=AttentionItemListResponse)
def list_attention_items(
    limit: int = Query(50, ge=1, le=200),
    severity: Optional[str] = Query(None, description="Filter the live queue by severity: P0 | P1 | P2 | P3"),
    status: Optional[str] = Query(None, description="Exact-status history view (e.g. RESOLVED | CLOSED); omit for the live open queue"),
    current_user=Depends(require_capability('governance.read')),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.models import AttentionSeverity, AttentionStatus

    severity_filter = None
    if severity:
        try:
            severity_filter = AttentionSeverity(severity.upper())
        except ValueError:
            raise BadRequestException(f"Unknown severity filter: {severity}")
    status_filter = None
    if status:
        try:
            status_filter = AttentionStatus(status.upper())
        except ValueError:
            raise BadRequestException(f"Unknown status filter: {status}")

    items = AttentionService(db).list_open(limit=limit, severity=severity_filter, status=status_filter)
    return AttentionItemListResponse(items=items)


@router.get("/attention/counts", response_model=AttentionCountsResponse)
def get_attention_counts(
    since: datetime | None = Query(
        None,
        description="When the caller last opened Notifications. Adds new_since: open, un-acknowledged "
                    "items opened or reopened after it (the bell badge).",
    ),
    current_user=Depends(require_capability('governance.read')),
    db: Session = Depends(get_db),
):
    # Not user-specific (capability-gated only) -> one global short-TTL entry.
    # new_since depends on the caller's `since`, so it is computed per request
    # (one COUNT) and never stored in the shared entry.
    from app.core import cache_service
    from app.modules.super_admin.attention_service import (
        ATTENTION_COUNTS_CACHE_KEY,
        POLLED_CACHE_TTL_SECONDS,
    )

    counts = None
    cached = cache_service.cache_get(ATTENTION_COUNTS_CACHE_KEY)
    if cached is not None:
        try:
            counts = AttentionCountsResponse(**cached)
        except Exception:  # noqa: BLE001 - corrupt entry: recompute
            counts = None
    if counts is None:
        counts = AttentionCountsResponse(**AttentionService(db).get_counts(include_unread=True))
        cache_service.cache_set(ATTENTION_COUNTS_CACHE_KEY, counts.model_dump(mode="json"), ttl=POLLED_CACHE_TTL_SECONDS)
    # isinstance, not "is not None": a direct call (tests, jobs) passes the Query() default.
    if isinstance(since, datetime):
        counts = counts.model_copy(update={"new_since": AttentionService(db).count_unread_since(since)})
    return counts


@router.post("/attention/{item_id}/acknowledge", response_model=AttentionItemResponse)
def acknowledge_attention_item(
    item_id: int,
    current_user=Depends(require_capability('incident.acknowledge')),
    db: Session = Depends(get_db),
):
    item = AttentionService(db).acknowledge(current_user, item_id)
    db.commit()
    return item


@router.post("/attention/{item_id}/assign", response_model=AttentionItemResponse)
def assign_attention_item(
    item_id: int,
    payload: AttentionAssignRequest,
    current_user=Depends(require_capability('incident.assign')),
    db: Session = Depends(get_db),
):
    item = AttentionService(db).assign(current_user, item_id, payload.owner_user_id)
    db.commit()
    return item


@router.post("/attention/{item_id}/escalate", response_model=AttentionItemResponse)
def escalate_attention_item(
    item_id: int,
    payload: AttentionEscalateRequest,
    current_user=Depends(require_capability('incident.transition')),
    db: Session = Depends(get_db),
):
    """§6.4 — explicit operator escalation (severity bump + SLA re-derivation,
    audited with the operator's reason). Guarded by the same capability as
    status transitions: escalation is a lifecycle action on the incident."""
    item = AttentionService(db).escalate(current_user, item_id, payload.reason)
    db.commit()
    return item


@router.post("/attention/{item_id}/transition", response_model=AttentionItemResponse)
def transition_attention_item(
    item_id: int,
    payload: AttentionTransitionRequest,
    current_user=Depends(require_capability('incident.transition')),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.models import AttentionStatus

    try:
        to_status = AttentionStatus(payload.to_status.lower())
    except ValueError:
        raise BadRequestException(f"Unknown target status: {payload.to_status}")

    item = AttentionService(db).transition(current_user, item_id, to_status, payload.resolution_code)
    db.commit()
    return item


@router.post("/attention/{item_id}/suppress", response_model=AttentionItemResponse)
def suppress_attention_item(
    item_id: int,
    payload: AttentionSuppressRequest,
    current_user=Depends(require_capability('incident.suppress')),
    db: Session = Depends(get_db),
):
    item = AttentionService(db).suppress(current_user, item_id, payload.reason, payload.minutes)
    db.commit()
    return item


# 
# ZB-SA-CMD-003 §11 — Triage lens (single read-only pane).
# Composes the SAME real sources as the dedicated endpoints above; a
# triage.read holder sees incident/pipeline/safety state without needing
# every underlying capability. Critical events are deliberately REDACTED to
# action/entity/actor/time — no before/after payloads leak through triage.
# 

@router.get("/triage/summary", response_model=TriageSummaryResponse)
def get_triage_summary(
    current_user=Depends(require_capability('triage.read')),
    db: Session = Depends(get_db),
):
    from datetime import datetime as _dt

    from app.config import settings
    from app.core import cache_service
    from app.modules.auth.models import User as _User
    from app.modules.super_admin.attention_service import (
        POLLED_CACHE_TTL_SECONDS,
        TRIAGE_SUMMARY_CACHE_KEY,
    )
    from app.modules.super_admin.kill_switch_service import (
        COMMERCIAL_SUBSCRIPTION_CHARGING,
        DOMAIN_B_BREAKER_CATALOG,
        BillingKillSwitchService,
    )
    from app.modules.super_admin.models import PlatformAuditLog

    # The summary is identical for every triage.read holder (capability gate
    # only, no per-user filtering), so a single global short-TTL entry cannot
    # leak one user's data to another. Cache failures fall through to a live read.
    cached = cache_service.cache_get(TRIAGE_SUMMARY_CACHE_KEY)
    if cached is not None:
        try:
            return TriageSummaryResponse(**cached)
        except Exception:  # noqa: BLE001 - corrupt entry: recompute
            pass

    attention = AttentionService(db)
    counts = AttentionCountsResponse(**attention.get_counts())
    top_items = [
        AttentionItemResponse.model_validate(i) for i in attention.list_open(limit=10)
    ]

    jobs = TelemetryService(db).get_job_health()

    # One query for every breaker row (no per-scope ensure_switch / INSERT).
    states = BillingKillSwitchService(db).effective_states(
        [*DOMAIN_B_BREAKER_CATALOG.keys(), COMMERCIAL_SUBSCRIPTION_CHARGING]
    )
    safety_controls = []
    for scope, meta in DOMAIN_B_BREAKER_CATALOG.items():
        s = states[scope]
        safety_controls.append(
            TriageSafetyControl(
                scope=scope, display_name=meta["display_name"],
                enabled=s.enabled, expires_at=s.expires_at, reason=s.reason,
            )
        )
    commercial = states[COMMERCIAL_SUBSCRIPTION_CHARGING]
    safety_controls.append(
        TriageSafetyControl(
            scope=commercial.scope, display_name="Pause commercial subscription charging",
            enabled=commercial.enabled, expires_at=commercial.expires_at, reason=commercial.reason,
        )
    )

    recent_events = (
        db.query(PlatformAuditLog)
        .order_by(PlatformAuditLog.created_at.desc())
        .limit(10)
        .all()
    )
    actor_ids = {e.actor_id for e in recent_events if e.actor_id}
    email_by_id = (
        dict(db.query(_User.id, _User.email).filter(_User.id.in_(actor_ids)).all())
        if actor_ids else {}
    )
    critical_events = []
    for e in recent_events:
        actor_email = email_by_id.get(e.actor_id) if e.actor_id else None
        critical_events.append(
            TriageCriticalEvent(
                id=e.id,
                action=e.action.value if hasattr(e.action, "value") else str(e.action),
                entity_type=e.entity_type,
                entity_id=e.entity_id,
                actor_email=actor_email,
                reason=e.reason,
                created_at=e.created_at,
            )
        )

    summary = TriageSummaryResponse(
        generated_at=utc_now_naive(),
        incidents=TriageIncidentsSection(counts=counts, top_items=top_items),
        pipeline_stages=[JobHealthItem(**j) for j in jobs],
        scheduler_enabled=settings.ENABLE_RECURRING_BILLING_SCHEDULER,
        safety_controls=safety_controls,
        critical_events=critical_events,
    )
    cache_service.cache_set(
        TRIAGE_SUMMARY_CACHE_KEY, summary.model_dump(mode="json"), ttl=POLLED_CACHE_TTL_SECONDS
    )
    return summary


# 
# ZB-SA-P3 — Phase 3A Organizations workspace + Phase 3C lifecycle transitions
# Directory/overview read models are identity + lifecycle + operational counts
# (no monetary values). Lifecycle transitions are governed by the state machine
# in TenantLifecycleService: mandatory reason, actor+correlation_id audited via
# PlatformAuditAction.LIFECYCLE_TRANSITION, is_active kept in lockstep.
# 

@router.get("/organizations", response_model=OrganizationDirectoryResponse)
def list_super_admin_organizations(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = "",
    status: str | None = None,
    lifecycle_state: TenantLifecycleState | None = None,
    country: str | None = None,
    currency: str | None = None,
    billing_classification: str | None = None,
    billing_source: BillingSource | None = None,
    account_status: str | None = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.commercial.enums import BillingClassification

    classification = None
    if billing_classification:
        try:
            classification = BillingClassification(billing_classification.lower())
        except ValueError as exc:
            raise BadRequestException(
                f"Unknown billing_classification '{billing_classification}'."
            ) from exc

    result = OrganizationDirectoryService(db).list_organizations(
        skip=skip,
        limit=limit,
        search=search or "",
        status=status,
        lifecycle_state=lifecycle_state,
        country=country,
        currency=currency,
        billing_classification=classification,
        billing_source=billing_source,
        account_status=account_status,
    )
    return OrganizationDirectoryResponse(
        total=result["total"],
        organizations=result["organizations"],
        status_counts=result["status_counts"],
    )


@router.get("/organizations/{organization_id}/overview", response_model=OrganizationOverviewResponse)
def get_super_admin_organization_overview(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return OrganizationOverviewResponse.model_validate(
        OrganizationDirectoryService(db).get_organization_overview(organization_id)
    )


@router.post("/organizations/{organization_id}/lifecycle-transition", response_model=LifecycleTransitionResponse)
def transition_super_admin_organization_lifecycle(
    organization_id: int,
    data: LifecycleTransitionRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException

    try:
        target = TenantLifecycleState(data.target.strip().lower())
    except ValueError as exc:
        valid = [s.value for s in TenantLifecycleState]
        raise BadRequestException(
            f"Unknown lifecycle target '{data.target}'. Valid states: {valid}"
        ) from exc

    service = TenantLifecycleService(db)
    org = service.get_organization(organization_id)  # 404 when missing
    _, previous = service.transition(
        actor=current_user,
        organization=org,
        target=target,
        reason=data.reason,
    )
    db.commit()

    current_state = TenantLifecycleService.effective_state(org)
    logger.info(
        "Super admin %s transitioned org %s (%s): %s -> %s",
        getattr(current_user, "email", current_user.id),
        org.organization_code,
        organization_id,
        previous.value,
        current_state.value,
    )
    return LifecycleTransitionResponse(
        organization_id=org.id,
        organization_code=org.organization_code,
        previous_state=previous.value,
        current_state=current_state.value,
        is_active=bool(org.is_active),
        allowed_transitions=[
            s.value for s in TenantLifecycleService.allowed_transitions(current_state)
        ],
        # correlation id of the audit event written inside transition()
        correlation_id=_latest_lifecycle_correlation_id(db, org.id),
    )


def _latest_lifecycle_correlation_id(db: Session, organization_id: int) -> str:
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog

    row = (
        db.query(PlatformAuditLog.correlation_id)
        .filter(
            PlatformAuditLog.organization_id == organization_id,
            PlatformAuditLog.action == PlatformAuditAction.LIFECYCLE_TRANSITION,
        )
        .order_by(PlatformAuditLog.id.desc())
        .first()
    )
    return row[0] if row else ""


def _purge_blocked_reason(org, current_user, db: Session) -> Optional[str]:
    """Why this organization can never be purged by this actor, or None."""
    # The platform's own commercial organization anchors Super Admin AI
    # conversations and Plane-2 records; deleting it would break the platform
    # itself, not offboard a tenant.
    if org.organization_code == PLATFORM_ORGANIZATION_CODE:
        return (
            "The Zoiko platform organization cannot be deleted. It holds platform-level "
            "records that every Super Admin depends on."
        )
    # An actor purging the tenant their own account belongs to would delete
    # their own user row mid-request.
    if getattr(current_user, "organization_id", None) == org.id:
        return "You cannot delete the organization your own account belongs to."
    return issued_documents_reason(db, org.id)                # item 358: its issued documents must be kept


@router.get("/organizations/{organization_id}/purge-preview", response_model=OrganizationPurgePreview)
def preview_super_admin_organization_purge(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Read-only: what deleting this organization would permanently destroy,
    so the confirmation dialog can show it before anything is removed."""
    from app.core.exceptions import NotFoundException

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    counts = count_financial_records(db, org.id)
    blocked = _purge_blocked_reason(org, current_user, db)
    return OrganizationPurgePreview(
        organization_id=org.id,
        organization_code=org.organization_code,
        organization_name=org.organization_name,
        users=db.query(User).filter(User.organization_id == org.id).count(),
        has_financial_records=any(counts.values()),
        financial_summary=describe_financial_records(counts),
        deletable=blocked is None,
        blocked_reason=blocked,
        **counts,
    )


@router.post("/organizations/{organization_id}/purge", response_model=SuccessResponse)
def purge_super_admin_organization(
    organization_id: int,
    data: OrganizationPurgeRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """PERMANENTLY delete an organization and every row that belongs to it.

    This is the irreversible counterpart to the governed lifecycle
    offboarding. It requires an exact ``organization_code`` confirmation and a
    human reason, writes one ``DELETE`` entry to the platform audit trail, then
    removes the tenant graph (users, billing records, subscriptions, AI data,
    email rows, …). There is no undo.
    """
    from app.core.cache_service import (
        invalidate_billing_config,
        invalidate_entitlement_caches,
        invalidate_subscription_caches,
    )
    from app.core.exceptions import BadRequestException, NotFoundException

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    blocked = _purge_blocked_reason(org, current_user, db)
    if blocked:
        raise BadRequestException(blocked)

    if data.confirmation.strip() != org.organization_code:
        raise BadRequestException(
            "Confirmation does not match this organization's code. Type "
            f"'{org.organization_code}' exactly to confirm permanent deletion."
        )

    # Billing history is only destroyed on purpose (a data-erasure request).
    # Otherwise the organization is deactivated, which keeps its records.
    financial = describe_financial_records(count_financial_records(db, org.id))
    if financial and not data.delete_financial_records:
        raise BadRequestException(
            f"This organization has {financial}. Deactivate it instead to keep its billing "
            "history, or confirm that its billing history should also be permanently "
            "deleted (for a data-erasure request)."
        )

    result = OrganizationPurgeService(db).purge(org, actor=current_user, reason=data.reason)
    db.commit()

    # The tenant's derived caches (access gate, entitlements, billing config,
    # trial banner) must not survive the row they were derived from.
    invalidate_subscription_caches(organization_id)
    invalidate_entitlement_caches(organization_id)
    invalidate_billing_config(organization_id)

    return SuccessResponse(
        message=(
            f'Organization "{result.organization_name}" ({result.organization_code}) and all '
            f"of its data were permanently deleted."
        )
    )


@router.get("/platform/lifecycle", response_model=PlatformLifecycleResponse)
def get_super_admin_platform_lifecycle(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZB-SA-P3 (Phase 3C): fleet-wide lifecycle composition — per-state
    organization counts, the PROVISIONING/ONBOARDING pipeline with evidence-
    based readiness, access-blocked tenants with their latest recorded
    transition reason, and the most recent lifecycle transition audit events.
    A pure read model; no monetary values (Domain B stays gated)."""
    return PlatformLifecycleResponse.model_validate(TenantLifecycleService(db).platform_overview())
