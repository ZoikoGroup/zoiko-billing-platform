"""
modules/organizations/router.py
-------------------------------
Organization endpoints.

  - Super Admin: list all orgs, create orgs, suspend/reactivate.
  - Org-scoped admins (org_admin / billing_admin): read/update their own
    organization profile.

Registration of a brand-new org happens through /auth/register (public),
which creates the Organization + first org_admin in one transaction.
"""

from app.core.time_utils import utc_now_naive
import logging
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import exc as sa_exc
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.exceptions import BadRequestException, NotFoundException, ForbiddenException
from app.modules.auth.schemas import SuccessResponse
from app.core.dependencies import (
    get_current_super_admin,
    get_current_org_admin,
    get_current_billing_admin,
    get_current_user,
    get_super_admin_organization_id,
)
from app.modules.organizations.schemas import (
    OrganizationBase,
    OrganizationUpdate,
    OrganizationResponse,
    OrganizationListResponse,
    OrganizationDashboardStats,
    OrganizationDetail,
    PrivilegedAccessLogEntry,
    PrivilegedAccessLogResponse,
    TenantPrivilegedAccessRevokeRequest,
    TenantPrivilegedAccessApproveRequest,
    TenantPrivilegedAccessDenyRequest,
    RecentCustomer,
)
from app.modules.commercial.schemas import (
    CommercialAccountResponse,
    CommercialSubscriptionResponse,
)
from app.modules.super_admin.schemas import BillingClassificationUpdate

logger = logging.getLogger("zoiko_billing.organizations")

router = APIRouter(prefix="/organizations", tags=["Organizations"])


def _dispatch_org_created_notification(organization_id: int, actor_email: str) -> None:
    """Send an org-created notification with a background-owned DB session."""
    from app.database import SessionLocal
    from app.modules.organizations.models import Organization
    from app.services.email_service import notify_super_admins_org_created

    db = SessionLocal()
    try:
        organization = db.query(Organization).filter(Organization.id == organization_id).first()
        if organization is not None:
            notify_super_admins_org_created(
                db=db,
                organization=organization,
                actor_email=actor_email,
            )
    except Exception as exc:  # noqa: BLE001 - notification must never affect the committed org
        logger.warning(
            "[email] Super Admin org-created notification failed for org %s: %s",
            organization_id,
            exc,
        )
    finally:
        db.close()


# ── Org-scoped (own organization only) ──────────────────────────────────────

