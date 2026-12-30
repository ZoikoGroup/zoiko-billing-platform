# Local end-to-end and accessibility checks (R3-20)

Playwright specs for the tax and payments screens, run by hand against LOCAL servers. They are not run by vitest
(`vite.config.js` `test.include` is `src/**` only) and are not part of CI. They use their own ports and a throw-away
database, so the normal dev servers (`:8001` backend, `:5173` vite) are never touched.

| File | What it checks |
|---|---|
| `tax-flows.e2e.js` | 1. Org Admin adds a legal entity and a registration and sees the activation request; 2. Tenant Tax Approver decision with a REAL MFA step-up; 3. Billing Admin issues a governed invoice and a governed credit note; 4. an invoice blocked by a missing fact appears in Exceptions |
| `a11y.e2e.js` | axe-core (WCAG 2.0/2.1/2.2 A and AA tags) on every Round 2 and Round 3 screen, in a real browser (colour contrast and target size ARE measured). serious/critical fail the run; minor/moderate are printed as `AXE [...]` lines |
| `post_release_202.spec.js` | 22 Dec 2026 post-release checks of PR #202 (29 checks, screenshots in `docs/ux/screenshots/release-202/`); needs `post_release_fixture.py` and `e2e_server.py` (both run by `reset-backend.sh`), `verify_export_zip.py` checks the downloaded ZIP. Restart the backend before each run |
| `finance_approver_journey.spec.js` | 30 Dec 2026, items 308 and 312: the Org Admin asks for a credit note, the Finance Approver signs in, reads the card and approves with a reason, and one audit row names both; a Finance Approver is refused on their own number check; a logo is uploaded, trimmed and removed. Needs `FRONTEND_URL` of the backend to be the web address under test |
| `finance_approver_pages.spec.js` | Items 296, 306, 307 and 309: opens every page of the Finance Approver's menu at 1440 and 390 px; fails on a 403, an error screen, an enabled write button, a bare dash, a spinner that stays, or a page wider than the screen |
| `finance_approver_screens.spec.js` | The before and after pictures in `docs/ux/screenshots/finance-approver/` (`TCC_SHOTS=before` or `after`) |
| `au_tenant_flow.spec.js` | The Australian tenant flow at 1440 with the AMAZONS seed (`build` in `backend/tests/privacy/test_au_tenant_end_to_end.py`) on a local PostgreSQL; results in `docs/tax/AU_TENANT_FLOW_TEST.md` |
| `helpers.js` | API login (one per account, cached), TOTP generator, axe injection from `node_modules/axe-core/axe.min.js` |
| `governed_fixture.py` | local fixture, see "What the fixture does" |
| `reset-backend.sh` | fresh SQLite file + seed + fixture + backend on `:8011` |
| `vite.e2e.config.js` | vite on `:5183`, browser pointed at the e2e backend; the normal `vite.config.js` is unchanged |
| `playwright.config.js` | Chromium only, one worker, no `webServer` (you start the servers) |

Nothing is downloaded: it uses `@playwright/test`, `axe-core` and the Chromium already in your `ms-playwright` cache.
All URLs must be loopback (`helpers.js` refuses anything else).

## Run it

Use three terminals, from the repo root.

1. Backend on `:8011` with a fresh throw-away database (the file is deleted and recreated each time; give it a path
   outside the repo):

   ```sh
   bash frontend/e2e/reset-backend.sh /tmp/e2e_demo.sqlite3        # Windows: any writable path, e.g. C:/Temp/e2e_demo.sqlite3
   ```

   It generates fresh encryption and signing keys per run, uses Stripe placeholders, runs `scripts.seed_local_demo`
   (the README "Local demo data" accounts, password `ZoikoLocal#Demo2026`), then the fixture, then uvicorn. It never
   reads `backend/.env` itself, but the settings loader may, so it forces `MFA_STEP_UP_BYPASS=false` and both tax
   step-up guards ON.

2. Frontend on `:5183`:

   ```sh
   cd frontend
   npx vite --config e2e/vite.e2e.config.js
   ```

   `frontend/.env` points the browser at `:8001`; this config overrides it to `http://127.0.0.1:8011`
   (`E2E_API_URL`, `E2E_WEB_PORT` change the ports; the backend allows the `:5183` origin through
   `BILLING_CORS_ORIGINS`, see `reset-backend.sh`).

3. The specs (headless is the default):

   ```sh
   cd frontend
   npx playwright test -c e2e/playwright.config.js                    # everything (about 2 minutes)
   npx playwright test -c e2e/playwright.config.js a11y               # accessibility only
   npx playwright test -c e2e/playwright.config.js --headed           # watch the browser
   npx playwright test -c e2e/playwright.config.js --ui               # interactive runner
   ```

Restart step 1 before every run of `tax-flows.e2e.js`: it creates records and enrols MFA, so a second run against
the same database fails (duplicate entity code, MFA already enabled, invoice already issued). `a11y.e2e.js` can be
repeated freely. Failures leave screenshots and traces in `frontend/test-results/e2e/` (already git-ignored).

## How MFA is handled (scenario 2)

No guard is weakened. The approver account has no MFA when the scenario starts:

1. Approve opens the step-up prompt; a code is refused with "MFA is not enabled on this account".
2. The spec enrols a real authenticator through `/api/auth/mfa/setup/start` and `/verify` (the same endpoints as the
   MFA screen) and computes TOTP codes from the returned secret in `helpers.js`.
3. Approve opens the prompt again; a wrong code is refused; the next-step code is accepted and the legal basis is
   approved. The scenario then waits 31 s because the server rejects a code from a time step it already accepted
   (replay protection).

One setting is relaxed for the throw-away backend: `TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS=0`. By default a newly enrolled
factor cannot approve tax changes for 24 hours (Phase 5d-F), which would make the scenario impossible in one run.
The cooling-off itself is covered by the backend tests.

## What the fixture does, and what cannot be done locally

* Zoiko has not PUBLISHED any market in a fresh seed (publishing is a multi-role, MFA-gated release chain). So an
  activation cannot be proposed for a new market (the Mode list is empty, which the spec asserts: fail closed), the
  seeded GB activation and the regime change cannot be approved ("the platform has not made this market available",
  asserted in the scenario), and no entity can legitimately become GOVERNED. The only seeded item the approver can
  approve is the legal basis, so that is the decision the spec makes.
* `governed_fixture.py` therefore switches the demo GB seller entity to GOVERNED directly in the scratch database
  (no server code or guard is changed) and adds two draft invoices: `DEMO-GBP-0002` with a valid quote (so the Billing
  Admin can issue it and then credit it) and `DEMO-NOFACT-0001` for a customer with no tax address and no quote
  (refused as NOT_DETERMINED, listed in Exceptions). It refuses any non-local database.
* The seeded committed quote on `DEMO-GBP-0001` has no rounding mode, so a governed credit note on that invoice is
  refused ("does not record a rounding mode"); the credit note scenario uses the invoice issued in the same scenario.

## Running with the chunk-load retry (low-memory machines)

`npm run e2e -- <spec name>` (from `frontend/`) runs the suite through `e2e/run-e2e.mjs`. If a test fails because a lazily loaded page
file could not be fetched ("Failed to fetch dynamically imported module", the app's "Zoiko Billing was updated. Reload to continue."
overlay), that test (and the ones after it in the same serial spec that did not run) is re-run ONCE. Every other failure is reported as
it is and never re-run. Plain `npx playwright test` still has no retries.
