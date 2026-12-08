"""Timed provider calls for the operations-health latency metric (Task 12)

New platform table tax_provider_call_samples: provider name, kind of call, duration in ms, ok flag, time. No tenant,
document or amount. Additive: nothing existing is changed. Downgrade drops the table (it holds only metrics).

Revision ID: d7a2c4e6f8b1
Revises: b5d7f9a1c3e6
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d7a2c4e6f8b1"
down_revision: Union[str, Sequence[str], None] = "b5d7f9a1c3e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "tax_provider_call_samples"


def _has_table() -> bool:
    return TABLE in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has_table():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_name", sa.String(100), nullable=False),
        sa.Column("call_kind", sa.String(20), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(f"ix_{TABLE}_id", TABLE, ["id"])
    op.create_index(f"ix_{TABLE}_created_at", TABLE, ["created_at"])


def downgrade() -> None:
    if _has_table():
        op.drop_table(TABLE)
