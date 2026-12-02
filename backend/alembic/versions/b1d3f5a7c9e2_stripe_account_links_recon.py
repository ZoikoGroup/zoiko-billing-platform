"""Stripe Account Links and payout reconciliation (P1-8)

New tables only (tenant data, organization_id NOT NULL): stripe_account_links, stripe_payout_recons.
Downgrade drops both; it loses only link attempts and payout reconciliation rows (Stripe keeps the data).

Revision ID: b1d3f5a7c9e2
Revises: a9c1e3b5d7f2
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1d3f5a7c9e2"
down_revision: Union[str, Sequence[str], None] = "a9c1e3b5d7f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "stripe_account_links",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("environment", sa.String(10), nullable=False),
        sa.Column("connected_account_id", sa.String(255), nullable=False),
        sa.Column("state_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_stripe_account_links_id", "stripe_account_links", ["id"])
    op.create_index("ix_stripe_account_links_organization_id", "stripe_account_links", ["organization_id"])

    op.create_table(
        "stripe_payout_recons",
        sa.Column("id", sa.Integer(), primary_key=True), _org(),
        sa.Column("connected_account_id", sa.String(255), nullable=False),
        sa.Column("payout_id", sa.String(255), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("payout_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("payout_status", sa.String(20), nullable=True),
        sa.Column("arrival_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("txn_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("gross_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("fee_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("net_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("matched_payments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("mismatches", sa.JSON(), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "connected_account_id", "payout_id", name="uq_stripe_payout_recon"),
    )
    op.create_index("ix_stripe_payout_recons_id", "stripe_payout_recons", ["id"])
    op.create_index("ix_stripe_payout_recons_organization_id", "stripe_payout_recons", ["organization_id"])


def downgrade() -> None:
    op.drop_table("stripe_payout_recons")
    op.drop_table("stripe_account_links")
