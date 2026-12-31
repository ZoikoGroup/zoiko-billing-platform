"""
modules/organizations/schemas.py
--------------------------------
"""
import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.credential_rules import validate_public_email
from app.core.organization_name import validate_organization_name
from app.core.phone_rules import validate_phone
from app.modules.commercial.enums import BillingClassification, BillingSource


class OrganizationBase(BaseModel):
    organization_name: str = Field(..., min_length=1, max_length=200)
    display_name: Optional[str] = None
    legal_name: Optional[str] = Field(None, max_length=255)
    industry: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = Field(None, max_length=100)
    state: Optional[str] = Field(None, max_length=100)
    country: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    website: Optional[str] = Field(None, max_length=500)
    tax_no: Optional[str] = None
    registration_number: Optional[str] = None
    # ZB-SA-CMD-003 v3.0: no "USD" default. When omitted, the creation
    # endpoint derives the currency from the organization's country via
    # auth/country_currency.resolve_currency — and an unmapped country is an
    # explicit error, never a silent USD fallback.
    currency: Optional[str] = None
    timezone: str = "UTC"
    fiscal_year_start: Optional[str] = "01-01"
    fiscal_year_end: Optional[str] = "12-31"

    @field_validator("organization_name", "display_name", "legal_name")
    @classmethod
    def _check_names(cls, v: Optional[str], info) -> Optional[str]:
        return validate_organization_name(v, info.field_name.replace("_", " ").capitalize())

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: Optional[str]) -> Optional[str]:
        return validate_public_email(v) if v else v

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = v.strip().upper()
            if not re.match(r"^[A-Z]{3}$", v):
                raise ValueError("currency must be a 3-letter ISO-4217 code")
            from app.modules.auth.country_currency import is_valid_currency_code

            if not is_valid_currency_code(v):
                raise ValueError("currency must be a supported ISO-4217 currency code")
        return v


