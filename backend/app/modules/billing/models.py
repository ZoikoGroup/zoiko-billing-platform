"""
modules/billing/models.py
-------------------------
Enterprise SQLAlchemy ORM models for the Zoiko Billing module.

Follows Zoiko Billing enterprise patterns for multi-tenancy, audit, and RBAC.

Tables (23):
  Core        - billing_settings, billing_customers, customer_contacts
  Catalog     - product_categories, products, pricing_plans, plan_tiers
  Sales       - contracts, quotations, quotation_items
  Recurring   - subscription_plans, subscriptions, subscription_events
  Invoicing   - invoices, invoice_items, invoice_status_history
  Payments    - payment_methods, payments, payment_allocations, payment_attempts
  Credits     - credit_notes, credit_note_applications, refunds, write_offs
  Tax         - tax_rates, taxes
  Collections - dunning_levels, dunning_cases, collections_cases, collection_actions
  Revenue     - revenue_recognition_schedules, revenue_recognition_entries
  Audit       - billing_audit_logs
"""

import enum

from app.core.logo_address import LogoAddress
from app.core.money_type import Money
from app.modules.tax.identifier_crypto import EncryptedIdentifier
from sqlalchemy import (
    Column, Integer, String, Numeric, Boolean, Date, DateTime,
    Text, ForeignKey, JSON, Time, UniqueConstraint,
    Index, CheckConstraint, LargeBinary, false,
)
from sqlalchemy import event, text
from sqlalchemy.schema import FetchedValue
from sqlalchemy.orm import Session, relationship
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.sql import func

from app.database import Base

from app.core.db_types import CaseInsensitiveEnum
from app.modules.tax.enums import TaxContextStatus

# ZB-TAX-ARCH-001 §07: rates are decimal fixed-point, never floats, and must
# hold real-world precision (e.g. New York City 8.875%). Numeric(5, 2) could
# not; 9 digits / 6 decimal places covers 0.000000–100.000000.
TAX_RATE_NUMERIC = Numeric(9, 6)


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class CustomerStatus(str, enum.Enum):
    ACTIVE    = "active"
    INACTIVE  = "inactive"
    SUSPENDED = "suspended"
    CLOSED    = "closed"


class CustomerType(str, enum.Enum):
    BUSINESS   = "business"
    INDIVIDUAL = "individual"
    NON_PROFIT = "non_profit"
    GOVERNMENT = "government"


class ProductType(str, enum.Enum):
    SERVICE      = "service"
    GOOD         = "good"
    SUBSCRIPTION = "subscription"
    USAGE        = "usage"
    RETAINER     = "retainer"
    OTHER        = "other"


class BillingPeriod(str, enum.Enum):
    MONTHLY      = "monthly"
    QUARTERLY    = "quarterly"
    SEMI_ANNUAL  = "semi_annual"
    ANNUAL       = "annual"
    ONE_TIME     = "one_time"


class BillingFrequency(str, enum.Enum):
    ONE_TIME    = "one_time"
    MONTHLY     = "monthly"
    QUARTERLY   = "quarterly"
    YEARLY      = "yearly"
    USAGE_BASED = "usage_based"
    RECURRING   = "recurring"


class PricingModel(str, enum.Enum):
    FLAT      = "flat"
    PER_UNIT  = "per_unit"
    TIERED    = "tiered"
    VOLUME    = "volume"
    GRADUATED = "graduated"


class PriceSource(str, enum.Enum):
    CATALOG      = "catalog"
    PRICING_PLAN = "pricing_plan"
    NEGOTIATED   = "negotiated"
    # services/pricing_engine.py precedence
    CUSTOMER_PRICE_LIST = "customer_price_list"
    DEFAULT_PRICE_LIST  = "default_price_list"


class ResolvedPriceType(str, enum.Enum):
    """Semantics of the price that PriceResolver returned.

    UNIT            - price applies per unit (line total = price * qty)
    LUMP_SUM        - price is the line total regardless of qty
    GRADUATED_TOTAL - price is the computed graduated total (never * qty)
    """
    UNIT            = "unit"
    LUMP_SUM        = "lump_sum"
    GRADUATED_TOTAL = "graduated_total"


class QuoteStatus(str, enum.Enum):
    DRAFT     = "draft"
    SENT      = "sent"
    ACCEPTED  = "accepted"
    REJECTED  = "rejected"
    EXPIRED   = "expired"
    CONVERTED = "converted"
    CANCELLED = "cancelled"


class ContractStatus(str, enum.Enum):
    DRAFT      = "draft"
    ACTIVE     = "active"
    EXPIRED    = "expired"
    TERMINATED = "terminated"
    CANCELLED  = "cancelled"


# Contract statuses that make a linked subscription ineligible for further
# recurring billing. Contract and subscription lifecycles are intentionally
# independent in this domain model (cancelling/terminating a contract never
# mutates subscription.status) — this constant backs an eligibility filter
# applied at billing-selection time, not a cascade. Used by
# SubscriptionRepository.list_due_for_billing, tasks/recurring_billing.py,
# and SubscriptionService.generate_invoice / get_invoice_schedule_summary.
CONTRACT_BLOCKED_STATUSES = {ContractStatus.CANCELLED, ContractStatus.TERMINATED}


class PlanCategory(str, enum.Enum):
    SUBSCRIPTION = "subscription"
    USAGE        = "usage"
    RETAINER     = "retainer"
    BUNDLE       = "bundle"


class BillingSubscriptionStatus(str, enum.Enum):
    ACTIVE    = "active"
    PAUSED    = "paused"
    PAST_DUE  = "past_due"
    CANCELLED = "cancelled"
    EXPIRED   = "expired"


class InvoiceStatus(str, enum.Enum):
    DRAFT     = "draft"
    SENT      = "sent"
    PAID      = "paid"
    OVERDUE   = "overdue"
    CANCELLED = "cancelled"
    PARTIALLY_PAID = "partially_paid"
    REFUNDED  = "refunded"
    # RC2 Phase 3: an invoice (or the remainder of it) that has been written
    # off — collection has been given up on, distinct from REFUNDED (money
    # moved back) or CANCELLED (voided before any collection effort).
    WRITTEN_OFF = "written_off"


class InvoiceType(str, enum.Enum):
    STANDARD     = "standard"
    SUBSCRIPTION = "subscription"
    USAGE        = "usage"
    CREDIT       = "credit"
    DEBIT        = "debit"


class InvoiceItemType(str, enum.Enum):
    PRODUCT    = "product"
    DISCOUNT   = "discount"
    TAX        = "tax"
    SHIPPING   = "shipping"
    ADJUSTMENT = "adjustment"


class PaymentType(str, enum.Enum):
    INVOICE_PAYMENT      = "invoice_payment"
    SUBSCRIPTION_PAYMENT = "subscription_payment"
    MANUAL               = "manual"
    REFUND               = "refund"
    DEPOSIT              = "deposit"


class PaymentStatus(str, enum.Enum):
    PENDING    = "pending"
    PROCESSING = "processing"
    CLEARED    = "cleared"
    FAILED     = "failed"
    CANCELLED  = "cancelled"
    REFUNDED   = "refunded"


class PaymentGatewayType(str, enum.Enum):
    CREDIT_CARD  = "credit_card"
    ACH          = "ach"
    PAYPAL       = "paypal"
    BANK_ACCOUNT = "bank_account"
    WALLET       = "wallet"
    WIRE_TRANSFER = "wire_transfer"
    BANK_TRANSFER = "bank_transfer"
    CASH         = "cash"
    CHECK        = "check"


class PaymentMethodStatus(str, enum.Enum):
    ACTIVE   = "active"
    EXPIRED  = "expired"
    FAILED   = "failed"
    REMOVED  = "removed"


class CreditNoteType(str, enum.Enum):
    REFUND       = "refund"
    ADJUSTMENT   = "adjustment"
    PROMOTIONAL  = "promotional"
    WRITE_OFF    = "write_off"
    CANCELLATION = "cancellation"
    # RC2: reason-based credit note types (additive — the five above remain
    # valid for any existing/legacy credit notes).
    FULL_CREDIT         = "full_credit"
    PARTIAL_CREDIT      = "partial_credit"
    ITEM_CREDIT         = "item_credit"
    SERVICE_CREDIT      = "service_credit"
    PRICING_ADJUSTMENT  = "pricing_adjustment"
    TAX_ADJUSTMENT      = "tax_adjustment"
    GOODWILL            = "goodwill"


class CreditNoteStatus(str, enum.Enum):
    DRAFT             = "draft"
    # RC2: an explicit approval gate between DRAFT and ISSUED.
    APPROVED          = "approved"
    ISSUED            = "issued"
    PARTIALLY_APPLIED = "partially_applied"
    FULLY_APPLIED     = "fully_applied"
    VOIDED            = "voided"


class RefundType(str, enum.Enum):
    FULL   = "full"
    PARTIAL = "partial"
    # RC2 Phase 2: reason/origin-based refund types (additive)
    CREDIT_NOTE_REFUND       = "credit_note_refund"
    OVERPAYMENT_REFUND       = "overpayment_refund"
    DUPLICATE_PAYMENT_REFUND = "duplicate_payment_refund"
    MANUAL_REFUND            = "manual_refund"
    OFFLINE_REFUND           = "offline_refund"


class RefundStatus(str, enum.Enum):
    PENDING    = "pending"   # legacy pre-RC2-Phase-2 value, kept for backward compatibility
    DRAFT             = "draft"
    PENDING_APPROVAL  = "pending_approval"
    APPROVED          = "approved"
    PROCESSING = "processing"
    COMPLETED  = "completed"
    FAILED     = "failed"
    REJECTED   = "rejected"
    CANCELLED         = "cancelled"


class RefundSource(str, enum.Enum):
    INVOICE                 = "invoice"
    PAYMENT                 = "payment"
    CREDIT_NOTE             = "credit_note"
    CUSTOMER_CREDIT_BALANCE = "customer_credit_balance"


class RefundMethod(str, enum.Enum):
    BANK_TRANSFER      = "bank_transfer"
    CARD_REFUND        = "card_refund"
    UPI                = "upi"
    CASH               = "cash"
    CHEQUE             = "cheque"
    WALLET             = "wallet"
    MANUAL_ADJUSTMENT  = "manual_adjustment"


class IntegrationEnvironment(str, enum.Enum):
    TEST = "test"
    LIVE = "live"


class IntegrationConnectionStatus(str, enum.Enum):
    """Normalized Zoiko-level status for a tenant's Stripe Connect account —
    derived from the raw charges_enabled/payouts_enabled/requirements fields
    on the Stripe Account object, so the rest of the platform never has to
    reason about Stripe's own vocabulary directly."""
    PENDING_ONBOARDING    = "pending_onboarding"
    ONBOARDING_INCOMPLETE = "onboarding_incomplete"
    ACTION_REQUIRED       = "action_required"
    ACTIVE                = "active"
    RESTRICTED            = "restricted"
    DISABLED              = "disabled"
    DISCONNECTED          = "disconnected"


class DisputeStatus(str, enum.Enum):
    """Mirrors Stripe's own Dispute.status vocabulary directly (unlike
    PaymentStatus/RefundStatus) since disputes are a Stripe-specific concept
    with no broader internal lifecycle of their own."""
    WARNING_NEEDS_RESPONSE = "warning_needs_response"
    WARNING_UNDER_REVIEW   = "warning_under_review"
    WARNING_CLOSED         = "warning_closed"
    NEEDS_RESPONSE         = "needs_response"
    UNDER_REVIEW           = "under_review"
    WON                    = "won"
    LOST                   = "lost"


class WriteOffType(str, enum.Enum):
    """Note: distinct from the legacy CreditNoteType.WRITE_OFF value — this is
    a first-class Write-off/Financial-Adjustment entity (RC2 Phase 3), not a
    credit note classification."""
    BAD_DEBT               = "bad_debt"
    CUSTOMER_BANKRUPTCY    = "customer_bankruptcy"
    SMALL_BALANCE          = "small_balance"
    DUPLICATE_BALANCE      = "duplicate_balance"
    ACCOUNTING_ADJUSTMENT  = "accounting_adjustment"
    MANUAL_ADJUSTMENT      = "manual_adjustment"
    GOODWILL_ADJUSTMENT    = "goodwill_adjustment"


class AdjustmentType(str, enum.Enum):
    DEBIT_ADJUSTMENT     = "debit_adjustment"
    CREDIT_ADJUSTMENT    = "credit_adjustment"
    TAX_ADJUSTMENT       = "tax_adjustment"
    DISCOUNT_ADJUSTMENT  = "discount_adjustment"
    SERVICE_ADJUSTMENT   = "service_adjustment"
    CURRENCY_ADJUSTMENT  = "currency_adjustment"


class WriteOffSource(str, enum.Enum):
    INVOICE                     = "invoice"
    CUSTOMER_OUTSTANDING_BALANCE = "customer_outstanding_balance"
    RECEIVABLE                  = "receivable"
    ADJUSTMENT_ONLY             = "adjustment_only"


class WriteOffStatus(str, enum.Enum):
    DRAFT             = "draft"
    PENDING_APPROVAL  = "pending_approval"
    APPROVED          = "approved"
    EXECUTED          = "executed"
    REVERSED          = "reversed"
    CANCELLED         = "cancelled"


class TaxType(str, enum.Enum):
    SALES_TAX   = "sales_tax"
    VAT         = "vat"
    GST         = "gst"
    SERVICE_TAX = "service_tax"
    WITHHOLDING = "withholding"
    CUSTOMS     = "customs"


class TaxApplicability(str, enum.Enum):
    PRODUCTS = "products"
    SERVICES = "services"
    BOTH     = "both"


class DunningStatus(str, enum.Enum):
    ACTIVE    = "active"
    RESOLVED  = "resolved"
    ESCALATED = "escalated"
    CLOSED    = "closed"


class CollectionsStatus(str, enum.Enum):
    OPEN        = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED    = "resolved"
    CLOSED      = "closed"
    ESCALATED   = "escalated"


class CollectionsPriority(str, enum.Enum):
    LOW    = "low"
    NORMAL = "normal"
    HIGH   = "high"
    URGENT = "urgent"


class RecognitionMethod(str, enum.Enum):
    IMMEDIATE        = "immediate"
    DAILY_PRORATED   = "daily_prorated"
    MONTHLY_PRORATED = "monthly_prorated"
    MILESTONE        = "milestone"
    MANUAL           = "manual"


class RecognitionStatus(str, enum.Enum):
    PENDING     = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED   = "completed"
    ON_HOLD     = "on_hold"


class BillingAuditAction(str, enum.Enum):
    CREATE    = "create"
    UPDATE    = "update"
    DELETE    = "delete"
    SEND      = "send"
    APPROVE   = "approve"
    REJECT    = "reject"
    PAY       = "pay"
    REFUND    = "refund"
    CANCEL    = "cancel"
    VOID      = "void"
    EXPORT    = "export"
    WRITE_OFF = "write_off"
    REVERSE   = "reverse"


# ═══════════════════════════════════════════════════════════════════════════════
# PRICING ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class PriceListStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"
    DEPRECATED = "deprecated"


class PricingRuleType(str, enum.Enum):
    PERCENTAGE_DISCOUNT = "percentage_discount"
    FIXED_DISCOUNT = "fixed_discount"
    TIER_PRICING = "tier_pricing"
    VOLUME_PRICING = "volume_pricing"
    QUANTITY_BREAK = "quantity_break"
    CUSTOMER_PRICING = "customer_pricing"
    ORGANIZATION_PRICING = "organization_pricing"
    REGIONAL_PRICING = "regional_pricing"
    DATE_BASED_PRICING = "date_based_pricing"
    BUY_GET = "buy_get"
    BUNDLE_PRICING = "bundle_pricing"
    LOYALTY_PRICING = "loyalty_pricing"


class PricingRuleScope(str, enum.Enum):
    PRODUCT = "product"
    PRODUCT_CATEGORY = "product_category"
    CUSTOMER = "customer"
    CUSTOMER_GROUP = "customer_group"
    ORGANIZATION = "organization"
    REGION = "region"
    GLOBAL = "global"


class PricingRuleStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    INACTIVE = "inactive"
    EXPIRED = "expired"
    SCHEDULED = "scheduled"


class DiscountType(str, enum.Enum):
    COUPON = "coupon"
    PROMOTION = "promotion"
    CAMPAIGN = "campaign"
    SEASONAL = "seasonal"
    MANUAL_OVERRIDE = "manual_override"
    AUTOMATIC = "automatic"
    LOYALTY = "loyalty"
    REFERRAL = "referral"
    BULK = "bulk"
    EARLY_BIRD = "early_bird"


class DiscountStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    EXPIRED = "expired"
    EXHAUSTED = "exhausted"
    CANCELLED = "cancelled"
    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"


class TaxPricingType(str, enum.Enum):
    INCLUSIVE = "inclusive"
    EXCLUSIVE = "exclusive"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 01: BILLING SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════


class BillingSetting(Base):
    __tablename__ = "billing_settings"

    id                        = Column(Integer, primary_key=True, index=True)
    organization_id           = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True)
    default_currency          = Column(String(3), default="USD")
    fiscal_year_start         = Column(String(5), default="01-01")
    default_payment_terms     = Column(String(50), default="net_30")
    default_invoice_prefix    = Column(String(10), default="INV-")
    default_quote_prefix      = Column(String(10), default="QTE-")
    auto_generate_invoice_number = Column(Boolean, default=True)
    invoice_number_format     = Column(String(100), nullable=True)
    default_tax_rate_id       = Column(Integer, ForeignKey("tax_rates.id", ondelete="SET NULL"), nullable=True)
    auto_apply_credits        = Column(Boolean, default=True)
    auto_send_invoices        = Column(Boolean, default=False)
    auto_send_receipts        = Column(Boolean, default=True)
    auto_dunning              = Column(Boolean, default=True)
    dunning_level_count       = Column(Integer, default=4)
    payment_reminder_days_before = Column(Integer, default=3)
    late_payment_fee_percentage  = Column(Numeric(5, 2), default=0)
    late_payment_fee_flat     = Column(Money(15, 3), default=0)
    enable_revenue_recognition   = Column(Boolean, default=False)
    enable_multi_currency     = Column(Boolean, default=False)
    billing_email             = Column(String(255), nullable=True)
    billing_phone             = Column(String(30), nullable=True)
    terms_and_conditions      = Column(Text, nullable=True)
    logo_url                  = Column(String(500), nullable=True)
    is_active                 = Column(Boolean, default=True)
    created_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at                = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                = Column(DateTime(timezone=True), onupdate=func.now())


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 02: BILLING CUSTOMERS
# ═══════════════════════════════════════════════════════════════════════════════


