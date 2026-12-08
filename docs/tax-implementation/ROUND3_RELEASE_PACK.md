# Round 3 release pack (tax/p0-gaps into main)

Written for: the person who will open, review and merge the Round 3 pull request, and the people who watch the staging rehearsal and the production deploy.

Status: **prepared 8 Dec 2026. Nothing was opened, merged or deployed by writing this.** Every statement about the branch comes from `git diff origin/main...tax/p0-gaps` (24 commits, 88 files, about 6,800 lines added) at commit 274d8a8 plus the docs commit that adds this file. Names of people, dates for the window and any production values are left blank for the owners to fill in.

## 1. What tax/p0-gaps contains compared with main

### Payments (Stripe Connect). Owned by someone else; shown for completeness
- Webhook and lifecycle controls P01 to P14 (separate platform and Connect signing secrets, timestamp tolerance, quarantine, replay needing an authenticator code), refund and dispute reconciliation, an UNSETTLED_PAYMENT flag after a grace period. P10 and P13 need the human sandbox run (STRIPE_SANDBOX_EVIDENCE.md).

### Operations (Task 12)
- Per-scope health metrics incl. provider latency and verification-outage rates, provisional alert thresholds (overridable by setting), exception owner/severity/next action, reconciliation period close with a second-person override. Read-only Operations health screen for the reliability operator and auditor.

### Tax reporting and market registry (Task 13)
- Market capability registry (every country catalogued by default; states above that only from the certification register), platform screen for release signatory, tax publisher, auditor; tenants see states only.
- Tenant tax reports: liabilities by seller, authority, currency and period (a liability, not revenue; CSV export is audited and the report is sealed with SHA-256), effective rule history, failed-calculation queue. Screens in Tax Governance for org admin and finance approver only.

### Certification enforcement readiness (Task 3)
- Would-have-blocked report (read-only: release signatory, tax publisher, auditor), grandfathering dry-run (platform administrator, MFA, creates nothing), FLAG_ROLLOUT_RUNBOOK.md. **No flag mode was changed.**

### India (Part B)
- Export, SEZ and OIDAR supplies fail closed with INDIA_EXPORT_/SEZ_/OIDAR_RULES_NOT_APPROVED (no tax is calculated; shown on the Exceptions page). Evidence slots (LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status) exist as data and validation only.

### Security and test hardening
- Cross-tenant matrix for non-tax billing endpoints, acceptance-matrix test additions, signed-fixture slot and harness (no signed files yet).

### Vendor readiness (Task 5, except Stripe)
- Contract suites, sandbox switch, redacting recorder and a vendor file for AvaTax, Vertex, India IRP provider, HMRC, ABN Lookup, VIES and ZoikoSuite. Tests only: nothing calls a vendor and no credential is stored.

### Deploy tooling merged from main
- Pre-flight waits for CI started by the same push (main commit e350383).

### Documentation
- Close-out register (210 records), acceptance matrix, next-task list, runbooks, guides.

## 2. New migrations, in order
Alembic head before this branch: `b5d7f9a1c3e6` (read the production `alembic_version` before the window to confirm what production has; this pack does not know it).

| # | Revision | What it does | Downgrade |
| --- | --- | --- | --- |
| 1 | `d7a2c4e6f8b1` tax_provider_call_samples | New platform table for provider call timing (14-day samples) | Drops the table. Safe: only short-lived metrics are lost |
| 2 | `e8b3d5f7a9c2` reconciliation_period_closes | New tenant table: period close records and overrides | Drops the table. Loses close records; safe only if no period has been closed yet |
| 3 | `f9c4e6a8b0d2` india_supply_evidence | New tenant table for India evidence slots | Drops the table. Safe today: nothing records into it (no screen or API yet) |

All three are additive (create a table, guarded by "already exists"), take no lock on existing tables, and have a single head (`test_alembic_graph.py`). Rule for production: **do not run a downgrade in production**; roll the code back and leave the extra tables (they are unused by old code).