class OrganizationUpdate(BaseModel):
    organization_name: Optional[str] = Field(None, min_length=1, max_length=200)
    display_name: Optional[str] = None
    legal_name: Optional[str] = Field(None, max_length=255)
    industry: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = Field(None, max_length=100)
    state: Optional[str] = Field(None, max_length=100)
    country: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    website: Optional[str] = Field(None, max_length=500)
    tax_no: Optional[str] = None
    registration_number: Optional[str] = None
    currency: Optional[str] = None
    timezone: Optional[str] = None
    fiscal_year_start: Optional[str] = None
    fiscal_year_end: Optional[str] = None
    require_tenant_approval_for_support_access: Optional[bool] = None

    @field_validator("organization_name", "display_name", "legal_name")
    @classmethod
    def _check_names(cls, v: Optional[str], info) -> Optional[str]:
        return validate_organization_name(v, info.field_name.replace("_", " ").capitalize())

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: Optional[str]) -> Optional[str]:
        return validate_public_email(v) if v else v

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, v: Optional[str]) -> Optional[str]:
        return validate_phone(v)

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = v.strip().upper()
            if not re.match(r"^[A-Z]{3}$", v):
                raise ValueError("currency must be a 3-letter ISO-4217 code")
        return v

    @field_validator("fiscal_year_start", "fiscal_year_end")
    @classmethod
    def _validate_fiscal_year(cls, v: Optional[str]) -> Optional[str]:
        if v:
            v = v.strip()
            if not re.match(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$", v):
                raise ValueError("fiscal year must be in MM-DD format")
        return v


class OrganizationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_name: str
    organization_code: str
    display_name: Optional[str] = None
    logo_url: Optional[str] = None                  # item 356: only GET /organizations/me fills it (the page header)
    legal_name: Optional[str] = None
    industry: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    postal_code: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    tax_no: Optional[str] = Field(None, description="Masked (last 4 only); the full value is never returned")
    # What kind of tax identifier tax_no is (GSTIN, VAT number, EIN, ...), when
    # known. Only populated by the super-admin organization read.
    tax_no_label: Optional[str] = None
    registration_number: Optional[str] = None
    currency: str
    timezone: str
    fiscal_year_start: Optional[str] = None
    fiscal_year_end: Optional[str] = None
    billing_classification: BillingClassification
    billing_source: BillingSource
    is_active: bool
    require_tenant_approval_for_support_access: bool = False
    created_at: datetime
    updated_at: datetime

    @field_validator("tax_no", mode="before")
    @classmethod
    def _mask_tax_no(cls, value):
        from app.modules.tax.identifier_crypto import mask_or_none
        return mask_or_none(value)


class OrganizationListResponse(BaseModel):
    organizations: list[OrganizationResponse]
    total: int


class RecentCustomer(BaseModel):
    id: int
    name: str
    initials: str
    status: str
    statusColor: str
    currency: Optional[str] = None
    company_name: Optional[str] = None
    email: Optional[str] = None
    customer_type: Optional[str] = None
    country: Optional[str] = None
    created_at: Optional[str] = None


class OrganizationDashboardStats(BaseModel):
    total_customers: int = 0
    active_customers: int = 0
    customer_count_rules: dict[str, str] = {}
    active_subscriptions: int = 0
    open_invoices: int = 0
    overdue_invoices: int = 0
    outstanding_amount: float = 0
    revenue_this_month: float = 0
    # Active users with the Billing Admin role (Organization Admins are not
    # counted here; they also manage billing -- see org_admins).
    billing_admins: int = 0
    org_admins: int = 0
    currency: Optional[str] = None
    recent_customers: list[RecentCustomer] = []


class OrganizationDetail(BaseModel):
    id: int
    name: str
    code: str
    status: str
    admin_name: Optional[str] = None
    admin_email: Optional[str] = None
    legal_name: Optional[str] = None
    industry: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    postal_code: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    currency: Optional[str] = None
    timezone: str = "UTC"
    fiscal_year_start: Optional[str] = None
    fiscal_year_end: Optional[str] = None
    # Editable via PUT /organizations/me; returned so the edit form can show
    # (and not blank out) the saved values.
    tax_no: Optional[str] = Field(None, description="Masked (last 4 only); the full value is never returned")
    tax_no_from_registration: bool = False         # item 319: read-only here
    tax_registration_waiting: bool = False
    registration_number: Optional[str] = None
    billing_classification: Optional[BillingClassification] = None
    billing_source: Optional[BillingSource] = None
    # ZB-SEC-PRIV-001 opt-in; editable via PUT /organizations/me, returned so
    # the page shows the real setting instead of assuming one.
    require_tenant_approval_for_support_access: bool = False
    total_customers: int = 0
    active_customers: int = 0
    customer_count_rules: dict[str, str] = {}
    billing_admins: int = 0
    logo_url: Optional[str] = None
    created_at: datetime


# ZB-SA-CMD-003 §19/§20 — tenant-visible privileged support-access log.
# One row per support-access SESSION (grant), not a raw per-event audit
# replay — reads directly from PrivilegedTenantAccessGrant so reason/
# ticket_reference are always present without reconstructing them from
# audit-log metadata.

    @field_validator("tax_no", mode="before")
    @classmethod
    def _mask_tax_no(cls, value):
        from app.modules.tax.identifier_crypto import mask_or_none
        return mask_or_none(value)


class PrivilegedAccessLogEntry(BaseModel):
    id: Optional[int] = None
    requested_at: datetime
    status: str  # pending_approval | approved | active | exited | expired | denied | revoked | expired_unused
    reason: str
    ticket_reference: str
    activated_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None  # exited_at, or expires_at if lazily expired
    correlation_id: str
    is_break_glass: bool = False
    requested_minutes: Optional[int] = None
    expires_at: Optional[datetime] = None
    # pending_approval only: when the request lapses if nobody decides
    approval_expires_at: Optional[datetime] = None
    # denial note or revoke reason, when there is one
    decision_note: Optional[str] = None
    # the temporary login support used in your organization
    support_username: Optional[str] = None


class PrivilegedAccessLogResponse(BaseModel):
    entries: list[PrivilegedAccessLogEntry]


class TenantPrivilegedAccessRevokeRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=2000)


class TenantPrivilegedAccessApproveRequest(BaseModel):
    note: Optional[str] = Field(None, max_length=2000)


class TenantPrivilegedAccessDenyRequest(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)