class BillingCustomer(Base):
    __tablename__ = "billing_customers"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_code     = Column(String(50), nullable=False)
    company_name      = Column(String(255), nullable=False)
    display_name      = Column(String(255), nullable=False)
    legal_name        = Column(String(255), nullable=True)

    first_name        = Column(String(100), nullable=True)
    last_name         = Column(String(100), nullable=True)
    email             = Column(String(255), nullable=True)
    alternate_email   = Column(String(255), nullable=True)
    mobile            = Column(String(30), nullable=True)
    phone             = Column(String(30), nullable=True)
    website           = Column(String(500), nullable=True)

    designation       = Column(String(100), nullable=True)
    industry          = Column(String(100), nullable=True)
    employee_count    = Column(Integer, nullable=True)
    customer_type     = Column(CaseInsensitiveEnum(CustomerType), default=CustomerType.BUSINESS, nullable=False)

    gst_number        = Column(String(50), nullable=True)
    vat_number        = Column(String(50), nullable=True)
    pan               = Column(String(50), nullable=True)
    tin               = Column(String(50), nullable=True)
    tax_category      = Column(String(50), nullable=True)
    tax_id            = Column(String(100), nullable=True)
    tax_id_type       = Column(String(50), nullable=True)

    billing_address   = Column(Text, nullable=True)
    shipping_address  = Column(Text, nullable=True)
    billing_country   = Column(String(100), nullable=True)
    shipping_country  = Column(String(100), nullable=True)
    payment_terms     = Column(String(50), default="net_30")
    currency          = Column(String(3), default="USD")
    credit_limit      = Column(Money(15, 3), default=0)
    credit_days       = Column(Integer, nullable=True)
    price_list        = Column(String(100), nullable=True)
    # Price list the pricing engine uses for this customer (before the org default).
    price_list_id     = Column(Integer, ForeignKey("price_lists.id", ondelete="SET NULL"), nullable=True, index=True)
    # "Billed by" (item 82): the company that bills this customer; empty = not chosen
    billed_by_entity_id = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="SET NULL",
                                                     name="fk_billing_customers_billed_by_entity_id", use_alter=True), nullable=True)
    stripe_customer_id = Column(String(255), nullable=True, index=True)

    outstanding_balance = Column(Money(15, 3), default=0)
    total_revenue       = Column(Money(15, 3), default=0)
    total_invoices      = Column(Integer, default=0)
    total_payments      = Column(Integer, default=0)
    lifetime_value      = Column(Money(15, 3), default=0)
    credit_balance      = Column(Money(15, 3), default=0)

    notes             = Column(Text, nullable=True)
    tags              = Column(JSON, nullable=True)
    custom_fields     = Column(JSON, nullable=True)
    status            = Column(CaseInsensitiveEnum(CustomerStatus), default=CustomerStatus.ACTIVE, nullable=False, index=True)
    is_active         = Column(Boolean, default=True)
    deleted_at        = Column(DateTime, nullable=True)
    created_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at        = Column(DateTime(timezone=True), onupdate=func.now())
    version           = Column(Integer, nullable=False, default=1, server_default="1")

    organization      = relationship("Organization", foreign_keys=[organization_id])
    contacts          = relationship("CustomerContact", back_populates="customer", lazy="selectin")
    invoices          = relationship("Invoice", back_populates="customer", foreign_keys="Invoice.customer_id")
    subscriptions     = relationship("Subscription", back_populates="customer", foreign_keys="Subscription.customer_id")
    payments          = relationship("Payment", back_populates="customer", foreign_keys="Payment.customer_id")
    credit_notes      = relationship("CreditNote", back_populates="customer", foreign_keys="CreditNote.customer_id")
    refunds           = relationship("Refund", back_populates="customer", foreign_keys="Refund.customer_id")
    write_offs        = relationship("WriteOff", back_populates="customer", foreign_keys="WriteOff.customer_id")
    quotations        = relationship("Quotation", back_populates="customer", foreign_keys="Quotation.customer_id")
    contracts_rel     = relationship("Contract", back_populates="customer", foreign_keys="Contract.customer_id")
    dunning_cases     = relationship("DunningCase", back_populates="customer", foreign_keys="DunningCase.customer_id")
    collections_cases = relationship("CollectionsCase", back_populates="customer", foreign_keys="CollectionsCase.customer_id")
    promise_to_pays   = relationship("PromiseToPay", back_populates="customer", foreign_keys="PromiseToPay.customer_id")

    __table_args__ = (
        UniqueConstraint("organization_id", "customer_code", name="uq_billing_customers_org_code"),
    )

    def __repr__(self):
        return f"<BillingCustomer id={self.id} code={self.customer_code} name={self.company_name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 03: CUSTOMER CONTACTS
# ═══════════════════════════════════════════════════════════════════════════════


class CustomerContact(Base):
    __tablename__ = "customer_contacts"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id     = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    salutation      = Column(String(20), nullable=True)
    first_name      = Column(String(100), nullable=False)
    last_name       = Column(String(100), nullable=False)
    email           = Column(String(255), nullable=False)
    phone           = Column(String(30), nullable=True)
    mobile          = Column(String(30), nullable=True)
    job_title       = Column(String(200), nullable=True)
    department      = Column(String(100), nullable=True)
    is_primary      = Column(Boolean, default=False)
    is_active       = Column(Boolean, default=True)
    notes           = Column(Text, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    customer        = relationship("BillingCustomer", back_populates="contacts")

    __table_args__ = (
        UniqueConstraint("customer_id", "email", name="uq_customer_contacts_customer_email"),
    )

    def __repr__(self):
        return f"<CustomerContact id={self.id} name={self.first_name} {self.last_name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 04: PRODUCT CATEGORIES
# ═══════════════════════════════════════════════════════════════════════════════


class ProductCategory(Base):
    __tablename__ = "product_categories"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name            = Column(String(200), nullable=False)
    code            = Column(String(50), nullable=False)
    description     = Column(Text, nullable=True)
    parent_id       = Column(Integer, ForeignKey("product_categories.id", ondelete="SET NULL"), nullable=True)
    sort_order      = Column(Integer, default=0)
    icon            = Column(String(50), nullable=True)
    color           = Column(String(7), nullable=True)
    is_active       = Column(Boolean, default=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    children        = relationship("ProductCategory", backref="parent", remote_side=[id])
    products        = relationship("Product", back_populates="category")

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_product_categories_org_code"),
    )

    def __repr__(self):
        return f"<ProductCategory id={self.id} name={self.name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 05: PRODUCTS
# ═══════════════════════════════════════════════════════════════════════════════


class Product(Base):
    __tablename__ = "products"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    category_id       = Column(Integer, ForeignKey("product_categories.id", ondelete="SET NULL"), nullable=True)
    name              = Column(String(255), nullable=False)
    code              = Column(String(50), nullable=False)
    description       = Column(Text, nullable=True)
    product_type      = Column(CaseInsensitiveEnum(ProductType), default=ProductType.SERVICE, nullable=False)
    unit_label        = Column(String(50), nullable=True)
    currency          = Column(String(3), default="USD")
    default_price     = Column(Money(15, 3), default=0)
    cost_price        = Column(Money(15, 3), default=0)
    tax_percentage    = Column(TAX_RATE_NUMERIC, default=0)
    tax_inclusive     = Column(Boolean, default=False)
    is_subscribable   = Column(Boolean, default=False)
    is_usage_billable = Column(Boolean, default=False)
    is_active         = Column(Boolean, default=True)
    image_url         = Column(String(2048), nullable=True)
    brand             = Column(String(255), nullable=True)
    billing_frequency = Column(CaseInsensitiveEnum(BillingFrequency), default=BillingFrequency.ONE_TIME, nullable=False)
    default_discount  = Column(Numeric(5, 2), default=0)
    invoice_description = Column(Text, nullable=True)
    original_price    = Column(Money(15, 3), nullable=True)
    tax_category_id   = Column(Integer, nullable=True)
    country           = Column(String(100), nullable=True)
    gst_vat_group     = Column(String(50), nullable=True)
    # "Sold by" (item 82): the company that sells this product; empty = not chosen
    sold_by_entity_id = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="SET NULL", name="fk_products_sold_by_entity_id",
                                                   use_alter=True), nullable=True)
    deleted_at        = Column(DateTime, nullable=True)
    created_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    updated_at        = Column(DateTime(timezone=True), onupdate=func.now())

    category          = relationship("ProductCategory", back_populates="products")
    pricing_plans     = relationship("PricingPlan", back_populates="product")

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_products_org_code"),
    )

    def __repr__(self):
        return f"<Product id={self.id} code={self.code} name={self.name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 06: PRICING PLANS
# ═══════════════════════════════════════════════════════════════════════════════


class PricingPlan(Base):
    __tablename__ = "pricing_plans"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    product_id        = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    name              = Column(String(255), nullable=False)
    billing_period    = Column(CaseInsensitiveEnum(BillingPeriod), nullable=False)
    billing_cycle_count = Column(Integer, default=0)
    pricing_model     = Column(CaseInsensitiveEnum(PricingModel), default=PricingModel.FLAT, nullable=False)
    unit_price        = Column(Numeric(16, 4), nullable=True)
    # The plan's own currency (None only on rows older than the column; readers
    # fall back to the product's currency).
    currency          = Column(String(3), nullable=True)
    flat_fee          = Column(Money(15, 3), default=0)
    setup_fee         = Column(Money(15, 3), default=0)
    min_quantity      = Column(Integer, default=1)
    max_quantity      = Column(Integer, nullable=True)
    trial_days        = Column(Integer, default=0)
    is_active         = Column(Boolean, default=True)
    effective_from    = Column(Date, nullable=False)
    effective_to      = Column(Date, nullable=True)
    created_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    updated_at        = Column(DateTime(timezone=True), onupdate=func.now())

    product           = relationship("Product", back_populates="pricing_plans")
    tiers             = relationship("PlanTier", back_populates="pricing_plan")

    __table_args__ = (
        UniqueConstraint("product_id", "billing_period", "effective_from", name="uq_pricing_plans_product_period"),
        CheckConstraint("unit_price >= 0", name="ck_pricing_plans_unit_price"),
    )

    def __repr__(self):
        return f"<PricingPlan id={self.id} name={self.name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 07: PLAN TIERS (for tiered/volume/graduated pricing)
# ═══════════════════════════════════════════════════════════════════════════════


class PlanTier(Base):
    __tablename__ = "plan_tiers"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    pricing_plan_id = Column(Integer, ForeignKey("pricing_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    from_quantity   = Column(Integer, nullable=False)
    to_quantity     = Column(Integer, nullable=True)
    unit_price      = Column(Numeric(16, 4), nullable=True)
    flat_fee        = Column(Money(15, 3), default=0)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    pricing_plan    = relationship("PricingPlan", back_populates="tiers")

    __table_args__ = (
        CheckConstraint("from_quantity > 0", name="ck_plan_tiers_from_qty"),
        CheckConstraint("to_quantity IS NULL OR to_quantity > from_quantity", name="ck_plan_tiers_range"),
    )

    def __repr__(self):
        return f"<PlanTier id={self.id} from={self.from_quantity} to={self.to_quantity}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 08: PRICE LISTS
# ═══════════════════════════════════════════════════════════════════════════════


class PriceList(Base):
    __tablename__ = "price_lists"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name                = Column(String(255), nullable=False)
    code                = Column(String(50), nullable=False)
    description         = Column(Text, nullable=True)
    version             = Column(Integer, nullable=False, default=1, server_default="1")
    status              = Column(CaseInsensitiveEnum(PriceListStatus), default=PriceListStatus.DRAFT, nullable=False, index=True)
    currency            = Column(String(3), default="USD")
    is_default          = Column(Boolean, default=False)
    effective_from      = Column(Date, nullable=False)
    effective_to        = Column(Date, nullable=True)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    items               = relationship("PriceListItem", back_populates="price_list", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_price_lists_org_code"),
    )

    def __repr__(self):
        return f"<PriceList id={self.id} code={self.code} version={self.version}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 09: PRICE LIST ITEMS
# ═══════════════════════════════════════════════════════════════════════════════


class PriceListItem(Base):
    __tablename__ = "price_list_items"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    price_list_id       = Column(Integer, ForeignKey("price_lists.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_price          = Column(Numeric(16, 4), nullable=False)
    min_quantity        = Column(Integer, default=1)
    max_quantity        = Column(Integer, nullable=True)
    currency            = Column(String(3), default="USD")
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    price_list          = relationship("PriceList", back_populates="items")
    product             = relationship("Product")

    __table_args__ = (
        UniqueConstraint("price_list_id", "product_id", "min_quantity", name="uq_price_list_items_list_product_qty"),
        CheckConstraint("unit_price >= 0", name="ck_price_list_items_price"),
        CheckConstraint("min_quantity > 0", name="ck_price_list_items_min_qty"),
    )

    def __repr__(self):
        return f"<PriceListItem id={self.id} product={self.product_id} price={self.unit_price}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 10: PRICING RULES
# ═══════════════════════════════════════════════════════════════════════════════


class PricingRule(Base):
    __tablename__ = "pricing_rules"

    id                      = Column(Integer, primary_key=True, index=True)
    organization_id         = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name                    = Column(String(255), nullable=False)
    code                    = Column(String(50), nullable=False)
    description             = Column(Text, nullable=True)
    rule_type               = Column(CaseInsensitiveEnum(PricingRuleType), nullable=False, index=True)
    scope                   = Column(CaseInsensitiveEnum(PricingRuleScope), default=PricingRuleScope.GLOBAL, nullable=False)
    priority                = Column(Integer, default=0)
    stackable               = Column(Boolean, default=True)
    max_stack_count         = Column(Integer, default=1)
    value                   = Column(Numeric(16, 4), nullable=True)
    value_type              = Column(String(20), default="percentage")
    min_quantity            = Column(Integer, nullable=True)
    max_quantity            = Column(Integer, nullable=True)
    buy_quantity            = Column(Integer, nullable=True)
    get_quantity            = Column(Integer, nullable=True)
    get_discount_percentage = Column(Numeric(5, 2), nullable=True)
    customer_id             = Column(Integer, ForeignKey("billing_customers.id", ondelete="CASCADE"), nullable=True)
    customer_group          = Column(String(100), nullable=True)
    product_id              = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=True)
    product_category_id     = Column(Integer, ForeignKey("product_categories.id", ondelete="CASCADE"), nullable=True)
    region                  = Column(String(100), nullable=True)
    country                 = Column(String(100), nullable=True)
    state                   = Column(String(100), nullable=True)
    currency                = Column(String(3), nullable=True)
    effective_from          = Column(Date, nullable=False)
    effective_to            = Column(Date, nullable=True)
    valid_from_time         = Column(Time, nullable=True)
    valid_to_time           = Column(Time, nullable=True)
    days_of_week            = Column(JSON, nullable=True)
    status                  = Column(CaseInsensitiveEnum(PricingRuleStatus), default=PricingRuleStatus.DRAFT, nullable=False, index=True)
    is_active               = Column(Boolean, default=True)
    auto_apply              = Column(Boolean, default=False)
    requires_approval       = Column(Boolean, default=False)
    approved_by             = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at             = Column(DateTime, nullable=True)
    usage_limit             = Column(Integer, nullable=True)
    usage_count             = Column(Integer, default=0)
    per_customer_limit      = Column(Integer, nullable=True)
    deleted_at              = Column(DateTime, nullable=True)
    created_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())

    product                 = relationship("Product", foreign_keys=[product_id])
    product_category        = relationship("ProductCategory", foreign_keys=[product_category_id])
    customer                = relationship("BillingCustomer", foreign_keys=[customer_id])
    approver                = relationship("User", foreign_keys=[approved_by])

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_pricing_rules_org_code"),
        CheckConstraint("priority >= 0", name="ck_pricing_rules_priority"),
        CheckConstraint("value >= 0", name="ck_pricing_rules_value"),
        CheckConstraint("min_quantity IS NULL OR min_quantity > 0", name="ck_pricing_rules_min_qty"),
        CheckConstraint("max_quantity IS NULL OR max_quantity >= min_quantity", name="ck_pricing_rules_max_qty"),
    )

    def __repr__(self):
        return f"<PricingRule id={self.id} code={self.code} type={self.rule_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 11: PRICING RULE TIERS (for tiered/volume pricing rules)
# ═══════════════════════════════════════════════════════════════════════════════


class PricingRuleTier(Base):
    __tablename__ = "pricing_rule_tiers"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    pricing_rule_id     = Column(Integer, ForeignKey("pricing_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    from_quantity       = Column(Integer, nullable=False)
    to_quantity         = Column(Integer, nullable=True)
    discount_percentage = Column(Numeric(5, 2), nullable=True)
    discount_amount     = Column(Money(15, 3), nullable=True)
    unit_price          = Column(Numeric(16, 4), nullable=True)
    flat_fee            = Column(Money(15, 3), default=0)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    pricing_rule        = relationship("PricingRule")

    __table_args__ = (
        CheckConstraint("from_quantity > 0", name="ck_pricing_rule_tiers_from_qty"),
        CheckConstraint("to_quantity IS NULL OR to_quantity > from_quantity", name="ck_pricing_rule_tiers_range"),
    )

    def __repr__(self):
        return f"<PricingRuleTier id={self.id} from={self.from_quantity} to={self.to_quantity}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 12: COUPONS / PROMOTIONS / CAMPAIGNS
# ═══════════════════════════════════════════════════════════════════════════════


class Discount(Base):
    __tablename__ = "discounts"

    id                      = Column(Integer, primary_key=True, index=True)
    organization_id         = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name                    = Column(String(255), nullable=False)
    code                    = Column(String(50), nullable=True)
    description             = Column(Text, nullable=True)
    discount_type           = Column(CaseInsensitiveEnum(DiscountType), nullable=False, index=True)
    discount_value          = Column(Numeric(16, 4), nullable=False)
    value_type              = Column(String(20), default="percentage")
    min_order_amount        = Column(Money(15, 3), nullable=True)
    max_discount_amount     = Column(Money(15, 3), nullable=True)
    currency          = Column(String(3), nullable=True)
    usage_limit             = Column(Integer, nullable=True)
    usage_count             = Column(Integer, default=0)
    per_customer_limit      = Column(Integer, default=1)
    customer_id             = Column(Integer, ForeignKey("billing_customers.id", ondelete="SET NULL"), nullable=True)
    customer_group          = Column(String(100), nullable=True)
    product_ids             = Column(JSON, nullable=True)
    category_ids            = Column(JSON, nullable=True)
    excluded_product_ids    = Column(JSON, nullable=True)
    excluded_category_ids   = Column(JSON, nullable=True)
    valid_from              = Column(DateTime, nullable=False, index=True)
    valid_to                = Column(DateTime, nullable=True, index=True)
    timezone                = Column(String(50), default="UTC")
    stackable               = Column(Boolean, default=False)
    applies_to_sale_items   = Column(Boolean, default=True)
    applies_to_subscription = Column(Boolean, default=False)
    first_order_only        = Column(Boolean, default=False)
    status                  = Column(CaseInsensitiveEnum(DiscountStatus), default=DiscountStatus.DRAFT, nullable=False, index=True)
    is_active               = Column(Boolean, default=True)
    requires_approval       = Column(Boolean, default=False)
    approved_by             = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at             = Column(DateTime, nullable=True)
    auto_apply              = Column(Boolean, default=False)
    deleted_at              = Column(DateTime, nullable=True)
    created_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())

    customer                = relationship("BillingCustomer", foreign_keys=[customer_id])
    approver                = relationship("User", foreign_keys=[approved_by])

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_discounts_org_code"),
        CheckConstraint("discount_value >= 0", name="ck_discounts_value"),
        CheckConstraint("usage_limit IS NULL OR usage_limit > 0", name="ck_discounts_usage_limit"),
    )

    def __repr__(self):
        return f"<Discount id={self.id} code={self.code} type={self.discount_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 13: DISCOUNT USAGES (tracking)
# ═══════════════════════════════════════════════════════════════════════════════


class DiscountUsage(Base):
    __tablename__ = "discount_usages"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    discount_id         = Column(Integer, ForeignKey("discounts.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="SET NULL"), nullable=True, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    quotation_id        = Column(Integer, ForeignKey("quotations.id", ondelete="SET NULL"), nullable=True)
    order_amount        = Column(Money(15, 3), nullable=False)
    discount_amount     = Column(Money(15, 3), nullable=False)
    used_at             = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    discount            = relationship("Discount")
    customer            = relationship("BillingCustomer", foreign_keys=[customer_id])
    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    quotation           = relationship("Quotation", foreign_keys=[quotation_id])

    def __repr__(self):
        return f"<DiscountUsage id={self.id} discount={self.discount_id} amount={self.discount_amount}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 14: CURRENCY PRICING
# ═══════════════════════════════════════════════════════════════════════════════


class CurrencyPricing(Base):
    __tablename__ = "currency_pricing"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    currency            = Column(String(3), nullable=False, index=True)
    price               = Column(Numeric(16, 4), nullable=False)
    cost_price          = Column(Money(15, 3), nullable=True)
    price_list_id       = Column(Integer, ForeignKey("price_lists.id", ondelete="SET NULL"), nullable=True)
    conversion_type     = Column(String(20), default="manual")
    exchange_rate       = Column(Numeric(12, 6), nullable=True)
    exchange_rate_date  = Column(Date, nullable=True)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    product             = relationship("Product", foreign_keys=[product_id])
    price_list          = relationship("PriceList", foreign_keys=[price_list_id])

    __table_args__ = (
        UniqueConstraint("organization_id", "product_id", "currency", name="uq_currency_pricing_org_product_currency"),
        CheckConstraint("price >= 0", name="ck_currency_pricing_price"),
    )

    def __repr__(self):
        return f"<CurrencyPricing id={self.id} product={self.product_id} currency={self.currency} price={self.price}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 15: TAX PRICING
# ═══════════════════════════════════════════════════════════════════════════════


class TaxPricing(Base):
    __tablename__ = "tax_pricing"

    id                      = Column(Integer, primary_key=True, index=True)
    organization_id         = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name                    = Column(String(255), nullable=False)
    code                    = Column(String(50), nullable=False)
    description             = Column(Text, nullable=True)
    tax_type                = Column(CaseInsensitiveEnum(TaxType), nullable=False)
    tax_category_id         = Column(Integer, nullable=True)
    country                 = Column(String(100), nullable=True)
    region                  = Column(String(100), nullable=True)
    state                   = Column(String(100), nullable=True)
    city                    = Column(String(100), nullable=True)
    postal_code             = Column(String(20), nullable=True)
    rate                    = Column(TAX_RATE_NUMERIC, nullable=False)
    pricing_type            = Column(CaseInsensitiveEnum(TaxPricingType), default=TaxPricingType.EXCLUSIVE, nullable=False)
    applies_to_products     = Column(Boolean, default=True)
    applies_to_services     = Column(Boolean, default=True)
    applies_to_shipping     = Column(Boolean, default=False)
    is_compound             = Column(Boolean, default=False)
    compound_order          = Column(Integer, default=0)
    is_recoverable          = Column(Boolean, default=True)
    hsn_sac_code            = Column(String(20), nullable=True)
    effective_from          = Column(Date, nullable=False)
    effective_to            = Column(Date, nullable=True)
    is_default              = Column(Boolean, default=False)
    is_active               = Column(Boolean, default=True)
    deleted_at              = Column(DateTime, nullable=True)
    created_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now())
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_tax_pricing_org_code"),
        CheckConstraint("rate BETWEEN 0 AND 100", name="ck_tax_pricing_rate"),
    )

    def __repr__(self):
        return f"<TaxPricing id={self.id} code={self.code} rate={self.rate}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 16: TAX GROUPS
# ═══════════════════════════════════════════════════════════════════════════════


class TaxRateMapping(Base):
    """Tax Pricing: which tax rate a product, or every product in a category,
    gets when "Auto-calculate tax" fills in a line's rate (services/line_tax.py).
    Exactly one of product_id / category_id is set."""
    __tablename__ = "tax_rate_mappings"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    product_id      = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=True, index=True)
    category_id     = Column(Integer, ForeignKey("product_categories.id", ondelete="CASCADE"), nullable=True, index=True)
    tax_rate_id     = Column(Integer, ForeignKey("tax_rates.id", ondelete="CASCADE"), nullable=False)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "product_id", name="uq_tax_rate_mappings_product"),
        UniqueConstraint("organization_id", "category_id", name="uq_tax_rate_mappings_category"),
        CheckConstraint("(product_id IS NULL) <> (category_id IS NULL)", name="ck_tax_rate_mappings_one_target"),
    )


