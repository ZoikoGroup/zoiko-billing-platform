"""Confirmed UK tax points and their slices (1 Jan 2027, spec v2.0 section 5)

Two new tables, empty at first. No existing table or row is read or changed, so the running version keeps working. They are only
written when UK_CONTINUOUS_TAX_POINT=suggest (the default is off) and a person confirms a suggested date.

  uk_tax_point_confirmations  who confirmed which date, and which earlier payments they gave to which line
  uk_tax_point_slices         the date, rate, net and VAT of each part of a line, kept with its tax quote

The same trigger as on the tax quotes refuses changes and deletes (except a tenant erasure). The new foreign keys need a short lock on
organizations, users, tax_quotes and tax_quote_lines; if one is busy for more than 5 seconds the migration stops, with nothing changed.

Downgrade drops both tables. It refuses while they hold rows, because those are nowhere else. Turning the setting off needs no
migration. To drop them anyway, after a backup: alembic -x drop_uk_tax_points=yes downgrade ...

Revision ID: c9e4a7b2d6f3
Revises: b7d2f6a4c8e1
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "c9e4a7b2d6f3"
down_revision: Union[str, Sequence[str], None] = "b7d2f6a4c8e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONFIRMATIONS, SLICES = "uk_tax_point_confirmations", "uk_tax_point_slices"
MONEY = sa.Numeric(15, 3)
FROZEN = {
    CONFIRMATIONS: "organization_id,invoice_id,tax_date,payments,basis_hash,source_refs,confirmed_at",
    SLICES: "organization_id,confirmation_id,tax_quote_id,tax_quote_line_id,line_number,kind,payment_id,tax_point,rate_percent,"
            "gross_amount,net_amount,vat_amount,reason",
}


def _org():
    return sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)


def _protect(table: str) -> None:
    """tax_tenant_record_guard() exists since the tax tables of phase 2."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"CREATE TRIGGER trg_{table}_guard BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW "
                   f"EXECUTE FUNCTION tax_tenant_record_guard('{FROZEN[table]}', '*')")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    there = sa.inspect(bind)
    if not there.has_table(CONFIRMATIONS):
        op.create_table(
            CONFIRMATIONS,
            sa.Column("id", sa.Integer(), primary_key=True),
            _org(),
            sa.Column("invoice_id", sa.Integer(), nullable=False),
            sa.Column("tax_date", sa.Date(), nullable=False),
            sa.Column("payments", sa.JSON(), nullable=False),
            sa.Column("basis_hash", sa.String(64), nullable=False),
            sa.Column("source_refs", sa.JSON(), nullable=False),
            sa.Column("confirmed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        )
        for column in ("organization_id", "invoice_id"):
            op.create_index(f"ix_{CONFIRMATIONS}_{column}", CONFIRMATIONS, [column])
        _protect(CONFIRMATIONS)
    if not there.has_table(SLICES):
        op.create_table(
            SLICES,
            sa.Column("id", sa.Integer(), primary_key=True),
            _org(),
            sa.Column("confirmation_id", sa.Integer(), sa.ForeignKey(f"{CONFIRMATIONS}.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("tax_quote_id", sa.Integer(), sa.ForeignKey("tax_quotes.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("tax_quote_line_id", sa.Integer(), sa.ForeignKey("tax_quote_lines.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("line_number", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("payment_id", sa.Integer(), nullable=True),
            sa.Column("tax_point", sa.Date(), nullable=False),
            sa.Column("rate_percent", sa.Numeric(9, 6), nullable=False),
            sa.Column("gross_amount", MONEY, nullable=False),
            sa.Column("net_amount", MONEY, nullable=False),
            sa.Column("vat_amount", MONEY, nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
        )
        for column in ("organization_id", "confirmation_id", "tax_quote_id"):
            op.create_index(f"ix_{SLICES}_{column}", SLICES, [column])
        _protect(SLICES)
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout TO DEFAULT")


def downgrade() -> None:
    bind = op.get_bind()
    there = sa.inspect(bind)
    allowed = context.get_x_argument(as_dictionary=True).get("drop_uk_tax_points") == "yes"
    for table in (SLICES, CONFIRMATIONS):
        if there.has_table(table):
            kept = bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar() or 0
            if kept and not allowed:
                raise RuntimeError(f"{table} holds {kept} rows that are nowhere else. Set UK_CONTINUOUS_TAX_POINT=off to stop using "
                                   "them. To drop them anyway, run the downgrade with -x drop_uk_tax_points=yes after a backup.")
    for table in (SLICES, CONFIRMATIONS):
        if there.has_table(table):
            op.drop_table(table)
