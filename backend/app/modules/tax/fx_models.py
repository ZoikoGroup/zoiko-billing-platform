"""
app/modules/tax/fx_models.py
----------------------------
Statutory FX policy (P1-1; Doc 02 "Statutory FX & authority checks").

Platform data (no organization_id, no tenant data): the approved way tax
amounts are converted into a jurisdiction's reporting currency. It is a
different data product from the commercial display rate in
billing/services/exchange_rate_service.py, which tax code never reads
(tests/test_tax_fx_fence.py).

  TaxFxPolicy  one approved, effective-dated, versioned rule per scope
               (country, transaction class, supply category, currency pair):
               the source, the date rule, publication lag, weekend rule, the
               permitted fallback window and the rate convention.
  TaxFxRate    one published rate of an approved source and day, with its
               retrieval time and proof hash. Only the policy's source code
               makes a rate usable; there is no default source.
"""
import enum

from sqlalchemy import Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.db_types import CaseInsensitiveEnum
from app.database import Base
from app.modules.tax.enums import SupplyCategory, TransactionClass


class FxPolicyStatus(str, enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    RETIRED = "retired"


class FxSourceKind(str, enum.Enum):
    AUTHORITY_FEED = "authority_feed"          # a rate the tax authority or central bank publishes
    ACCOUNTING_METHOD = "accounting_method"    # a permitted accounting method (Tax-approved)


class FxDateRule(str, enum.Enum):
    TAX_POINT_DATE = "tax_point_date"          # the rate of the tax point itself
    PRIOR_MONTH_END = "prior_month_end"        # the last day of the month before the tax point
    MONTH_START = "month_start"                # the first day of the tax point's month


class FxWeekendRule(str, enum.Enum):
    NONE = "none"                              # the exact reference date only
    PRIOR_BUSINESS_DAY = "prior_business_day"  # Saturday/Sunday move back to Friday
    NEXT_BUSINESS_DAY = "next_business_day"    # Saturday/Sunday move on to Monday


class TaxFxPolicy(Base):
    __tablename__ = "tax_fx_policies"

    id                 = Column(Integer, primary_key=True, index=True)
    version            = Column(Integer, nullable=False, default=1)
    status             = Column(CaseInsensitiveEnum(FxPolicyStatus), nullable=False, default=FxPolicyStatus.DRAFT, index=True)

    # Scope. NULL class / category = any (the more specific policy wins).
    country_code       = Column(String(2), nullable=False, index=True)       # the reporting jurisdiction's country
    transaction_class  = Column(CaseInsensitiveEnum(TransactionClass), nullable=True)
    supply_category    = Column(CaseInsensitiveEnum(SupplyCategory), nullable=True)
    from_currency      = Column(String(3), nullable=False)                   # the document currency
    to_currency        = Column(String(3), nullable=False)                   # the tax / reporting currency

    # Source and date rules.
    source_kind        = Column(CaseInsensitiveEnum(FxSourceKind), nullable=False)
    source_code        = Column(String(60), nullable=False)                  # matches TaxFxRate.source_code
    source_name        = Column(String(200), nullable=False)
    legal_basis        = Column(Text, nullable=False)                        # the legal source and its version
    date_rule          = Column(CaseInsensitiveEnum(FxDateRule), nullable=False)
    timezone           = Column(String(64), nullable=True)
    publication_lag_days = Column(Integer, nullable=False, default=0)
    weekend_rule       = Column(CaseInsensitiveEnum(FxWeekendRule), nullable=False, default=FxWeekendRule.NONE)
    fallback_days      = Column(Integer, nullable=False, default=0)          # 0 = no fallback permitted

    # Rate convention: 1 rate_base = rate quote rate_quote. MULTIPLY when
    # from == rate_base, DIVIDE when from == rate_quote (derived, stored on the snapshot).
    rate_base          = Column(String(3), nullable=False)
    rate_quote         = Column(String(3), nullable=False)

    valid_from         = Column(Date, nullable=False)
    valid_to           = Column(Date, nullable=True)

    created_by         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at         = Column(DateTime(timezone=True), nullable=False)
    approved_by        = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at        = Column(DateTime(timezone=True), nullable=True)
    retired_by         = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    retired_at         = Column(DateTime(timezone=True), nullable=True)
    retire_reason      = Column(Text, nullable=True)

    __table_args__ = (Index("ix_tax_fx_policies_scope", "country_code", "from_currency", "to_currency", "status"),)


class TaxFxRate(Base):
    __tablename__ = "tax_fx_rates"

    id              = Column(Integer, primary_key=True, index=True)
    source_code     = Column(String(60), nullable=False)
    base_currency   = Column(String(3), nullable=False)
    quote_currency  = Column(String(3), nullable=False)
    rate_date       = Column(Date, nullable=False)
    rate            = Column(Numeric(24, 10), nullable=False)               # 1 base = rate quote
    published_at    = Column(DateTime(timezone=True), nullable=True)        # the source's own timestamp
    retrieved_at    = Column(DateTime(timezone=True), nullable=False)
    source_hash     = Column(String(64), nullable=False)                    # hash of the source document (proof)
    proof_ref       = Column(String(500), nullable=True)
    loaded_by       = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at      = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("source_code", "base_currency", "quote_currency", "rate_date",
                                       name="uq_tax_fx_rate_source_pair_date"),)
