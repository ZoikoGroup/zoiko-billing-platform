"""The company behind a refund, and request keys (29 Dec 2026, items 108 and 110)

refunds.seller_entity_id and refunds.paid_invoice_ids: a full refund removes the payment's links to its invoices, so the refund
keeps which company issued it and which invoices the money had paid. Both optional; empty means "work it out", as before.
request_keys: one row per request the screen sent once (send, record payment, create credit note), so a retry after a timeout
answers the first result. Additive only: no existing row is read, changed or filled in.

Revision ID: d7f2b9c4a1e8
Revises: c4e8a1b6d9f2
Create Date: 2026-12-29
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d7f2b9c4a1e8"
down_revision: Union[str, Sequence[str], None] = "c4e8a1b6d9f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _has(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has("refunds", "seller_entity_id"):
        with op.batch_alter_table("refunds") as batch:
            batch.add_column(sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey(
                "seller_legal_entities.id", name="fk_refunds_seller_entity_id", ondelete="SET NULL"), nullable=True))
    if not _has("refunds", "paid_invoice_ids"):
        op.add_column("refunds", sa.Column("paid_invoice_ids", sa.JSON(), nullable=True))
    if "request_keys" not in _tables():
        op.create_table(
            "request_keys",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("operation", sa.String(40), nullable=False),
            sa.Column("request_key", sa.String(255), nullable=False),
            sa.Column("request_hash", sa.String(64), nullable=False),
            sa.Column("done", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("result_id", sa.Integer(), nullable=True),
            sa.Column("answer", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
            sa.UniqueConstraint("organization_id", "operation", "request_key", name="uq_request_key"),
        )
        op.create_index("ix_request_keys_organization_id", "request_keys", ["organization_id"])


def downgrade() -> None:
    if "request_keys" in _tables():
        op.drop_table("request_keys")
    if _has("refunds", "paid_invoice_ids"):
        op.drop_column("refunds", "paid_invoice_ids")
    if _has("refunds", "seller_entity_id"):
        with op.batch_alter_table("refunds") as batch:
            batch.drop_column("seller_entity_id")
