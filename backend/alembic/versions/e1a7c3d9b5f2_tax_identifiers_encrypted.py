"""Encrypt tax identifiers at rest (P0-2)

customer_tax_ids.value_raw / value_normalized and
entity_tax_registrations.registration_number become Fernet envelopes
("enc:v1:...", key TAX_IDENTIFIER_ENCRYPTION_KEY). Beside them:
  * value_hash / registration_number_hash: HMAC-SHA256 (TAX_IDENTIFIER_HASH_KEY),
    organisation-scoped, indexed, for equality lookup and duplicate detection;
  * value_last4 / registration_number_last4: for the masked display.

Backfill encrypts every existing row in place (idempotent: rows already
"enc:v1:" are left, only their hash/last-4 are filled). The retention trigger
that freezes these columns is paused for the backfill only, then restored.
The columns widen to TEXT (an envelope is longer than 100 characters).

Downgrade decrypts back to the original plaintext, narrows the columns and
drops the lookup columns. Both directions need the keys; with a key missing or
wrong the migration raises before changing anything it cannot undo (the whole
migration runs in one transaction), so no row is lost.

Revision ID: e1a7c3d9b5f2
Revises: c4d5e6f7a8b9
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e1a7c3d9b5f2"
down_revision: Union[str, Sequence[str], None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BATCH = 500
# table -> (kind used in the hash, [(encrypted column, nullable)], hash col, last4 col, source column for hash/last4)
SPECS = {
    "customer_tax_ids": ("CUSTOMER_TAX_ID", ("value_raw", "value_normalized"), "value_hash", "value_last4",
                         "value_normalized"),
    "entity_tax_registrations": ("REGISTRATION", ("registration_number",), "registration_number_hash",
                                 "registration_number_last4", "registration_number"),
}


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _pause(table: str):
    if _is_postgres():
        op.execute(f"ALTER TABLE {table} DISABLE TRIGGER trg_{table}_guard")


def _resume(table: str):
    if _is_postgres():
        op.execute(f"ALTER TABLE {table} ENABLE TRIGGER trg_{table}_guard")


def upgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # fail before touching anything if a key is missing
    bind = op.get_bind()
    for table, (kind, cols, hash_col, last4_col, src) in SPECS.items():
        if not _has_column(table, hash_col):
            op.add_column(table, sa.Column(hash_col, sa.String(64), nullable=True))
            op.create_index(f"ix_{table}_{hash_col}", table, [hash_col])
        if not _has_column(table, last4_col):
            op.add_column(table, sa.Column(last4_col, sa.String(4), nullable=True))
        if _is_postgres():
            for c in cols:
                op.alter_column(table, c, type_=sa.Text(), existing_type=sa.String(100),
                                existing_nullable=False)

        _pause(table)
        t = sa.table(table, sa.column("id"), sa.column("organization_id"), *(sa.column(c) for c in cols),
                     sa.column(hash_col), sa.column(last4_col))
        last_id = 0
        while True:
            rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
            if not rows:
                break
            for r in rows:
                last_id = r["id"]
                values = {c: ic.encrypt_identifier(ic.decrypt_identifier(r[c])) for c in cols}
                plain = ic.decrypt_identifier(r[src])
                values[hash_col] = ic.identifier_hash(r["organization_id"], kind, plain)
                values[last4_col] = ic.last4(plain)
                bind.execute(t.update().where(t.c.id == r["id"]).values(**values))
        _resume(table)


def downgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    bind = op.get_bind()
    for table, (kind, cols, hash_col, last4_col, src) in SPECS.items():
        _pause(table)
        t = sa.table(table, sa.column("id"), *(sa.column(c) for c in cols))
        last_id = 0
        while True:
            rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
            if not rows:
                break
            for r in rows:
                last_id = r["id"]
                bind.execute(t.update().where(t.c.id == r["id"]).values(
                    **{c: ic.decrypt_identifier(r[c]) for c in cols}))
        _resume(table)
        if _is_postgres():
            for c in cols:
                op.alter_column(table, c, type_=sa.String(100), existing_type=sa.Text(), existing_nullable=False)
        if _has_column(table, hash_col):
            op.drop_index(f"ix_{table}_{hash_col}", table_name=table)
            op.drop_column(table, hash_col)
        if _has_column(table, last4_col):
            op.drop_column(table, last4_col)
