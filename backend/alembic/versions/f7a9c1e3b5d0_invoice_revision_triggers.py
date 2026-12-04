"""Invoice revision triggers (R2-17)

invoices.revision must move for every content change however it was written, including bulk SQL that bypasses
the ORM. PostgreSQL only; no column or data change.

- invoice_revision_bump() + trg_invoices_revision (BEFORE UPDATE, per row): when the row minus the bookkeeping
  keys differs from the old row minus the same keys, and the writer did not set revision itself, revision + 1.
  Working on to_jsonb(row) means a column added later is content unless it is listed as bookkeeping here.
- invoice_items_revision_bump() + AFTER INSERT / UPDATE / DELETE statement triggers on invoice_items (transition
  tables): revision + 1 once per affected invoice per statement (UPDATE only when something other than
  updated_at/updated_by changed; a line moved between invoices bumps both).

SQLite (tests) gets equivalent triggers from the model metadata. Downgrade drops the triggers and functions.

Revision ID: f7a9c1e3b5d0
Revises: e3a5c7d9f1b4
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f7a9c1e3b5d0"
down_revision: Union[str, Sequence[str], None] = "e3a5c7d9f1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INVOICE_IGNORED = (
    "revision", "updated_at", "updated_by", "tax_quote_id", "reminded_at", "sent_at", "stripe_invoice_id",
    "stripe_payment_intent_id", "stripe_checkout_session_id", "public_link_version",
)
_ITEM_IGNORED = ("updated_at", "updated_by")


def _arr(keys):
    return "ARRAY[" + ", ".join(f"'{k}'" for k in keys) + "]::text[]"


INVOICE_FN = f"""
CREATE OR REPLACE FUNCTION invoice_revision_bump() RETURNS trigger AS $fn$
BEGIN
    IF NEW.revision IS NOT DISTINCT FROM OLD.revision
       AND (to_jsonb(NEW) - {_arr(_INVOICE_IGNORED)}) IS DISTINCT FROM (to_jsonb(OLD) - {_arr(_INVOICE_IGNORED)}) THEN
        NEW.revision := COALESCE(OLD.revision, 1) + 1;
    END IF;
    RETURN NEW;
END
$fn$ LANGUAGE plpgsql
"""

ITEM_FN = f"""
CREATE OR REPLACE FUNCTION invoice_items_revision_bump() RETURNS trigger AS $fn$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE invoices SET revision = COALESCE(revision, 1) + 1
        WHERE id IN (SELECT invoice_id FROM new_rows);
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE invoices SET revision = COALESCE(revision, 1) + 1
        WHERE id IN (SELECT invoice_id FROM old_rows);
    ELSE
        UPDATE invoices SET revision = COALESCE(revision, 1) + 1
        WHERE id IN (
            SELECT o.invoice_id FROM old_rows o JOIN new_rows n ON n.id = o.id
            WHERE (to_jsonb(o) - {_arr(_ITEM_IGNORED)}) IS DISTINCT FROM (to_jsonb(n) - {_arr(_ITEM_IGNORED)})
            UNION
            SELECT n.invoice_id FROM old_rows o JOIN new_rows n ON n.id = o.id
            WHERE (to_jsonb(o) - {_arr(_ITEM_IGNORED)}) IS DISTINCT FROM (to_jsonb(n) - {_arr(_ITEM_IGNORED)})
        );
    END IF;
    RETURN NULL;
END
$fn$ LANGUAGE plpgsql
"""

TRIGGERS = [
    "DROP TRIGGER IF EXISTS trg_invoices_revision ON invoices",
    "CREATE TRIGGER trg_invoices_revision BEFORE UPDATE ON invoices FOR EACH ROW EXECUTE FUNCTION invoice_revision_bump()",
    "DROP TRIGGER IF EXISTS trg_invoice_items_revision_ins ON invoice_items",
    "CREATE TRIGGER trg_invoice_items_revision_ins AFTER INSERT ON invoice_items REFERENCING NEW TABLE AS new_rows "
    "FOR EACH STATEMENT EXECUTE FUNCTION invoice_items_revision_bump()",
    "DROP TRIGGER IF EXISTS trg_invoice_items_revision_upd ON invoice_items",
    "CREATE TRIGGER trg_invoice_items_revision_upd AFTER UPDATE ON invoice_items REFERENCING OLD TABLE AS old_rows "
    "NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION invoice_items_revision_bump()",
    "DROP TRIGGER IF EXISTS trg_invoice_items_revision_del ON invoice_items",
    "CREATE TRIGGER trg_invoice_items_revision_del AFTER DELETE ON invoice_items REFERENCING OLD TABLE AS old_rows "
    "FOR EACH STATEMENT EXECUTE FUNCTION invoice_items_revision_bump()",
]


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return  # SQLite gets its triggers from the model metadata
    op.execute(INVOICE_FN)
    op.execute(ITEM_FN)
    for stmt in TRIGGERS:
        op.execute(stmt)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TRIGGER IF EXISTS trg_invoice_items_revision_del ON invoice_items")
    op.execute("DROP TRIGGER IF EXISTS trg_invoice_items_revision_upd ON invoice_items")
    op.execute("DROP TRIGGER IF EXISTS trg_invoice_items_revision_ins ON invoice_items")
    op.execute("DROP TRIGGER IF EXISTS trg_invoices_revision ON invoices")
    op.execute("DROP FUNCTION IF EXISTS invoice_items_revision_bump()")
    op.execute("DROP FUNCTION IF EXISTS invoice_revision_bump()")
