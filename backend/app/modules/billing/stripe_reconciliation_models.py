"""
app/modules/billing/stripe_reconciliation_models.py
--------------------------------------------------
P1-8 tables (tenant data, organization_id NOT NULL):

  stripe_account_links       one-time Account Link attempts: only an HMAC of the return nonce is stored,
                             bound to organization, user, seller entity, environment and the Stripe
                             account; consumed atomically on return.
  stripe_payout_recons       one row per Stripe payout of the tenant's connected account, reconciled
                             against Billing payments: counts and amounts only, mismatches flagged.
                             Nothing here moves money.
"""
from app.core.money_type import Money
from sqlalchemy import (
    JSON, Column, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint,
)

from app.database import Base


class StripeAccountLink(Base):
    __tablename__ = "stripe_account_links"

    id                   = Column(Integer, primary_key=True, index=True)
    organization_id      = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    user_id              = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seller_entity_id     = Column(Integer, ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False)
    environment          = Column(String(10), nullable=False)
    connected_account_id = Column(String(255), nullable=False)
    state_hash           = Column(String(64), nullable=False, unique=True)
    created_at           = Column(DateTime(timezone=True), nullable=False)
    expires_at           = Column(DateTime(timezone=True), nullable=False)
    consumed_at          = Column(DateTime(timezone=True), nullable=True)


class StripePayoutRecon(Base):
    __tablename__ = "stripe_payout_recons"

    id                   = Column(Integer, primary_key=True, index=True)
    organization_id      = Column(Integer, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    connected_account_id = Column(String(255), nullable=False)
    payout_id            = Column(String(255), nullable=False)
    currency             = Column(String(3), nullable=False)
    payout_amount        = Column(Money(15, 3), nullable=False)
    payout_status        = Column(String(20), nullable=True)
    arrival_date         = Column(DateTime(timezone=True), nullable=True)
    txn_count            = Column(Integer, nullable=False, default=0)
    gross_amount         = Column(Money(15, 3), nullable=False, default=0)
    fee_amount           = Column(Money(15, 3), nullable=False, default=0)
    net_amount           = Column(Money(15, 3), nullable=False, default=0)
    matched_payments     = Column(Integer, nullable=False, default=0)
    state                = Column(String(12), nullable=False)          # MATCHED | MISMATCH
    mismatches           = Column(JSON, nullable=True)                 # [{code, balance_transaction_id?}]
    reconciled_at        = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "connected_account_id", "payout_id", name="uq_stripe_payout_recon"),
    )
