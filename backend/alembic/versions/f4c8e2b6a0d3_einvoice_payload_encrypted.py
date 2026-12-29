"""Encrypt the stored India e-invoice data at rest

einvoice_records.payload_json (JSON), signed_invoice and signed_qr (TEXT) become Fernet envelopes ("enc:v1:...", key
TAX_IDENTIFIER_ENCRYPTION_KEY), the same model as seller_gstin beside them. All three contain GSTINs. PostgreSQL:
payload_json becomes TEXT first; the JSON text itself is kept as stored. No hash or last-4 column: nothing looks these
values up. payload_digest is over the document, not the stored text, so it does not change.

Backfill walks the table by id in batches; plaintext is encrypted and read back before it is written; NULL, empty
strings and rows already "enc:v1:" are left alone (idempotent, safe to run again). Needs the keys: fails before any
change when a key is missing in production, and stops if any value is still plaintext at the end. Prints and logs no value.

Downgrade validates the keys and decrypts every envelope into memory first (a wrong key, or text that is not JSON,
raises with NOTHING changed), then writes the plaintext back and restores the JSON column. No data is lost in either
direction. The previous application version cannot read the envelopes, so run the downgrade before going back to it.

Revision ID: f4c8e2b6a0d3
Revises: e3b7d1a9f4c6
Create Date: 2026-12-29
"""
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4c8e2b6a0d3"
down_revision: Union[str, Sequence[str], None] = "e3b7d1a9f4c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BATCH = 200
TABLE = "einvoice_records"
COLUMNS = ("payload_json", "signed_invoice", "signed_qr")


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
            values = {}
            for c in COLUMNS:
                if not isinstance(r[c], str) or not r[c].strip() or ic.is_encrypted(r[c]):
                    continue
                values[c] = ic.encrypt_identifier(r[c])
                if ic.decrypt_identifier(values[c]) != r[c]:
                    raise RuntimeError(f"{TABLE}.{c} id {r['id']} did not read back after encryption; nothing was changed.")
            if values:
                bind.execute(t.update().where(t.c.id == r["id"]).values(**values))
                done += len(values)
    return done


def require_all_encrypted(bind) -> None:
    """Never report success with plaintext left behind: counts what is not an envelope and stops the migration."""
    t = _table()
    left = {c: bind.execute(sa.select(sa.func.count()).select_from(t).where(
        t.c[c].isnot(None), sa.func.trim(t.c[c]) != "", sa.not_(t.c[c].like("enc:v1:%")))).scalar() for c in COLUMNS}
    if any(left.values()):
        raise RuntimeError(f"{TABLE} still has values that are not encrypted: {left}. Nothing was changed.")


def backfill_decrypt(bind) -> int:
    """Decrypt everything into memory first (a wrong key or text that is not JSON raises here, nothing written)."""
    from app.modules.tax import identifier_crypto as ic

    t = _table()
    plan = []
    for rows in _batches(bind, t):
        for r in rows:
            values = {c: ic.decrypt_identifier(r[c]) for c in COLUMNS if ic.is_encrypted(r[c])}
            if "payload_json" in values:
                try:
                    json.loads(values["payload_json"])
                except ValueError:
                    raise RuntimeError(f"{TABLE}.payload_json id {r['id']} is not JSON; nothing was changed.") from None
            if values:
                plan.append((r["id"], values))
    for row_id, values in plan:
        bind.execute(t.update().where(t.c.id == row_id).values(**values))
    return sum(len(v) for _, v in plan)


def upgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # fail before touching anything if a key is missing
    if _is_postgres():
        op.alter_column(TABLE, "payload_json", type_=sa.Text(), existing_type=sa.JSON(), existing_nullable=False,
                        postgresql_using="payload_json::text")
    backfill_encrypt(op.get_bind())
    require_all_encrypted(op.get_bind())


def downgrade() -> None:
    from app.modules.tax import identifier_crypto as ic

    ic.validate_keys_at_startup()       # decrypting needs the keys; refuse before changing anything
    backfill_decrypt(op.get_bind())
    if _is_postgres():
        op.alter_column(TABLE, "payload_json", type_=sa.JSON(), existing_type=sa.Text(), existing_nullable=False,
                        postgresql_using="payload_json::json")
