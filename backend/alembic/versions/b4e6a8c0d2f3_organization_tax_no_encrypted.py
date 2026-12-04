"""Encrypt organizations.tax_no and billing_configurations.tax_number at rest (R2-14, D-R2-d)

organizations.tax_no becomes a Fernet envelope ("enc:v1:...", key TAX_IDENTIFIER_ENCRYPTION_KEY), widened to
TEXT; beside it tax_no_hash (HMAC-SHA256 under TAX_IDENTIFIER_HASH_KEY, organisation-scoped, kind
ORGANIZATION_TAX_NO, indexed) and tax_no_last4. billing_configurations.tax_number (the copy the invoice PDF
seller block prints) becomes an envelope too (no extra columns; the mask is computed from the decrypted value).

Backfill walks both tables by id in batches, encrypts plaintext, fills hash/last-4 (organizations); rows already
"enc:v1:" only get hash/last-4 filled; NULL stays NULL. Idempotent. Needs the keys: fails before any change
when one is missing.

Downgrade first decrypts every envelope in memory (a wrong key aborts with nothing changed), then writes the
plaintext back, narrows the columns and drops the lookup columns.

Revision ID: b4e6a8c0d2f3
Revises: f7a9c1e3b5d0
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4e6a8c0d2f3"
down_revision: Union[str, Sequence[str], None] = "f7a9c1e3b5d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BATCH = 500
KIND = "ORGANIZATION_TAX_NO"


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _batches(bind, t, last_id=0):
    while True:
        rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
        if not rows:
            return
        yield rows
        last_id = rows[-1]["id"]


def backfill_encrypt(bind) -> None:
    from app.modules.tax import identifier_crypto as ic

    orgs = sa.table("organizations", sa.column("id"), sa.column("tax_no"), sa.column("tax_no_hash"),
                    sa.column("tax_no_last4"))
    for rows in _batches(bind, orgs):
        for r in rows:
            stored = r["tax_no"]
            if stored is None:
                continue
            plain = ic.decrypt_identifier(stored)
            values = {} if ic.is_encrypted(stored) else {"tax_no": ic.encrypt_identifier(plain)}
            bind.execute(orgs.update().where(orgs.c.id == r["id"]).values(
                **values, tax_no_hash=ic.identifier_hash(r["id"], KIND, plain), tax_no_last4=ic.last4(plain)))
    cfg = sa.table("billing_configurations", sa.column("id"), sa.column("tax_number"))
    for rows in _batches(bind, cfg):
        for r in rows:
            stored = r["tax_number"]
            if stored is not None and not ic.is_encrypted(stored):
                bind.execute(cfg.update().where(cfg.c.id == r["id"]).values(tax_number=ic.encrypt_identifier(stored)))


def backfill_decrypt(bind) -> None:
    """Decrypt everything into memory first (a wrong key raises here, nothing written), then write."""
    from app.modules.tax import identifier_crypto as ic

    orgs = sa.table("organizations", sa.column("id"), sa.column("tax_no"))
    cfg = sa.table("billing_configurations", sa.column("id"), sa.column("tax_number"))
    plan = []
    for table, col in ((orgs, "tax_no"), (cfg, "tax_number")):
        for rows in _batches(bind, table):
            for r in rows:
                if r[col] is not None and ic.is_encrypted(r[col]):
                    plan.append((table, col, r["id"], ic.decrypt_identifier(r[col])))
    for table, col, row_id, plain in plan:
        bind.execute(table.update().where(table.c.id == row_id).values(**{col: plain}))


def upgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # fail before touching anything if a key is missing
    if not _has_column("organizations", "tax_no_hash"):
        op.add_column("organizations", sa.Column("tax_no_hash", sa.String(64), nullable=True))
        op.create_index("ix_organizations_tax_no_hash", "organizations", ["tax_no_hash"])
    if not _has_column("organizations", "tax_no_last4"):
        op.add_column("organizations", sa.Column("tax_no_last4", sa.String(4), nullable=True))
    if _is_postgres():
        op.alter_column("organizations", "tax_no", type_=sa.Text(), existing_type=sa.String(50),
                        existing_nullable=True)
        op.alter_column("billing_configurations", "tax_number", type_=sa.Text(), existing_type=sa.String(100),
                        existing_nullable=True)
    backfill_encrypt(op.get_bind())


def downgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # decrypting needs the keys; refuse before changing anything
    backfill_decrypt(op.get_bind())
    if _is_postgres():
        op.alter_column("billing_configurations", "tax_number", type_=sa.String(100), existing_type=sa.Text(),
                        existing_nullable=True)
        op.alter_column("organizations", "tax_no", type_=sa.String(50), existing_type=sa.Text(),
                        existing_nullable=True)
    if _has_column("organizations", "tax_no_hash"):
        op.drop_index("ix_organizations_tax_no_hash", table_name="organizations")
        op.drop_column("organizations", "tax_no_hash")
    if _has_column("organizations", "tax_no_last4"):
        op.drop_column("organizations", "tax_no_last4")