## 3. New settings, secrets, roles, flags
- Settings (names only; defaults are safe): `TAX_OPS_THRESHOLD_OVERRIDES`, `STRIPE_WEBHOOK_CONNECT_SECRET`, `STRIPE_WEBHOOK_TOLERANCE_SECONDS` (300), `STRIPE_SETTLEMENT_GRACE_DAYS` (7, provisional), `WEBHOOK_REPLAY_STEP_UP_REQUIRED` (true). No new deploy secret is required by the workflows. `STRIPE_WEBHOOK_CONNECT_SECRET` is needed only when a separate Connect destination is created in Stripe (blank = legacy single-secret mode).
- Test-only variables (never set on a server): `VENDOR_SANDBOX`, `VENDOR_RECORD`, `VENDOR_FACTORY_*`, `VENDOR_*` credentials.
- New capabilities, no new roles: `ops_health.read` (reliability operator, auditor), `reconciliation_period.close` (security operator), `reconciliation_period.override` (platform administrator only). The would-have-blocked report and grandfathering dry-run reuse `tax_certification.read` and `tax_certification.backfill`.
- Flags and default modes, unchanged: PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, REPORTING in audit; E_INVOICE enforce. Vendor switches (HMRC, ABN, VIES, IRP, Stripe Tax comparator) stay OFF.

## 4. Staging rehearsal
Run it before any production step. Fill in the result table in STAGING_REHEARSAL.md.

1. GitHub, Actions, **Deploy Staging**, Run workflow. Branch: `tax/p0-gaps` (or enter the ref). Tick **seed_rehearsal** to create the pilot test tenant and users (idempotent).
2. Job **preflight** (runs on the runner first): secrets are SET (never a value), exactly one Alembic head, CI status. On staging, "CI not green" is a warning, not a refusal; read it anyway. Expect: all `NAME: SET`, `one head`, a CI line for the commit.
3. Job **deploy**: refuses if the staging host equals the production host; deploys; runs migrations in one transaction. Expect the log to end with "Deploy complete."
4. **Smoke test** in the log: `/ready` returns 200 and reports the expected migration `f9c4e6a8b0d2`; an unauthenticated login with a made-up user returns a 4xx. Expect "Smoke passed: revision f9c4e6a8b0d2, login 4xx." If the port cannot be found it warns and skips: set `BACKEND_HEALTH_PORT` and rerun.
5. Run the manual checks below with the rehearsal users. Record each as pass or fail with a screenshot path.

### 20-item manual check list
Org Admin (rehearsal tenant)
1. Sign in with MFA; the dashboard loads.
2. Tax Governance opens; Overview, Legal entities and Registrations load without errors.
3. **Tax liabilities** shows the period table, "liability owed to the authority, not revenue", and an evidence seal; Export CSV downloads a file and an audit entry appears.
4. **Rule history** lists the rate versions used, with valid dates.
5. **Failed calculations** shows reasons with owner, severity and next action (or the empty state).
6. A billing admin (not org admin) does NOT see the three new menu items.
Invoices and documents
7. Create and finalize a UK invoice under governed tax: tax lines and the seller's full tax registration number appear.
8. The invoice PDF shows full tax numbers (not masked), correct totals, and no "tax unavailable" text.
9. Create a credit note on it; the tax lines reverse; the liability report for the original period drops by the credited tax once it is issued.
10. An India invoice with a buyer outside India (export) is refused with INDIA_EXPORT_RULES_NOT_APPROVED and appears on **Taxes > Exceptions** with owner and severity.
Payments (read only; Stripe sandbox testing is owned elsewhere)
11. The Payments page loads; no live key or secret is visible anywhere.
12. A Pay-now link for an unpaid invoice renders; a deauthorized or unconnected tenant sees "not configured", not an error.
Exceptions
13. Taxes > Exceptions lists exceptions with owner, severity and next action.
Super Admin (rehearsal platform staff)
14. Certification & Release loads; modes show audit for every flag except E_INVOICE (enforce). Nothing is changed.
15. **Would have blocked** opens for release signatory, tax publisher and auditor; a finance read-only user cannot open it.
16. **Market capabilities** shows every country as Catalogued; no country shows Live approved.
17. Operations health loads for the reliability operator and auditor with provisional thresholds labelled as such.
18. The grandfathering dry-run (platform administrator, MFA) returns a preview and creates no scope (scope count unchanged).
19. Webhook inbox: replaying a quarantined row asks for an authenticator code.
Tenancy
20. Sign in as a second tenant: none of the first tenant's liabilities, rule history, failed calculations or evidence appear.

