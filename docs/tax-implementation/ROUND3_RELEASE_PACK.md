# Round 3 release pack (tax/p0-gaps into main)

> **Superseded for the next release by RELEASE_PACK_2026-12.md.** Round 3 (PR #183) is merged and deployed; this file is kept as the record of that release and its 22-item check list.

Written for: the person who will open, review and merge the Round 3 pull request, and the people who watch the staging rehearsal and the production deploy.

Status: **prepared 8 Dec 2026. Nothing was opened, merged or deployed by writing this.** Every statement about the branch comes from `git diff origin/main...tax/p0-gaps` and was re-checked against the branch on 8 Dec evening after the India evidence API and screens were added (the migration list, setting names and workflow facts below were re-read from the files, not from memory). Names of people, dates for the window and any production values are left blank for the owners to fill in.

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
- Export, SEZ and OIDAR supplies fail closed with INDIA_EXPORT_/SEZ_/OIDAR_RULES_NOT_APPROVED (no tax is calculated; shown on the Exceptions page).
- Tenant API and screen (Tax Governance > India evidence, org admin and finance approver only, audited, tenant-scoped) to record LUT/bond, foreign-currency receipt, SEZ authorisation and OIDAR buyer status, and a "Buyer is an SEZ unit: Yes / No" field on the customer tax evidence screen for customers with an Indian address. A Yes holds the invoice (INDIA_SEZ_RULES_NOT_APPROVED); a later No releases it. Recording changes no tax result.

### Security and test hardening
- Cross-tenant matrix for non-tax billing endpoints, acceptance-matrix test additions, signed-fixture slot and harness (no signed files yet).

### Vendor readiness (Task 5, except Stripe)
- Contract suites, sandbox switch, redacting recorder and a vendor file for AvaTax, Vertex, India IRP provider, HMRC, ABN Lookup, VIES and ZoikoSuite. Tests only: nothing calls a vendor and no credential is stored.

### Deploy tooling merged from main
- Pre-flight waits for CI started by the same push (main commit e350383).

### Documentation
- Close-out register (210 records), acceptance matrix, next-task list, runbooks, guides.

## 2. New migrations, in order
Chain checked from the files: `b5d7f9a1c3e6` (already on main) then `d7a2c4e6f8b1`, then `e8b3d5f7a9c2`, then `f9c4e6a8b0d2` (the head). The three below are the only migrations on this branch that main does not have, and **none was added after `f9c4e6a8b0d2`**: the India API and the SEZ yes/no answer store text values in the existing `india_supply_evidence` table. Read the production `alembic_version` before the window to confirm what production has; this pack does not know it. Migrations from main that production may still lack (for example the tax identifier migrations such as `e1a7c3d9b5f2`) run in the same upgrade and need the tax keys in section 4a.

| # | Revision | What it does | Downgrade |
| --- | --- | --- | --- |
| 1 | `d7a2c4e6f8b1` tax_provider_call_samples | New platform table for provider call timing (14-day samples) | Drops the table. Safe: only short-lived metrics are lost |
| 2 | `e8b3d5f7a9c2` reconciliation_period_closes | New tenant table: period close records and overrides | Drops the table. Loses close records; safe only if no period has been closed yet |
| 3 | `f9c4e6a8b0d2` india_supply_evidence | New tenant table for India evidence (LUT/bond, receipt, SEZ authorisation, OIDAR status, SEZ yes/no answers) | Drops the table. **Loses every India evidence record and SEZ answer**, and a buyer answered Yes would then be taxed as domestic. Safe only while nothing has been recorded; once tenants use it, roll code forward instead |

All three are additive (create a table, guarded by "already exists"), take no lock on existing tables, and have a single head (`test_alembic_graph.py`). If a downgrade is ever run on a copy, undo them in reverse order: `f9c4e6a8b0d2`, then `e8b3d5f7a9c2`, then `d7a2c4e6f8b1`. Rule for production: **do not run a downgrade in production**; roll the code back and leave the extra tables (they are unused by old code).

## 3. New settings, secrets, roles, flags
- Settings (names only; defaults are safe; this is the complete list of new names in `backend/app/config.py` on the branch, and no new `os.getenv` name was added to application code): `TAX_OPS_THRESHOLD_OVERRIDES`, `STRIPE_WEBHOOK_CONNECT_SECRET`, `STRIPE_WEBHOOK_TOLERANCE_SECONDS` (300), `STRIPE_SETTLEMENT_GRACE_DAYS` (7, provisional), `WEBHOOK_REPLAY_STEP_UP_REQUIRED` (true). No new deploy secret and no workflow change comes from this branch (the workflows differ from main only by main's own pre-flight change). `STRIPE_WEBHOOK_CONNECT_SECRET` is needed only when a separate Connect destination is created in Stripe (blank = legacy single-secret mode).
- Test-only variables (never set on a server): `VENDOR_SANDBOX`, `VENDOR_RECORD`, `VENDOR_FACTORY_*`, `VENDOR_*` credentials.
- New capabilities, no new roles: `ops_health.read` (reliability operator, auditor), `reconciliation_period.close` (security operator), `reconciliation_period.override` (platform administrator only). The would-have-blocked report and grandfathering dry-run reuse `tax_certification.read` and `tax_certification.backfill`.
- Flags and default modes, unchanged: PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, REPORTING in audit; E_INVOICE enforce. Vendor switches (HMRC, ABN, VIES, IRP, Stripe Tax comparator) stay OFF.

## 4a. Before the rehearsal: staging needs its OWN tax keys
The staging rehearsal must not use production keys. Before clicking Run workflow, in GitHub, Settings, Environments, **staging** (not the production environment, and not repository-level secrets):
1. `STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY` and `STAGING_TAX_IDENTIFIER_HASH_KEY` are set, **generated fresh for staging and different from the production values** (`TAX_IDENTIFIER_ENCRYPTION_KEY`, `TAX_IDENTIFIER_HASH_KEY`). A person generates them on a trusted machine; nobody pastes a key into chat, a ticket or a log. The encryption key is a valid Fernet key; the two staging keys differ from each other.
2. The other staging secrets the workflow reads are also set (names only): `STAGING_BILLING_DATABASE_URL` (the staging database, never production), `STAGING_BILLING_SECRET_KEY`, `STAGING_MFA_ENCRYPTION_KEY`, `STAGING_TAX_PROVIDER_ENCRYPTION_KEY`, `STAGING_TAX_PROVIDER_PSEUDONYM_KEY`, `STAGING_SSH_HOST`, `STAGING_SSH_USER`, `STAGING_SSH_KEY`; `STAGING_STRIPE_*` only if staging uses Stripe test mode.
3. `STAGING_SSH_HOST` is a different machine from the production host (`GCP_SSH_HOST`); the workflow refuses if they match.
4. Know what the automatic check does and does not do: the pre-flight prints `NAME: SET` or `MISSING`, checks the encryption key's format and that the two staging keys differ. **It cannot tell whether a staging key equals a production key.** A person with access to both vaults confirms they differ (compare fingerprints or generation records, never the values).
Why: the tax identifier migrations encrypt stored tax IDs under these keys, so staging data would be readable with production keys, and a staging leak would expose production keys. If a staging key is changed after the first rehearsal, the staging database must be rebuilt, because identifiers already stored cannot be decrypted with a new key.

## 4. Staging rehearsal
Run it before any production step (and only after section 4a). Fill in the result table in STAGING_REHEARSAL.md.

1. GitHub, Actions, **Deploy Staging**, Run workflow. Branch: `tax/p0-gaps` (or enter the ref). Tick **seed_rehearsal** to create the pilot test tenant and users (idempotent).
2. Job **preflight** (runs on the runner first): secrets are SET (never a value), exactly one Alembic head, CI status. On staging, "CI not green" is a warning, not a refusal; read it anyway. Expect: all `NAME: SET`, `one head`, a CI line for the commit.
3. Job **deploy**: refuses if the staging host equals the production host; deploys; runs migrations in one transaction. Expect the log to end with "Deploy complete."
4. **Smoke test** in the log: `/ready` returns 200 and reports the expected migration `f9c4e6a8b0d2`; an unauthenticated login with a made-up user returns a 4xx. Expect "Smoke passed: revision f9c4e6a8b0d2, login 4xx." If the port cannot be found it warns and skips: set `BACKEND_HEALTH_PORT` and rerun.
5. Run the manual checks below with the rehearsal users. Record each as pass or fail with a screenshot path.

### 22-item manual check list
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
India evidence
20. Tax Governance > India evidence opens for an org admin; record a LUT/bond for a seller entity and see it listed. A billing admin does not see the menu item.
21. On Customer tax evidence, an Indian customer shows "Buyer is an SEZ unit"; answer Yes, then try to quote an invoice to that buyer: it is held with INDIA_SEZ_RULES_NOT_APPROVED on Taxes > Exceptions; answer No and the hold clears. A UK customer does not show the question.
Tenancy
22. Sign in as a second tenant: none of the first tenant's liabilities, rule history, failed calculations or India evidence appear.

### Pass / fail criteria
- **Pass:** the deploy and smoke test succeed; all 22 items pass; no 5xx in the backend log during the checks; no flag mode changed; `alembic current` is `f9c4e6a8b0d2`; a downgrade of the three new migrations and an upgrade back succeeds on a staging copy (same round trip CI runs).
- **Fail (stop, do not merge):** any item fails; any new 5xx; a secret or full tax ID in a log or screenshot; a flag mode different from section 3; a cross-tenant leak (item 22).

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
- India: export, SEZ and OIDAR fail closed with explicit reason codes; tenant API and screen to record evidence and a "Buyer is an SEZ unit" answer (Yes holds the invoice).
- Payments controls P01 to P14 and P13 reconciliation logic (Stripe testing is owned by someone else).
- Vendor readiness kits (contract suites, recorder, vendor docs) for seven vendors; no calls, no credentials.
- Docs: close-out register, acceptance matrix, runbooks, this release pack.

## Migrations (additive; no downgrade in production)
`d7a2c4e6f8b1`, `e8b3d5f7a9c2`, `f9c4e6a8b0d2`. One Alembic head.

## Test plan
- [ ] CI green (backend-tests, frontend-tests, Postgres round trip, `*_pg.py`)
- [ ] Deploy Staging of this branch with seed_rehearsal; smoke test passes
- [ ] The 22-item manual check list in ROUND3_RELEASE_PACK.md passes
- [ ] Staging used its own tax identifier keys (ROUND3_RELEASE_PACK.md section 4a)
- [ ] Flag modes unchanged after the rehearsal

## Not in this PR
No live vendor connection, no certification sign-off, no flag moved to enforce, no real Stripe sandbox evidence (P10, P13 open), no India tax rules (D03-T12, C04-T19 need the Tax Lead).

🤖 Generated with [Claude Code](https://claude.com/claude-code)

## 7. 9 December follow-up (PR #183 is merged and deployed; this is the next release)

Decisions taken on 9 Dec, each recorded in OPEN_ROWS_TRIAGE.md and the register as "decided 9 Dec, pending CTO / Tax Lead confirmation".

### New migration (head after this release: `a4c6e8b0d2f3`, down from `f9c4e6a8b0d2`)
| Migration | What it does | Downgrade |
| --- | --- | --- |
| `a4c6e8b0d2f3` governed_numbering | Adds nullable columns: series, period and confirmation settings on `seller_legal_entities`; series, period and sequence on `invoices` and `credit_notes`; `seller_entity_id` on `credit_notes`; and two partial unique indexes (`uq_invoices_seller_series_period_seq`, `uq_credit_notes_seller_series_period_seq`, only where a sequence exists) | Drops the indexes and the columns. Existing numbers stay valid because `uq_invoices_org_number` and `uq_credit_notes_org_number` still hold. Loses only the record of which series and period a governed number came from. Still: do not run a downgrade in production |

Additive, idempotent (`test_governed_numbering_migration.py`), no data rewrite, no lock beyond the column additions. Update every "expected revision" in this pack to `a4c6e8b0d2f3` after this release; the smoke test reads it from `alembic heads`.

### Behaviour changes (what an operator or tenant may notice)
1. **Commit, void and adjust endpoints** (ARCH-09-API): `POST /api/v1/tax/invoices/{id}/commit`, `/void`, `/adjust` (kind CREDIT or DEBIT). The billing routes are unchanged and share the same code.
2. **`expected_revision` stays optional on finalize.** A finalize without it logs a warning (`zoiko_billing.invoice.finalize_revision`) and is counted (`app/core/revision_metrics.py`, in-process, resets on restart). The Billing UI sends it everywhere it can (invoice detail, bulk finalize in the list). **Plan to make it mandatory:** after one full release in which the "without revision" share is near zero for every tenant integration, announce a date, make the field required on both finalize routes, and return 422 with a message that names the fix. The CTO confirms the date.
3. **Child-list routes answer 404** for another tenant's parent (`/billing/contracts/{id}/amendments`, `/billing/currency-pricing/by-product/{id}`, `/billing/customers/{id}/activity`). An owner's own parent with no children still answers 200 with an empty list. A client that treated a 200 as "parent exists" must now handle 404.
4. **Finalize is refused (400 `SELLER_ENTITY_MISSING`)** for an invoice with no seller entity when the organization has any GOVERNED seller. The refusal holds the finalize operation and the draft appears in the tax Exceptions list (owner: org admin). Legacy-regime organizations are unchanged.
5. **Governed numbering** (E02-MODEL): invoices and credit notes of a GOVERNED seller are numbered `SERIES/PERIOD/00001` per seller, series and period (default series `INV`, `IV` for India, `CN`; period = calendar year, or April to March for India). Legacy sellers and every existing number are untouched. Two governed sellers of one organization must use different series (the second is refused with a clear message, because the organization-wide number must stay unique). Settings: `GET/PUT /api/v1/tax/legal-entities/{id}/numbering` (org admin, audited); locked once the seller has drawn numbers; shows `PENDING_TAX_LEAD_CONFIRMATION` until the Tax Lead confirms the period rules.
6. **C04-T30 decision:** Billing keeps no ledger; the ZoikoSuite export and its reconciliation (per record type and currency) are the boundary.

### Extra checks for the rehearsal
- [ ] `alembic current` is `a4c6e8b0d2f3`; a downgrade and upgrade round trip on a staging copy succeeds (CI runs it).
- [ ] A governed seller issues two invoices and a credit note: numbers are consecutive per series and period; the number in the PDF matches.
- [ ] A legacy organization issues an invoice: its number follows the organization's own format.
- [ ] Another tenant's contract, product and customer ids answer 404 on the three child-list routes.
- [ ] Finalize of a seller-less draft in a governed organization is refused and listed in Exceptions.
- [ ] The finalize warning and counter move when a call has no `expected_revision`.
- [ ] Concurrent finalizes on one governed seller produce distinct numbers (CI `test_governed_numbering_pg.py` runs with `TAX_PG_RACE_COMMITS=1`).

### Open confirmations
- Tax Lead: the period rules per seller (calendar year, April to March) and the default series codes.
- CTO: the date `expected_revision` becomes mandatory; the 404 answer on child lists; the no-ledger boundary.
