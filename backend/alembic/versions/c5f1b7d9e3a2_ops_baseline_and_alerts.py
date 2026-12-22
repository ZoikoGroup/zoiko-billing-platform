"""ops baseline and alerts (T4, 22 Dec 2026): daily samples, accepted thresholds, alert state

Additive: three new platform (non-tenant, aggregate-only) tables. Nothing existing is touched. Idempotent upgrade; the
downgrade drops only these tables.

Revision ID: c5f1b7d9e3a2
Revises: b4e6a8c0d2f5
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5f1b7d9e3a2"
down_revision: Union[str, Sequence[str], None] = "b4e6a8c0d2f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "ops_baseline_samples" not in have:
        op.create_table(
            "ops_baseline_samples",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("scope", sa.String(40), nullable=False),
            sa.Column("metric", sa.String(60), nullable=False),
            sa.Column("value", sa.Float(), nullable=True),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("day", "scope", "metric", name="uq_ops_baseline_sample"),
        )
        op.create_index("ix_ops_baseline_samples_day", "ops_baseline_samples", ["day"])
    if "ops_threshold_settings" not in have:
        op.create_table(
            "ops_threshold_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("scope", sa.String(40), nullable=False),
            sa.Column("metric", sa.String(60), nullable=False),
            sa.Column("value", sa.Float(), nullable=False),
            sa.Column("basis", sa.JSON(), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("accepted_by", sa.Integer(), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("scope", "metric", name="uq_ops_threshold_setting"),
        )
    if "ops_alert_state" not in have:
        op.create_table(
            "ops_alert_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("scope", sa.String(40), nullable=False),
            sa.Column("metric", sa.String(60), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("firing_since", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_value", sa.Float(), nullable=True),
            sa.UniqueConstraint("scope", "metric", name="uq_ops_alert_state"),
        )


def downgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    for table in ("ops_alert_state", "ops_threshold_settings", "ops_baseline_samples"):
        if table in have:
            op.drop_table(table)
