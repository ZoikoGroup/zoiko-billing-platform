# Running the tests on a laptop

Written 22 Dec 2026 (T3). Nothing here changes product behaviour. Everything runs on your machine with throwaway data:
no production, no real keys, and `backend/.env` is never read by these scripts.

## Backend (memory-safe shards)

The whole backend suite in one pytest process can run a laptop out of memory. The scripts split it exactly like CI's
`backend-gate` (`python scripts/ci_shard.py N 4`, run from `backend/`) and run the shards one after another, one process each.

```bash
scripts/test_local.sh backend                 # macOS / Linux / Git Bash
scripts\test_local.ps1 backend                # Windows PowerShell
scripts/test_local.sh backend --shards 8      # smaller chunks for a small machine
scripts/test_local.sh backend --shards 4 --only 2    # just shard 2 (for example to re-run what failed)
```

Each shard prints one line (`backend shard 2/4: 41 files, 530 passed ... (exit 0)`), writes a JUnit XML file and a full log to
`test-results/` (git-ignored), and the script exits non-zero if any shard failed. It runs on a throwaway SQLite file
(`backend/test_run.sqlite3`). The privacy tests rewrite the tracked file `backend/evidence/privacy_control_report.json`; the
script restores it afterwards. Do not commit that file.

## Frontend

```bash
scripts/test_local.sh frontend                # one worker, forked processes (as CI)
scripts/test_local.sh frontend --workers 2
scripts/test_local.sh frontend -- roles       # only test files whose path contains "roles"
scripts\test_local.ps1 frontend -Workers 2 -VitestArgs roles
```

A full frontend run takes roughly ten minutes with one worker. Do not run it at the same time as a big backend run.

## PostgreSQL tests (`*_pg.py`)

The race and trigger tests need a real PostgreSQL. They skip on SQLite. Start a throwaway one with Docker:

```bash
scripts/test_pg.sh up       # postgres:16 on localhost:55432, data in memory (docker-compose.test-db.yml)
scripts/test_pg.sh run      # alembic upgrade head, then the PG-only tests, then the race tests (same lists as CI)
scripts/test_pg.sh down     # stop it and delete its data
```

Windows: `scripts\test_pg.ps1 up | run | down`. Port 55432 is used so it never clashes with the development database from
`docker-compose.yml` (5432) or a PostgreSQL installed on your machine. The script generates throwaway encryption keys on each run.
The race tests commit to the test database, which is why they run last and alone; `down` wipes it.

## Things that behave differently on a laptop

- **`test_credentials_need_a_dedicated_key`** needs `MFA_ENCRYPTION_KEY`. If it is empty on your machine the test skips with a
  message. CI always sets it, and the test fails (not skips) when the `CI` variable is set. To run it locally, put any Fernet
  key in your shell (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
- **`TestStripeConnect`** tests are self-contained: they no longer pick up a Connect client id from your local `.env`.
- **OpenAPI schema in the route sweeps** (the IDOR and tenant-isolation tests): `tests/conftest.py` builds the schema once on a
  worker thread with a large stack, because the schema of this many routes can overflow the small default stack on Windows.
  It is test-only.
- Tests that need a CI-only secret say so in their skip message; run `pytest -rs` to see the reasons.
