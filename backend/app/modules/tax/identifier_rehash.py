"""
app/modules/tax/identifier_rehash.py
------------------------------------
Hash-key rotation job for the tax identifier lookup hashes (R3-10, design in FINAL_REPORT.md "R2-7").

The lookup hashes are HMAC-SHA256 values under TAX_IDENTIFIER_HASH_KEY, organisation-scoped. To rotate the key:
  1. set TAX_IDENTIFIER_HASH_KEY_PREVIOUS to the old key and TAX_IDENTIFIER_HASH_KEY to the new one (the read
     window opens: identifier_crypto lookups accept a match on either key);
  2. run this job (backend/scripts/rehash_tax_identifiers.py): it walks each table by primary key in batches,
     decrypts the identifier, and writes the hash under the CURRENT key (and the last 4 characters);
  3. verify (rows whose hash does not match the current key must be zero for every table), then remove the
     previous key. See the runbook in FINAL_REPORT.md.

Safety:
  * refuses to run when the previous key is unset (or equal to the current key): without it nobody can tell a
    rotation from a mistake;
  * idempotent: a row whose hash already equals the new value is not written; safe to stop and start again;
  * resumable: the caller keeps a checkpoint {table: last primary key done}; each batch commits on its own;
  * one platform audit entry at start, at finish and on failure, and one log line per batch: counts only.
    No identifier, no hash and no key is ever written to a log or an audit entry;
  * tenant data is only read and rewritten in place (hash and last-4 columns of the same row); nothing is
    printed per tenant.
"""
import logging
from dataclasses import dataclass
from typing import Callable, Optional

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.modules.tax import identifier_crypto as ic

logger = logging.getLogger("app.tax.identifier_rehash")

DEFAULT_BATCH = 500
AUDIT_ENTITY = "tax_identifier_hash_rotation"


class RehashRefused(RuntimeError):
    """The job will not start (keys not set up for a rotation)."""


@dataclass(frozen=True)
class TableSpec:
    table: str
    kind: str                     # the hash "kind" used by the writer of the row
    plain_col: str                # the (encrypted) column holding the identifier
    hash_col: str
    last4_col: Optional[str]
    org_col: str = "organization_id"      # "id" for organizations (the organisation is the row itself)


TABLES = (
    TableSpec("customer_tax_ids", "CUSTOMER_TAX_ID", "value_normalized", "value_hash", "value_last4"),
    TableSpec("entity_tax_registrations", "REGISTRATION", "registration_number", "registration_number_hash",
              "registration_number_last4"),
    TableSpec("seller_legal_entities", "SELLER_PRIMARY_TAX_ID", "primary_tax_id", "primary_tax_id_hash",
              "primary_tax_id_last4"),
    TableSpec("organizations", "ORGANIZATION_TAX_NO", "tax_no", "tax_no_hash", "tax_no_last4", org_col="id"),
    # India e-invoice records (P1-5): part of a unique key, hashed with the same key under kind GSTIN.
    TableSpec("einvoice_records", "GSTIN", "seller_gstin", "seller_gstin_hash", "seller_gstin_last4"),
)


def require_rotation_keys() -> None:
    """The job runs only inside a rotation window: current key valid, previous key set and different."""
    ic.validate_keys_at_startup()
    if not ic.previous_hash_key_configured():
        raise RehashRefused("TAX_IDENTIFIER_HASH_KEY_PREVIOUS is not set; the re-hash job runs only while a hash-key "
                            "rotation window is open. Nothing was changed.")
    previous = (ic.settings.TAX_IDENTIFIER_HASH_KEY_PREVIOUS or "").strip()
    current = (ic.settings.TAX_IDENTIFIER_HASH_KEY or "").strip()
    if current and previous == current:
        raise RehashRefused("TAX_IDENTIFIER_HASH_KEY_PREVIOUS equals TAX_IDENTIFIER_HASH_KEY; there is nothing to "
                            "rotate. Nothing was changed.")


def _table(spec: TableSpec):
    cols = [sa.column("id"), sa.column(spec.org_col), sa.column(spec.plain_col), sa.column(spec.hash_col)]
    if spec.last4_col:
        cols.append(sa.column(spec.last4_col))
    seen, unique = set(), []
    for c in cols:
        if c.name not in seen:
            seen.add(c.name)
            unique.append(c)
    return sa.table(spec.table, *unique)


def _batches(session: Session, spec: TableSpec, last_id: int, batch_size: int):
    t = _table(spec)
    while True:
        rows = session.execute(sa.select(t).where(t.c.id > last_id).order_by(t.c.id).limit(batch_size)).mappings().all()
        if not rows:
            return
        yield t, rows
        last_id = rows[-1]["id"]


