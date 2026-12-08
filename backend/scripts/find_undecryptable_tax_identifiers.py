"""
scripts/find_undecryptable_tax_identifiers.py
---------------------------------------------
READ-ONLY. Lists the rows whose encrypted tax identifier cannot be decrypted with the keys this environment has
(TAX_IDENTIFIER_ENCRYPTION_KEY, and TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS when set).

Such a row was written under another key: typically a different environment (a developer machine pointed at the
shared database) or a key replaced without a rotation. The application reads the value as empty (see
identifier_crypto.EncryptedIdentifier); this script says which rows those are so they can be repaired:

  * if the key that wrote them is known, set it as TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS and restart: the
    values decrypt again (and are re-encrypted under the current key the next time each row is saved);
  * otherwise the value is unrecoverable: re-enter the tax number for those organizations / records.

Prints only table, column and primary key ids, never a value, hash or key. Changes nothing.

Usage (on the server, from backend/ with the venv active and the production keys in the environment):
    python -m scripts.find_undecryptable_tax_identifiers --database-url postgresql://USER@HOST/DB
Exit code 1 when any row cannot be decrypted, 0 when every row is readable.
"""
import argparse
import sys

import sqlalchemy as sa
from sqlalchemy import create_engine

# (table, encrypted column) pairs. The identifier_rehash tables plus the billing
# customer columns that use the same EncryptedIdentifier type.
COLUMNS = (
    ("organizations", "tax_no"),
    ("customer_tax_ids", "value_raw"),
    ("customer_tax_ids", "value_normalized"),
    ("entity_tax_registrations", "registration_number"),
    ("seller_legal_entities", "primary_tax_id"),
    ("einvoice_records", "seller_gstin"),
)


def _billing_columns():
    """Every EncryptedIdentifier column declared on a mapped model, so a new one is never missed."""
    from app.database import Base
    from app.modules.tax.identifier_crypto import EncryptedIdentifier
    import app.main  # noqa: F401 - registers every model

    out = set(COLUMNS)
    for mapper in Base.registry.mappers:
        table = getattr(mapper, "local_table", None)
        if table is None:
            continue
        for col in table.columns:
            if isinstance(col.type, EncryptedIdentifier):
                out.add((table.name, col.name))
    return sorted(out)


def scan(database_url: str):
    from app.modules.tax.identifier_crypto import IdentifierKeyError, decrypt_identifier, is_encrypted

    engine = create_engine(database_url)
    report = {}
    with engine.connect() as conn:
        conn = conn.execution_options(postgresql_readonly=True)
        inspector = sa.inspect(conn)
        for table, column in _billing_columns():
            if not inspector.has_table(table) or column not in {c["name"] for c in inspector.get_columns(table)}:
                continue
            t = sa.table(table, sa.column("id"), sa.column(column))
            bad, checked = [], 0
            for row in conn.execute(sa.select(t.c.id, t.c[column]).where(t.c[column].isnot(None)).order_by(t.c.id)):
                value = row[1]
                if not is_encrypted(value):
                    continue
                checked += 1
                try:
                    decrypt_identifier(value)
                except IdentifierKeyError:
                    bad.append(row[0])
            report[f"{table}.{column}"] = {"encrypted": checked, "undecryptable_ids": bad}
    engine.dispose()
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args(argv)
    report = scan(args.database_url)
    any_bad = False
    for name, info in report.items():
        ids = info["undecryptable_ids"]
        any_bad = any_bad or bool(ids)
        print(f"{name}: encrypted={info['encrypted']} undecryptable={len(ids)}" + (f" ids={ids}" if ids else ""))
    print("RESULT: some rows cannot be decrypted with this environment's keys" if any_bad
          else "RESULT: every encrypted tax identifier is readable")
    return 1 if any_bad else 0


if __name__ == "__main__":
    sys.exit(main())
