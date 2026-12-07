"""Encrypt the typed registration numbers in billing_configurations at rest (R3-2)

billing_configurations.business_registration_number (VARCHAR 100), gst_number, vat_number, pan_number and
tin_number (VARCHAR 50) become Fernet envelopes ("enc:v1:...", key TAX_IDENTIFIER_ENCRYPTION_KEY), the same model as
tax_number (R2-14). PostgreSQL: the five columns widen to TEXT first (an envelope is about 120 characters). No hash
or last-4 column: nothing looks these values up (the mask is computed from the decrypted value).

Backfill walks the table by id in batches of 500; plaintext is encrypted; NULL, empty strings and rows already
"enc:v1:" are left alone (idempotent, safe to stop and run again). Needs the keys: fails before any change when a
key is missing.

Downgrade validates the keys, decrypts every envelope into memory first (a wrong key, or a plaintext longer than
the old column limit, raises with NOTHING changed), then writes the plaintext back in batches and narrows the
columns on PostgreSQL. No data is lost in either direction.

Revision ID: b5d7f9a1c3e6
Revises: b4f2d6a8c1e3
Create Date: 2026-12-04
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b5d7f9a1c3e6"
down_revision: Union[str, Sequence[str], None] = "b4f2d6a8c1e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BATCH = 500
TABLE = "billing_configurations"
COLUMNS = {"business_registration_number": 100, "gst_number": 50, "vat_number": 50, "pan_number": 50,
           "tin_number": 50}


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _table():
    return sa.table(TABLE, sa.column("id"), *[sa.column(c) for c in COLUMNS])


def _batches(bind, t, last_id=0):
    while True:
        rows = bind.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(BATCH)).mappings().all()
        if not rows:
            return
        yield rows
        last_id = rows[-1]["id"]


def backfill_encrypt(bind) -> int:
    """Encrypt every non-empty plaintext value; returns the number of values encrypted (counts only)."""
    from app.modules.tax import identifier_crypto as ic

    t = _table()
    done = 0
    for rows in _batches(bind, t):
        for r in rows:
            values = {c: ic.encrypt_identifier(r[c]) for c in COLUMNS
                      if isinstance(r[c], str) and r[c].strip() and not ic.is_encrypted(r[c])}
            if values:
                bind.execute(t.update().where(t.c.id == r["id"]).values(**values))
                done += len(values)
    return done


def backfill_decrypt(bind) -> int:
    """Decrypt everything into memory first (a wrong key or an over-long value raises here, nothing written)."""
    from app.modules.tax import identifier_crypto as ic

    t = _table()
    plan = []
    for rows in _batches(bind, t):
        for r in rows:
            values = {}
            for c, limit in COLUMNS.items():
                if r[c] is not None and ic.is_encrypted(r[c]):
                    plain = ic.decrypt_identifier(r[c])
                    if len(plain) > limit:
                        raise RuntimeError(f"A stored {c} is longer than the {limit}-character column it would go "
                                           f"back into (billing_configurations id {r['id']}); nothing was changed.")
                    values[c] = plain
            if values:
                plan.append((r["id"], values))
    for row_id, values in plan:
        bind.execute(t.update().where(t.c.id == row_id).values(**values))
    return sum(len(v) for _, v in plan)


def upgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # fail before touching anything if a key is missing
    if _is_postgres():
        for c, limit in COLUMNS.items():
            op.alter_column(TABLE, c, type_=sa.Text(), existing_type=sa.String(limit), existing_nullable=True)
    backfill_encrypt(op.get_bind())


def downgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # decrypting needs the keys; refuse before changing anything
    backfill_decrypt(op.get_bind())
    if _is_postgres():
        for c, limit in COLUMNS.items():
            op.alter_column(TABLE, c, type_=sa.String(limit), existing_type=sa.Text(), existing_nullable=True)