def _expected(spec: TableSpec, row) -> tuple:
    """(plaintext or None, organisation id, new hash or None, last4 or None) for one stored row."""
    plain = ic.decrypt_identifier(row[spec.plain_col])
    if plain is None or plain == "":
        return None, None, None, None
    org_id = row[spec.org_col]
    return plain, org_id, ic.identifier_hash(org_id, spec.kind, plain), ic.last4(plain)


def _audit(session: Session, kind: str, counts: dict, actor_id: Optional[int]) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(session).log_no_commit(
        actor_id=actor_id, actor_role="system", action=PlatformAuditAction.UPDATE, entity_type=AUDIT_ENTITY,
        metadata={"kind": kind, "counts": counts}, reason="TAX_IDENTIFIER_HASH_KEY rotation: re-hash job")
    session.commit()


def verify(session: Session, batch_size: int = DEFAULT_BATCH) -> dict:
    """Read-only. Per table: rows with an identifier, and how many carry a hash that is NOT the current key's.
    The previous key may only be removed when every `stale` is zero."""
    report = {}
    for spec in TABLES:
        total = stale = 0
        for _t, rows in _batches(session, spec, 0, batch_size):
            for row in rows:
                plain, _org, new_hash, _l4 = _expected(spec, row)
                if plain is None:
                    continue
                total += 1
                if row[spec.hash_col] != new_hash:
                    stale += 1
        report[spec.table] = {"rows": total, "stale": stale}
    return report


def rehash(session: Session, *, apply: bool = True, batch_size: int = DEFAULT_BATCH,
           checkpoint: Optional[dict] = None, on_batch: Optional[Callable[[str, int, dict], None]] = None,
           actor_id: Optional[int] = None) -> dict:
    """Re-hash every table to the current key. `checkpoint` ({table: last id already done}) resumes an
    interrupted run; `on_batch(table, last_id, batch_counts)` is called after each committed batch so the caller
    can persist the checkpoint. apply=False counts what would change and writes nothing (no audit entry).
    Returns counts only: {table: {rows, updated, unchanged, empty, from_previous_key, unknown_source}}."""
    require_rotation_keys()
    checkpoint = dict(checkpoint or {})
    report = {spec.table: {"rows": 0, "updated": 0, "unchanged": 0, "empty": 0, "from_previous_key": 0,
                           "unknown_source": 0} for spec in TABLES}
    if apply:
        _audit(session, "start", {"tables": [s.table for s in TABLES], "batch_size": batch_size,
                                  "resumed_tables": sorted(checkpoint)}, actor_id)
    try:
        for spec in TABLES:
            counts = report[spec.table]
            for t, rows in _batches(session, spec, int(checkpoint.get(spec.table, 0)), batch_size):
                batch = {"rows": 0, "updated": 0}
                for row in rows:
                    counts["rows"] += 1
                    batch["rows"] += 1
                    plain, org_id, new_hash, new_last4 = _expected(spec, row)
                    if plain is None:
                        counts["empty"] += 1
                        continue
                    stored = row[spec.hash_col]
                    if stored == new_hash and (not spec.last4_col or row[spec.last4_col] == new_last4):
                        counts["unchanged"] += 1
                        continue
                    if stored and stored != new_hash:
                        if stored == ic.identifier_hash_previous(org_id, spec.kind, plain):
                            counts["from_previous_key"] += 1
                        else:
                            counts["unknown_source"] += 1
                    counts["updated"] += 1
                    batch["updated"] += 1
                    if apply:
                        values = {spec.hash_col: new_hash}
                        if spec.last4_col:
                            values[spec.last4_col] = new_last4
                        session.execute(t.update().where(t.c.id == row["id"]).values(**values))
                last_id = rows[-1]["id"]
                if apply:
                    session.commit()                      # each batch commits on its own
                logger.info("identifier rehash batch table=%s rows=%d updated=%d last_id=%d apply=%s",
                            spec.table, batch["rows"], batch["updated"], last_id, apply)
                checkpoint[spec.table] = last_id
                if on_batch is not None:
                    on_batch(spec.table, last_id, dict(batch))
    except Exception as exc:
        session.rollback()
        if apply:
            _audit(session, "failure", {"tables": report, "error": type(exc).__name__}, actor_id)
        logger.error("identifier rehash failed error=%s", type(exc).__name__)
        raise
    if apply:
        _audit(session, "finish", {"tables": report}, actor_id)
    return report
