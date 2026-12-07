"""Encrypt seller_legal_entities.primary_tax_id at rest (R2-9)

primary_tax_id becomes a Fernet envelope ("enc:v1:...", key TAX_IDENTIFIER_ENCRYPTION_KEY), widened to TEXT.
Beside it: primary_tax_id_hash (HMAC-SHA256 under TAX_IDENTIFIER_HASH_KEY, organisation-scoped, indexed) and
primary_tax_id_last4 (masked display).

Backfill walks rows by id in batches, encrypts plaintext, fills hash/last-4; rows already "enc:v1:" only get
hash/last-4 filled; NULL stays NULL. Idempotent. Needs the keys: it fails before changing anything when one is
missing (same style as e1a7c3d9b5f2).

Downgrade decrypts every envelope back to plaintext (one transaction, so a wrong key aborts with nothing
changed), narrows to VARCHAR(100) and drops the lookup columns.

Revision ID: c9e1a3b5d7f0
Revises: d0f2b4c6e8a1
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9e1a3b5d7f0"
down_revision: Union[str, Sequence[str], None] = "d0f2b4c6e8a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BATCH = 500
TABLE = "seller_legal_entities"
KIND = "SELLER_PRIMARY_TAX_ID"


def _has_column(column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def backfill_encrypt(bind) -> None:
    from app.modules.tax import identifier_crypto as ic

    t = sa.table(TABLE, sa.column("id"), sa.column("organization_id"), sa.column("primary_tax_id"),
                 sa.column("primary_tax_id_hash"), sa.column("primary_tax_id_last4"))
    last_id = 0
    while True:
        rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
        if not rows:
            break
        for r in rows:
            last_id = r["id"]
            stored = r["primary_tax_id"]
            if stored is None:
                continue
            plain = ic.decrypt_identifier(stored)
            values = {} if ic.is_encrypted(stored) else {"primary_tax_id": ic.encrypt_identifier(plain)}
            bind.execute(t.update().where(t.c.id == r["id"]).values(
                **values,
                primary_tax_id_hash=ic.identifier_hash(r["organization_id"], KIND, plain),
                primary_tax_id_last4=ic.last4(plain)))


def backfill_decrypt(bind) -> None:
    from app.modules.tax import identifier_crypto as ic

    t = sa.table(TABLE, sa.column("id"), sa.column("primary_tax_id"))
    last_id = 0
    while True:
        rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
        if not rows:
            break
        for r in rows:
            last_id = r["id"]
            if r["primary_tax_id"] is not None:
                bind.execute(t.update().where(t.c.id == r["id"]).values(
                    primary_tax_id=ic.decrypt_identifier(r["primary_tax_id"])))


def upgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # fail before touching anything if a key is missing
    if not _has_column("primary_tax_id_hash"):
        op.add_column(TABLE, sa.Column("primary_tax_id_hash", sa.String(64), nullable=True))
        op.create_index(f"ix_{TABLE}_primary_tax_id_hash", TABLE, ["primary_tax_id_hash"])
    if not _has_column("primary_tax_id_last4"):
        op.add_column(TABLE, sa.Column("primary_tax_id_last4", sa.String(4), nullable=True))
    if _is_postgres():
        op.alter_column(TABLE, "primary_tax_id", type_=sa.Text(), existing_type=sa.String(100),
                        existing_nullable=True)
    backfill_encrypt(op.get_bind())


def downgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # decrypting needs the keys; refuse before changing anything
    backfill_decrypt(op.get_bind())
    if _is_postgres():
        op.alter_column(TABLE, "primary_tax_id", type_=sa.String(100), existing_type=sa.Text(),
                        existing_nullable=True)
    if _has_column("primary_tax_id_hash"):
        op.drop_index(f"ix_{TABLE}_primary_tax_id_hash", table_name=TABLE)
        op.drop_column(TABLE, "primary_tax_id_hash")
    if _has_column("primary_tax_id_last4"):
        op.drop_column(TABLE, "primary_tax_id_last4")
