"""
modules/organizations/models.py
-------------------------------
Organization model — the multi-tenant root entity of the standalone Billing
Platform. Replaces the old platform's hr.models.Organization.

Every billing row is scoped by organization_id; Super Admin is the only
role that may see across organizations.
"""

from app.core.time_utils import utc_now_naive
import enum
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, ForeignKey, event
from sqlalchemy.orm import relationship

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base
from app.modules.tax.identifier_crypto import EncryptedIdentifier, identifier_hash, last4
from app.modules.commercial.enums import BillingClassification, BillingSource


class TenantLifecycleState(str, enum.Enum):
    """ZB-SA-P3 — tenant lifecycle state machine (Phase 3C).

    Only states supported by the existing business model exist here:
      PROVISIONING  — row created, tenant not yet usable (reserved; the
                      current registration flow skips straight to ONBOARDING).
      ONBOARDING    — registered and active, but setup is incomplete
                      (no approved subscription assigned yet). Stamped by
                      register_enterprise; the tenant can already work while
                      onboarding completes.
      ACTIVE        — onboarded / activated; fully operational.
      SUSPENDED     — Super Admin action; access blocked (is_active=False),
                      records preserved.
      DEACTIVATING  — controlled wind-down started; access blocked.
      DEACTIVATED   — terminal; access permanently removed, history retained
                      (never a hard delete of billing data).

    Kept in lockstep with Organization.is_active by TenantLifecycleService:
    is_active stays False exactly for SUSPENDED/DEACTIVATING/DEACTIVATED so
    every existing auth check that reads is_active keeps its meaning.
    """

    PROVISIONING = "provisioning"
    ONBOARDING = "onboarding"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATING = "deactivating"
    DEACTIVATED = "deactivated"


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, index=True)
    organization_name = Column(String(200), nullable=False)
    organization_code = Column(String(20), unique=True, index=True, nullable=False)

    # Falls back to organization_name when unset — read by pdf_service.py /
    # email_service.py when rendering invoice/quote PDFs and branded emails.
    display_name = Column(String(200), nullable=True)

    # Contact / registration details
    industry = Column(String(100), nullable=True)
    address = Column(Text, nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    country = Column(String(100), nullable=True)
    postal_code = Column(String(20), nullable=True)
    email = Column(String(200), nullable=True)
    phone = Column(String(40), nullable=True)
    website = Column(String(500), nullable=True)
    legal_name = Column(String(255), nullable=True)
    # Single column covering GST/PAN/VAT/TIN. R2-14: encrypted at rest (enc:v1
    # envelope), org-scoped keyed hash and last 4 beside it; the API only ever
    # returns the masked form. Plaintext is decrypted server-side only to print
    # the seller block of an invoice.
    tax_no = Column(EncryptedIdentifier, nullable=True)
    tax_no_hash = Column(String(64), nullable=True, index=True)
    tax_no_last4 = Column(String(4), nullable=True)
    registration_number = Column(String(100), nullable=True)

    # Read by billing's product_service._resolve_org_currency() as the org's
    # base-currency fallback, and by recurring_billing.py's due-subscription
    # scan. ISO-4217 / IANA identifiers.
    currency = Column(String(3), nullable=False, default="USD", server_default="USD")
    timezone = Column(String(100), nullable=False, default="UTC", server_default="UTC")

    # MM-DD format, matching BillingConfiguration.fiscal_year_start/end so the
    # registration data can seed the billing configuration without reformatting.
    fiscal_year_start = Column(String(5), default="01-01", server_default="01-01")
    fiscal_year_end = Column(String(5), default="12-31", server_default="12-31")

    # Commercial-plane stamps (ZB-COM-BILL-001). Set server-side at
    # registration, never accepted from the client, and consumed by the
    # double-charge prevention check. Stored as the enum NAME by
    # CaseInsensitiveEnum.
    billing_classification = Column(
        CaseInsensitiveEnum(BillingClassification),
        default=BillingClassification.COMMERCIAL_STANDALONE,
        server_default="COMMERCIAL_STANDALONE",
        nullable=False,
    )
    billing_source = Column(
        CaseInsensitiveEnum(BillingSource),
        default=BillingSource.REGISTERED_VIA_STANDALONE,
        server_default="REGISTERED_VIA_STANDALONE",
        nullable=False,
    )

    # Tenant is onboarded by /auth/register and becomes active immediately.
    # Super Admin may suspend it.
    is_active = Column(Boolean, default=True, nullable=False)

    # ZB-SA-P3 (Phase 3C) — governed lifecycle state. Defaults to ACTIVE so
    # rows created before this column existed (and any non-registration
    # factory path) remain valid with no data migration; register_enterprise
    # stamps ONBOARDING explicitly for new tenants. Mutated ONLY through
    # TenantLifecycleService.transition (never written directly by routers).
    lifecycle_state = Column(
        CaseInsensitiveEnum(TenantLifecycleState),
        default=TenantLifecycleState.ACTIVE,
        server_default="ACTIVE",
        nullable=False,
    )

    # ZB-SEC-PRIV-001: when True, platform approval alone is insufficient —
    # a tenant admin must also approve before a privileged support grant can
    # be activated. Defaults to False (opt-in by the tenant org admin).
    require_tenant_approval_for_support_access = Column(
        Boolean, default=False, nullable=False, server_default="0",
    )

    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime, default=utc_now_naive, nullable=False)
    updated_at = Column(DateTime, default=utc_now_naive, onupdate=utc_now_naive, nullable=False)

    users = relationship(
        "User",
        back_populates="organization",
        foreign_keys="[User.organization_id]",
    )

    # 1:1 platform-plane relationship (PHASE 6). The CommercialAccount is the
    # org's commercial relationship with Zoiko — distinct from the Billing
    # module's BillingCustomer. billing_source/classification stay here as the
    # Phase 1 server-stamped source of truth.
    commercial_account = relationship(
        "CommercialAccount",
        back_populates="organization",
        uselist=False,
    )

    def __repr__(self):
        return f"<Organization id={self.id} code={self.organization_code} name={self.organization_name!r}>"


@event.listens_for(Organization, "before_insert")
@event.listens_for(Organization, "before_update")
def _organization_tax_no_lookup_columns(mapper, connection, target):
    plain = target.tax_no
    target.tax_no_hash = identifier_hash(target.id, "ORGANIZATION_TAX_NO", plain) if plain and target.id else None
    target.tax_no_last4 = last4(plain) if plain else None


@event.listens_for(Organization, "after_insert")
def _organization_tax_no_hash_after_insert(mapper, connection, target):
    """The organisation id (the hash scope) exists only after the insert."""
    if target.tax_no and not target.tax_no_hash:
        digest = identifier_hash(target.id, "ORGANIZATION_TAX_NO", target.tax_no)
        connection.execute(
            Organization.__table__.update().where(Organization.__table__.c.id == target.id).values(tax_no_hash=digest))
