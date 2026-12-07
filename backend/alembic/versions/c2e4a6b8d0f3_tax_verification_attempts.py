"""Authority lookup attempts (P1-9)

New table only (tenant rows, organization_id NOT NULL): tax_verification_attempts holds service, outcome,
reason code and time; never the number, name or the authority reply. Downgrade drops it.

Revision ID: c2e4a6b8d0f3
Revises: b1d3f5a7c9e2
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c2e4a6b8d0f3"
down_revision: Union[str, Sequence[str], None] = "b1d3f5a7c9e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_verification_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("service", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tax_verification_attempts_id", "tax_verification_attempts", ["id"])
    op.create_index("ix_tax_verification_attempts_organization_id", "tax_verification_attempts", ["organization_id"])
    op.create_index("ix_tax_verification_attempts_service", "tax_verification_attempts", ["service"])
    op.create_index("ix_tax_verification_attempts_created_at", "tax_verification_attempts", ["created_at"])


def downgrade() -> None:
    op.drop_table("tax_verification_attempts")
