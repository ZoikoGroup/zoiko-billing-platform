"""Tax Pricing: product / category -> tax rate mappings

Used by "Auto-calculate tax": a line without a tax rate gets, in order, the
product's own rate, the rate mapped to the product, the rate mapped to the
product's category, then the organization's default rate.

Revision ID: a1b2c3d4e5f7
Revises: f0a1b2c3d4e5
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a1b2c3d4e5f7'
down_revision: Union[str, Sequence[str], None] = 'f0a1b2c3d4e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("tax_rate_mappings"):
        return
    op.create_table(
        "tax_rate_mappings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("product_categories.id", ondelete="CASCADE"), nullable=True),
        sa.Column("tax_rate_id", sa.Integer(), sa.ForeignKey("tax_rates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "product_id", name="uq_tax_rate_mappings_product"),
        sa.UniqueConstraint("organization_id", "category_id", name="uq_tax_rate_mappings_category"),
        sa.CheckConstraint("(product_id IS NULL) <> (category_id IS NULL)", name="ck_tax_rate_mappings_one_target"),
    )
    op.create_index("ix_tax_rate_mappings_organization_id", "tax_rate_mappings", ["organization_id"])
    op.create_index("ix_tax_rate_mappings_product_id", "tax_rate_mappings", ["product_id"])
    op.create_index("ix_tax_rate_mappings_category_id", "tax_rate_mappings", ["category_id"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("tax_rate_mappings"):
        op.drop_table("tax_rate_mappings")