@router.get("/me", response_model=OrganizationResponse)
def get_my_organization(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    org_id = get_organization_id(current_user)
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    out = OrganizationResponse.model_validate(org)
    out.logo_url = _logo_url(db, org_id)
    return out


def _logo_url(db: Session, organization_id: int) -> Optional[str]:
    """Item 356: the company's own logo for the page header and My Organization, the one its documents use."""
    from app.modules.billing.models import BillingConfiguration

    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first()
    return (getattr(config, "logo_url", None) or getattr(config, "invoice_logo_url", None) or "").strip() or None


@router.put("/me", response_model=OrganizationResponse)
def update_my_organization(
    data: OrganizationUpdate,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    org_id = get_organization_id(current_user)
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    updates = data.model_dump(exclude_unset=True)
    if (updates.get("email") or "").lower() != (org.email or "").lower():
        from app.core.email_domain import require_deliverable_email
        require_deliverable_email(updates.get("email"))
    from app.modules.tax.identifier_crypto import is_masked, mask_or_none

    if is_masked(updates.get("tax_no")):
        updates.pop("tax_no")           # a masked value echoed back by a form is never a new identifier
    elif isinstance(updates.get("tax_no"), str):
        updates["tax_no"] = updates["tax_no"].strip() or None
    if "tax_no" in updates and updates["tax_no"] != org.tax_no:
        from app.modules.tax import number_fill

        number_fill.refuse_change(number_fill.organization_state(db, org)["tax_no_from_registration"])
    # Item 381: only a number that changed is checked, with the country and State this save leaves behind.
    from app.core import company_numbers

    country = updates.get("country", org.country)
    if "tax_no" in updates:
        updates["tax_no"] = company_numbers.checked(db, org_id, updates["tax_no"], country, old=org.tax_no,
                                                    state=updates.get("state", org.state))
    if "registration_number" in updates:
        updates["registration_number"] = company_numbers.checked(db, org_id, updates["registration_number"], country,
                                                                 old=org.registration_number, company=True)
    before = {field: getattr(org, field, None) for field in updates}
    for field, value in updates.items():
        setattr(org, field, value)
    # Item 382: the company record and Billing Settings are saved with it, all of them or none.
    from app.modules.organizations import company_details

    also = company_details.follow(db, org_id, getattr(current_user, "id", None), company_details.ORGANIZATION, before, updates)
    # Every settings write leaves an audit row (who, what changed, from what).
    # The tax number is audited masked (last 4 only), never in plaintext.
    changed = {f: v for f, v in updates.items() if str(before.get(f)) != str(v)}
    if changed:
        from app.modules.billing.models import BillingAuditAction
        from app.modules.billing.services.audit_service import BillingAuditService

        def _audit(field, value):
            if field == "tax_no":
                return mask_or_none(value)
            return str(value) if value is not None else None

        BillingAuditService(db).log_no_commit(
            org_id, getattr(current_user, "id", None), BillingAuditAction.UPDATE, "Organization", org.id,
            old_values={f: _audit(f, before[f]) for f in changed},
            new_values={**{f: _audit(f, v) for f, v in changed.items()}, **({"also_updated": also} if also else {})},
        )
    db.commit()
    db.refresh(org)
    if also:
        from app.core import cache_service

        cache_service.invalidate_billing_config(org_id)

    if "country" in updates and updates["country"]:
        # The billing configuration keeps its own copy of the country (registration checks, tax
        # defaults, System Health read it); keep the two in step so they cannot disagree.
        try:
            from app.modules.billing.models import BillingAuditAction, BillingConfiguration
            from app.modules.billing.services.audit_service import BillingAuditService

            cfg = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == org_id).first()
            if cfg is not None and cfg.country != org.country:
                old_country = cfg.country
                cfg.country = org.country
                cfg.updated_by = getattr(current_user, "id", None)
                db.commit()
                BillingAuditService(db).log(
                    org_id, getattr(current_user, "id", None), BillingAuditAction.UPDATE, "BillingConfiguration", cfg.id,
                    old_values={"country": old_country}, new_values={"country": org.country},
                )
        except Exception as e:  # noqa: BLE001 - never fail the organization save over the mirror
            logger.warning("Could not mirror country into the billing configuration for org %s: %s", org_id, e)
            db.rollback()

    if "currency" in updates and updates["currency"]:
        new_currency = updates["currency"].strip().upper()

        # Synchronize BillingConfiguration currency fields to match the new
        # organization currency. This ensures the dashboard, billing settings,
        # and other billing operations use the intended organization currency.
        # Only currency-related fields are updated; operational settings like
        # invoice_prefix, payment terms, date format, language, etc. are preserved.
        try:
            from app.modules.billing.models import BillingConfiguration, CurrencyCode
            from app.modules.billing.services.settings_service import BillingConfigurationService

            config = db.query(BillingConfiguration).filter(
                BillingConfiguration.organization_id == org_id
            ).first()
            if config:
                try:
                    currency_enum = CurrencyCode(new_currency)
                except ValueError:
                    currency_enum = None
                    logger.warning(
                        "Organization %s currency %r is not a valid CurrencyCode; "
                        "BillingConfiguration currency fields not updated",
                        org.organization_code, new_currency,
                    )
                if currency_enum is not None:
                    config.default_currency = currency_enum
                    config.home_currency = currency_enum
                    config.base_currency = currency_enum
                    # Ensure the new currency is in supported_currencies
                    supported = list(config.supported_currencies or [])
                    if new_currency not in supported:
                        supported.append(new_currency)
                        config.supported_currencies = supported
                    cfg_changed = {"base_currency": new_currency, "default_currency": new_currency, "home_currency": new_currency}
                    config.updated_by = getattr(current_user, "id", None)
                    db.commit()
                    from app.modules.billing.models import BillingAuditAction
                    from app.modules.billing.services.audit_service import BillingAuditService

                    BillingAuditService(db).log(
                        org_id, getattr(current_user, "id", None), BillingAuditAction.UPDATE, "BillingConfiguration", config.id,
                        new_values={**cfg_changed, "reason": "organization currency changed"},
                    )
                    logger.info(
                        "Synchronized BillingConfiguration currencies to %s for org %s",
                        new_currency, org.organization_code,
                    )
        except Exception as e:
            logger.warning(
                "Could not synchronize BillingConfiguration currencies for org %s: %s",
                org.organization_code, e,
            )
            db.rollback()

        # Best-effort starter tax catalogue seed (Phase 5.7) -- an org's
        # billing currency is only ever set here or defaults to USD at
        # registration, so this is the point where a currency with a real
        # catalogue entry (e.g. GBP) is actually likely to be selected.
        # Idempotent and never overwrites existing/custom tax rates.
        try:
            from app.modules.billing.services.tax_service import TaxService
            TaxService(db).seed_starter_tax_rates(org.id, org.currency, created_by=current_user.id, country_code=org.country)
        except Exception as e:
            logger.warning("Could not seed starter tax rates for org %s: %s", org.organization_code, e)

    return org


class CompanyDetailChoices(BaseModel):
    version: str = Field(..., max_length=40)
    choices: dict[str, int] = Field(..., min_length=1, max_length=10)


@router.get("/me/company-details", summary="Company details that differ between My Organization, Billing Settings and the company record (item 382)")
def get_company_detail_differences(current_user=Depends(get_current_billing_admin), db: Session = Depends(get_db)):
    from app.core.dependencies import get_organization_id
    from app.modules.organizations import company_details

    return company_details.view(db, get_organization_id(current_user))


@router.post("/me/company-details", summary="Choose one value for the details that differ; it is saved in every place at once (item 382)")
def choose_company_details(data: CompanyDetailChoices, current_user=Depends(get_current_org_admin), db: Session = Depends(get_db)):
    from app.core.dependencies import get_organization_id
    from app.modules.organizations import company_details

    return company_details.choose(db, get_organization_id(current_user), current_user.id, version=data.version, choices=data.choices)


@router.get("/me/dashboard-insights")
def get_my_dashboard_insights(
    date_from: Optional[str] = Query(None, description="YYYY-MM-DD, inclusive (default: 30 days ago)"),
    date_to: Optional[str] = Query(None, description="YYYY-MM-DD, inclusive (default: today)"),
    current_user=Depends(get_current_billing_admin),
    db: Session = Depends(get_db),
):
    """Period KPIs, revenue / payment / invoice-status / customer-growth series and recent activity
    for the caller's own organization (canonical metrics + audit trail)."""
    from app.core.dependencies import get_organization_id
    from app.core.aggregate_cache import cached_aggregate
    from app.modules.organizations.dashboard_insights import build_insights

    org_id = get_organization_id(current_user)
    # ~15 queries per load of the org admin's landing page. Cached per org and
    # dropped on any billing write (audit entries included), like the billing
    # dashboard aggregates; the 30 s TTL bounds anything else (e.g. a renamed user).
    return cached_aggregate(
        "org.dashboard_insights", org_id, {"date_from": date_from, "date_to": date_to},
        lambda: build_insights(db, org_id, date_from, date_to),
    )


@router.get("/me/dashboard-stats", response_model=OrganizationDashboardStats)
def get_my_organization_dashboard_stats(
    current_user=Depends(get_current_billing_admin),
    db: Session = Depends(get_db),
):
    """Org-scoped KPIs for the Organization Admin dashboard — computed from
    the billing module's own tables using SQL-level aggregations."""

    from sqlalchemy import func, case
    from app.core.dependencies import get_organization_id
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import (
        BillingCustomer, CustomerStatus, Subscription, BillingSubscriptionStatus,
        Invoice, InvoiceStatus,
    )
    from app.modules.organizations.models import Organization

    org_id = get_organization_id(current_user)

    org = db.query(Organization).filter(Organization.id == org_id).first()
    org_currency = org.currency if org else None

    # Perf (QA bug #42): this endpoint used to issue 6 separate round trips
    # for what are really just 3 tables' worth of counts (customers,
    # invoices, users) plus a 1-query subscription count -- each paying full
    # network latency to the remote Postgres instance. Collapsing same-table
    # counts into one conditional-aggregation query each cuts that to 4
    # round trips (customers, invoices, subscriptions, users) without
    # changing any of the returned values.
    # Every count and amount here comes from the same canonical source as
    # the billing overview and the Billing Admin workspace
    # (BillingDashboardService.get_kpis / services/metrics.py), so the three
    # screens show the same numbers for the same org.
    from app.modules.billing.services.dashboard_service import BillingDashboardService
    from app.modules.billing.services.metrics import BillingMetrics, open_invoice_clause

    kpis = BillingDashboardService(db).get_kpis(org_id)
    metrics = BillingMetrics(db, org_id)
    # The same customer counts as the Customers dashboard and the billing
    # overview (repositories.customer.customer_counts).
    from app.modules.billing.repositories.customer import CUSTOMER_COUNT_RULES, customer_counts

    counts = customer_counts(db, org_id)
    total_customers, active_customers = counts["total"], counts["active"]
    active_subscriptions = int(kpis.get("active_subscriptions", 0))
    # "Open" = every invoice with money still owed (sent, partially paid and
    # overdue) -- the same set the Outstanding amount sums.
    open_invoices = (
        db.query(func.count(Invoice.id)).filter(Invoice.organization_id == org_id, open_invoice_clause()).scalar()
    ) or 0
    # Same rule as the /invoices?status=overdue list this count links to
    # (flagged OVERDUE, or open and past due).
    from app.modules.billing.repositories.invoice import InvoiceRepository
    overdue_invoices = (
        db.query(func.count(Invoice.id))
        .filter(Invoice.organization_id == org_id, Invoice.is_active == True,  # noqa: E712
                InvoiceRepository.overdue_filter_clause())
        .scalar()
    ) or 0
    outstanding_amount = float(kpis.get("outstanding_amount", 0))
    # Billed revenue issued this calendar month (was all-time revenue under
    # a "This Month" label).
    revenue_this_month = float(kpis.get("monthly_revenue", 0))

    # Active users by role: Billing Admins are users with that role; the
    # Organization Admin(s) also manage billing but are shown separately.
    role_counts = dict(
        db.query(User.role, func.count(User.id))
        .filter(User.organization_id == org_id, User.is_active == True,  # noqa: E712
                User.role.in_([UserRole.BILLING_ADMIN, UserRole.ORG_ADMIN]))
        .group_by(User.role).all()
    )
    billing_admins = int(role_counts.get(UserRole.BILLING_ADMIN, 0))
    org_admins = int(role_counts.get(UserRole.ORG_ADMIN, 0))

    def _customer_name(c) -> str:
        person = " ".join(p for p in (getattr(c, "first_name", None), getattr(c, "last_name", None)) if p)
        return (c.display_name or c.company_name or person or "Unnamed Customer").strip()

    def _initials(name: str) -> str:
        words = [w for w in name.replace("#", " ").split() if w[:1].isalnum()]
        return "".join(w[0] for w in words[:2]).upper() or "U"

    # Newest first, and only live customers: deactivated, suspended, closed
    # and deleted ones are not "recent customers" (they are in the list page).
    recent_customers = [
        RecentCustomer(
            id=c.id,
            name=_customer_name(c),
            initials=_initials(_customer_name(c)),
            status=c.status.value if hasattr(c.status, "value") else str(c.status),
            statusColor="teal" if c.status == CustomerStatus.ACTIVE else "amber" if c.status == CustomerStatus.SUSPENDED else "off",
            currency=c.currency if hasattr(c, "currency") and c.currency else org_currency,
            company_name=c.company_name,
            email=c.email or None,
            customer_type=c.customer_type.value if hasattr(c.customer_type, "value") else (str(c.customer_type) if c.customer_type else None),
            country=getattr(c, "billing_country", None) or None,
            created_at=c.created_at.date().isoformat() if getattr(c, "created_at", None) else None,
        )
        for c in (
            db.query(BillingCustomer)
            .filter(BillingCustomer.organization_id == org_id, BillingCustomer.deleted_at.is_(None),
                    BillingCustomer.status == CustomerStatus.ACTIVE, BillingCustomer.is_active == True)  # noqa: E712
            .order_by(BillingCustomer.created_at.desc(), BillingCustomer.id.desc())
            .limit(5)
            .all()
        )
    ]

    return OrganizationDashboardStats(
        total_customers=total_customers,
        active_customers=active_customers,
        customer_count_rules=CUSTOMER_COUNT_RULES,
        active_subscriptions=active_subscriptions,
        open_invoices=open_invoices,
        overdue_invoices=overdue_invoices,
        outstanding_amount=outstanding_amount,
        revenue_this_month=revenue_this_month,
        billing_admins=billing_admins,
        org_admins=org_admins,
        currency=org_currency,
        recent_customers=recent_customers,
    )


@router.get("/me/privileged-access-log", response_model=PrivilegedAccessLogResponse)
def get_my_privileged_access_log(
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """ZB-SA-CMD-003 §19/§20, ZB-SEC-PRIV-001 — tenant-visible privileged support-access log.
    Includes status (pending, approved, active, revoked, emergency) so tenant sees live state."""
    from app.core.dependencies import get_organization_id
    from app.modules.super_admin.models import PrivilegedTenantAccessGrant
    from app.modules.super_admin.privileged_access_service import PrivilegedAccessService

    org_id = get_organization_id(current_user)
    svc = PrivilegedAccessService(db)

    grants = (
        db.query(PrivilegedTenantAccessGrant)
        .filter(PrivilegedTenantAccessGrant.organization_id == org_id)
        .order_by(PrivilegedTenantAccessGrant.requested_at.desc())
        .limit(limit)
        .all()
    )

    entries = []
    for g in grants:
        g = svc._expire_if_stale(g)
        entries.append(
            PrivilegedAccessLogEntry(
                id=g.id,
                requested_at=g.requested_at,
                status=g.status.value,
                reason=g.reason,
                ticket_reference=g.ticket_reference,
                activated_at=g.activated_at,
                ended_at=g.exited_at or (g.expires_at if g.status.value == "expired" else None),
                correlation_id=g.correlation_id,
                is_break_glass=g.is_break_glass,
                requested_minutes=g.requested_minutes,
                expires_at=g.expires_at,
                approval_expires_at=PrivilegedAccessService.approval_deadline(g),
                decision_note=g.approval_note or g.revoke_reason,
                support_username=g.support_username,
            )
        )
    return PrivilegedAccessLogResponse(entries=entries)


@router.post("/me/privileged-access/{grant_id}/revoke", response_model=SuccessResponse)
def tenant_revoke_privileged_access(
    grant_id: int,
    payload: TenantPrivilegedAccessRevokeRequest,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    """PRV-02, AT-18: Tenant org admin revokes support access immediately.
    Takes effect on the very next request. Returns 404 for grants not of caller's org."""
    from app.core.dependencies import get_organization_id
    from app.modules.super_admin.privileged_access_service import PrivilegedAccessService

    org_id = get_organization_id(current_user)
    svc = PrivilegedAccessService(db)
    svc.revoke_grant(
        actor=current_user,
        grant_id=grant_id,
        reason=payload.reason,
        is_tenant=True,
        tenant_org_id=org_id,
    )
    return {"message": "Privileged access grant revoked successfully."}


@router.post("/me/privileged-access/{grant_id}/approve", response_model=SuccessResponse)
def tenant_approve_privileged_access(
    grant_id: int,
    payload: TenantPrivilegedAccessApproveRequest = None,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    """An org admin approves a support access request. This is the only
    approval: it starts the read-only session immediately."""
    from app.core.dependencies import get_organization_id
    from app.modules.super_admin.privileged_access_service import PrivilegedAccessService

    org_id = get_organization_id(current_user)
    svc = PrivilegedAccessService(db)
    note = payload.note if payload else None
    svc.tenant_approve_grant(
        tenant_user=current_user,
        organization_id=org_id,
        grant_id=grant_id,
        note=note,
    )
    return {"message": "Support access approved. The session is active now."}


@router.post("/me/privileged-access/{grant_id}/deny", response_model=SuccessResponse)
def tenant_deny_privileged_access(
    grant_id: int,
    payload: TenantPrivilegedAccessDenyRequest,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    """An org admin declines a pending support access request."""
    from app.core.dependencies import get_organization_id
    from app.modules.super_admin.privileged_access_service import PrivilegedAccessService

    org_id = get_organization_id(current_user)
    PrivilegedAccessService(db).tenant_deny_grant(
        tenant_user=current_user,
        organization_id=org_id,
        grant_id=grant_id,
        note=payload.note,
    )
    return {"message": "Support access request declined."}


@router.get("/me/detail", response_model=OrganizationDetail)
def get_my_organization_detail(
    current_user=Depends(get_current_billing_admin),
    db: Session = Depends(get_db),
):
    """Richer org profile for the "My Organization" page."""
    from app.modules.tax import number_fill
    from app.core.dependencies import get_organization_id
    from app.modules.organizations.models import Organization
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.repositories.customer import CUSTOMER_COUNT_RULES, customer_counts
    from app.core.exceptions import BadRequestException

    org_id = get_organization_id(current_user)
    try:
        org = db.query(Organization).filter(Organization.id == org_id).first()
    except sa_exc.OperationalError:
        raise BadRequestException("The database is temporarily unavailable. Please try again in a moment.")
    if org is None:
        raise NotFoundException("Organization", "id")

    admin = (
        db.query(User)
        .filter(User.organization_id == org_id, User.role == UserRole.ORG_ADMIN)
        .order_by(User.created_at.asc())
        .first()
    )
    counts = customer_counts(db, org_id)                       # item 349: this page used to count deleted customers too
    billing_admins = (
        db.query(User)
        .filter(User.organization_id == org_id, User.role == UserRole.BILLING_ADMIN, User.is_active == True)  # noqa: E712
        .count()
    )

    return OrganizationDetail(
        id=org.id,
        name=org.organization_name,
        code=org.organization_code,
        status="active" if org.is_active else "deactivated",
        admin_name=f"{admin.first_name} {admin.last_name}".strip() if admin else None,
        admin_email=admin.email if admin else None,
        legal_name=org.legal_name,
        industry=org.industry,
        address=org.address,
        city=org.city,
        state=org.state,
        country=org.country,
        postal_code=org.postal_code,
        email=org.email,
        phone=org.phone,
        website=org.website,
        currency=org.currency,
        timezone=org.timezone,
        fiscal_year_start=org.fiscal_year_start,
        fiscal_year_end=org.fiscal_year_end,
        tax_no=org.tax_no,
        **number_fill.organization_state(db, org),
        registration_number=org.registration_number,
        billing_classification=org.billing_classification,
        billing_source=org.billing_source,
        require_tenant_approval_for_support_access=bool(org.require_tenant_approval_for_support_access),
        total_customers=counts["total"],
        active_customers=counts["active"],
        customer_count_rules=CUSTOMER_COUNT_RULES,
        billing_admins=billing_admins,
        logo_url=_logo_url(db, org_id),
        created_at=org.created_at,
    )



@router.get("/me/commercial-account", response_model=CommercialAccountResponse)
def get_my_commercial_account(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Tenant-facing read of the org's own commercial account (PHASE 6).

    organization_id ALWAYS comes from the authenticated user's token
    (get_organization_id) — a client-supplied organization_id is never
    trusted, so org A cannot read org B's account here. Read-only: tenants
    cannot change status / billing_source / billing_classification.

    Lazily ensures the account exists so pre-CommercialAccount tenants get a
    record without a data migration.
    """
    from app.core.dependencies import get_organization_id
    from app.modules.commercial.schemas import CommercialSubscriptionSummary
    from app.modules.commercial.service import (
        CommercialAccountService,
        CommercialSubscriptionService,
    )
    from app.modules.organizations.models import Organization

    org_id = get_organization_id(current_user)
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    account = CommercialAccountService(db).ensure_commercial_account(org_id)
    db.commit()  # persist a lazily-created account (get_db never commits)

    # PHASE 9: the tenant's own read-only view now also reports charging
    # readiness (double-charge prevention) and its current open subscription.
    can_charge = CommercialAccountService(db).can_charge(org)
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


@router.get("/me/commercial-subscription", response_model=CommercialSubscriptionResponse)
def get_my_commercial_subscription(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Tenant-facing read of the org's OWN commercial subscription (PHASE 7).

    organization_id ALWAYS comes from the authenticated user's token
    (get_organization_id) — org A can never read org B's subscription here.
    Read-only: tenants cannot change subscription status or plan.

    Returns the current open subscription when one exists, otherwise the most
    recent historical one; 404 if the org has never had a subscription
    (registration does not auto-assign one because no approved default plan
    exists in Phase 7).
    """
    from app.core.dependencies import get_organization_id
    from app.modules.commercial.models import (
        CommercialAccount,
        CommercialPlan,
        CommercialSubscription,
    )
    from app.modules.commercial.service import CommercialSubscriptionService
    from app.modules.organizations.models import Organization

    org_id = get_organization_id(current_user)
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    account = db.query(CommercialAccount).filter(CommercialAccount.organization_id == org_id).first()
    if account is None:
        raise NotFoundException("Commercial Subscription", "organization_id")

    svc = CommercialSubscriptionService(db)
    subscription = svc.get_active_subscription(account.id)
    if subscription is None:
        subscription = svc.get_most_recent_subscription(account.id)
    if subscription is None:
        raise NotFoundException("Commercial Subscription", "organization_id")

    plan = db.query(CommercialPlan).filter(CommercialPlan.id == subscription.commercial_plan_id).first()

    return CommercialSubscriptionResponse(
        id=subscription.id,
        commercial_account_id=subscription.commercial_account_id,
        organization_id=org.id,
        organization_code=org.organization_code,
        organization_name=org.organization_name,
        commercial_plan_id=subscription.commercial_plan_id,
        plan_code=plan.plan_code if plan else "",
        plan_name=plan.plan_name if plan else "",
        status=subscription.status,
        start_at=subscription.start_at,
        end_at=subscription.end_at,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
    )


# ── Super Admin only ────────────────────────────────────────────────────────
@router.get("/", response_model=OrganizationListResponse)
def list_organizations(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query("", description="Search by name or code"),
    include_inactive: bool = Query(True),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization

    query = db.query(Organization)
    if search:
        like = f"%{search}%"
        query = query.filter(
            (Organization.organization_name.ilike(like))
            | (Organization.organization_code.ilike(like))
        )
    if not include_inactive:
        query = query.filter(Organization.is_active == True)
    total = query.count()
    orgs = (
        query.order_by(Organization.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return OrganizationListResponse(organizations=orgs, total=total)


@router.get("/{organization_id}", response_model=OrganizationResponse)
def get_organization(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    # Tenants usually enter their company identity in Billing Settings / the
    # tax legal entity, not on the Organization row; fill the empty columns
    # from there (read-only; tax identifiers stay masked).
    from app.modules.organizations.profile_fallback import compose_super_admin_profile
    return OrganizationResponse(**compose_super_admin_profile(db, org))


@router.post("/", response_model=OrganizationResponse)
def create_organization(
    data: OrganizationBase,
    background_tasks: BackgroundTasks = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.code_generation import generate_organization_code
    from app.modules.auth.country_currency import resolve_currency
    from app.core.email_domain import require_deliverable_email
    from app.modules.organizations.models import Organization

    require_deliverable_email(data.email)
    from app.core import company_numbers

    data.tax_no = company_numbers.checked(db, None, data.tax_no, data.country, state=data.state)       # item 381
    data.registration_number = company_numbers.checked(db, None, data.registration_number, data.country, company=True)
    code = generate_organization_code(data.organization_name, db)
    # ZB-SA-CMD-003 v3.0: currency is ALWAYS derived from the organization's
    # country unless explicitly supplied — and an unmapped country with no
    # explicit currency is an explicit 400 error, never a silent USD fallback.
    currency = resolve_currency(data.currency, data.country)
    org = Organization(
        organization_name=data.organization_name,
        organization_code=code,
        display_name=data.display_name,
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
        timezone=data.timezone,
        fiscal_year_start=data.fiscal_year_start or "01-01",
        fiscal_year_end=data.fiscal_year_end or "12-31",
        is_active=True,
        created_by_user_id=current_user.id,
    )
    db.add(org)
    # Flush so org.id is assigned before it's used below — the session is
    # autoflush=False (app/database.py), so without this org.id would still
    # be None here and ensure_commercial_account(org.id) would fail.
    db.flush()
    # Provision the platform-plane commercial account in the same transaction
    # (PHASE 6) — every provisioning path creates it. billing_source /
    # billing_classification use the Organization's Phase 1 server-side
    # defaults (COMMERCIAL_STANDALONE / REGISTERED_VIA_STANDALONE); they are
    # never accepted from the client.
    from app.modules.commercial.service import (
        CommercialAccountService,
        CommercialSubscriptionService,
    )
    account = CommercialAccountService(db).ensure_commercial_account(org.id)
    # CommercialSubscription (PHASE 7): this Super-Admin-created-org path
    # carries no registrant plan selection, so it always falls back to the
    # approved is_default plan (a safe no-op if none exists). Flush-only.
    CommercialSubscriptionService(db).provision_default_subscription(account.id)
    # ZB-TAX-ARCH-001 Phase 0: default issuing seller legal entity, same
    # transaction (provisioning only; grants no read access to tenant data).
    from app.modules.tax.legal_entity_service import LegalEntityService
    LegalEntityService(db).ensure_default_entity(org.id, created_by=current_user.id)
    db.flush()

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.CREATE,
        entity_type="Organization",
        entity_id=org.id,
        organization_id=org.id,
        new_values={"organization_name": org.organization_name, "organization_code": code},
    )

    db.commit()
    db.refresh(org)
    logger.info("Super Admin %s created organization %s (%s)", current_user.email, org.organization_name, code)

    # ZB-SA-CMD-003 v3.0: notification is deliberately queued only after the
    # organization transaction commits. The background task opens its own
    # session because the request-scoped session is closed after the response.
    if background_tasks is not None:
        background_tasks.add_task(
            _dispatch_org_created_notification,
            organization_id=org.id,
            actor_email=current_user.email,
        )
    else:
        # Direct service-style callers in the existing test suite do not pass
        # FastAPI's task collector; retain their synchronous notification seam.
        try:
            from app.services.email_service import notify_super_admins_org_created

            notify_super_admins_org_created(
                db=db,
                organization=org,
                actor_email=current_user.email,
            )
        except Exception as exc:  # noqa: BLE001 - notification must never affect the committed org
            logger.warning("[email] Super Admin org-created notification failed for org %s: %s", code, exc)

    return org


@router.patch("/{organization_id}/status", response_model=OrganizationResponse)
def update_organization_status(
    organization_id: int,
    is_active: bool,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    previous_is_active = org.is_active
    org.is_active = is_active

    if previous_is_active != is_active:
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        PlatformAuditService(db).log_no_commit(
            actor_id=current_user.id,
            actor_role="super_admin",
            action=PlatformAuditAction.ACTIVATE if is_active else PlatformAuditAction.DEACTIVATE,
            entity_type="Organization",
            entity_id=org.id,
            organization_id=org.id,
            old_values={"is_active": previous_is_active},
            new_values={"is_active": is_active},
        )

    db.commit()
    db.refresh(org)
    logger.info(
        "Super Admin %s set organization %s is_active=%s",
        current_user.email, org.organization_code, is_active,
    )
    return org


@router.patch("/{organization_id}/billing-classification", response_model=OrganizationResponse)
def update_billing_classification(
    organization_id: int,
    data: BillingClassificationUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Controlled billing_classification mutation (ZB-COM-BILL-001 Phase 2).

    Requires an explicit reason and produces an audited before/after record
    with an effective timestamp — this is authorized+audited, not a
    maker-checker workflow (unlike catalog publishing), matching the
    standard's Phase 2 requirement ("authorization, reason, audit,
    before/after state, effective timestamp") rather than Phase 5's
    material-financial-operation list (which billing_classification changes
    are not part of).

    Environment name is never a factor here by construction — this endpoint
    only ever reads/writes the classification column; nothing in the
    codebase derives charge authorization from APP_ENV/DEBUG (see
    CommercialAccountService.can_charge).
    """
    from app.modules.commercial.enums import BillingClassification
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    try:
        new_classification = BillingClassification(data.billing_classification)
    except ValueError:
        valid = ", ".join(c.value for c in BillingClassification)
        raise BadRequestException(
            f"Invalid billing_classification '{data.billing_classification}'. Valid values: {valid}."
        )

    previous_classification = org.billing_classification
    if previous_classification == new_classification:
        return org  # no-op: no audit row for a non-change, matching the CommercialPlan convention

    org.billing_classification = new_classification

    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    effective_at = utc_now_naive()
    PlatformAuditService(db).log_no_commit(
        actor_id=current_user.id,
        actor_role="super_admin",
        action=PlatformAuditAction.UPDATE,
        entity_type="Organization",
        entity_id=org.id,
        organization_id=org.id,
        old_values={"billing_classification": previous_classification.value},
        new_values={"billing_classification": new_classification.value},
        reason=data.reason,
        metadata={"effective_at": effective_at.isoformat(), "field": "billing_classification"},
    )

    db.commit()
    db.refresh(org)
    logger.info(
        "Super Admin %s changed organization %s billing_classification %s -> %s (reason: %s)",
        current_user.email, org.organization_code,
        previous_classification.value, new_classification.value, data.reason,
    )
    return org


@router.delete("/{organization_id}", response_model=SuccessResponse)
def delete_organization(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Reject destructive tenant deletion in favour of governed offboarding.

    Billing records are financial history and must remain auditable. The
    supported offboarding path is the lifecycle endpoint, which requires an
    explicit reason and moves the tenant through DEACTIVATING/DEACTIVATED
    while preserving all tenant data. Keeping this legacy route explicit also
    prevents a caller from accidentally interpreting a failed hard-delete as
    a partially completed cleanup.
    """
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    raise BadRequestException(
        "Organizations cannot be hard-deleted because billing history must be retained. "
        "Use the governed lifecycle transition endpoint to deactivate this organization."
    )
