"""Certification register: scopes, G1-G8 gates, signatory gate list, history (P0-10)

New tables only (no existing data touched): tax_certification_scopes (six
capability flags, all default false), tax_certification_gates,
tax_release_signatory_gates, tax_certification_events. Platform data; no tenant
tax identifiers (seller and registration are masked references).

Downgrade drops the four tables (they exist only from this revision, so no
earlier data is lost).

Revision ID: a3c5e7f9b1d4
Revises: f2b8d4e6a1c3
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3c5e7f9b1d4"
down_revision: Union[str, Sequence[str], None] = "f2b8d4e6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FLAGS = ("payments", "tax_native", "tax_provider", "tenant_managed", "e_invoice", "reporting")


def upgrade() -> None:
    op.create_table(
        "tax_certification_scopes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("seller_ref", sa.String(120), nullable=False),
        sa.Column("registration_ref", sa.String(60), nullable=True),
        sa.Column("jurisdiction_code", sa.String(20), nullable=False),
        sa.Column("scenario", sa.String(120), nullable=False),
        sa.Column("tax_route", sa.String(60), nullable=False),
        sa.Column("fx_policy", sa.String(60), nullable=False, server_default="none"),
        sa.Column("payment_model", sa.String(60), nullable=False),
        sa.Column("document_capability", sa.String(60), nullable=False, server_default="none"),
        sa.Column("pack_version", sa.String(100), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rollback_owner", sa.String(120), nullable=True),
        sa.Column("release_id", sa.String(100), nullable=True),
        sa.Column("build_sha", sa.String(64), nullable=True),
        sa.Column("config_hash", sa.String(64), nullable=True),
        sa.Column("state", sa.String(20), nullable=False, server_default="INVENTORY"),
        sa.Column("state_before_hold", sa.String(20), nullable=True),
        *[sa.Column(f"flag_{f}", sa.Boolean(), nullable=False, server_default=sa.text("false")) for f in FLAGS],
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope_key", name="uq_tax_certification_scope_key"),
    )
    op.create_index("ix_tax_certification_scopes_id", "tax_certification_scopes", ["id"])
    op.create_index("ix_tax_certification_scopes_jurisdiction_code", "tax_certification_scopes", ["jurisdiction_code"])
    op.create_index("ix_tax_certification_scopes_state", "tax_certification_scopes", ["state"])

    op.create_table(
        "tax_certification_gates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_id", sa.Integer(), sa.ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("gate", sa.String(4), nullable=False),
        sa.Column("result", sa.String(20), nullable=False, server_default="NOT_RUN"),
        sa.Column("evidence_ref", sa.String(500), nullable=True),
        sa.Column("na_rationale", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("signed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("scope_id", "gate", name="uq_tax_certification_gate"),
    )
    op.create_index("ix_tax_certification_gates_id", "tax_certification_gates", ["id"])
    op.create_index("ix_tax_certification_gates_scope_id", "tax_certification_gates", ["scope_id"])

    op.create_table(
        "tax_release_signatory_gates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gate", sa.String(4), nullable=False),
        sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "gate", name="uq_tax_release_signatory_gate"),
    )
    op.create_index("ix_tax_release_signatory_gates_id", "tax_release_signatory_gates", ["id"])
    op.create_index("ix_tax_release_signatory_gates_user_id", "tax_release_signatory_gates", ["user_id"])

    op.create_table(
        "tax_certification_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_id", sa.Integer(), sa.ForeignKey("tax_certification_scopes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tax_certification_events_id", "tax_certification_events", ["id"])
    op.create_index("ix_tax_certification_events_scope_id", "tax_certification_events", ["scope_id"])
    op.create_index("ix_tax_certification_events_scope_time", "tax_certification_events", ["scope_id", "created_at"])


def downgrade() -> None:
    op.drop_table("tax_certification_events")
    op.drop_table("tax_release_signatory_gates")
    op.drop_table("tax_certification_gates")
    op.drop_table("tax_certification_scopes")
