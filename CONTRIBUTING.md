# Contributing

- Work on a feature branch and open a pull request; never push to `main`. CI runs on pull requests.
- Run the tests that cover your change before you push: see [docs/tax-implementation/LOCAL_TESTING.md](docs/LOCAL_TESTING.md)
  (`scripts/test_local.sh` / `scripts\test_local.ps1` for memory-safe shards, `scripts/test_pg.sh` for the PostgreSQL tests).
- Never commit `backend/.env`, keys or tokens, or `backend/evidence/privacy_control_report.json` (the tests rewrite it).
- Database changes are Alembic migrations: additive, idempotent, one head (`backend/tests/test_alembic_graph.py`). Never edit a
  migration that is already on `main`.
- New behaviour that changes things for existing tenants goes behind a flag that is OFF by default (Rollout controls).