class TaxGroup(Base):
    __tablename__ = "tax_groups"

    id                      = Column(Integer, primary_key=True, index=True)
    organization_id         = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name                    = Column(String(255), nullable=False)
    code                    = Column(String(50), nullable=False)
    description             = Column(Text, nullable=True)
    country                 = Column(String(100), nullable=True)
    region                  = Column(String(100), nullable=True)
    is_default              = Column(Boolean, default=False)
    is_active               = Column(Boolean, default=True)
    deleted_at              = Column(DateTime, nullable=True)
    created_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by              = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now())
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_tax_groups_org_code"),
    )

    def __repr__(self):
        return f"<TaxGroup id={self.id} code={self.code}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 17: TAX GROUP MEMBERS
# ═══════════════════════════════════════════════════════════════════════════════


class TaxGroupMember(Base):
    __tablename__ = "tax_group_members"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    tax_group_id        = Column(Integer, ForeignKey("tax_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    tax_pricing_id      = Column(Integer, ForeignKey("tax_pricing.id", ondelete="CASCADE"), nullable=False, index=True)
    display_order       = Column(Integer, default=0)
    is_active           = Column(Boolean, default=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    tax_group           = relationship("TaxGroup")
    tax_pricing         = relationship("TaxPricing")

    __table_args__ = (
        UniqueConstraint("tax_group_id", "tax_pricing_id", name="uq_tax_group_members_group_tax"),
    )

    def __repr__(self):
        return f"<TaxGroupMember id={self.id} group={self.tax_group_id} tax={self.tax_pricing_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 18: CONTRACTS
# ═══════════════════════════════════════════════════════════════════════════════


class Contract(Base):
    __tablename__ = "contracts"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    quotation_id        = Column(Integer, ForeignKey("quotations.id", ondelete="SET NULL"), nullable=True, index=True)
    contract_number     = Column(String(50), nullable=False)
    contract_name       = Column(String(255), nullable=False)
    status              = Column(CaseInsensitiveEnum(ContractStatus), default=ContractStatus.DRAFT, nullable=False, index=True)
    start_date          = Column(Date, nullable=False, index=True)
    end_date            = Column(Date, nullable=True, index=True)
    notice_period_days  = Column(Integer, default=30)
    auto_renew          = Column(Boolean, default=False)
    renewal_term_days   = Column(Integer, nullable=True)
    # Billing schedule fields
    billing_period      = Column(CaseInsensitiveEnum(BillingPeriod), default=BillingPeriod.MONTHLY, nullable=False)
    billing_day         = Column(Integer, default=1)
    next_billing_date   = Column(Date, nullable=True)
    payment_terms       = Column(String(50), default="net_30")
    value               = Column(Money(15, 3), default=0)
    # UK Part C, C3: document-level discount (percent, 0-100), passed to every invoice generated from the contract.
    discount_percentage = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    currency            = Column(String(3), nullable=False, server_default="USD")
    signed_by_customer  = Column(Boolean, default=False)
    signed_by_org       = Column(Boolean, default=False)
    signed_at           = Column(DateTime, nullable=True)
    document_url        = Column(String(500), nullable=True)
    notes               = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    terminated_reason   = Column(Text, nullable=True)
    contract_version    = Column(Integer, default=1, nullable=False)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="contracts_rel")
    quotation           = relationship("Quotation", foreign_keys=[quotation_id])
    subscriptions       = relationship("Subscription", back_populates="contract")
    items               = relationship("ContractItem", back_populates="contract")
    amendments          = relationship("ContractAmendment", back_populates="contract", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("organization_id", "contract_number", name="uq_contracts_org_number"),
        CheckConstraint("discount_percentage >= 0 AND discount_percentage <= 100",
                        name="ck_contracts_discount_percentage_range"),
    )

    @property
    def customer_name(self):
        return (self.customer.display_name or self.customer.company_name) if self.customer else None

    @property
    def quotation_number(self):
        return self.quotation.quote_number if self.quotation else None

    def __repr__(self):
        return f"<Contract id={self.id} number={self.contract_number} status={self.status}>"


class ContractItem(Base):
    __tablename__ = "contract_items"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    contract_id         = Column(Integer, ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    line_number         = Column(Integer, nullable=False)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    description         = Column(String(1000), nullable=False)
    quantity            = Column(Numeric(12, 2), nullable=False, default=1)
    unit_price          = Column(Numeric(16, 4), nullable=False)
    discount_percentage = Column(Numeric(5, 2), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_percentage      = Column(TAX_RATE_NUMERIC, default=0)
    tax_amount          = Column(Money(15, 3), default=0)
    total_amount        = Column(Money(15, 3), nullable=False)
    is_tax_inclusive    = Column(Boolean, default=False)
    price_source        = Column(CaseInsensitiveEnum(PriceSource), nullable=True)
    pricing_plan_id     = Column(Integer, ForeignKey("pricing_plans.id", ondelete="SET NULL"), nullable=True, index=True)
    base_price          = Column(Numeric(16, 4), nullable=True)
    resolved_price      = Column(Numeric(16, 4), nullable=True)
    resolved_price_type = Column(CaseInsensitiveEnum(ResolvedPriceType), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    contract            = relationship("Contract", back_populates="items")

    __table_args__ = (
        UniqueConstraint("contract_id", "line_number", name="uq_contract_items_contract_line"),
        CheckConstraint("quantity > 0", name="ck_contract_items_qty"),
        CheckConstraint("unit_price >= 0", name="ck_contract_items_price"),
    )

    def __repr__(self):
        return f"<ContractItem id={self.id} line={self.line_number}>"


class ContractAmendment(Base):
    __tablename__ = "contract_amendments"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    contract_id         = Column(Integer, ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    amendment_number    = Column(Integer, nullable=False)
    amendment_date      = Column(Date, nullable=False, index=True)
    effective_date      = Column(Date, nullable=False, index=True)
    reason              = Column(String(1000), nullable=True)
    changed_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    previous_values     = Column(JSON, default=lambda: {})
    new_values          = Column(JSON, default=lambda: {})
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    contract            = relationship("Contract", back_populates="amendments")

    __table_args__ = (
        UniqueConstraint("contract_id", "amendment_number", name="uq_contract_amendments_number"),
    )

    def __repr__(self):
        return f"<ContractAmendment id={self.id} contract_id={self.contract_id} number={self.amendment_number}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 09: QUOTATIONS
# ═══════════════════════════════════════════════════════════════════════════════


class Quotation(Base):
    __tablename__ = "quotations"

    id                        = Column(Integer, primary_key=True, index=True)
    organization_id           = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id               = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    quote_number              = Column(String(50), nullable=False)
    quote_version             = Column(Integer, default=1)
    status                    = Column(CaseInsensitiveEnum(QuoteStatus), default=QuoteStatus.DRAFT, nullable=False, index=True)
    subject                   = Column(String(500), nullable=True)
    subtotal                  = Column(Money(15, 3), default=0)
    discount_percentage       = Column(Numeric(5, 2), default=0)
    discount_amount           = Column(Money(15, 3), default=0)
    tax_amount                = Column(Money(15, 3), default=0)
    total_amount              = Column(Money(15, 3), default=0)
    currency                  = Column(String(3), default="USD")
    valid_until               = Column(Date, nullable=True)
    accepted_at               = Column(DateTime, nullable=True)
    # Set when the Expiry Reminder Days email has been sent (one reminder per quote).
    expiry_reminder_sent_at   = Column(DateTime, nullable=True)
    rejected_reason           = Column(Text, nullable=True)
    converted_to_invoice_id   = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    converted_to_subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True)
    notes                     = Column(Text, nullable=True)
    terms                     = Column(Text, nullable=True)
    is_active                 = Column(Boolean, default=True)
    public_link_version       = Column(Integer, nullable=False, default=1, server_default="1")
    created_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at                = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at                = Column(DateTime(timezone=True), onupdate=func.now())
    # ZB-TAX-ARCH-001 Phase 2: issuing entity (assigned like invoices) and
    # whether the tax facts this quote was built on are still current.
    seller_entity_id          = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=True, index=True)
    tax_context_status        = Column(CaseInsensitiveEnum(TaxContextStatus), nullable=True)
    tax_classification_version = Column(Integer, nullable=True)

    customer                  = relationship("BillingCustomer", back_populates="quotations")
    items                     = relationship("QuotationItem", back_populates="quotation")
    # Read-only: the invoice this quotation became, for showing its real number.
    converted_invoice         = relationship("Invoice", foreign_keys=[converted_to_invoice_id], viewonly=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "quote_number", name="uq_quotations_org_number"),
    )

    @property
    def customer_name(self):
        return (self.customer.display_name or self.customer.company_name) if self.customer else None

    @property
    def converted_to_invoice_number(self):
        return self.converted_invoice.invoice_number if self.converted_invoice else None

    @property
    def tax_date(self):
        """D-UKD-15: the date governed VAT on a quotation is worked out for. A quotation has no tax point of its own (no
        column, no migration): it is the day the quotation was made, so the estimate stays stable. The invoice made
        from it has its own tax date and is worked out again."""
        created = self.created_at
        return created.date() if created is not None else None

    def __repr__(self):
        return f"<Quotation id={self.id} number={self.quote_number} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 10: QUOTATION ITEMS
# ═══════════════════════════════════════════════════════════════════════════════


class QuotationVersion(Base):
    """A saved earlier state of a quotation (Quotation Settings -> Version History). One row per edit."""
    __tablename__ = "quotation_versions"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    quotation_id    = Column(Integer, ForeignKey("quotations.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number  = Column(Integer, nullable=False)
    snapshot        = Column(JSON, nullable=False)
    reason          = Column(String(100), nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("quotation_id", "version_number", name="uq_quotation_versions_number"),
    )


class QuotationItem(Base):
    __tablename__ = "quotation_items"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    quotation_id        = Column(Integer, ForeignKey("quotations.id", ondelete="CASCADE"), nullable=False, index=True)
    line_number         = Column(Integer, nullable=False)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    description         = Column(String(1000), nullable=False)
    quantity            = Column(Numeric(12, 2), nullable=False, default=1)
    unit_price          = Column(Numeric(16, 4), nullable=False)
    discount_percentage = Column(Numeric(5, 2), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_percentage      = Column(TAX_RATE_NUMERIC, default=0)
    tax_amount          = Column(Money(15, 3), default=0)
    total_amount        = Column(Money(15, 3), nullable=False)
    is_tax_inclusive    = Column(Boolean, default=False)
    price_source        = Column(CaseInsensitiveEnum(PriceSource), nullable=True)
    # Pricing engine provenance: list / plan used, currency pricing, FX,
    # rules and discounts applied (ids and effect). See pricing_engine.py.
    pricing_details     = Column(JSON, nullable=True)
    pricing_plan_id     = Column(Integer, ForeignKey("pricing_plans.id", ondelete="SET NULL"), nullable=True, index=True)
    base_price          = Column(Numeric(16, 4), nullable=True)
    resolved_price      = Column(Numeric(16, 4), nullable=True)
    exchange_rate       = Column(Numeric(12, 6), nullable=True)
    original_currency   = Column(String(3), nullable=True)
    original_amount     = Column(Money(15, 3), nullable=True)
    quote_currency      = Column(String(3), nullable=True)
    converted_amount    = Column(Money(15, 3), nullable=True)
    # Semantics of resolved_price above -- see ResolvedPriceType. Needed so a
    # later recalculation of this item's total (e.g. after another line item
    # on the same quote is edited) knows not to re-multiply a lump-sum/
    # graduated-total price by quantity a second time.
    resolved_price_type = Column(CaseInsensitiveEnum(ResolvedPriceType), nullable=True)
    # Traceability only -- NOT a live join. See InvoiceItem.tax_rate_id.
    tax_rate_id         = Column(Integer, ForeignKey("tax_rates.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    quotation           = relationship("Quotation", back_populates="items")
    tax_rate            = relationship("TaxRate", foreign_keys=[tax_rate_id])

    __table_args__ = (
        UniqueConstraint("quotation_id", "line_number", name="uq_quotation_items_quote_line"),
        CheckConstraint("quantity > 0", name="ck_quotation_items_qty"),
        CheckConstraint("unit_price >= 0", name="ck_quotation_items_price"),
    )

    def __repr__(self):
        return f"<QuotationItem id={self.id} line={self.line_number}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 11: SUBSCRIPTION PLANS
# ═══════════════════════════════════════════════════════════════════════════════


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    plan_code         = Column(String(50), nullable=False)
    plan_name         = Column(String(255), nullable=False)
    description       = Column(Text, nullable=True)
    category          = Column(CaseInsensitiveEnum(PlanCategory), nullable=False)
    billing_period    = Column(CaseInsensitiveEnum(BillingPeriod), nullable=False)
    billing_cycles    = Column(Integer, default=0)
    pricing_model     = Column(CaseInsensitiveEnum(PricingModel), default=PricingModel.FLAT, nullable=False)
    unit_price        = Column(Numeric(16, 4), nullable=True)
    setup_fee         = Column(Money(15, 3), default=0)
    trial_days        = Column(Integer, default=0)
    is_public         = Column(Boolean, default=True)
    sort_order        = Column(Integer, default=0)
    is_active         = Column(Boolean, default=True)
    created_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    updated_at        = Column(DateTime(timezone=True), onupdate=func.now())

    subscriptions     = relationship("Subscription", back_populates="plan")

    __table_args__ = (
        UniqueConstraint("organization_id", "plan_code", name="uq_subscription_plans_org_code"),
    )

    def __repr__(self):
        return f"<SubscriptionPlan id={self.id} code={self.plan_code}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 12: SUBSCRIPTIONS
# ═══════════════════════════════════════════════════════════════════════════════


class Subscription(Base):
    __tablename__ = "subscriptions"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    plan_id             = Column(Integer, ForeignKey("subscription_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    contract_id         = Column(Integer, ForeignKey("contracts.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    pricing_plan_id     = Column(Integer, ForeignKey("pricing_plans.id", ondelete="SET NULL"), nullable=True, index=True)
    subscription_number = Column(String(50), nullable=False)
    status              = Column(CaseInsensitiveEnum(BillingSubscriptionStatus), default=BillingSubscriptionStatus.ACTIVE, nullable=False, index=True)
    currency            = Column(String(3), nullable=True, index=True)
    quantity            = Column(Integer, default=1)
    unit_price          = Column(Numeric(16, 4), nullable=False)
    price_source        = Column(CaseInsensitiveEnum(PriceSource), nullable=True)
    base_price          = Column(Numeric(16, 4), nullable=True)
    resolved_price      = Column(Numeric(16, 4), nullable=True)
    setup_fee           = Column(Money(15, 3), default=0)
    discount_percentage = Column(Numeric(5, 2), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_percentage      = Column(TAX_RATE_NUMERIC, default=0)
    start_date          = Column(Date, nullable=False, index=True)
    current_term_start  = Column(Date, nullable=False)
    current_term_end    = Column(Date, nullable=False, index=True)
    trial_end_date      = Column(Date, nullable=True)
    cancelled_at        = Column(DateTime, nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    paused_at           = Column(DateTime, nullable=True)
    resume_at           = Column(Date, nullable=True)
    last_billed_at      = Column(DateTime, nullable=True)
    next_billing_at     = Column(Date, nullable=True)
    stripe_subscription_id = Column(String(255), nullable=True, index=True)
    stripe_price_id     = Column(String(255), nullable=True)
    cancel_at_period_end = Column(Boolean, default=False)
    stripe_cancel_at    = Column(DateTime, nullable=True)
    # Client-supplied key for retry-safe subscription creation. It is scoped
    # by organization so one tenant cannot consume another tenant's key.
    idempotency_key      = Column(String(255), nullable=True)
    idempotency_request_hash = Column(String(64), nullable=True)
    notes               = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="subscriptions")
    plan                = relationship("SubscriptionPlan", back_populates="subscriptions")
    contract            = relationship("Contract", back_populates="subscriptions")
    events              = relationship("SubscriptionEvent", back_populates="subscription")

    __table_args__ = (
        UniqueConstraint("organization_id", "subscription_number", name="uq_subscriptions_org_number"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_subscriptions_org_idempotency_key"),
    )

    # -- Plan/Customer display-name hybrid properties (read-only, from
    # relationship) --
    # Same established pattern as WriteOff/Refund/CreditNote: the schema
    # (SubscriptionResponse.plan_name/customer_name) declares these fields
    # and Pydantic reads them off the ORM object via from_attributes=True.
    # The paginated list repository eager-loads plan/customer so a page of
    # subscriptions never lazy-loads per row.
    @hybrid_property
    def plan_name(self):
        return self.plan.plan_name if self.plan else None

    @hybrid_property
    def customer_name(self):
        if self.customer:
            return self.customer.display_name or self.customer.company_name
        return None

    def __repr__(self):
        return f"<Subscription id={self.id} number={self.subscription_number} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 13: SUBSCRIPTION EVENTS (change/audit log)
# ═══════════════════════════════════════════════════════════════════════════════


class SubscriptionEvent(Base):
    __tablename__ = "subscription_events"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type      = Column(String(50), nullable=False)  # TODO: migrate to CaseInsensitiveEnum(SubscriptionEventType)
    old_value       = Column(JSON, nullable=True)
    new_value       = Column(JSON, nullable=True)
    reason          = Column(Text, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    subscription    = relationship("Subscription", back_populates="events")

    def __repr__(self):
        return f"<SubscriptionEvent id={self.id} type={self.event_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 14: INVOICES (enhanced from existing)
# ═══════════════════════════════════════════════════════════════════════════════


class Invoice(Base):
    __tablename__ = "invoices"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    subscription_id     = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    quotation_id        = Column(Integer, ForeignKey("quotations.id", ondelete="SET NULL"), nullable=True, index=True)
    contract_id         = Column(Integer, ForeignKey("contracts.id", ondelete="SET NULL"), nullable=True, index=True)
    # ZB-TAX-ARCH-001 §02/§07: the issuing seller legal entity. Tax
    # registrations and obligations belong to this entity, not the tenant.
    # Nullable only for rows created before Phase 0; the migration backfills
    # every existing invoice to its organization's default entity, and new
    # invoices are always assigned one (InvoiceService).
    seller_entity_id    = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=True, index=True)
    invoice_number      = Column(String(50), nullable=False)
    invoice_type        = Column(CaseInsensitiveEnum(InvoiceType), default=InvoiceType.STANDARD, nullable=False, index=True)
    status              = Column(CaseInsensitiveEnum(InvoiceStatus), default=InvoiceStatus.DRAFT, nullable=False, index=True)
    issue_date          = Column(Date, nullable=False, index=True)
    due_date            = Column(Date, nullable=False, index=True)
    # §08.1 step 2: the legal tax point date, in the seller's jurisdiction-
    # local calendar. Distinct from issue_date (time-of-supply rules can
    # differ). Under the LEGACY_MANUAL regime it is set from issue_date at
    # finalization; the GOVERNED regime (Phase 3) requires it explicitly.
    tax_date            = Column(Date, nullable=True, index=True)
    # ZB-TAX-ARCH-001 Phase 3a: the committed governed tax quote (the
    # invoice's immutable tax snapshot). NULL for LEGACY_MANUAL invoices.
    tax_quote_id        = Column(Integer, ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=True, index=True)
    subtotal            = Column(Money(15, 3), default=0)
    discount_percentage = Column(Numeric(5, 2), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_amount          = Column(Money(15, 3), default=0)
    shipping_amount     = Column(Money(15, 3), default=0)
    round_off           = Column(Money(15, 3), default=0)
    total_amount        = Column(Money(15, 3), default=0)
    paid_amount         = Column(Money(15, 3), default=0)
    balance_due         = Column(Money(15, 3), default=0)
    currency            = Column(String(3), default="USD")
    exchange_rate       = Column(Numeric(12, 6), default=1)
    notes               = Column(Text, nullable=True)
    sent_at             = Column(DateTime, nullable=True)
    reminded_at         = Column(DateTime, nullable=True)
    paid_at             = Column(DateTime, nullable=True)
    cancelled_at        = Column(DateTime, nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    payment_terms       = Column(String(50), nullable=True)
    po_number           = Column(String(100), nullable=True)
    stripe_invoice_id       = Column(String(255), nullable=True, index=True)
    stripe_payment_intent_id = Column(String(255), nullable=True)
    stripe_checkout_session_id = Column(String(255), nullable=True, index=True)
    is_recurring        = Column(Boolean, default=False)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    public_link_version = Column(Integer, nullable=False, default=1, server_default="1")
    # R2-4: content revision, bumped when the invoice or one of its lines changes (a database trigger, see the R2-17 block
    # at the end of this module). finalize takes expected_revision and answers 409 when it no longer matches.
    revision            = Column(Integer, nullable=False, default=1, server_default="1", server_onupdate=FetchedValue())
    # Client-supplied key for retry-safe draft invoice creation. It is scoped
    # by organization so a tenant cannot consume another tenant's key.
    idempotency_key      = Column(String(255), nullable=True)
    idempotency_request_hash = Column(String(64), nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="invoices", foreign_keys=[customer_id])
    seller_entity       = relationship("SellerLegalEntity", foreign_keys=[seller_entity_id])
    subscription        = relationship("Subscription", foreign_keys=[subscription_id])
    quotation           = relationship("Quotation", foreign_keys=[quotation_id])
    contract            = relationship("Contract", foreign_keys=[contract_id])
    items               = relationship("InvoiceItem", back_populates="invoice")
    status_history      = relationship("InvoiceStatusHistory", back_populates="invoice")
    payment_allocations = relationship("PaymentAllocation", back_populates="invoice")
    credit_note_applications = relationship("CreditNoteApplication", back_populates="invoice")

    @property
    def governed_tax(self) -> bool:
        return self.tax_quote_id is not None
    communications           = relationship("InvoiceCommunication", back_populates="invoice")

    # E02-MODEL (decided 9 Dec): numbers of GOVERNED sellers come from a per seller + series + period sequence.
    # NULL for every legacy invoice; the partial unique index below keeps each sequence number single-use.
    numbering_series_code = Column(String(8), nullable=True)
    numbering_period_key  = Column(String(7), nullable=True)
    numbering_sequence    = Column(Integer, nullable=True)

    __table_args__ = (
        Index("uq_invoices_seller_series_period_seq", "seller_entity_id", "numbering_series_code",
              "numbering_period_key", "numbering_sequence", unique=True,
              sqlite_where=text("numbering_sequence IS NOT NULL"),
              postgresql_where=text("numbering_sequence IS NOT NULL")),
        UniqueConstraint("organization_id", "invoice_number", name="uq_invoices_org_number"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_invoices_org_idempotency_key"),
        CheckConstraint("total_amount >= 0", name="ck_invoices_total"),
        CheckConstraint("paid_amount >= 0", name="ck_invoices_paid"),
        CheckConstraint("discount_percentage BETWEEN 0 AND 100", name="ck_invoices_discount_pct"),
    )

    def __repr__(self):
        return f"<Invoice id={self.id} number={self.invoice_number} status={self.status}>"

    # -- Customer detail hybrid properties (read-only, from relationship) --
    @hybrid_property
    def customer_name(self):
        if self.customer:
            return self.customer.display_name or self.customer.company_name
        return None

    @hybrid_property
    def customer_email(self):
        return self.customer.email if self.customer else None

    @hybrid_property
    def customer_phone(self):
        return self.customer.phone if self.customer else None

    @hybrid_property
    def customer_mobile(self):
        return self.customer.mobile if self.customer else None

    @hybrid_property
    def customer_billing_address(self):
        return self.customer.billing_address if self.customer else None

    @hybrid_property
    def customer_shipping_address(self):
        return self.customer.shipping_address if self.customer else None

    @hybrid_property
    def customer_gst_number(self):
        return self.customer.gst_number if self.customer else None

    @hybrid_property
    def customer_vat_number(self):
        return self.customer.vat_number if self.customer else None

    @hybrid_property
    def customer_pan(self):
        return self.customer.pan if self.customer else None

    @hybrid_property
    def customer_tax_id(self):
        return self.customer.tax_id if self.customer else None

    @hybrid_property
    def customer_tax_id_type(self):
        return self.customer.tax_id_type if self.customer else None

    @hybrid_property
    def customer_company_name(self):
        return self.customer.company_name if self.customer else None

    @hybrid_property
    def customer_display_name(self):
        return self.customer.display_name if self.customer else None

    @hybrid_property
    def customer_first_name(self):
        return self.customer.first_name if self.customer else None

    @hybrid_property
    def customer_last_name(self):
        return self.customer.last_name if self.customer else None

    @hybrid_property
    def customer_website(self):
        return self.customer.website if self.customer else None

    @hybrid_property
    def customer_designation(self):
        return self.customer.designation if self.customer else None

    @hybrid_property
    def customer_industry(self):
        return self.customer.industry if self.customer else None

    @hybrid_property
    def customer_employee_count(self):
        return self.customer.employee_count if self.customer else None

    @hybrid_property
    def customer_currency(self):
        return self.customer.currency if self.customer else None

    @hybrid_property
    def customer_payment_terms(self):
        return self.customer.payment_terms if self.customer else None

    @hybrid_property
    def customer_credit_limit(self):
        return self.customer.credit_limit if self.customer else None

    @hybrid_property
    def customer_credit_days(self):
        return self.customer.credit_days if self.customer else None


# =======
# TABLE 15: INVOICE ITEMS (replaces invoice_lines)
# ═══════════════════════════════════════════════════════════════════════════════


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    line_number         = Column(Integer, nullable=False)
    product_id          = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    item_type           = Column(CaseInsensitiveEnum(InvoiceItemType), default=InvoiceItemType.PRODUCT, nullable=False)
    description         = Column(String(1000), nullable=False)
    quantity            = Column(Numeric(12, 2), nullable=False, default=1)
    unit_price          = Column(Numeric(16, 4), nullable=False)
    discount_percentage = Column(Numeric(5, 2), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_percentage      = Column(TAX_RATE_NUMERIC, default=0)
    tax_amount          = Column(Money(15, 3), default=0)
    total               = Column(Money(15, 3), nullable=False)
    is_tax_inclusive    = Column(Boolean, default=False)
    sort_order          = Column(Integer, default=0)
    exchange_rate       = Column(Numeric(12, 6), nullable=True)
    exchange_rate_timestamp = Column(DateTime(timezone=True), nullable=True)
    original_currency   = Column(String(3), nullable=True)
    original_amount     = Column(Money(15, 3), nullable=True)
    invoice_currency    = Column(String(3), nullable=True)
    converted_amount    = Column(Money(15, 3), nullable=True)
    price_source        = Column(CaseInsensitiveEnum(PriceSource), nullable=True)
    # Pricing engine provenance: list / plan used, currency pricing, FX,
    # rules and discounts applied (ids and effect). See pricing_engine.py.
    pricing_details     = Column(JSON, nullable=True)
    pricing_plan_id     = Column(Integer, ForeignKey("pricing_plans.id", ondelete="SET NULL"), nullable=True, index=True)
    base_price          = Column(Numeric(16, 4), nullable=True)
    resolved_price      = Column(Numeric(16, 4), nullable=True)
    resolved_price_type = Column(CaseInsensitiveEnum(ResolvedPriceType), nullable=True)
    # Traceability only -- NOT a live join. tax_percentage/tax_amount above
    # remain the historical snapshot; this points at the TaxRate catalogue
    # entry that produced them, matching the existing Tax.tax_rate_id pattern
    # (SET NULL, never CASCADE, so deleting/deactivating a TaxRate can never
    # remove or corrupt historical invoice financials).
    tax_rate_id         = Column(Integer, ForeignKey("tax_rates.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    invoice             = relationship("Invoice", back_populates="items")
    tax_rate            = relationship("TaxRate", foreign_keys=[tax_rate_id])

    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_items_invoice_line"),
        CheckConstraint("quantity > 0", name="ck_invoice_items_qty"),
        CheckConstraint("unit_price >= 0", name="ck_invoice_items_price"),
        CheckConstraint("discount_percentage BETWEEN 0 AND 100", name="ck_invoice_items_discount_pct"),
    )

    def __repr__(self):
        return f"<InvoiceItem id={self.id} line={self.line_number}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 16: INVOICE STATUS HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


class InvoiceFinalizeKey(Base):
    """Next batch (B2): the Idempotency-Key store for finalize. One row per (organization, invoice, key); the database
    UNIQUE constraint, not application code, guarantees a key is recorded once. request_hash tells the same request
    (replay the first answer) from a different one (409 IDEMPOTENCY_KEY_REUSED)."""
    __tablename__ = "invoice_finalize_keys"
    __table_args__ = (UniqueConstraint("organization_id", "invoice_id", "idempotency_key", name="uq_invoice_finalize_key"),)

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = Column(String(255), nullable=False)
    request_hash    = Column(String(64), nullable=False)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class RequestKey(Base):
    """Item 110: the key a screen sends with "Send", "Record payment" or "Create credit note". The database UNIQUE constraint
    guarantees one row per (organization, operation, key); see services/request_keys.py."""
    __tablename__ = "request_keys"
    __table_args__ = (UniqueConstraint("organization_id", "operation", "request_key", name="uq_request_key"),)

    id              = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    operation       = Column(String(40), nullable=False)
    request_key     = Column(String(255), nullable=False)
    request_hash    = Column(String(64), nullable=False)
    done            = Column(Boolean, default=False, server_default="false", nullable=False)
    result_id       = Column(Integer, nullable=True)
    answer          = Column(JSON, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class InvoiceStatusHistory(Base):
    __tablename__ = "invoice_status_history"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status     = Column(CaseInsensitiveEnum(InvoiceStatus), nullable=True)
    to_status       = Column(CaseInsensitiveEnum(InvoiceStatus), nullable=False)
    changed_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason          = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    invoice         = relationship("Invoice", back_populates="status_history")

    def __repr__(self):
        return f"<InvoiceStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


class CommunicationEventType(str, enum.Enum):
    EMAIL_SENT          = "email_sent"
    EMAIL_DELIVERED     = "email_delivered"
    EMAIL_BOUNCED       = "email_bounced"
    EMAIL_FAILED        = "email_failed"
    REMINDER_SENT       = "reminder_sent"
    SMS_SENT            = "sms_sent"
    NOTE_ADDED          = "note_added"
    MANUAL_RESEND       = "manual_resend"
    PAYMENT_RECEIPT_SENT = "payment_receipt_sent"


class CommunicationEventStatus(str, enum.Enum):
    SENT     = "sent"
    DELIVERED = "delivered"
    FAILED   = "failed"
    BOUNCED  = "bounced"


class InvoiceCommunication(Base):
    __tablename__ = "invoice_communications"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type      = Column(CaseInsensitiveEnum(CommunicationEventType), nullable=False, index=True)
    recipient       = Column(String(255), nullable=True)
    subject         = Column(String(500), nullable=True)
    body_preview    = Column(String(500), nullable=True)
    status          = Column(CaseInsensitiveEnum(CommunicationEventStatus), nullable=False, default=CommunicationEventStatus.SENT)
    event_metadata  = Column("metadata", JSON, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    organization    = relationship("Organization", foreign_keys=[organization_id])
    invoice         = relationship("Invoice", foreign_keys=[invoice_id])
    actor           = relationship("User", foreign_keys=[created_by])

    __table_args__ = (
        Index("ix_inv_comms_org_invoice", "organization_id", "invoice_id"),
    )

    def __repr__(self):
        return f"<InvoiceCommunication id={self.id} invoice={self.invoice_id} event={self.event_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 17: PAYMENT METHODS
# ═══════════════════════════════════════════════════════════════════════════════


class PaymentMethod(Base):
    __tablename__ = "payment_methods"

    id                        = Column(Integer, primary_key=True, index=True)
    organization_id           = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id               = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_type              = Column(CaseInsensitiveEnum(PaymentGatewayType), nullable=False)
    gateway                   = Column(String(50), nullable=False)
    gateway_customer_id       = Column(String(255), nullable=True)
    gateway_payment_method_id = Column(String(255), nullable=True)
    is_default                = Column(Boolean, default=False)
    last_four                 = Column(String(4), nullable=True)
    card_brand                = Column(String(50), nullable=True)
    card_expiry_month         = Column(Integer, nullable=True)
    card_expiry_year          = Column(Integer, nullable=True)
    bank_name                 = Column(String(255), nullable=True)
    account_last_four         = Column(String(4), nullable=True)
    billing_address           = Column(Text, nullable=True)
    status                    = Column(CaseInsensitiveEnum(PaymentMethodStatus), default=PaymentMethodStatus.ACTIVE, nullable=False)
    verified_at               = Column(DateTime, nullable=True)
    is_active                 = Column(Boolean, default=True)
    created_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by                = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at                = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                = Column(DateTime(timezone=True), onupdate=func.now())

    customer                  = relationship("BillingCustomer", foreign_keys=[customer_id])
    payments                  = relationship("Payment", back_populates="payment_method")

    def __repr__(self):
        return f"<PaymentMethod id={self.id} type={self.payment_type} default={self.is_default}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 18: PAYMENTS
# ═══════════════════════════════════════════════════════════════════════════════


class Payment(Base):
    __tablename__ = "payments"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_number      = Column(String(50), nullable=False)
    transaction_id      = Column(String(255), nullable=True)
    payment_method_id   = Column(Integer, ForeignKey("payment_methods.id", ondelete="SET NULL"), nullable=True, index=True)
    payment_type        = Column(CaseInsensitiveEnum(PaymentType), nullable=False, index=True)
    status              = Column(CaseInsensitiveEnum(PaymentStatus), default=PaymentStatus.PENDING, nullable=False, index=True)
    amount              = Column(Money(15, 3), nullable=False)
    currency            = Column(String(3), default="USD")
    exchange_rate       = Column(Numeric(12, 6), default=1)
    gateway             = Column(CaseInsensitiveEnum(PaymentGatewayType), nullable=True)
    gateway_charge_id   = Column(String(255), nullable=True)
    stripe_payment_intent_id = Column(String(255), nullable=True, index=True)
    stripe_checkout_session_id = Column(String(255), nullable=True)
    gateway_fee         = Column(Money(15, 3), default=0)
    net_amount          = Column(Money(15, 3), default=0)
    payment_date        = Column(Date, nullable=False, index=True)
    cleared_at          = Column(DateTime, nullable=True)
    failure_reason      = Column(Text, nullable=True)
    failure_code        = Column(String(50), nullable=True)
    receipt_sent        = Column(Boolean, default=False)
    notes               = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="payments", foreign_keys=[customer_id])
    payment_method      = relationship("PaymentMethod", back_populates="payments")
    allocations         = relationship("PaymentAllocation", back_populates="payment")
    attempts            = relationship("PaymentAttempt", back_populates="payment")

    __table_args__ = (
        UniqueConstraint("organization_id", "payment_number", name="uq_payments_org_number"),
        UniqueConstraint("organization_id", "transaction_id", name="uq_payments_org_transaction"),
        CheckConstraint("amount > 0", name="ck_payments_amount"),
    )

    @property
    def customer_name(self):
        return (self.customer.display_name or self.customer.company_name) if self.customer else None

    def __repr__(self):
        return f"<Payment id={self.id} number={self.payment_number} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 19: PAYMENT ALLOCATIONS
# ═══════════════════════════════════════════════════════════════════════════════


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_id      = Column(Integer, ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    amount          = Column(Money(15, 3), nullable=False)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    payment         = relationship("Payment", back_populates="allocations")
    invoice         = relationship("Invoice", back_populates="payment_allocations")

    __table_args__ = (
        UniqueConstraint("payment_id", "invoice_id", name="uq_payalloc_payment_invoice"),
        CheckConstraint("amount > 0", name="ck_payalloc_amount"),
    )

    def __repr__(self):
        return f"<PaymentAllocation id={self.id} payment={self.payment_id} invoice={self.invoice_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 20: PAYMENT ATTEMPTS
# ═══════════════════════════════════════════════════════════════════════════════


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_id      = Column(Integer, ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_number  = Column(Integer, nullable=False)
    status          = Column(CaseInsensitiveEnum(PaymentStatus), nullable=False)
    gateway_response = Column(JSON, nullable=True)
    failure_reason  = Column(Text, nullable=True)
    attempted_at    = Column(DateTime(timezone=True), server_default=func.now())

    payment         = relationship("Payment", back_populates="attempts")

    def __repr__(self):
        return f"<PaymentAttempt id={self.id} attempt={self.attempt_number} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 21: CREDIT NOTES
# ═══════════════════════════════════════════════════════════════════════════════


class CreditNote(Base):
    __tablename__ = "credit_notes"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    credit_note_number  = Column(String(50), nullable=False)
    credit_note_type    = Column(CaseInsensitiveEnum(CreditNoteType), nullable=False)
    reason              = Column(Text, nullable=True)                  # internal: never on the customer's PDF or email
    customer_note       = Column(Text, nullable=True)                  # item 135: what the customer reads there
    status              = Column(CaseInsensitiveEnum(CreditNoteStatus), default=CreditNoteStatus.DRAFT, nullable=False, index=True)
    subtotal            = Column(Money(15, 3), default=0)
    discount_amount     = Column(Money(15, 3), default=0)
    tax_amount          = Column(Money(15, 3), default=0)
    total_amount        = Column(Money(15, 3), nullable=False)
    remaining_amount    = Column(Money(15, 3), nullable=False)
    currency            = Column(String(3), default="USD")
    exchange_rate       = Column(Numeric(12, 6), nullable=True)
    issue_date          = Column(Date, nullable=False, index=True)
    approved_at         = Column(DateTime, nullable=True)
    approved_by         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    voided_at           = Column(DateTime, nullable=True)
    voided_reason       = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    deleted_at          = Column(DateTime, nullable=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="credit_notes", foreign_keys=[customer_id])
    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    applications        = relationship("CreditNoteApplication", back_populates="credit_note")

    @property
    def invoice_number(self):
        return self.invoice.invoice_number if self.invoice else None

    @property
    def governed_tax(self) -> bool:
        """Its tax was reversed from a governed invoice's snapshot, never typed."""
        return bool(self.invoice is not None and self.invoice.tax_quote_id is not None)

    status_history       = relationship("CreditNoteStatusHistory", back_populates="credit_note")
    communications       = relationship("CreditNoteCommunication", back_populates="credit_note")

    # E02-MODEL (decided 9 Dec): as on invoices; the seller is the invoice's seller entity.
    seller_entity_id      = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=True)
    numbering_series_code = Column(String(8), nullable=True)
    numbering_period_key  = Column(String(7), nullable=True)
    numbering_sequence    = Column(Integer, nullable=True)

    __table_args__ = (
        Index("uq_credit_notes_seller_series_period_seq", "seller_entity_id", "numbering_series_code",
              "numbering_period_key", "numbering_sequence", unique=True,
              sqlite_where=text("numbering_sequence IS NOT NULL"),
              postgresql_where=text("numbering_sequence IS NOT NULL")),
        UniqueConstraint("organization_id", "credit_note_number", name="uq_credit_notes_org_number"),
        CheckConstraint("total_amount > 0", name="ck_credit_notes_total"),
    )

    def __repr__(self):
        return f"<CreditNote id={self.id} number={self.credit_note_number} status={self.status}>"

    # -- Customer detail hybrid properties (read-only, from relationship) --
    @hybrid_property
    def customer_name(self):
        if self.customer:
            return self.customer.display_name or self.customer.company_name
        return None

    @hybrid_property
    def customer_email(self):
        return self.customer.email if self.customer else None

    @hybrid_property
    def customer_phone(self):
        return self.customer.phone if self.customer else None

    @hybrid_property
    def customer_billing_address(self):
        return self.customer.billing_address if self.customer else None

    @hybrid_property
    def customer_billing_country(self):
        return self.customer.billing_country if self.customer else None

    @hybrid_property
    def customer_currency(self):
        return self.customer.currency if self.customer else None


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 21b: CREDIT NOTE STATUS HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


class CreditNoteStatusHistory(Base):
    __tablename__ = "credit_note_status_history"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    credit_note_id  = Column(Integer, ForeignKey("credit_notes.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status     = Column(CaseInsensitiveEnum(CreditNoteStatus), nullable=True)
    to_status       = Column(CaseInsensitiveEnum(CreditNoteStatus), nullable=False)
    changed_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason          = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    credit_note     = relationship("CreditNote", back_populates="status_history")

    def __repr__(self):
        return f"<CreditNoteStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 21c: CREDIT NOTE COMMUNICATIONS
# ═══════════════════════════════════════════════════════════════════════════════


class CreditNoteCommunication(Base):
    __tablename__ = "credit_note_communications"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    credit_note_id  = Column(Integer, ForeignKey("credit_notes.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type      = Column(CaseInsensitiveEnum(CommunicationEventType), nullable=False, index=True)
    recipient       = Column(String(255), nullable=True)
    subject         = Column(String(500), nullable=True)
    body_preview    = Column(String(500), nullable=True)
    status          = Column(CaseInsensitiveEnum(CommunicationEventStatus), nullable=False, default=CommunicationEventStatus.SENT)
    event_metadata  = Column("metadata", JSON, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    organization    = relationship("Organization", foreign_keys=[organization_id])
    credit_note     = relationship("CreditNote", back_populates="communications")
    actor           = relationship("User", foreign_keys=[created_by])

    __table_args__ = (
        Index("ix_cn_comms_org_creditnote", "organization_id", "credit_note_id"),
    )

    def __repr__(self):
        return f"<CreditNoteCommunication id={self.id} credit_note={self.credit_note_id} event={self.event_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 22: CREDIT NOTE APPLICATIONS
# ═══════════════════════════════════════════════════════════════════════════════


class CreditNoteApplication(Base):
    __tablename__ = "credit_note_applications"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    credit_note_id  = Column(Integer, ForeignKey("credit_notes.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    amount          = Column(Money(15, 3), nullable=False)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    credit_note     = relationship("CreditNote", back_populates="applications")
    invoice         = relationship("Invoice", back_populates="credit_note_applications")

    @property
    def invoice_number(self):
        return self.invoice.invoice_number if self.invoice else None

    def __repr__(self):
        return f"<CreditNoteApplication id={self.id} cn={self.credit_note_id} inv={self.invoice_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 23: REFUNDS
# ═══════════════════════════════════════════════════════════════════════════════


class Refund(Base):
    __tablename__ = "refunds"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id     = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    payment_id      = Column(Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True, index=True)
    credit_note_id  = Column(Integer, ForeignKey("credit_notes.id", ondelete="SET NULL"), nullable=True, index=True)
    # Item 108: a full refund removes the payment's links to its invoices, so the refund keeps the company that issued it
    # and the invoices the money had paid. Empty: worked out as before.
    seller_entity_id = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="SET NULL"), nullable=True)
    paid_invoice_ids = Column(JSON, nullable=True)
    refund_number   = Column(String(50), nullable=False)
    refund_type     = Column(CaseInsensitiveEnum(RefundType), nullable=False)
    refund_source   = Column(CaseInsensitiveEnum(RefundSource), nullable=False, default=RefundSource.PAYMENT)
    refund_method   = Column(CaseInsensitiveEnum(RefundMethod), nullable=True)
    status          = Column(CaseInsensitiveEnum(RefundStatus), default=RefundStatus.DRAFT, nullable=False, index=True)
    amount          = Column(Money(15, 3), nullable=False)
    currency        = Column(String(3), default="USD")
    exchange_rate   = Column(Numeric(12, 6), nullable=True)
    gateway         = Column(CaseInsensitiveEnum(PaymentGatewayType), nullable=True)
    gateway_refund_id = Column(String(255), nullable=True)
    reference_number = Column(String(100), nullable=True)
    # Caller-supplied dedup key so a retried "create refund" request (e.g. a
    # network timeout on the original call) returns the existing refund
    # instead of creating a second one. NULL for refunds created without a
    # key (existing behavior, unchanged) — NULLs don't collide under the
    # unique constraint below on either Postgres or SQLite.
    idempotency_key = Column(String(255), nullable=True, index=True)
    reason          = Column(Text, nullable=True)
    approved_at     = Column(DateTime, nullable=True)
    approved_by     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    processing_started_at = Column(DateTime, nullable=True)
    processed_by    = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    completed_at    = Column(DateTime, nullable=True)
    failure_reason  = Column(Text, nullable=True)
    cancelled_at    = Column(DateTime, nullable=True)
    cancelled_by    = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    is_active       = Column(Boolean, default=True)
    deleted_at      = Column(DateTime(timezone=True), nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    customer        = relationship("BillingCustomer", back_populates="refunds", foreign_keys=[customer_id])
    invoice         = relationship("Invoice", foreign_keys=[invoice_id])
    payment         = relationship("Payment", foreign_keys=[payment_id])
    credit_note     = relationship("CreditNote", foreign_keys=[credit_note_id])
    status_history  = relationship("RefundStatusHistory", back_populates="refund", cascade="all, delete-orphan")
    communications  = relationship("RefundCommunication", back_populates="refund", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("organization_id", "refund_number", name="uq_refunds_org_number"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_refunds_org_idempotency_key"),
        CheckConstraint("amount > 0", name="ck_refunds_amount"),
    )

    def __repr__(self):
        return f"<Refund id={self.id} number={self.refund_number} status={self.status}>"

    # -- Customer detail hybrid properties (read-only, from relationship) --
    # Same established pattern as Invoice/CreditNote: the schema
    # (RefundResponse.customer_name/customer_email) declares these fields and
    # Pydantic reads them off the ORM object via from_attributes=True.
    @hybrid_property
    def customer_name(self):
        if self.customer:
            return self.customer.display_name or self.customer.company_name
        return None

    @hybrid_property
    def customer_email(self):
        return self.customer.email if self.customer else None


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 23b: REFUND STATUS HISTORY
# ═══════════════════════════════════════════════════════════════════════════════


class RefundStatusHistory(Base):
    __tablename__ = "refund_status_history"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    refund_id       = Column(Integer, ForeignKey("refunds.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status     = Column(CaseInsensitiveEnum(RefundStatus), nullable=True)
    to_status       = Column(CaseInsensitiveEnum(RefundStatus), nullable=False)
    changed_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason          = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    refund          = relationship("Refund", back_populates="status_history")

    def __repr__(self):
        return f"<RefundStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 23c: REFUND COMMUNICATIONS
# ═══════════════════════════════════════════════════════════════════════════════


class RefundCommunication(Base):
    __tablename__ = "refund_communications"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    refund_id       = Column(Integer, ForeignKey("refunds.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type      = Column(CaseInsensitiveEnum(CommunicationEventType), nullable=False, index=True)
    recipient       = Column(String(255), nullable=True)
    subject         = Column(String(500), nullable=True)
    body_preview    = Column(String(500), nullable=True)
    status          = Column(CaseInsensitiveEnum(CommunicationEventStatus), nullable=False, default=CommunicationEventStatus.SENT)
    event_metadata  = Column("metadata", JSON, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    organization    = relationship("Organization", foreign_keys=[organization_id])
    refund          = relationship("Refund", back_populates="communications")
    actor           = relationship("User", foreign_keys=[created_by])

    __table_args__ = (
        Index("ix_refund_comms_org_refund", "organization_id", "refund_id"),
    )

    def __repr__(self):
        return f"<RefundCommunication id={self.id} refund={self.refund_id} type={self.event_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 23d: WRITE-OFFS (RC2 Phase 3 — Write-off & Financial Adjustment)
# ═══════════════════════════════════════════════════════════════════════════════


class WriteOff(Base):
    __tablename__ = "write_offs"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id       = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id        = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    write_off_number  = Column(String(50), nullable=False)
    write_off_type    = Column(CaseInsensitiveEnum(WriteOffType), nullable=False)
    adjustment_type   = Column(CaseInsensitiveEnum(AdjustmentType), nullable=True)
    write_off_source  = Column(CaseInsensitiveEnum(WriteOffSource), nullable=False, default=WriteOffSource.INVOICE)
    status            = Column(CaseInsensitiveEnum(WriteOffStatus), default=WriteOffStatus.DRAFT, nullable=False, index=True)
    amount            = Column(Money(15, 3), nullable=False)
    currency          = Column(String(3), default="USD")
    exchange_rate     = Column(Numeric(12, 6), nullable=True)
    reason            = Column(Text, nullable=True)
    notes             = Column(Text, nullable=True)
    approved_at       = Column(DateTime, nullable=True)
    approved_by       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    executed_at       = Column(DateTime, nullable=True)
    executed_by       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversed_at       = Column(DateTime, nullable=True)
    reversed_by       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reversal_reason   = Column(Text, nullable=True)
    cancelled_at      = Column(DateTime, nullable=True)
    cancelled_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancellation_reason = Column(Text, nullable=True)
    is_active         = Column(Boolean, default=True)
    deleted_at        = Column(DateTime(timezone=True), nullable=True)
    created_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    updated_at        = Column(DateTime(timezone=True), onupdate=func.now())

    customer          = relationship("BillingCustomer", back_populates="write_offs", foreign_keys=[customer_id])
    invoice           = relationship("Invoice", foreign_keys=[invoice_id])
    status_history    = relationship("WriteOffStatusHistory", back_populates="write_off", cascade="all, delete-orphan")
    communications    = relationship("WriteOffCommunication", back_populates="write_off", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("organization_id", "write_off_number", name="uq_write_offs_org_number"),
        CheckConstraint("amount > 0", name="ck_write_offs_amount"),
    )

    def __repr__(self):
        return f"<WriteOff id={self.id} number={self.write_off_number} status={self.status}>"

    # -- Customer detail hybrid properties (read-only, from relationship) --
    # Same established pattern as Invoice/CreditNote/Refund: the schema
    # (WriteOffResponse.customer_name/customer_email) declares these fields
    # and Pydantic reads them off the ORM object via from_attributes=True.
    @hybrid_property
    def customer_name(self):
        if self.customer:
            return self.customer.display_name or self.customer.company_name
        return None

    @hybrid_property
    def customer_email(self):
        return self.customer.email if self.customer else None


class WriteOffStatusHistory(Base):
    __tablename__ = "write_off_status_history"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    write_off_id    = Column(Integer, ForeignKey("write_offs.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status     = Column(CaseInsensitiveEnum(WriteOffStatus), nullable=True)
    to_status       = Column(CaseInsensitiveEnum(WriteOffStatus), nullable=False)
    changed_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason          = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    write_off       = relationship("WriteOff", back_populates="status_history")

    def __repr__(self):
        return f"<WriteOffStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


class WriteOffCommunication(Base):
    __tablename__ = "write_off_communications"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    write_off_id    = Column(Integer, ForeignKey("write_offs.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type      = Column(CaseInsensitiveEnum(CommunicationEventType), nullable=False, index=True)
    recipient       = Column(String(255), nullable=True)
    subject         = Column(String(500), nullable=True)
    body_preview    = Column(String(500), nullable=True)
    status          = Column(CaseInsensitiveEnum(CommunicationEventStatus), nullable=False, default=CommunicationEventStatus.SENT)
    event_metadata  = Column("metadata", JSON, nullable=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    organization    = relationship("Organization", foreign_keys=[organization_id])
    write_off       = relationship("WriteOff", back_populates="communications")
    actor           = relationship("User", foreign_keys=[created_by])

    __table_args__ = (
        Index("ix_write_off_comms_org_write_off", "organization_id", "write_off_id"),
    )

    def __repr__(self):
        return f"<WriteOffCommunication id={self.id} write_off={self.write_off_id} type={self.event_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 24: TAX RATES
# ═══════════════════════════════════════════════════════════════════════════════


class TaxRate(Base):
    __tablename__ = "tax_rates"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name            = Column(String(255), nullable=False)
    code            = Column(String(50), nullable=False)
    jurisdiction    = Column(String(255), nullable=False)
    rate            = Column(TAX_RATE_NUMERIC, nullable=False)
    tax_type        = Column(CaseInsensitiveEnum(TaxType), nullable=False)
    is_compound     = Column(Boolean, default=False)
    is_recoverable  = Column(Boolean, default=True)
    effective_from  = Column(Date, nullable=False)
    effective_to    = Column(Date, nullable=True)
    applies_to      = Column(CaseInsensitiveEnum(TaxApplicability), default=TaxApplicability.BOTH, nullable=False)
    country_code    = Column(String(2), nullable=True)
    currency_code   = Column(String(3), nullable=True)
    tax_type_label  = Column(String(50), nullable=True)
    priority        = Column(Integer, default=0)
    is_default      = Column(Boolean, default=False)
    is_active       = Column(Boolean, default=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_tax_rates_org_code"),
        CheckConstraint("rate BETWEEN 0 AND 100", name="ck_tax_rates_rate"),
    )

    def __repr__(self):
        return f"<TaxRate id={self.id} code={self.code} rate={self.rate}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 25: TAXES (transaction-level tax records)
# ═══════════════════════════════════════════════════════════════════════════════


class Tax(Base):
    __tablename__ = "taxes"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id      = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    credit_note_id  = Column(Integer, ForeignKey("credit_notes.id", ondelete="SET NULL"), nullable=True)
    tax_rate_id     = Column(Integer, ForeignKey("tax_rates.id", ondelete="SET NULL"), nullable=True)
    taxable_amount  = Column(Money(15, 3), nullable=False)
    tax_amount      = Column(Money(15, 3), nullable=False)
    tax_percentage  = Column(TAX_RATE_NUMERIC, nullable=False)
    jurisdiction    = Column(String(255), nullable=True)
    tax_type        = Column(CaseInsensitiveEnum(TaxType), nullable=True)
    is_reverse_charge = Column(Boolean, default=False)
    is_active       = Column(Boolean, default=True)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    invoice         = relationship("Invoice", foreign_keys=[invoice_id])
    credit_note     = relationship("CreditNote", foreign_keys=[credit_note_id])
    tax_rate        = relationship("TaxRate", foreign_keys=[tax_rate_id])

    def __repr__(self):
        return f"<Tax id={self.id} amount={self.tax_amount} rate={self.tax_percentage}>"


class DunningActionType(str, enum.Enum):
    EMAIL_REMINDER = "email_reminder"
    SMS_REMINDER = "sms_reminder"
    LATE_FEE = "late_fee"
    PHONE_CALL = "phone_call"
    ESCALATE_COLLECTIONS = "escalate_collections"


class PromiseToPayStatus(str, enum.Enum):
    PENDING   = "pending"
    OVERDUE   = "overdue"
    FULFILLED = "fulfilled"
    BROKEN    = "broken"
    CANCELLED = "cancelled"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 26: DUNNING LEVELS (configuration)
# ═══════════════════════════════════════════════════════════════════════════════


class DunningLevel(Base):
    __tablename__ = "dunning_levels"

    id                = Column(Integer, primary_key=True, index=True)
    organization_id   = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    level_number      = Column(Integer, nullable=False)
    name              = Column(String(100), nullable=False)
    min_days_overdue  = Column(Integer, nullable=False)
    max_days_overdue  = Column(Integer, nullable=True)
    action_type       = Column(CaseInsensitiveEnum(DunningActionType), nullable=False)
    action_template   = Column(String(500), nullable=True)
    fee_amount        = Column(Money(15, 3), default=0)
    fee_currency      = Column(String(3), nullable=True)   # the currency fee_amount was set in; empty = base currency
    fee_percentage    = Column(Numeric(5, 2), default=0)
    is_active         = Column(Boolean, default=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self):
        return f"<DunningLevel id={self.id} level={self.level_number} name={self.name}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 27: DUNNING CASES
# ═══════════════════════════════════════════════════════════════════════════════


class DunningCase(Base):
    __tablename__ = "dunning_cases"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    status              = Column(CaseInsensitiveEnum(DunningStatus), default=DunningStatus.ACTIVE, nullable=False, index=True)
    current_level       = Column(Integer, nullable=False, default=1)
    total_overdue_amount = Column(Money(15, 3), nullable=False)
    days_overdue        = Column(Integer, nullable=False)
    last_action_at      = Column(DateTime, nullable=True)
    last_action_type    = Column(CaseInsensitiveEnum(DunningActionType), nullable=True)
    next_action_at      = Column(Date, nullable=True)
    auto_escalate       = Column(Boolean, default=True)
    resolved_at         = Column(DateTime, nullable=True)
    resolution_note     = Column(Text, nullable=True)
    notes               = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="dunning_cases", foreign_keys=[customer_id])
    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    status_history      = relationship("DunningCaseStatusHistory", back_populates="case", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<DunningCase id={self.id} level={self.current_level} status={self.status}>"


class DunningCaseStatusHistory(Base):
    __tablename__ = "dunning_case_status_history"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    dunning_case_id = Column(Integer, ForeignKey("dunning_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status     = Column(String(30), nullable=True)
    to_status       = Column(String(30), nullable=False)
    changed_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason          = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    case            = relationship("DunningCase", back_populates="status_history")

    def __repr__(self):
        return f"<DunningCaseStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 28: COLLECTIONS CASES
# ═══════════════════════════════════════════════════════════════════════════════


class CollectionsCase(Base):
    __tablename__ = "collections_cases"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    case_number         = Column(String(50), nullable=False)
    status              = Column(CaseInsensitiveEnum(CollectionsStatus), default=CollectionsStatus.OPEN, nullable=False, index=True)
    assigned_to         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    total_outstanding   = Column(Money(15, 3), nullable=False)
    amount_collected    = Column(Money(15, 3), default=0)
    days_overdue        = Column(Integer, nullable=False)
    priority            = Column(CaseInsensitiveEnum(CollectionsPriority), default=CollectionsPriority.NORMAL, nullable=False, index=True)
    last_contact_at     = Column(DateTime, nullable=True)
    next_action_date    = Column(Date, nullable=True)
    resolution          = Column(Text, nullable=True)
    resolved_at         = Column(DateTime, nullable=True)
    notes               = Column(Text, nullable=True)
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="collections_cases", foreign_keys=[customer_id])
    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    assignee            = relationship("User", foreign_keys=[assigned_to])
    actions             = relationship("CollectionAction", back_populates="collection")
    status_history      = relationship("CollectionsCaseStatusHistory", back_populates="case", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("organization_id", "case_number", name="uq_collections_cases_org_number"),
    )

    def __repr__(self):
        return f"<CollectionsCase id={self.id} number={self.case_number} status={self.status}>"


class CollectionsCaseStatusHistory(Base):
    __tablename__ = "collections_case_status_history"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    collections_case_id = Column(Integer, ForeignKey("collections_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status         = Column(String(30), nullable=True)
    to_status           = Column(String(30), nullable=False)
    changed_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason              = Column(Text, nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())

    case                = relationship("CollectionsCase", back_populates="status_history")

    def __repr__(self):
        return f"<CollectionsCaseStatusHistory id={self.id} {self.from_status}->{self.to_status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 29: COLLECTION ACTIONS
# ═══════════════════════════════════════════════════════════════════════════════


class CollectionAction(Base):
    __tablename__ = "collection_actions"

    id               = Column(Integer, primary_key=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    collection_id    = Column(Integer, ForeignKey("collections_cases.id", ondelete="CASCADE"), nullable=False, index=True)
    action_type      = Column(CaseInsensitiveEnum(DunningActionType), nullable=False)
    description      = Column(Text, nullable=True)
    performed_by     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    performed_at     = Column(DateTime(timezone=True), server_default=func.now())
    outcome          = Column(Text, nullable=True)
    follow_up_date   = Column(Date, nullable=True)

    collection       = relationship("CollectionsCase", back_populates="actions")

    def __repr__(self):
        return f"<CollectionAction id={self.id} type={self.action_type}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 29b: PROMISE TO PAY (RC2 Phase 4 — Collections & Dunning Automation)
# ═══════════════════════════════════════════════════════════════════════════════


class PromiseToPay(Base):
    __tablename__ = "promise_to_pay"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id         = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    dunning_case_id     = Column(Integer, ForeignKey("dunning_cases.id", ondelete="SET NULL"), nullable=True, index=True)
    collections_case_id = Column(Integer, ForeignKey("collections_cases.id", ondelete="SET NULL"), nullable=True, index=True)
    promise_amount      = Column(Money(15, 3), nullable=False)
    promise_date        = Column(Date, nullable=False)
    status              = Column(CaseInsensitiveEnum(PromiseToPayStatus), default=PromiseToPayStatus.PENDING, nullable=False, index=True)
    notes               = Column(Text, nullable=True)
    fulfilled_at        = Column(DateTime, nullable=True)
    broken_at           = Column(DateTime, nullable=True)
    cancelled_at        = Column(DateTime, nullable=True)
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    customer            = relationship("BillingCustomer", back_populates="promise_to_pays", foreign_keys=[customer_id])
    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    dunning_case        = relationship("DunningCase", foreign_keys=[dunning_case_id])
    collections_case    = relationship("CollectionsCase", foreign_keys=[collections_case_id])

    __table_args__ = (
        CheckConstraint("promise_amount > 0", name="ck_promise_to_pay_amount"),
    )

    # BUG-65: the promise list shows who promised, against which invoice,
    # in which currency -- not "#202".
    @property
    def customer_name(self):
        return (self.customer.display_name or self.customer.company_name) if self.customer else None

    @property
    def invoice_number(self):
        return self.invoice.invoice_number if self.invoice else None

    @property
    def currency(self):
        if self.invoice and self.invoice.currency:
            return self.invoice.currency
        return self.customer.currency if self.customer else None

    def __repr__(self):
        return f"<PromiseToPay id={self.id} amount={self.promise_amount} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 30: REVENUE RECOGNITION SCHEDULES
# ═══════════════════════════════════════════════════════════════════════════════


class RevenueRecognitionSchedule(Base):
    __tablename__ = "revenue_recognition_schedules"

    id                  = Column(Integer, primary_key=True, index=True)
    organization_id     = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id          = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id     = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True)
    recognition_method  = Column(CaseInsensitiveEnum(RecognitionMethod), nullable=False)
    total_amount        = Column(Money(15, 3), nullable=False)
    recognized_amount   = Column(Money(15, 3), default=0)
    deferred_amount     = Column(Money(15, 3), default=0)
    start_date          = Column(Date, nullable=False)
    end_date            = Column(Date, nullable=False)
    status              = Column(CaseInsensitiveEnum(RecognitionStatus), default=RecognitionStatus.PENDING, nullable=False)
    is_active           = Column(Boolean, default=True)
    created_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    invoice             = relationship("Invoice", foreign_keys=[invoice_id])
    subscription        = relationship("Subscription", foreign_keys=[subscription_id])
    entries             = relationship("RevenueRecognitionEntry", back_populates="schedule")

    def __repr__(self):
        return f"<RevenueRecognitionSchedule id={self.id} method={self.recognition_method} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 31: REVENUE RECOGNITION ENTRIES
# ═══════════════════════════════════════════════════════════════════════════════


class RevenueRecognitionEntry(Base):
    __tablename__ = "revenue_recognition_entries"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    schedule_id     = Column(Integer, ForeignKey("revenue_recognition_schedules.id", ondelete="CASCADE"), nullable=False, index=True)
    entry_date      = Column(Date, nullable=False)
    amount          = Column(Money(15, 3), nullable=False)
    is_released     = Column(Boolean, default=False)
    released_at     = Column(DateTime, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    schedule        = relationship("RevenueRecognitionSchedule", back_populates="entries")

    def __repr__(self):
        return f"<RevenueRecognitionEntry id={self.id} date={self.entry_date} amount={self.amount}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 32: BILLING AUDIT LOGS (immutable, append-only)
# ═══════════════════════════════════════════════════════════════════════════════


class BillingAuditLog(Base):
    __tablename__ = "billing_audit_logs"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    actor_id        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    entity_type     = Column(String(50), nullable=False)
    entity_id       = Column(Integer, nullable=True)
    action          = Column(CaseInsensitiveEnum(BillingAuditAction), nullable=False)
    old_values      = Column(JSON, nullable=True)
    new_values      = Column(JSON, nullable=True)
    changes         = Column(JSON, nullable=True)
    ip_address      = Column(String(50), nullable=True)
    user_agent      = Column(String(500), nullable=True)
    request_id      = Column(String(100), nullable=True)
    timestamp       = Column(DateTime(timezone=True), server_default=func.now())

    organization    = relationship("Organization", foreign_keys=[organization_id])
    actor           = relationship("User", foreign_keys=[actor_id])

    __table_args__ = (
        # Index for entity lookups
        Index("ix_billing_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_billing_audit_logs_org_action", "organization_id", "action"),
        Index("ix_billing_audit_logs_timestamp", "timestamp"),
    )

    def __repr__(self):
        return f"<BillingAuditLog id={self.id} entity={self.entity_type}:{self.entity_id} action={self.action}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 33: BILLING CONFIGURATION (Enterprise-grade settings)
# ═══════════════════════════════════════════════════════════════════════════════


class CurrencyCode(str, enum.Enum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    CAD = "CAD"
    AUD = "AUD"
    ZAR = "ZAR"
    INR = "INR"
    JPY = "JPY"
    CNY = "CNY"
    BRL = "BRL"
    CHF = "CHF"
    SEK = "SEK"
    NOK = "NOK"
    DKK = "DKK"
    NZD = "NZD"
    SGD = "SGD"
    HKD = "HKD"
    KRW = "KRW"
    MXN = "MXN"
    AED = "AED"
    SAR = "SAR"
    QAR = "QAR"
    KWD = "KWD"
    MYR = "MYR"
    THB = "THB"
    NGN = "NGN"
    PKR = "PKR"
    BDT = "BDT"
    LKR = "LKR"
    NPR = "NPR"
    BHD = "BHD"
    OMR = "OMR"


class PaymentTerm(str, enum.Enum):
    DUE_ON_RECEIPT = "due_on_receipt"
    NET_7 = "net_7"
    NET_10 = "net_10"
    NET_15 = "net_15"
    NET_30 = "net_30"
    NET_45 = "net_45"
    NET_60 = "net_60"
    NET_90 = "net_90"


class DateFormat(str, enum.Enum):
    DD_MM_YYYY = "DD-MM-YYYY"
    MM_DD_YYYY = "MM-DD-YYYY"
    YYYY_MM_DD = "YYYY-MM-DD"
    DD_MM_YY = "DD-MM-YY"
    MM_DD_YY = "MM-DD-YY"


class NumberFormat(str, enum.Enum):
    PREFIX_SEQ = "PREFIX-{SEQ}"
    PREFIX_YYYY_SEQ = "PREFIX-{YYYY}-{SEQ}"
    PREFIX_YYYYMM_SEQ = "PREFIX-{YYYYMM}-{SEQ}"
    PREFIX_YYYY_MM_SEQ = "PREFIX-{YYYY}-{MM}-{SEQ}"
    PREFIX_MM_YYYY_SEQ = "PREFIX-{MM}-{YYYY}-{SEQ}"


class ExchangeRateProvider(str, enum.Enum):
    MANUAL = "manual"
    ECB = "ecb"
    FIXER = "fixer"
    OPEN_ER_API = "open_er_api"
    XE = "xe"
    CURRENCY_LAYER = "currency_layer"


class RoundingMethod(str, enum.Enum):
    NONE = "none"
    UP = "up"
    DOWN = "down"
    HALF_UP = "half_up"
    HALF_DOWN = "half_down"
    HALF_EVEN = "half_even"


class SequenceReset(str, enum.Enum):
    NEVER = "never"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUALLY = "annually"


class TaxCalculationMethod(str, enum.Enum):
    EXCLUSIVE = "exclusive"
    INCLUSIVE = "inclusive"


class RevenueRecognitionMethod(str, enum.Enum):
    IMMEDIATE = "immediate"
    DAILY = "daily_prorated"
    MONTHLY = "monthly_prorated"
    MILESTONE = "milestone"
    MANUAL = "manual"


class InvoiceTemplate(str, enum.Enum):
    STANDARD = "standard"
    MODERN = "modern"
    PROFESSIONAL = "professional"
    MINIMAL = "minimal"
    BOLD = "bold"
    COMPACT = "compact"


class DraftBehaviour(str, enum.Enum):
    SAVE_AS_DRAFT = "save_as_draft"
    AUTO_FINALIZE = "auto_finalize"
    SEND_FOR_APPROVAL = "send_for_approval"


class CurrencySymbolPosition(str, enum.Enum):
    BEFORE = "before"
    AFTER = "after"


class TaxRoundingMethod(str, enum.Enum):
    PER_LINE = "per_line"
    PER_INVOICE = "per_invoice"
    PER_LINE_ITEM = "per_line_item"


class RecognizedRevenueMethod(str, enum.Enum):
    CASH = "cash"
    ACCRUAL = "accrual"
    DEFERRED = "deferred"


class ReminderChannel(str, enum.Enum):
    EMAIL = "email"
    SMS = "sms"
    WHATSAPP = "whatsapp"


class OrganizationLogo(Base):
    """A logo uploaded as a file (item 312): one per organization and use, re-encoded by the server. `token` is the unguessable
    part of its public address."""
    __tablename__ = "organization_logos"

    id              = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    kind            = Column(String(10), nullable=False)          # company (General) or invoice (Invoicing)
    token           = Column(String(64), nullable=False)
    media_type      = Column(String(20), nullable=False)
    content         = Column(LargeBinary, nullable=False)
    sha256          = Column(String(64), nullable=False)
    size_bytes      = Column(Integer, nullable=False)
    width           = Column(Integer, nullable=False)
    height          = Column(Integer, nullable=False)
    uploaded_by     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    uploaded_at     = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "kind", name="uq_organization_logos_org_kind"),
        UniqueConstraint("token", name="uq_organization_logos_token"),
        CheckConstraint("kind IN ('company', 'invoice')", name="ck_organization_logos_kind"),
    )


class BillingConfiguration(Base):
    __tablename__ = "billing_configurations"

    # ── Primary ──
    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True)

    # ── General ──
    company_name             = Column(String(255), nullable=True)
    billing_email            = Column(String(255), nullable=True)
    billing_phone            = Column(String(30), nullable=True)
    support_email            = Column(String(255), nullable=True)
    website                  = Column(String(500), nullable=True)
    logo_url                 = Column(LogoAddress(500), nullable=True)
    fiscal_year_start        = Column(String(5), default="01-01")
    fiscal_year_end          = Column(String(5), default="12-31")
    default_currency         = Column(CaseInsensitiveEnum(CurrencyCode), default=CurrencyCode.USD, nullable=False)
    supported_currencies     = Column(JSON, default=lambda: ["USD"])
    date_format              = Column(CaseInsensitiveEnum(DateFormat), default=DateFormat.DD_MM_YYYY, nullable=False)
    timezone                 = Column(String(50), default="UTC")
    language                 = Column(String(10), default="en")

    # ── Address ──
    country                  = Column(String(100), nullable=True)
    state                    = Column(String(100), nullable=True)
    city                     = Column(String(100), nullable=True)
    postal_code              = Column(String(20), nullable=True)
    address_line1            = Column(String(255), nullable=True)
    address_line2            = Column(String(255), nullable=True)

    # ── Registration ──
    # R3-2: the typed registration numbers are encrypted at rest (enc:v1 envelope, same model as tax_number
    # below). Python sees plaintext; every API response and audit entry carries the masked form only.
    business_registration_number = Column(EncryptedIdentifier, nullable=True)
    gst_number               = Column(EncryptedIdentifier, nullable=True)
    vat_number               = Column(EncryptedIdentifier, nullable=True)
    pan_number               = Column(EncryptedIdentifier, nullable=True)
    tin_number               = Column(EncryptedIdentifier, nullable=True)

    # ── Invoicing ──
    invoice_prefix                  = Column(String(10), default="INV-")
    invoice_number_format           = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_YYYY_SEQ, nullable=False)
    invoice_sequence_reset          = Column(CaseInsensitiveEnum(SequenceReset), default=SequenceReset.ANNUALLY, nullable=False)
    quote_prefix                    = Column(String(10), default="QTE-")
    quote_number_format             = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_YYYY_SEQ, nullable=False)
    quote_sequence_reset            = Column(CaseInsensitiveEnum(SequenceReset), default=SequenceReset.ANNUALLY, nullable=False)
    quote_terms_and_conditions      = Column(Text, nullable=True)
    credit_note_prefix              = Column(String(10), default="CN-")
    credit_note_number_format       = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_YYYY_SEQ, nullable=False)
    credit_note_sequence_reset      = Column(CaseInsensitiveEnum(SequenceReset), default=SequenceReset.ANNUALLY, nullable=False)
    refund_prefix                   = Column(String(10), default="RF-")
    refund_number_format            = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_YYYY_SEQ, nullable=False)
    refund_sequence_reset           = Column(CaseInsensitiveEnum(SequenceReset), default=SequenceReset.ANNUALLY, nullable=False)
    write_off_prefix                = Column(String(10), default="WO-")
    write_off_number_format         = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_YYYY_SEQ, nullable=False)
    write_off_sequence_reset        = Column(CaseInsensitiveEnum(SequenceReset), default=SequenceReset.ANNUALLY, nullable=False)
    auto_generate_invoice_number    = Column(Boolean, default=True)
    auto_send_invoices              = Column(Boolean, default=False)
    invoice_footer                  = Column(Text, nullable=True)
    invoice_terms                   = Column(Text, nullable=True)
    invoice_notes                   = Column(Text, nullable=True)
    invoice_logo_url                = Column(LogoAddress(500), nullable=True)
    invoice_watermark               = Column(String(500), nullable=True)
    invoice_template                = Column(CaseInsensitiveEnum(InvoiceTemplate), default=InvoiceTemplate.STANDARD, nullable=False)
    invoice_pdf_template            = Column(String(50), default="standard")
    draft_behaviour                 = Column(CaseInsensitiveEnum(DraftBehaviour), default=DraftBehaviour.SAVE_AS_DRAFT, nullable=False)
    invoice_terms_and_conditions    = Column(Text, nullable=True)
    show_tax_breakdown              = Column(Boolean, default=True)
    show_discount                   = Column(Boolean, default=True)
    show_shipping                   = Column(Boolean, default=True)
    default_due_days                = Column(Integer, default=30)
    payment_reminder_days_before    = Column(Integer, default=3)
    late_payment_fee_percentage     = Column(Numeric(5, 2), default=0)
    late_payment_fee_flat           = Column(Money(15, 3), default=0)
    late_payment_fee_currency       = Column(String(3), nullable=True)   # the currency the flat fee was set in; empty = base currency

    # ── Currency ──
    base_currency                   = Column(CaseInsensitiveEnum(CurrencyCode), default=CurrencyCode.USD, nullable=False)
    currency_precision              = Column(Integer, default=2)
    currency_symbol_position        = Column(CaseInsensitiveEnum(CurrencySymbolPosition), default=CurrencySymbolPosition.BEFORE, nullable=False)

    # ── Payments ──
    default_payment_terms           = Column(CaseInsensitiveEnum(PaymentTerm), default=PaymentTerm.NET_30, nullable=False)
    payment_term_options            = Column(JSON, default=lambda: ["net_30", "net_15", "net_7", "due_on_receipt"])
    supported_payment_methods       = Column(JSON, default=lambda: ["credit_card", "bank_transfer", "cash", "offline"])
    auto_send_receipts              = Column(Boolean, default=True)
    exchange_rate_provider          = Column(CaseInsensitiveEnum(ExchangeRateProvider), default=ExchangeRateProvider.MANUAL, nullable=False)
    exchange_rate_auto_update       = Column(Boolean, default=False)
    exchange_rates                  = Column(JSON, nullable=True)
    exchange_rate_base_currency     = Column(String(3), nullable=True)
    exchange_rate_last_refreshed    = Column(DateTime(timezone=True), nullable=True)
    exchange_rate_auto_refresh      = Column(Boolean, default=False)
    exchange_rate_usd               = Column(Numeric(14, 6), nullable=True)
    exchange_rate_inr               = Column(Numeric(14, 6), nullable=True)
    exchange_rate_gbp               = Column(Numeric(14, 6), nullable=True)
    exchange_rate_eur               = Column(Numeric(14, 6), nullable=True)
    exchange_rate_aed               = Column(Numeric(14, 6), nullable=True)
    exchange_rate_updated_at        = Column(DateTime(timezone=True), nullable=True)
    exchange_rate_updated_by        = Column(Integer, nullable=True)
    rounding_method                 = Column(CaseInsensitiveEnum(RoundingMethod), default=RoundingMethod.HALF_UP, nullable=False)
    rounding_precision              = Column(Integer, default=2)
    default_trial_days              = Column(Integer, default=0)
    default_pricing_strategy        = Column(String(20), default="flat")
    default_billing_frequency       = Column(CaseInsensitiveEnum(BillingPeriod), default=BillingPeriod.MONTHLY, nullable=False)

    # ── Payment Gateways ──
    gateway_stripe_enabled          = Column(Boolean, default=False)
    gateway_razorpay_enabled        = Column(Boolean, default=False)
    gateway_paypal_enabled          = Column(Boolean, default=True)
    gateway_cash_enabled            = Column(Boolean, default=True)
    gateway_bank_transfer_enabled   = Column(Boolean, default=True)
    gateway_upi_enabled             = Column(Boolean, default=False)
    gateway_offline_enabled         = Column(Boolean, default=True)
    webhook_secret                  = Column(String(500), nullable=True)
    retry_rules                     = Column(JSON, default=lambda: {"max_retries": 3, "retry_interval_hours": 24})
    auto_capture_enabled            = Column(Boolean, default=True)
    refund_settings                 = Column(JSON, default=lambda: {"auto_approve": False, "refund_window_days": 30, "require_reason": True})
    grace_period_days               = Column(Integer, default=0)
    credit_limit                    = Column(Money(15, 3), default=0)

    # ── Tax ──
    tax_calculation_method          = Column(CaseInsensitiveEnum(TaxCalculationMethod), default=TaxCalculationMethod.EXCLUSIVE, nullable=False)
    default_tax_rate_id             = Column(Integer, ForeignKey("tax_rates.id", ondelete="SET NULL"), nullable=True)
    tax_label                       = Column(String(50), default="VAT")
    # What this org's tax identifier is actually called (GSTIN, VAT
    # Registration Number, EIN, ABN, ...) -- seeded from the registration
    # country's tax profile (utils/country_tax_profiles.py). Distinct from
    # tax_label (the tax SYSTEM's name, e.g. "GST"/"VAT") and from
    # tax_number (the org's actual stored identifier value below).
    tax_id_label                    = Column(String(100), nullable=True)
    # R2-14: the seller-block copy of the organization tax number; encrypted at rest
    # (enc:v1), masked in every response, decrypted server-side only to print documents.
    tax_number                      = Column(EncryptedIdentifier, nullable=True)
    tax_profiles                    = Column(JSON, default=lambda: [])
    is_tax_inclusive_default        = Column(Boolean, default=False)
    show_tax_on_invoice             = Column(Boolean, default=True)
    enable_auto_tax_calculation     = Column(Boolean, default=False)
    # Gate for the document/calculation preferences (services/document_prefs.py):
    # false = legacy behaviour (existing orgs), true = the settings apply.
    document_prefs_applied          = Column(Boolean, default=False, nullable=False, server_default="0")

    # ── Tax Types ──
    gst_enabled                     = Column(Boolean, default=False)
    gst_settings                    = Column(JSON, default=lambda: {})
    vat_settings                    = Column(JSON, default=lambda: {})
    sales_tax_enabled               = Column(Boolean, default=False)
    sales_tax_settings              = Column(JSON, default=lambda: {})
    service_tax_enabled             = Column(Boolean, default=False)
    service_tax_settings            = Column(JSON, default=lambda: {})
    withholding_tax_enabled         = Column(Boolean, default=False)
    withholding_tax_settings        = Column(JSON, default=lambda: {})
    reverse_charge_enabled          = Column(Boolean, default=False)
    reverse_charge_settings         = Column(JSON, default=lambda: {})
    compound_tax_enabled            = Column(Boolean, default=False)
    compound_tax_settings           = Column(JSON, default=lambda: {})
    tax_regions                     = Column(JSON, default=lambda: [])
    tax_categories                  = Column(JSON, default=lambda: [])
    hsn_sac_codes                   = Column(JSON, default=lambda: [])
    tax_rounding_method             = Column(CaseInsensitiveEnum(TaxRoundingMethod), default=TaxRoundingMethod.PER_LINE, nullable=False)

    # ── Dunning & Collections ──
    auto_dunning                        = Column(Boolean, default=False)
    dunning_level_count                 = Column(Integer, default=4)
    dunning_wait_days                   = Column(Integer, default=3)
    dunning_action_types                = Column(JSON, default=lambda: ["email_reminder"])
    enable_escalation_to_collections    = Column(Boolean, default=False)
    collections_wait_days               = Column(Integer, default=30)
    dunning_email_template              = Column(Text, nullable=True)
    reminder_schedule                   = Column(JSON, default=lambda: {"before_due": [3, 1], "after_due": [0, 3, 7, 14, 30]})
    reminder_sms_enabled                = Column(Boolean, default=False)
    reminder_whatsapp_enabled           = Column(Boolean, default=False)
    auto_suspend_enabled                = Column(Boolean, default=False)
    grace_days                          = Column(Integer, default=0)
    penalty_settings                    = Column(JSON, default=lambda: {"type": "percentage", "value": 0, "max_cap": None})
    interest_settings                   = Column(JSON, default=lambda: {"annual_rate": 0, "compounding": "simple", "waive_first_x_days": 0})
    final_notice_template              = Column(Text, nullable=True)

    # ── Revenue Recognition ──
    enable_revenue_recognition      = Column(Boolean, default=False)
    revenue_recognition_method      = Column(CaseInsensitiveEnum(RevenueRecognitionMethod), default=RevenueRecognitionMethod.IMMEDIATE, nullable=False)
    revenue_recognition_deferral_days = Column(Integer, default=0)
    recognized_revenue_method       = Column(CaseInsensitiveEnum(RecognizedRevenueMethod), default=RecognizedRevenueMethod.ACCRUAL, nullable=False)
    revenue_accounts                = Column(JSON, default=lambda: {"deferred_revenue": None, "recognized_revenue": None, "contract_asset": None})
    recognition_frequency           = Column(String(50), default="monthly")
    recognition_schedule            = Column(JSON, default=lambda: [])

    # ── Multi-currency ──
    enable_multi_currency           = Column(Boolean, default=False)
    home_currency                   = Column(CaseInsensitiveEnum(CurrencyCode), default=CurrencyCode.USD, nullable=False)

    # ── Notifications ──
    email_templates                 = Column(JSON, default=lambda: {})
    sms_templates                   = Column(JSON, default=lambda: {})
    notification_preferences        = Column(JSON, default=lambda: {})

    # ── Notification Events ──
    notify_invoice_created          = Column(Boolean, default=True)
    notify_invoice_sent             = Column(Boolean, default=True)
    notify_invoice_paid             = Column(Boolean, default=True)
    notify_invoice_overdue          = Column(Boolean, default=True)
    notify_subscription_renewed     = Column(Boolean, default=True)
    notify_subscription_cancelled   = Column(Boolean, default=True)
    notify_payment_failed           = Column(Boolean, default=True)
    notify_payment_success          = Column(Boolean, default=True)
    notify_customer_created         = Column(Boolean, default=False)

    # ── Feature Flags / Advanced ──
    enable_approval_workflow        = Column(Boolean, default=False)
    enable_credit_notes             = Column(Boolean, default=True)
    enable_discounts                = Column(Boolean, default=True)
    enable_retainers                = Column(Boolean, default=True)
    enable_schedule_invoicing       = Column(Boolean, default=True)
    enable_partial_payments         = Column(Boolean, default=True)
    enable_auto_apply_credits       = Column(Boolean, default=False)
    enable_quotes                   = Column(Boolean, default=True)
    enable_contracts                = Column(Boolean, default=True)
    enable_usage_billing            = Column(Boolean, default=True)
    enable_refunds                  = Column(Boolean, default=True)
    enable_audit_logs               = Column(Boolean, default=True)
    security_settings               = Column(JSON, default=lambda: {})

    # ── Subscription / Payment module settings (frontend-only fields with
    # no dedicated column -- same "typed JSON blob, shallow-merged on
    # update" idiom already used above for tax_preferences/tax_profiles,
    # rather than one migration per field for two settings pages that are
    # almost entirely composed of these) ──
    subscription_extra_settings     = Column(JSON, default=lambda: {})
    payment_extra_settings          = Column(JSON, default=lambda: {})
    # Pricing Settings' "Rounding Rule" is a nearest-increment concept
    # (nearest $0.01/$0.10/$1.00) distinct from -- and not a valid member
    # of -- the strict `rounding_method` enum above (none/up/down/half_up/
    # half_down/half_even, consumed nowhere in the calculation pipeline
    # today; round_money() always uses ROUND_HALF_UP regardless of that
    # setting). Storing it here rather than forcing it into that column
    # avoids either an invalid-enum error or a user-facing copy change.
    pricing_extra_settings          = Column(JSON, default=lambda: {})
    # Customer Settings: {"require_billing_address": bool, "require_tax_id": bool}
    customer_extra_settings         = Column(JSON, default=lambda: {})
    # Quotation Settings: {"require_customer_acceptance": bool (default True),
    #   "discount_approval_threshold": number|None, "expiry_reminder_days": int|None}
    quotation_extra_settings        = Column(JSON, default=lambda: {})

    # ── Relationship Terminology ──
    relationship_terminology        = Column(String(20), default="customer")

    # ── Product Settings ──
    product_numbering_prefix        = Column(String(20), default="PROD-")
    product_numbering_format        = Column(String(100), default="{PREFIX}{NUMBER}")
    default_category_id             = Column(Integer, nullable=True)
    default_tax_rate                = Column(String(50), nullable=True)
    max_discount_percentage         = Column(Numeric(5, 2), nullable=True)
    usage_billing_unit              = Column(String(50), default="unit")
    usage_billing_rounding          = Column(String(20), default="nearest")
    auto_archive_days               = Column(Integer, nullable=True)
    product_visibility              = Column(String(20), default="visible")
    require_sku                     = Column(String(10), default="no")

    # ── Customer Settings ──
    # Server-side customer numbering reuses the document-numbering grammar
    # (NumberFormat + render_document_number + DocumentSequence, doc_type
    # "customer"). The two "require" flags are enforced on customer creation
    # only (CustomerService.create_customer); existing customers and edits are
    # never blocked. server_default keeps existing rows and SQLite dev DBs valid.
    default_customer_type           = Column(CaseInsensitiveEnum(CustomerType), default=CustomerType.BUSINESS, server_default="BUSINESS", nullable=False)
    customer_numbering_prefix       = Column(String(10), default="CUST-", server_default="CUST-", nullable=False)
    customer_numbering_format       = Column(CaseInsensitiveEnum(NumberFormat), default=NumberFormat.PREFIX_SEQ, server_default="PREFIX_SEQ", nullable=False)
    require_billing_address         = Column(Boolean, default=False, server_default=false(), nullable=False)
    require_tax_id                  = Column(Boolean, default=False, server_default=false(), nullable=False)

    # ── Contract Settings ──
    default_contract_prefix         = Column(String(20), default="CTR-")
    contract_number_format          = Column(String(100), default="{PREFIX}{NUMBER}")
    auto_generate_contract_number   = Column(Boolean, default=True)
    default_notice_period_days      = Column(Integer, default=30)
    default_contract_term_days      = Column(Integer, default=365)
    auto_renew_default              = Column(Boolean, default=False)
    default_renewal_term_days       = Column(Integer, default=365)
    require_customer_signature      = Column(Boolean, default=False)
    require_org_signature           = Column(Boolean, default=True)
    default_terms_and_conditions    = Column(Text, nullable=True)

    # ── Audit ──
    is_active         = Column(Boolean, default=True)
    created_by   = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by   = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())
    version      = Column(Integer, nullable=False, default=1, server_default="1")

    organization = relationship("Organization", foreign_keys=[organization_id])

    __table_args__ = (
        CheckConstraint("default_due_days >= 0", name="ck_billingconfig_due_days"),
        CheckConstraint("grace_period_days >= 0", name="ck_billingconfig_grace"),
        CheckConstraint("credit_limit >= 0", name="ck_billingconfig_credit"),
        CheckConstraint("rounding_precision >= 0", name="ck_billingconfig_rounding"),
    )

    def __repr__(self):
        return f"<BillingConfiguration id={self.id} org={self.organization_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 34: CUSTOMER DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════════


class CustomerDocument(Base):
    __tablename__ = "customer_documents"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id     = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    file_name       = Column(String(255), nullable=False)
    file_path       = Column(String(500), nullable=False)
    file_size       = Column(Integer, nullable=True)
    mime_type       = Column(String(100), nullable=True)
    document_type   = Column(String(50), nullable=True)
    notes           = Column(Text, nullable=True)
    uploaded_by     = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    version         = Column(Integer, default=1)
    is_active       = Column(Boolean, default=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    organization    = relationship("Organization", foreign_keys=[organization_id])
    customer        = relationship("BillingCustomer", foreign_keys=[customer_id])
    uploader        = relationship("User", foreign_keys=[uploaded_by])

    def __repr__(self):
        return f"<CustomerDocument id={self.id} name={self.file_name} customer={self.customer_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 35: CUSTOMER NOTES
# ═══════════════════════════════════════════════════════════════════════════════


class CustomerNote(Base):
    __tablename__ = "customer_notes"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id     = Column(Integer, ForeignKey("billing_customers.id", ondelete="RESTRICT"), nullable=False, index=True)
    content         = Column(Text, nullable=False)
    is_pinned       = Column(Boolean, default=False)
    is_internal     = Column(Boolean, default=False)
    created_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_active       = Column(Boolean, default=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_at      = Column(DateTime(timezone=True), onupdate=func.now())

    organization    = relationship("Organization", foreign_keys=[organization_id])
    customer        = relationship("BillingCustomer", foreign_keys=[customer_id])
    creator         = relationship("User", foreign_keys=[created_by])
    updater         = relationship("User", foreign_keys=[updated_by])

    def __repr__(self):
        return f"<CustomerNote id={self.id} customer={self.customer_id}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 36: DOCUMENT SEQUENCES (concurrency-safe per-org numbering)
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentSequence(Base):
    """Monotonic per-organization per-document-type sequence counter.

    Every issue is guarded by SELECT ... FOR UPDATE on the row, so two
    concurrent issuers can never observe the same last_number (this is what
    the old count()+1 numbering could not guarantee). Replaces count()-based
    numbering for invoices, credit notes, refunds and write-offs.
    """
    __tablename__ = "document_sequences"

    id              = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    doc_type        = Column(String(30), nullable=False)
    last_number     = Column(Integer, nullable=False, default=0)
    window_start    = Column(Date, nullable=True)
    updated_at      = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "doc_type", name="uq_document_sequences_org_type"),
    )

    def __repr__(self):
        return f"<DocumentSequence org={self.organization_id} type={self.doc_type} last={self.last_number}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 37: STRIPE EVENTS (webhook idempotency ledger)
# ═══════════════════════════════════════════════════════════════════════════════


class StripeEvent(Base):
    """One row per Stripe event id processed by the webhook handler.

    The unique event_id is the idempotency guarantee: a webhook that Stripe
    re-delivers is skipped, and the original processing outcome is returned.
    """
    __tablename__ = "stripe_events"

    id              = Column(Integer, primary_key=True, index=True)
    event_id        = Column(String(255), nullable=False, index=True)
    event_type      = Column(String(100), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    status          = Column(String(20), nullable=False, default="processed")
    payload         = Column(JSON, nullable=True)
    processed_at    = Column(DateTime(timezone=True), server_default=func.now())
    error           = Column(Text, nullable=True)

    # Connect-era enrichment (additive — existing rows keep these NULL/1).
    # connected_account_id is how a Connect webhook event is actually scoped
    # (the event's top-level `account` field), independent of and more
    # reliable than the organization_id metadata extraction above, which
    # stays as a secondary/legacy signal for non-Connect event types.
    connected_account_id = Column(String(255), nullable=True, index=True)
    environment          = Column(CaseInsensitiveEnum(IntegrationEnvironment), nullable=True)
    processing_attempts  = Column(Integer, nullable=False, default=1, server_default="1")
    correlation_id        = Column(String(100), nullable=True, index=True)

    # Durable inbox (P0-6/P0-7). The same row is the webhook ledger and the
    # inbox: status RECEIVED -> PROCESSING -> PROCESSED | FAILED (retry due at
    # next_attempt_at) -> DEAD_LETTER. Stored lower-case like the legacy values.
    # Uniqueness is provider + environment + account + event id; account_key is
    # the Connect account id or "platform" (never NULL, so the key is enforceable).
    provider             = Column(String(30), nullable=False, default="stripe", server_default="stripe")
    account_key          = Column(String(255), nullable=False, default="platform", server_default="platform")
    livemode             = Column(Boolean, nullable=True)
    received_at          = Column(DateTime(timezone=True), server_default=func.now())
    next_attempt_at      = Column(DateTime(timezone=True), nullable=True, index=True)
    dead_lettered_at     = Column(DateTime(timezone=True), nullable=True)
    replayed_by          = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    replayed_at          = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "provider", "environment", "account_key", "event_id",
            name="uq_stripe_events_provider_env_account_event",
        ),
    )

    def __repr__(self):
        return f"<StripeEvent id={self.id} event={self.event_id} type={self.event_type}>"


class ImportSession(Base):
    """A previewed customer/product/tax-rate import waiting to be confirmed (see services/import_session_store.py)."""
    __tablename__ = "import_sessions"

    id              = Column(String(36), primary_key=True)
    kind            = Column(String(20), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    payload         = Column(Text, nullable=False)
    created_at      = Column(DateTime, server_default=func.now())
    expires_at      = Column(DateTime, nullable=False, index=True)


class StripeOAuthState(Base):
    """One-time OAuth `state` nonce (P0-5). Only an HMAC of the nonce is stored.
    Bound to user, organization, optional seller entity, environment and the
    exact redirect URI; consumed atomically on the callback."""
    __tablename__ = "stripe_oauth_states"

    id               = Column(Integer, primary_key=True, index=True)
    state_hash       = Column(String(64), nullable=False, unique=True, index=True)
    organization_id  = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id          = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seller_entity_id = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="SET NULL"), nullable=True)
    environment      = Column(CaseInsensitiveEnum(IntegrationEnvironment), nullable=False)
    redirect_uri     = Column(String(1000), nullable=False)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    expires_at       = Column(DateTime(timezone=True), nullable=False)
    consumed_at      = Column(DateTime(timezone=True), nullable=True)


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 38: STRIPE CONNECTED ACCOUNTS (Plane 2 tenant Stripe Connect)
# ═══════════════════════════════════════════════════════════════════════════════


class StripeConnectedAccount(Base):
    """A tenant's Stripe Connect Standard account (Plane 2 only — the tenant
    is always the merchant of record for direct charges made against this
    account; Zoiko is never a party to the underlying charge).

    No per-tenant Stripe secret key is ever stored here or anywhere else:
    every API call against this account is made with Zoiko's own platform
    STRIPE_SECRET_KEY plus the (non-secret) connected_account_id passed as
    the Stripe-Account header. connected_account_id is safe to store as a
    plain column and safe to return to the tenant's own authenticated
    frontend session.
    """
    __tablename__ = "stripe_connected_accounts"

    id                    = Column(Integer, primary_key=True, index=True)
    organization_id       = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    provider              = Column(String(30), nullable=False, default="stripe", server_default="stripe")
    environment           = Column(CaseInsensitiveEnum(IntegrationEnvironment), nullable=False)
    connected_account_id  = Column(String(255), nullable=False, index=True)
    account_type          = Column(String(20), nullable=False, default="standard", server_default="standard")
    country                = Column(String(2), nullable=True)
    default_currency       = Column(String(3), nullable=True)
    charges_enabled        = Column(Boolean, nullable=False, default=False, server_default="false")
    payouts_enabled        = Column(Boolean, nullable=False, default=False, server_default="false")
    details_submitted      = Column(Boolean, nullable=False, default=False, server_default="false")
    capabilities            = Column(JSON, nullable=True)
    requirements_currently_due = Column(JSON, nullable=True)
    disabled_reason          = Column(String(255), nullable=True)
    status                   = Column(
        CaseInsensitiveEnum(IntegrationConnectionStatus),
        nullable=False,
        default=IntegrationConnectionStatus.PENDING_ONBOARDING,
        server_default="PENDING_ONBOARDING",
    )
    connected_at             = Column(DateTime(timezone=True), nullable=True)
    disconnected_at          = Column(DateTime(timezone=True), nullable=True)
    last_synced_at           = Column(DateTime(timezone=True), nullable=True)
    created_by               = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at               = Column(DateTime(timezone=True), server_default=func.now())
    updated_at               = Column(DateTime(timezone=True), onupdate=func.now())

    organization              = relationship("Organization", foreign_keys=[organization_id])

    __table_args__ = (
        UniqueConstraint("organization_id", "provider", "environment", name="uq_stripe_connected_account_org_env"),
        UniqueConstraint("connected_account_id", name="uq_stripe_connected_account_id"),
    )

    def __repr__(self):
        return f"<StripeConnectedAccount org={self.organization_id} account={self.connected_account_id} status={self.status}>"


# ═══════════════════════════════════════════════════════════════════════════════
# TABLE 39: DISPUTES (Stripe chargebacks against Plane 2 payments)
# ═══════════════════════════════════════════════════════════════════════════════


class Dispute(Base):
    """A Stripe dispute/chargeback against a Plane 2 payment. A dispute is a
    reversal/adjustment layered on top of settled payment history — it never
    deletes or replaces the original Payment row (see PaymentService for how
    the affected invoice's balance is recalculated when one is lost)."""
    __tablename__ = "disputes"

    id                    = Column(Integer, primary_key=True, index=True)
    organization_id       = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    payment_id            = Column(Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True, index=True)
    connected_account_id  = Column(String(255), nullable=True, index=True)
    gateway_dispute_id    = Column(String(255), nullable=False, index=True)
    gateway_charge_id     = Column(String(255), nullable=True)
    amount                = Column(Money(15, 3), nullable=False)
    currency              = Column(String(3), nullable=False)
    status                = Column(CaseInsensitiveEnum(DisputeStatus), nullable=False)
    reason                = Column(String(100), nullable=True)
    evidence_due_by       = Column(DateTime(timezone=True), nullable=True)
    is_charge_refundable  = Column(Boolean, nullable=True)
    closed_at             = Column(DateTime(timezone=True), nullable=True)
    created_at            = Column(DateTime(timezone=True), server_default=func.now())
    updated_at            = Column(DateTime(timezone=True), onupdate=func.now())

    payment               = relationship("Payment", foreign_keys=[payment_id])

    __table_args__ = (
        UniqueConstraint("gateway_dispute_id", name="uq_disputes_gateway_dispute_id"),
    )

    def __repr__(self):
        return f"<Dispute id={self.id} gateway_id={self.gateway_dispute_id} status={self.status}>"


# ── R2-4 / R2-17: invoice revision counter ───────────────────────────────────
# Columns whose change is NOT an edit of what the customer is billed (bookkeeping, links, reminders), so a
# client holding revision N is not made stale by the quote step or a reminder.
_REVISION_IGNORED = frozenset({
    "revision", "updated_at", "updated_by", "tax_quote_id", "reminded_at", "sent_at", "stripe_invoice_id",
    "stripe_payment_intent_id", "stripe_checkout_session_id", "public_link_version",
})
_ITEM_REVISION_IGNORED = frozenset({"updated_at", "updated_by"})

# R2-17: the database owns the counter. A trigger bumps invoices.revision for every content change, whichever way
# it was written (ORM, Query.update, update() statements, raw SQL), so there is no ORM hook any more. PostgreSQL
# gets its triggers from alembic f7a9c1e3b5d0; SQLite (tests, local) gets the equivalent here when the tables are
# created, so the tests exercise the same behaviour. The column is marked server-updated so the ORM re-reads it.


def _sqlite_revision_ddl(invoice_table, item_table):
    inv_cols = [c.name for c in invoice_table.columns if c.name not in _REVISION_IGNORED]
    item_cols = [c.name for c in item_table.columns if c.name not in _ITEM_REVISION_IGNORED]
    inv_changed = " OR ".join(f'NEW."{c}" IS NOT OLD."{c}"' for c in inv_cols)
    item_changed = " OR ".join(f'NEW."{c}" IS NOT OLD."{c}"' for c in item_cols)
    bump = "UPDATE invoices SET revision = COALESCE(revision, 1) + 1 WHERE id = {};"
    invoice_ddl = [
        "CREATE TRIGGER IF NOT EXISTS trg_invoices_revision AFTER UPDATE ON invoices "
        f"WHEN NEW.revision IS OLD.revision AND ({inv_changed}) "
        "BEGIN UPDATE invoices SET revision = COALESCE(OLD.revision, 1) + 1 WHERE id = NEW.id; END",
    ]
    item_ddl = [
        "CREATE TRIGGER IF NOT EXISTS trg_invoice_items_revision_ins AFTER INSERT ON invoice_items "
        f"BEGIN {bump.format('NEW.invoice_id')} END",
        "CREATE TRIGGER IF NOT EXISTS trg_invoice_items_revision_del AFTER DELETE ON invoice_items "
        f"BEGIN {bump.format('OLD.invoice_id')} END",
        "CREATE TRIGGER IF NOT EXISTS trg_invoice_items_revision_upd AFTER UPDATE ON invoice_items "
        f"WHEN {item_changed} BEGIN {bump.format('NEW.invoice_id')} END",
        "CREATE TRIGGER IF NOT EXISTS trg_invoice_items_revision_mv AFTER UPDATE ON invoice_items "
        f"WHEN NEW.invoice_id IS NOT OLD.invoice_id BEGIN {bump.format('OLD.invoice_id')} END",
    ]
    return invoice_ddl, item_ddl


def _register_sqlite_revision_triggers():
    from sqlalchemy import DDL

    invoice_ddl, item_ddl = _sqlite_revision_ddl(Invoice.__table__, InvoiceItem.__table__)
    for stmt in invoice_ddl:
        event.listen(Invoice.__table__, "after_create", DDL(stmt).execute_if(dialect="sqlite"))
    for stmt in item_ddl:
        event.listen(InvoiceItem.__table__, "after_create", DDL(stmt).execute_if(dialect="sqlite"))


_register_sqlite_revision_triggers()


# R2-6: round Money columns to the row's own currency at write time (models that carry a currency).
from app.core.money_type import register_money_rounding  # noqa: E402

register_money_rounding(Product, PricingPlan, Discount, CurrencyPricing, Contract, Quotation, Subscription)
# R2-15: customer credit limit and credit balance are in the customer's own currency; the other customer money
# columns (outstanding_balance, total_revenue, lifetime_value) are base-currency figures, rounded by the services.
register_money_rounding(BillingCustomer, only={"credit_limit", "credit_balance"})

# R2-15: new documents only in fully covered currencies (see utils/currency_guard.py).
from app.modules.billing.utils.currency_guard import register_currency_guard  # noqa: E402

register_currency_guard((Quotation, "quotes"), (Contract, "contracts"), (Invoice, "invoices"),
                        (CreditNote, "credit notes"), (Subscription, "subscriptions"))
