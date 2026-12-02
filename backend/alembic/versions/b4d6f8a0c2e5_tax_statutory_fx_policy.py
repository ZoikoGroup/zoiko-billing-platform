"""Statutory FX policy, rates and the FX snapshot on tax quotes (P1-1)

New tables tax_fx_policies and tax_fx_rates (platform data), and a nullable
tax_quotes.fx_snapshot JSON column. Nothing existing is rewritten.

Downgrade drops the column and the two tables. The column only ever holds
evidence added from this revision on, so no earlier data is lost; rolling back
discards the FX evidence recorded since (take a backup first).

Revision ID: b4d6f8a0c2e5
Revises: a3c5e7f9b1d4
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4d6f8a0c2e5"
down_revision: Union[str, Sequence[str], None] = "a3c5e7f9b1d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_fx_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("country_code", sa.String(2), nullable=False),
        sa.Column("transaction_class", sa.String(30), nullable=True),
        sa.Column("supply_category", sa.String(30), nullable=True),
        sa.Column("from_currency", sa.String(3), nullable=False),
        sa.Column("to_currency", sa.String(3), nullable=False),
        sa.Column("source_kind", sa.String(30), nullable=False),
        sa.Column("source_code", sa.String(60), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("legal_basis", sa.Text(), nullable=False),
        sa.Column("date_rule", sa.String(30), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=True),
        sa.Column("publication_lag_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("weekend_rule", sa.String(30), nullable=False, server_default="NONE"),
        sa.Column("fallback_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rate_base", sa.String(3), nullable=False),
        sa.Column("rate_quote", sa.String(3), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retire_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_tax_fx_policies_id", "tax_fx_policies", ["id"])
    op.create_index("ix_tax_fx_policies_status", "tax_fx_policies", ["status"])
    op.create_index("ix_tax_fx_policies_country_code", "tax_fx_policies", ["country_code"])
    op.create_index("ix_tax_fx_policies_scope", "tax_fx_policies",
                    ["country_code", "from_currency", "to_currency", "status"])

    op.create_table(
        "tax_fx_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_code", sa.String(60), nullable=False),
        sa.Column("base_currency", sa.String(3), nullable=False),
        sa.Column("quote_currency", sa.String(3), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(24, 10), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("proof_ref", sa.String(500), nullable=True),
        sa.Column("loaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_code", "base_currency", "quote_currency", "rate_date",
                            name="uq_tax_fx_rate_source_pair_date"),
    )
    op.create_index("ix_tax_fx_rates_id", "tax_fx_rates", ["id"])

    op.add_column("tax_quotes", sa.Column("fx_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tax_quotes", "fx_snapshot")
    op.drop_index("ix_tax_fx_rates_id", table_name="tax_fx_rates")
    op.drop_table("tax_fx_rates")
    for ix in ("ix_tax_fx_policies_scope", "ix_tax_fx_policies_country_code", "ix_tax_fx_policies_status",
               "ix_tax_fx_policies_id"):
        op.drop_index(ix, table_name="tax_fx_policies")
    op.drop_table("tax_fx_policies")
