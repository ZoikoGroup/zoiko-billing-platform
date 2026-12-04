# PR description: tax/deploy-keys -> main

## Title
Deploy: supply and pre-check the tax identifier keys before migrations (starts the combined production release)

## READ THIS FIRST: merging this PR starts the production deploy of ALL 22 migrations
The deploy workflow runs on every push to main. Main already holds Round 1 (PR #172) and Round 2 (PR #174). Production is still at alembic `c4d5e6f7a8b9`. The first deploy of Round 1 stopped at migration `e1a7c3d9b5f2` because the tax identifier keys were missing on the VM, so nothing of Round 1 or Round 2 has reached the database. Merging this PR therefore runs `alembic upgrade head` over all 22 migrations (head `f1a3c5e7b9d2`), including in-place encryption of existing tax IDs and the widening of about 100 money columns. Do not merge until the pre-merge checklist below is complete. The release procedure is RELEASE_RUNBOOK.md; the rehearsal is STAGING_REHEARSAL.md.

## What this PR changes
- `.github/workflows/deploy.yml` (production): passes `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` to the VM script; writes them into `backend/.env` when provided (an existing value is kept when the secret is empty); stops with a clear error before migrations if either key is missing; runs the same key validation the app and the migration use (`validate_keys_at_startup`) before `alembic upgrade head`.
- `.github/workflows/deploy-staging.yml`: the same with `STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY` and `STAGING_TAX_IDENTIFIER_HASH_KEY`.
- `docs/tax-implementation/FINAL_REPORT.md`: the release plan as one combined release, and the one-time runbook to create and install the keys.
- `docs/tax-implementation/RELEASE_RUNBOOK.md`, `STAGING_REHEARSAL.md`, `PR_DEPLOY_KEYS.md`: this release's procedure.
- `backend/tests/test_tax_identifier_encryption.py`: a flaky check fixed (a short fragment like "GB" could appear by chance in random base64 ciphertext).
No application code changes. Secrets are never printed; the workflow only checks that a key is present and valid.

## Why
Without the keys the encryption migration cannot run, and the app refuses to boot in production. The failure used to show up halfway through the deploy; now it stops before anything changes and names the missing key.

## Tests
- Key and workflow checks: `backend/tests/test_startup_secret_guard.py`, `test_tax_identifier_encryption.py` (50 runs with fresh keys, 50 passed).
- CI on this branch (backend-tests, frontend-tests); the same job passed three ways locally (Python 3.13 parallel and serial, Python 3.11, Postgres 16) before the merge of main.
- Not covered by automated tests: the GitHub Actions SSH script itself (it only runs on the VM). That is what the staging rehearsal is for.

## Pre-merge checklist (all required)
- [ ] CI green on this PR after main was merged in.
- [ ] Reviewer read both workflow files (`deploy.yml`, `deploy-staging.yml`) and the key handling.
- [ ] Branch protection on main is on (required checks, one approving review).
- [ ] The identifier keys exist in the vault with a second approved backup copy and are installed (GitHub secrets, or the server's `backend/.env`). The encryption key differs from `MFA_ENCRYPTION_KEY`. Staging has its own pair.
- [ ] `BILLING_SECRET_KEY` is set on the production server.
- [ ] Staging rehearsal of ref `main` passed, with downgrade/upgrade of the high-risk migrations and the screen click-through filled in (STAGING_REHEARSAL.md).
- [ ] Fresh production database backup taken, completion confirmed, name and time noted; restore steps read (RESTORE_DRILL.md revision-trigger note).
- [ ] At least two people chosen for `tenant_tax_approver`, both with MFA enrolled.
- [ ] Rugvedh told (PR #171 goes live); support told (Super Admins no longer approve tenants' refunds, write-offs, credit notes).
- [ ] Quiet window chosen; one person watches the log, one runs the post-deploy checks.

## Post-merge checklist
- [ ] Deploy log: key pre-check passes, alembic reaches `f1a3c5e7b9d2`, backend and tax worker units active, `/ready` 200, frontend swapped, "Deploy complete."
- [ ] `alembic current` on the server is `f1a3c5e7b9d2 (head)`.
- [ ] Post-deploy checks in RELEASE_RUNBOOK.md section 3 (existing invoices and payments open, tax IDs masked, Tax Governance opens, no error spike).
- [ ] First two `tenant_tax_approver` holders assigned (RELEASE_RUNBOOK.md section 4); confirm in the audit log.
- [ ] Certification flags are still in audit mode (E_INVOICE enforces); nobody moved a flag.
- [ ] If anything failed: do not retry blindly; follow RELEASE_RUNBOOK.md section 5 (nothing changed if migrations failed; otherwise restore the backup, then revert via a revert PR).

## Migrations in this release (22, chain `c4d5e6f7a8b9` -> `f1a3c5e7b9d2`)
High risk: `e1a7c3d9b5f2` (encrypts existing tax IDs in place), `f2b8d4e6a1c3` (rewrites stripe_events keys), `e4a6b8c0d2f5` (55 money columns), `d0f2b4c6e8a1` (29 money columns), `c9e1a3b5d7f0` (encrypts seller primary tax IDs), `f7a9c1e3b5d0` (revision triggers), `b4e6a8c0d2f3` (encrypts organizations.tax_no and billing tax number), `f1a3c5e7b9d2` (17 money columns). The full list and per-migration notes are in FINAL_REPORT.md.

## Known limits
Postgres-only behaviour (the migrations, the trigger DDL) is proven by CI on Postgres 16 and by the rehearsal, not by the local SQLite tests. Vendor integrations stay OFF; rule packs unpublished; certification flags in audit mode.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
