"""user_platform_roles: a Zoiko user may hold several platform roles (21 Dec 2026)

Additive: one new link table (user, platform role). The existing users.platform_role column is kept untouched: it stays
the primary role and the fallback for every user who has no link rows, so no existing user changes (no backfill; what a
user holds is the union of the column and the link rows). Older code ignores the table. Idempotent upgrade; the
downgrade drops only this table (each user keeps the single role in the column).

Revision ID: a9d3f5b7c1e4
Revises: f7c2a9e4b6d1
Create Date: 2026-12-21
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9d3f5b7c1e4"
down_revision: Union[str, Sequence[str], None] = "f7c2a9e4b6d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "user_platform_roles"


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if TABLE in insp.get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform_role", sa.String(50), nullable=False),
        sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "platform_role", name="uq_user_platform_role"),
    )
    op.create_index("ix_user_platform_roles_user_id", TABLE, ["user_id"])


def downgrade() -> None:
    if TABLE in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table(TABLE)
