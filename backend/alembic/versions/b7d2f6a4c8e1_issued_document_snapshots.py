"""Seller and customer details kept with each issued document (31 Dec 2026, item 358)

Two new tables, empty at first. No existing table or row is read or changed. Documents issued before this keep reading today's
details; nothing is filled in for them.

  document_logo_files        the logo pictures of issued documents, once per organization
  document_issuer_snapshots  one row per invoice, credit note or debit note, written when it is issued

Triggers refuse every change and every delete of their rows. The new foreign keys need a short lock on organizations, invoices,
credit_notes and debit_notes; if one of them is busy for more than 5 seconds the migration stops, with nothing changed.

Downgrade drops both tables. It refuses while a document has its details saved there, because they exist nowhere else. First choice
is ISSUED_DOCUMENTS_READ_LIVE=true (no migration). To drop them anyway: alembic -x drop_issued_snapshots=yes downgrade ...

Revision ID: b7d2f6a4c8e1
Revises: a1c5e9d3b7f2
Create Date: 2026-12-31
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "b7d2f6a4c8e1"
down_revision: Union[str, Sequence[str], None] = "a1c5e9d3b7f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LOGOS, SNAPSHOTS = "document_logo_files", "document_issuer_snapshots"

GUARD = """
CREATE OR REPLACE FUNCTION issued_document_keep() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION '% rows belong to an issued document: they are never changed or deleted', TG_TABLE_NAME
    USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""


def _protect(table: str) -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(GUARD)
        op.execute(f"CREATE TRIGGER trg_{table}_keep BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION issued_document_keep()")
    elif dialect == "sqlite":
        for action in ("UPDATE", "DELETE"):
            op.execute(f"CREATE TRIGGER trg_{table}_keep_{action.lower()} BEFORE {action} ON {table} BEGIN "
                       f"SELECT RAISE(ABORT, '{table} rows belong to an issued document: they are never changed or deleted'); END")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    there = sa.inspect(bind)
    if not there.has_table(LOGOS):
        op.create_table(
            LOGOS,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("token", sa.String(64), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("media_type", sa.String(20), nullable=False),
            sa.Column("content", sa.LargeBinary(), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "sha256", name="uq_document_logo_files_org_sha"),
            sa.UniqueConstraint("token", name="uq_document_logo_files_token"),
        )
        _protect(LOGOS)
    if not there.has_table(SNAPSHOTS):
        op.create_table(
            SNAPSHOTS,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("credit_note_id", sa.Integer(), sa.ForeignKey("credit_notes.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("debit_note_id", sa.Integer(), sa.ForeignKey("debit_notes.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("format_version", sa.Integer(), nullable=False),
            sa.Column("seller", sa.Text(), nullable=False),            # encrypted
            sa.Column("buyer", sa.Text(), nullable=False),             # encrypted
            sa.Column("logo_file_id", sa.Integer(), sa.ForeignKey(f"{LOGOS}.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("company_logo_file_id", sa.Integer(), sa.ForeignKey(f"{LOGOS}.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("invoice_id", name="uq_document_issuer_snapshots_invoice"),
            sa.UniqueConstraint("credit_note_id", name="uq_document_issuer_snapshots_credit_note"),
            sa.UniqueConstraint("debit_note_id", name="uq_document_issuer_snapshots_debit_note"),
            sa.CheckConstraint(
                "(CASE WHEN invoice_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN credit_note_id IS NULL THEN 0 ELSE 1 END)"
                " + (CASE WHEN debit_note_id IS NULL THEN 0 ELSE 1 END) = 1", name="ck_document_issuer_snapshots_one_document"),
        )
        op.create_index("ix_document_issuer_snapshots_organization_id", SNAPSHOTS, ["organization_id"])
        _protect(SNAPSHOTS)
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout TO DEFAULT")


def downgrade() -> None:
    bind = op.get_bind()
    there = sa.inspect(bind)
    if there.has_table(SNAPSHOTS):
        kept = bind.execute(sa.text(f"SELECT count(*) FROM {SNAPSHOTS}")).scalar() or 0
        if kept and context.get_x_argument(as_dictionary=True).get("drop_issued_snapshots") != "yes":
            raise RuntimeError(
                f"{kept} issued documents have their details saved in {SNAPSHOTS}, and nowhere else. Set "
                "ISSUED_DOCUMENTS_READ_LIVE=true to stop using them. To drop them anyway, run the downgrade with "
                "-x drop_issued_snapshots=yes after a backup.")
        op.drop_table(SNAPSHOTS)
    if there.has_table(LOGOS):
        op.drop_table(LOGOS)
    if bind.dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS issued_document_keep()")
