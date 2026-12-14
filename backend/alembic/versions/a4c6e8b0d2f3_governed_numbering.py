"""Per seller + series + period numbering for GOVERNED sellers (E02-MODEL, decided 9 Dec)

Additive. seller_legal_entities gains optional series/period settings; invoices and credit_notes gain the series,
period and sequence a governed number was drawn from (NULL on every existing row, so existing numbers are untouched),
credit_notes gains seller_entity_id, and a partial unique index on each table keeps every governed sequence number
single-use. Downgrade drops the indexes and columns. The issued numbers themselves stay valid because
uq_invoices_org_number and uq_credit_notes_org_number still hold.

Revision ID: a4c6e8b0d2f3
Revises: f9c4e6a8b0d2
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4c6e8b0d2f3"
down_revision: Union[str, Sequence[str], None] = "f9c4e6a8b0d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ADDITIONS = {
    "seller_legal_entities": [
        ("invoice_series_code", sa.String(8)), ("credit_note_series_code", sa.String(8)),
        ("numbering_period", sa.String(24)), ("numbering_confirmed_at", sa.DateTime(timezone=True)),
    ],
    "invoices": [("numbering_series_code", sa.String(8)), ("numbering_period_key", sa.String(7)),
                 ("numbering_sequence", sa.Integer())],
    "credit_notes": [("seller_entity_id", sa.Integer()), ("numbering_series_code", sa.String(8)),
                     ("numbering_period_key", sa.String(7)), ("numbering_sequence", sa.Integer())],
}
INDEXES = {"invoices": "uq_invoices_seller_series_period_seq", "credit_notes": "uq_credit_notes_seller_series_period_seq"}


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    for table, cols in ADDITIONS.items():
        have = _columns(table)
        for name, kind in cols:
            if name not in have:
                op.add_column(table, sa.Column(name, kind, nullable=True))
    if "seller_entity_id" in _columns("credit_notes") and "fk_credit_notes_seller_entity" not in {
            f["name"] for f in sa.inspect(op.get_bind()).get_foreign_keys("credit_notes")}:
        if op.get_bind().dialect.name != "sqlite":
            op.create_foreign_key("fk_credit_notes_seller_entity", "credit_notes", "seller_legal_entities",
                                  ["seller_entity_id"], ["id"], ondelete="RESTRICT")
    for table, name in INDEXES.items():
        if name not in _indexes(table):
            op.create_index(name, table, ["seller_entity_id", "numbering_series_code", "numbering_period_key",
                                          "numbering_sequence"], unique=True,
                            postgresql_where=sa.text("numbering_sequence IS NOT NULL"),
                            sqlite_where=sa.text("numbering_sequence IS NOT NULL"))


def downgrade() -> None:
    for table, name in INDEXES.items():
        if name in _indexes(table):
            op.drop_index(name, table_name=table)
    if op.get_bind().dialect.name != "sqlite" and "fk_credit_notes_seller_entity" in {
            f["name"] for f in sa.inspect(op.get_bind()).get_foreign_keys("credit_notes")}:
        op.drop_constraint("fk_credit_notes_seller_entity", "credit_notes", type_="foreignkey")
    for table, cols in ADDITIONS.items():
        have = _columns(table)
        for name, _kind in reversed(cols):
            if name in have:
                op.drop_column(table, name)
