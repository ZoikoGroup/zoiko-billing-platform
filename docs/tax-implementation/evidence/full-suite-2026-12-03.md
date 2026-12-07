# Full-suite verification, 2026-12-03

- Branch: `tax/p0-gaps`. Head commit: `463de5f` (= origin/main, PR #172). Nothing committed or pushed.
- Uncommitted: 184 `git status` entries (63 untracked).
- Machine: 8 cores, about 7.8 GB RAM. No real database was reached; unit tests use in-memory SQLite per test.
- `pytest-xdist` and `pytest-timeout` were installed in the backend venv only (not in requirements.txt). CI could use them too (suggestion).

## Backend

Command (keys generated fresh per run, none shown here):

    python -m pytest tests --ignore=tests/ai_assistant --ignore-glob='*_pg.py' \
      -n 2 --dist loadfile --timeout=300 -q -rfE -p no:cacheprovider --junitxml=<scratch>/backend_full.xml

Environment: BILLING_DATABASE_URL = a localhost placeholder (never reached), MFA_ENCRYPTION_KEY and TAX_IDENTIFIER_ENCRYPTION_KEY = fresh Fernet keys, TAX_IDENTIFIER_HASH_KEY = fresh random string, Stripe placeholder keys, PYTHONUTF8=1.

`-n auto` (8 workers), `-n 4` and `-n 3` crashed from memory pressure (MemoryError, "can't start new thread", worker death), so `-n 2` was used.

| Run | Result | Time |
|---|---|---|
| Run 1 | 30 failed: 4 baseline, 3 memory casualties (pass serially), 23 regressions of ours (all fixed) | |
| Run 2 (after fixes) | **3405 passed, 4 failed** (the 4 baseline), 345 warnings | 27:01 |

No test hit the 300 s timeout (junit XML checked for tests at or above 250 s).

### Baseline failures (fail on origin/main too, not ours)
- `test_stripe_plane2::TestStripeConnect::test_get_status_reports_connect_configured` and `::test_onboarding_url_raises_without_client_id` (STRIPE_CONNECT_CLIENT_ID is set in .env).
- `tests/privacy/test_tax_phase4d0_gates.py::test_coverage_needs_a_signed_in_user` (503 instead of 401, needs Postgres).
- `tests/test_email_t0_security.py::test_ops_t0_alerts_route_to_internal_channels` (needs Postgres).

### CI only (not run locally, not counted as passed)
All `*_pg.py` files, the race tests, the alembic upgrade/downgrade round trip on all 22 migrations, the Postgres DDL of the invoice revision triggers (SQLite equivalents are tested).

### Regressions of ours found by run 1 and fixed
- R2-15 currency guard fired before the tax engine's refusal (CLF/UYW tests in `test_tax_phase3a_governed`, `test_tax_vertex_and_comparator`): tests now open the guard.
- R2-2 certification gate in the shadow comparator (8 `phase7_shadow` failures): `ShadowDetermination` skips the gate.
- R2-16 required `seller_entity_id` (13 certification-register tests): fixture and closed vocabulary.
- R2-17 revision triggers inflated `invoices.revision` during data-only restore: restore harness drops and recreates the triggers; documented in RESTORE_DRILL.md.

### Flaky tests seen
- Ciphertext fragment checks in `test_tax_identifier_encryption.py` (about lines 53 and 207), `test_tax_seller_primary_tax_id.py`, `test_org_tax_no_encrypted.py`: a short fragment such as "GB" or "123" can occur by chance in random base64. Replaced by checks that cannot fail by chance (`enc:v1:` prefix, not equal to plaintext, full plaintext absent, decrypts back). **50 runs, fresh keys each run: 50 passed, 0 failed.**
- Memory casualties under parallel load (not flakes of the tests themselves): `test_stripe_plane2_phase_gaps` dedup (MemoryError), phase5c1 ("can't start new thread"), `test_tax_import_cycle` (MemoryError). All pass serially.

## Frontend

Command: `NODE_OPTIONS=--max-old-space-size=6144 npx vitest run` from `frontend/`.

- Earlier full run (before the payment-detail change): 244 files, 1732 tests passed.
- Latest full run: **245 files, 1738 tests: 1737 passed, 1 failed**, 223 s. The failure is the known flaky test below.
- New this round: `payment-detail.allocate-currency.test.jsx` (6 tests: KWD 0.001 cap, GBP float remainder 0.0000000001 shows no panel, GBP and JPY steps). Mutation check done (rounding removed, tests fail, restored).

### Known flaky test: `categories.b4.hardening.test.jsx`
Test: "a failed product load is an error with Retry, not an empty category". Failure: `findByText(/Couldn't reach the server/)` timed out (default 5 s wait) in the full parallel run (223 s, heavily loaded).

| Condition | Pass / fail |
|---|---|
| Alone, on `tax/p0-gaps`, 20 runs | 20 / 0 |
| Whole `src/modules/billing/products` folder, on `tax/p0-gaps`, 5 runs | 5 / 0 |
| Alone, on origin/main in a separate worktree, 10 runs | 10 / 0 |
| Full suite on `tax/p0-gaps`: earlier run / latest run | passed / failed once |

Import closure: 21 local files. Three are changed on this branch: `components/billing-ui.jsx` (2 added lines: an `errorId` prop and `id` attribute), `utils/currency.js` (63 added lines, no deletions) and `service/billingService.js` (mocked by the test, never loaded). The test setup only imports jest-dom. None of the changes touch the category load or error path.

Classification: load-dependent timing flake, **not a regression** (fails 1 in 2 full runs, 0 in 35 isolated and folder runs, never reliably). It fails far less than 1 in 20 in isolation, so no code fix was made. It could not be shown whether it is pre-existing or made worse by our changes: it never fails alone on either branch, and only the loaded full suite triggers it. A full-suite comparison run on main was not done. Suggested fix if it recurs in CI: raise the `findBy` timeout in that one test.

## Housekeeping
- `backend/evidence/privacy_control_report.json` was regenerated by the tests and restored with `git checkout`.
- The temporary baseline worktree `../zb-baseline` was deregistered; Windows refused to delete the leftover folder (permission denied), so the empty folder can be deleted by hand.
