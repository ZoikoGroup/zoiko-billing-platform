# Backup-restore and replay drill

Status: SQLite half built and passing (P2-7). The Postgres half is NOT run yet: it needs the CI Postgres service and is
listed below as what that drill must additionally do. Nothing here is a certification or a recovery guarantee.

## What the runnable drill proves (SQLite)

Run from `backend/` (any machine with the project venv):

    python -m tests.restore_drill            # prints a JSON report, exit code 1 unless every check passed
    pytest tests/test_tax_restore_drill.py   # same drill, plus proof that it notices a damaged backup

It builds a throwaway in-memory database holding an issued governed invoice (committed tax snapshot, `ISSUED`
operation), two debit notes (numbering series), three payments awaiting async confirmation and webhook events (one
processed, one only received). It then:

1. exports every table as a dump-shaped JSON file (stored values only, no ORM types, like a data-only dump);
2. loads it into a fresh schema and compares row count and a content digest per table;
3. checks the restored tax snapshot (`view_quote`), the restored operation (`view_operation`) and the invoice-to-quote
   link read exactly as before;
4. checks numbering: the series counter is restored and the next debit note gets the next number with no gap and no
   duplicate;
5. replays the provider's events (including one the backup never saw) through the real receive path and the inbox
   worker: events already stored are recognised as duplicates, the received-but-unprocessed one and the lost one are
   processed exactly once, and a second full replay changes nothing;
6. fails (tests `test_the_drill_notices_a_damaged_backup`) when a snapshot table, the operations table or the numbering
   series is missing from the dump.

Tenant scoping: every read in the drill filters by `organization_id` of the drill organization.

## What the CI / Postgres drill must additionally do

The SQLite drill cannot prove any of these. The CI job (Postgres service, same migration chain as production) must:

1. Build the schema with `alembic upgrade head` (not `create_all`) and run the same population, so migrations, indexes,
   unique keys and the money column widening (P2-5) are part of what is restored.
2. Take a real `pg_dump --format=custom`, restore with `pg_restore` into an empty database created from the same
   migration head, and run the same checks (row counts, per-table digests, snapshot, operation, numbering, replay).
3. Restore with the write-once and retention triggers ENABLED (`trg_*_guard`, tenant record guards, quote status guard):
   the restore order and the use of `--disable-triggers` or a superuser role must be decided and documented; after the
   restore, an UPDATE of a frozen snapshot column must still be refused.
4. Check sequences: after restore `SELECT last_value` of each serial must be at least `max(id)` (restore with
   `setval`), otherwise the next insert collides. Check `document_number_series` allocation under concurrency after the
   restore (the existing `test_tax_debit_numbering_pg.py` approach, `TAX_PG_TEST_URL` and `TAX_PG_RACE_COMMITS=1`).
5. Point-in-time recovery: restore to a timestamp between two issued invoices and confirm the later invoice, its
   operation and its number are absent together (no orphan operation, no consumed number without a document), then
   replay the later events and confirm the same state as the live run.
6. Replay against the restored Postgres with the real unique key (`provider + environment + account_key + event_id`):
   a duplicate delivery must hit the constraint path and return `duplicate: true`, never a second row.
7. Prove that secrets are NOT in the dump or are encrypted in it: identifier columns hold the `enc:v1:` envelope, no
   provider credential or webhook secret appears in plain text (grep the dump), and that the restore environment has the
   `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` needed to read them (a restore without the keys must
   fail loudly, not return garbage).
8. Record RPO and RTO measured in the drill (time to restore, size of the replay window) and attach the report as
   evidence. Any target value is a decision for the Engineering Lead; none is claimed here.
9. Run the drill on a schedule (at least before each release) and keep the JSON reports.

## Limits of the SQLite drill

- `create_all` stands in for the migration chain; Postgres-only objects (triggers, partial indexes, `FOR UPDATE`
  allocation) are not exercised.
- It restores into an empty database; it does not test restoring over existing data or a partial restore of one tenant.
- Timestamps and numeric values are compared as stored by SQLite; Postgres types (`numeric`, `timestamptz`, `jsonb`)
  need the CI run.

## Restore note: invoice revision triggers (R2-17, found 2026-12-03)

`invoices.revision` is owned by database triggers (Postgres migration f7a9c1e3b5d0; the SQLite twin is created with the tables). A data-only restore inserts `invoice_items` rows, which fires the item triggers and raises the parent invoice's revision. Restored invoices would then carry a different revision from the backup, and a client holding the old `expected_revision` would get 409 REVISION_CONFLICT on finalize.

- Postgres: load the data with triggers off, for example `pg_restore --disable-triggers` (needs a superuser) or `SET session_replication_role = replica` for the load session, then verify that `revision` equals the backup for every invoice.
- The SQLite drill (`tests/restore_drill`, `restore_dump`) drops the five revision triggers while the rows load and recreates them afterwards. `test_the_drill_passes_end_to_end` failed with `restore_row_counts_and_content` before this change, which is how the problem was found.
- Add the revision check to the Postgres/CI half of the drill.