### Pass / fail criteria
- **Pass:** the deploy and smoke test succeed; all 20 items pass; no 5xx in the backend log during the checks; no flag mode changed; `alembic current` is `f9c4e6a8b0d2`; a downgrade of the three new migrations and an upgrade back succeeds on a staging copy (same round trip CI runs).
- **Fail (stop, do not merge):** any item fails; any new 5xx; a secret or full tax ID in a log or screenshot; a flag mode different from section 3; a cross-tenant leak (item 20).

## 5. Production plan
Before the window
1. Read production's current `alembic_version` and confirm it is a revision on the main chain; write it in the release log.
2. Take a fresh database backup (snapshot or dump), confirm it completed, note its name and time. Check that the restore steps in RESTORE_DRILL.md are known to the person on call.
3. Confirm CI is green on the PR head and branch protection requirements are met (a repo admin setting; see RELEASE_RUNBOOK.md).
4. Pick a quiet window. The new migrations only create tables, so they are fast; any earlier pending migrations from main are timed in RELEASE_RUNBOOK.md.
5. Name the people: one watches the deploy log, one runs the first-hour checks, one decides on rollback. (Names to be filled in by the owner.)
6. Tell support: new tax reports for org admins and finance approvers; India export, SEZ and OIDAR invoices are refused with a clear reason until the Tax Lead approves rules.

The merge and deploy
7. A human opens the PR from the draft below, a different person reviews, and a human merges (never Claude). The push to main runs the production deploy (preflight, then deploy, then smoke test).
8. Watch the log end with "Deploy complete." and the smoke line.

How to roll back
- **Code:** if the deploy fails before the migration commits, the workflow restores the previous files and the old process keeps serving. After the migration commits, nothing is rolled back automatically: revert the merge commit (a new PR) or redeploy the previous commit; old code ignores the three new tables.
- **What NOT to roll back:** migrations. Do not run `alembic downgrade` in production, and do not restore the backup unless data was damaged; restoring loses everything written since the backup.

First-hour checks
1. `/ready` returns 200 with the expected revision `f9c4e6a8b0d2`.
2. Sign in as an org admin and a super admin; open Tax Governance > Tax liabilities and Certification & Release.
3. Flag modes unchanged (audit; E_INVOICE enforce). Vendor switches still off.
4. Backend and worker units active; no 5xx burst in the log; the reconciliation worker heartbeat is fresh on Operations health.
5. Create nothing new in production beyond what a normal user would; confirm one real invoice still finalizes.
6. Record the result and the time in the release log.

## 6. Pull request draft (do not open from this file; a human opens it)

**Title:** Round 3: tax operations, reporting, certification readiness and India fail-closed

**Body:**

## Summary
- Operations: per-scope health metrics with provisional thresholds, exception owner/severity, reconciliation period close with second-person override.
- Reporting: market capability registry (every country catalogued), tenant tax liability, rule-history and failed-calculation reports with screens in Tax Governance; CSV export is audited.
- Certification: would-have-blocked report, grandfathering dry-run, flag rollout runbook. No flag mode changes.
- India: export, SEZ and OIDAR fail closed with explicit reason codes; evidence slots added as data only.
- Payments controls P01 to P14 and P13 reconciliation logic (Stripe testing is owned by someone else).
- Vendor readiness kits (contract suites, recorder, vendor docs) for seven vendors; no calls, no credentials.
- Docs: close-out register, acceptance matrix, runbooks, this release pack.

## Migrations (additive; no downgrade in production)
`d7a2c4e6f8b1`, `e8b3d5f7a9c2`, `f9c4e6a8b0d2`. One Alembic head.

## Test plan
- [ ] CI green (backend-tests, frontend-tests, Postgres round trip, `*_pg.py`)
- [ ] Deploy Staging of this branch with seed_rehearsal; smoke test passes
- [ ] The 20-item manual check list in ROUND3_RELEASE_PACK.md passes
- [ ] Flag modes unchanged after the rehearsal

## Not in this PR
No live vendor connection, no certification sign-off, no flag moved to enforce, no real Stripe sandbox evidence (P10, P13 open), no India tax rules (D03-T12, C04-T19 need the Tax Lead).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
