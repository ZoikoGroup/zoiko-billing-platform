"""Rollout controls: flag registry, per-tenant overrides, maker-checker changes (17 Dec 2026)

Additive: three new tables, no change to any existing table, no data. Nothing is switched on by this migration: with the
tables empty every flag resolves exactly as before (environment, then code default). Downgrade drops only these tables.

- rollout_flags:    the registry (key, label, allowed modes, default); rows are written by the application from code.
- rollout_settings: a mode per flag, globally (organization_id NULL) or for one tenant.
- rollout_changes:  a move to an enforcing mode waits here for a second platform administrator.

Revision ID: a2c4e6f8b0d3
Revises: d6f8a0c2e4b6
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a2c4e6f8b0d3"
down_revision: Union[str, Sequence[str], None] = "d6f8a0c2e4b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "rollout_flags" not in have:
        op.create_table(
            "rollout_flags",
            sa.Column("key", sa.String(80), primary_key=True),
            sa.Column("label", sa.String(255), nullable=False),
            sa.Column("kind", sa.String(30), nullable=False),
            sa.Column("allowed_modes", sa.JSON(), nullable=False),
            sa.Column("default_mode", sa.String(10), nullable=False, server_default="off"),
            sa.Column("managed_by", sa.String(30), nullable=True),
        )
    if "rollout_settings" not in have:
        op.create_table(
            "rollout_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("flag_key", sa.String(80), nullable=False),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
            sa.Column("mode", sa.String(10), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("set_by", sa.Integer(), nullable=True),
            sa.Column("confirmed_by", sa.Integer(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("flag_key", "organization_id", name="uq_rollout_setting"),
        )
        op.create_index("ix_rollout_settings_flag_key", "rollout_settings", ["flag_key"])
        op.create_index("ix_rollout_settings_organization_id", "rollout_settings", ["organization_id"])
    if "rollout_changes" not in have:
        op.create_table(
            "rollout_changes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("flag_key", sa.String(80), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=True),
            sa.Column("from_mode", sa.String(10), nullable=True),
            sa.Column("to_mode", sa.String(10), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column("requested_by", sa.Integer(), nullable=False),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("decided_by", sa.Integer(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_reason", sa.Text(), nullable=True),
        )
        op.create_index("ix_rollout_changes_flag_key", "rollout_changes", ["flag_key"])
        op.create_index("ix_rollout_changes_organization_id", "rollout_changes", ["organization_id"])
        op.create_index("ix_rollout_changes_status", "rollout_changes", ["status"])


def downgrade() -> None:
    have = _tables()
    for name in ("rollout_changes", "rollout_settings", "rollout_flags"):
        if name in have:
            op.drop_table(name)
