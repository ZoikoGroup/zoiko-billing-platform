"""Source licence records (P2-1 / P2-2)

New platform tables only (no organization_id, no tenant data): tax_source_licences (one per source
register entry) and tax_source_licence_events (append-only history). Downgrade drops both, events first.

Revision ID: d3f5a7b9c1e4
Revises: c2e4a6b8d0f3
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d3f5a7b9c1e4"
down_revision: Union[str, Sequence[str], None] = "c2e4a6b8d0f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_source_licences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("handoff_ref", sa.String(10), nullable=False),
        sa.Column("licensor", sa.String(300), nullable=False),
        sa.Column("terms_url", sa.String(1000), nullable=False),
        sa.Column("attribution_text", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("status_reason", sa.Text(), nullable=True),
        sa.Column("status_changed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tax_source_licences_id", "tax_source_licences", ["id"])
    op.create_index("ix_tax_source_licences_handoff_ref", "tax_source_licences", ["handoff_ref"], unique=True)
    op.create_table(
        "tax_source_licence_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("licence_id", sa.Integer(), sa.ForeignKey("tax_source_licences.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("from_status", sa.String(12), nullable=True),
        sa.Column("to_status", sa.String(12), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tax_source_licence_events_id", "tax_source_licence_events", ["id"])
    op.create_index("ix_tax_source_licence_events_licence_id", "tax_source_licence_events", ["licence_id"])


def downgrade() -> None:
    op.drop_table("tax_source_licence_events")
    op.drop_table("tax_source_licences")
