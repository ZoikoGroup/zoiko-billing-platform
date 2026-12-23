"""login choice tokens (one sign-in form, 23 Dec 2026)

Adds login_choice_tokens: short-lived (5 minutes), single-use tokens issued when one email has both a Zoiko staff account and a
customer account and the password matches both. The token holds no session. Additive and reversible.

Revision ID: b2d6f8a0c4e1
Revises: a1c5e7b9d3f2
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2d6f8a0c4e1"
down_revision: Union[str, Sequence[str], None] = "a1c5e7b9d3f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "login_choice_tokens"


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_login_choice_tokens_id", TABLE, ["id"])
    op.create_index("ix_login_choice_tokens_token_hash", TABLE, ["token_hash"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
