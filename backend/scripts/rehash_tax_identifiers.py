"""
scripts/rehash_tax_identifiers.py
---------------------------------
Hash-key rotation job for the tax identifier lookup hashes (R3-10). Runbook: docs/tax-implementation/FINAL_REPORT.md,
section "R2-7: identifier key rotation".

It re-computes the lookup hash of every encrypted tax identifier under the CURRENT TAX_IDENTIFIER_HASH_KEY, for the
tables customer_tax_ids, entity_tax_registrations, seller_legal_entities, organizations and einvoice_records.

  * It runs only while TAX_IDENTIFIER_HASH_KEY_PREVIOUS is set (and different from the current key). Otherwise it
    refuses and changes nothing.
  * Default is a DRY RUN (counts only, nothing written). Pass --apply to write.
  * --verify is read-only: per table, how many rows carry a hash that is not the current key's. Exit code 1 when any
    row is stale, 0 when every table is clean (only then remove the previous key).
  * Resumable and idempotent: --checkpoint-file holds {table: last primary key done} (ids only); a restart skips
    what is done, and rows already current are never written again.
  * One platform audit entry at start, at finish and on failure (counts only) and one log line per batch (counts
    only). No identifier, hash or key is ever printed or logged.
  * It refuses to run unless --database-url is given. The keys come from the environment (never from this command
    line). Run it on a copy of production-like data first, with a database backup taken beforehand.

Usage (DevOps, from backend/ with the venv active and both hash keys exported):
    python -m scripts.rehash_tax_identifiers --database-url postgresql://USER@HOST/DB                (dry run)
    python -m scripts.rehash_tax_identifiers --database-url ... --apply --checkpoint-file rehash.json
    python -m scripts.rehash_tax_identifiers --database-url ... --verify
"""
import argparse
import json
import os
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def _load_checkpoint(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return {str(k): int(v) for k, v in data.items()}


def _save_checkpoint(path, checkpoint):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(checkpoint, fh)
    os.replace(tmp, path)


def render(report: dict) -> str:
    lines = []
    for table, counts in report.items():
        lines.append(f"{table}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return "\n".join(lines)


def run(database_url: str, *, apply=False, verify=False, batch_size=500, checkpoint_file=None):
    from app.modules.tax import identifier_rehash as job

    engine = create_engine(database_url)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        if verify:
            return job.verify(session, batch_size=batch_size)
        checkpoint = _load_checkpoint(checkpoint_file)

        def on_batch(table, last_id, _counts):
            checkpoint[table] = last_id
            if checkpoint_file and apply:
                _save_checkpoint(checkpoint_file, checkpoint)

        return job.rehash(session, apply=apply, batch_size=batch_size, checkpoint=checkpoint, on_batch=on_batch)
    finally:
        session.close()
        engine.dispose()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database-url", default=None, help="REQUIRED. The database to re-hash.")
    parser.add_argument("--apply", action="store_true", help="write the new hashes (default: dry run, counts only)")
    parser.add_argument("--verify", action="store_true", help="read-only: count rows not on the current key")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--checkpoint-file", default=None, help="JSON {table: last id done}; created and updated")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    if not args.database_url:
        print("Refusing to run: pass --database-url explicitly.", file=sys.stderr)
        return 2
    if args.apply and args.verify:
        print("Use either --apply or --verify, not both.", file=sys.stderr)
        return 2
    from app.modules.tax.identifier_rehash import RehashRefused

    try:
        result = run(args.database_url, apply=args.apply, verify=args.verify, batch_size=max(1, args.batch_size),
                     checkpoint_file=args.checkpoint_file)
    except RehashRefused as exc:
        print(f"Refusing to run: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2) if args.json else render(result))
    if args.verify:
        return 1 if any(c["stale"] for c in result.values()) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
