# Global Tax & Payments — plan for Friday 4 December 2026

Save as docs/tax-implementation/TOMORROW_PLAN.md.

Start only when BOTH checks are green:
- PR #174 (tax/p0-gaps): backend-tests and frontend-tests (after 3e9bdab)
- tax/deploy-keys: backend-tests (after commit fca03b2)
If either is red, do not start: send the failed step name and the
"short test summary info" lines first.

Known from 3 December:
- tax/deploy-keys passed CI's exact steps locally three ways (Python 3.13
  parallel and serial, Python 3.11 like CI, Postgres 16): 3087 passed,
  privacy controls 76 passed. The earlier red run was most likely the
  random-fragment encryption test, fixed in fca03b2.
- tax/p0-gaps: migration a7c9e1f3b5d8 cast fix and the StepUpModal race fix
  are in 3e9bdab. With the cast fix, all 22 migrations, the round trip, the
  76 Postgres-only tests and 4 race tests passed on Postgres 16.
- Local click-through (localhost, SQLite): the new screens appear. It showed
  UI problems in Org Admin, now items R3-6 to R3-8 below.

The day has two tracks. Track A is people (DevOps, Security, reviewers);
Track B is Claude in VS Code. They meet at step A4 and B3.

---------------------------------------------------------------------------

## Track A — people (in this order)

### A1. Prepare Release 1 (DevOps + Security, morning)
Release 1 = the Round 1 work already on main (PR #172): 14 migrations,
including in-place encryption of existing tax IDs.
- [ ] Generate the production key pair on a trusted machine (not in chat,
      not in CI logs):
        python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   -> TAX_IDENTIFIER_ENCRYPTION_KEY
        python -c "import secrets; print(secrets.token_urlsafe(32))"                              -> TAX_IDENTIFIER_HASH_KEY
      The encryption key must differ from MFA_ENCRYPTION_KEY and from both
      TAX_PROVIDER_* keys. Never reuse a value that has appeared in any chat.
- [ ] Store both in the vault, plus a second approved backup copy. If they
      are lost after the migration, encrypted tax IDs cannot be recovered.
      Never change them later.
- [ ] Put them where the deploy reads them: either GitHub secrets
      TAX_IDENTIFIER_ENCRYPTION_KEY / TAX_IDENTIFIER_HASH_KEY, or the
      production server's backend/.env.
- [ ] Confirm BILLING_SECRET_KEY is set on the production server.
- [ ] Generate a DIFFERENT pair for staging and store it as
      STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY / STAGING_TAX_IDENTIFIER_HASH_KEY.
- [ ] Choose at least two people for tenant_tax_approver (two, so one can
      cover for the other; not the same people who publish tax rules).
- [ ] Tell Rugvedh: his trial and plan-management changes (PR #171) go live
      in this deploy.
- [ ] Tell support: Super Admins no longer approve tenants' refunds,
      write-offs or credit notes (tenant Finance Approvers do).

### A2. Open and review the deploy-keys PR
- [ ] Open the PR: base main, compare tax/deploy-keys (description:
      docs/tax-implementation/PR_DEPLOY_KEYS.md, written by Claude in B1).
- [ ] One reviewer checks the two workflow files.
- [ ] Turn on branch protection for main (Settings -> Branches): require
      the backend-tests and frontend-tests checks to pass and 1 approving
      review before merging. From now on nobody can merge to production by
      accident.

### A3. Release 1 (merge = production deploy)
- [ ] Take a fresh production database backup (snapshot or pg_dump) and
      confirm it completed. Note its name/time in the release log.
- [ ] Merge the deploy-keys PR. This runs "Deploy Zoiko Billing" on main.
- [ ] Watch the deploy log: key pre-check passes, alembic reaches
      f6b8d0e2a4c7, services restart, the final health check passes.
- [ ] Post-deploy checks (checklist in docs/tax-implementation/
      RELEASE1_RUNBOOK.md, written by Claude in B1):
      /ready returns 200; an Org Admin can open Tax > Tax Governance; a
      registration number shows masked; a draft invoice gets a tax quote;
      existing invoices and payments open normally; a Stripe payment page
      opens; no error spike in the logs.
- [ ] Assign tenant_tax_approver to the chosen people (go-live runbook in
      FINAL_REPORT.md; the Platform Roles screen arrives with Release 2).
- [ ] If the deploy fails: do NOT retry blindly. Send the failing step and
      log lines. If the database was changed and the app is broken, the
      fallback is: restore the backup taken above and revert the merge on
      main (Claude prepares the exact steps in RELEASE1_RUNBOOK.md).

### A4. Staging rehearsal of Release 2 (after B3 is green)
- [ ] Confirm the staging VM and its secrets exist (backend/docs/
      TAX_PHASE6.md "What our admin must provision"), including the
      STAGING_TAX_IDENTIFIER_* pair.
- [ ] GitHub -> Actions -> "Deploy Zoiko Billing Staging" -> Run workflow
      from main with ref = tax/p0-gaps and seed_rehearsal = true.
- [ ] Run the checks in docs/tax-implementation/STAGING_REHEARSAL.md
      (written by Claude in B4), including the downgrade/upgrade of the
      high-risk migrations and the screen click-through.
- [ ] Record results in the same file.

### A5. Review of PR #174
- [ ] Reviewers use docs/tax-implementation/REVIEW_GUIDE.md (Claude, B5).
- [ ] Release 2 (merging PR #174) happens only after: staging rehearsal
      passed, review approved, a fresh production backup. Probably Monday.

### Also (not engineering)
Named Tax Lead; vendor contracts (AvaTax, India IRP provider, HMRC, ABN,
VIES, ZoikoSuite export); real seller registrations; G1-G8 signatories;
DevOps removes public access to pgAdmin at api.zoikobilling.com.

---------------------------------------------------------------------------

## Track B — paste into Claude in VS Code

You are continuing the Global Tax & Payments programme in the
zoiko-billing-platform repo. Read docs/tax-implementation/TOMORROW_PLAN.md
(this file), FINAL_REPORT.md, PROGRESS.md and MASTER_PROMPT.md first.

Rules for today:
- Never push to main and never merge a PR. Push only tax/p0-gaps,
  tax/deploy-keys and (at the end of the day, B7) tax/round3, and only where
  a step says so.
- Work continuously: do not stop after each item. Stop only for the reasons
  below or when a step says to.
- Never touch production, staging servers, GitHub secrets, real keys or any
  non-localhost database. You prepare documents and code; people run
  releases.
- Every code change ships with tests; run the affected tests; full suites
  with the Phase 2 method in MASTER_PROMPT.md (-n 2 on this laptop).
- Keep PROGRESS.md updated after each step. Stop and ask only for real
  secrets, remote systems, data-loss risk, or contradicting specs.
- Restore backend/evidence/privacy_control_report.json if tests regenerate it.

### B1. Release 1 documents (morning, before A2)
1. docs/tax-implementation/PR_DEPLOY_KEYS.md: PR description for
   tax/deploy-keys (what it changes, why, the "merging = Release 1"
   warning, the pre-merge and post-merge checklists from A1/A3).
2. docs/tax-implementation/RELEASE1_RUNBOOK.md:
   - pre-deploy checklist (A1);
   - what the deploy does, step by step (from deploy.yml on tax/deploy-keys);
   - post-deploy verification with exact URLs/screens and expected results;
   - assigning the first tenant_tax_approver (exact API call, placeholders
     only, no real IDs or tokens);
   - failure handling: how to read where it stopped; if migrations
     failed inside their transaction nothing changed; if the app is broken
     after migrations, restore-from-backup steps and how to revert the merge
     on main via a revert PR;
   - who to tell afterwards (support, Rugvedh, tenants if any change is
     visible).
Commit both files to tax/deploy-keys as "Release 1 runbook and PR
description" and push tax/deploy-keys.

### B2. Wait for Release 1 (A3)
Do nothing on main. If I paste deploy errors, diagnose from the log and
deploy.yml, and propose a fix as a new commit on a new branch; do not push
until I say so.

### B3. Bring PR #174 up to date (after Release 1 is merged)
1. git fetch origin; on tax/p0-gaps run: git merge origin/main
   (merge, not rebase; the branch is already pushed).
2. Resolve the FINAL_REPORT.md conflict: keep both the deploy-keys runbook
   sections and the Round 2 content; make the release plan say Release 1 is
   done (with the date) and Release 2 is next.
3. Check alembic still has one head (f1a3c5e7b9d2) and that Round 2's first
   migration still follows f6b8d0e2a4c7.
4. Run the full backend and frontend suites (Phase 2 method).
5. Commit the merge, push tax/p0-gaps, and report the CI result on PR #174.
   If CI is red, send me the failing step and "short test summary info".

### B4. Staging rehearsal pack (while CI runs)
Write docs/tax-implementation/STAGING_REHEARSAL.md for DevOps to follow:
- preconditions: staging secrets listed by name (no values), staging DB
  backup first;
- how to run "Deploy Zoiko Billing Staging" with ref tax/p0-gaps;
- migration checks on the staging server: alembic current before/after;
  then for each high-risk migration (d0f2b4c6e8a1, c9e1a3b5d7f0,
  f7a9c1e3b5d0, b4e6a8c0d2f3, f1a3c5e7b9d2): downgrade one step, confirm the
  data is intact (row counts, a sample tax ID decrypts, money values
  unchanged), upgrade again; list the exact commands;
- data checks: encrypted columns hold ciphertext; masked values in API;
  money columns keep 3 decimals for a KWD sample; revision triggers bump on
  a bulk update;
- a screen click-through for every new screen, per role (Super Admin:
  Platform Roles, Tenant Approvals incl. legal bases and e-invoice
  obligations, Compliance Dashboard, Certification & Release incl. flag
  modes and grandfather panel, Webhook Inbox; Org Admin: Tax Governance
  wording, Stripe Onboarding, Payout Reconciliation, Accounting Export;
  Billing: seller picker on invoices, India GSTIN/HSN/IRP status, debit
  notes, finalize 202/409). Note which Org Admin screens still show the
  pre-R3-6..R3-8 problems (internal export target names, ZoikoSuite offered
  while not connected, two Stripe screens) so reviewers know they are
  scheduled, not missed;
- a results table to fill in (pass/fail/notes) and the go/no-go rule.
Commit to tax/p0-gaps as "Staging rehearsal checklist" and push.

### B5. Review guide (afternoon)
Write docs/tax-implementation/REVIEW_GUIDE.md for reviewers of PR #174:
- reading order by risk: the 8 migrations (high-risk first), then
  approval routing (tenant_tax_approver, last-holder guard, MFA), then
  certification enforcement, then India/IRP/debit notes, then money, then UI;
- for each: the files, what to check, the tests that prove it, and the
  known limits (CI-only tests, audit mode, synthetic fixtures);
- the note that shared files were committed whole, so review the PR as a
  whole and merge it as a whole;
- the Release 2 pre-merge checklist.
Commit to tax/p0-gaps as "Review guide for PR #174" and push.

### B6. Round 3 — the main work of the day
B1 is quick (about an hour); B3, B4 and B5 are triggered by events during
the day. Between them, work through Round 3 continuously, without stopping
after each item, using the MASTER_PROMPT.md method (implement + targeted
tests per item, record in PROGRESS.md, one full verification at the end).
When an event needs B3/B4/B5, pause Round 3 at the end of the current item,
do that step, then resume.

Branch: a new local branch tax/round3 created from tax/p0-gaps. Each item
cites its spec section; read it first. Order = value and risk.

Group 1 — fixes found in local testing (Org Admin)
R3-6 Accounting Export screen (/organization-admin/accounting-export):
     readable target names ("ZoikoSuite", "JSON file download"), never the
     codes file_json / zoikosuite; ZoikoSuite shown "Not connected —
     available once your ZoikoSuite connection is set up" and disabled while
     no reviewed live transport exists for the organization (block before the
     run, never per record); JSON for tenants becomes a tenant-scoped,
     audit-logged file download instead of writing to ACCOUNTING_EXPORT_DIR
     (keep that sink for internal/ops use only); a period with zero records
     shows "Nothing to export for this period"; tests for each case.
R3-7 One place to connect Stripe: merge Org Admin "Stripe Onboarding" and
     Billing "Payments > Stripe Connect" (/billing/payments/stripe-connect)
     into one screen (Account Links with requirements status, seller entity
     picker, refresh, disconnect); one menu entry; redirect the old URL; no
     backend OAuth/Account Links logic changes.
R3-8 Org Admin navigation: Accounting Export, Stripe (merged) and Payout
     Reconciliation under a "Payments & Integrations" group, consistent with
     the existing sidebar; frontend tests per role.
R3-9 Local demo seed script backend/scripts/seed_local_demo.py that refuses
     to run unless the database URL is a local SQLite file or localhost:
     demo customers with tax data, GBP/INR/KWD invoices, a payment, credit and
     debit notes, pending tenant proposals (activation, regime, legal basis),
     the six tax_cert_enforce_* settings, and one local Super Admin per role
     (tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory
     with gates, auditor, reliability_operator). Document in README.md; test
     that it refuses non-local URLs.

Group 2 — open items from Round 2
R3-1 Admin screen to backfill unmatched certification scopes (seller entity
     and registration), audit-logged, platform_administrator + MFA. Required
     before any flag leaves audit mode.
R3-2 Encrypt and mask the tax number typed into billing configuration (same
     model as organizations.tax_no); plan the migration first and list it
     under "Migrations to review".
R3-3 Discount, pricing and product forms: input step and validation from the
     currency's decimals instead of 0.01; KWD and JPY tests.
R3-4 Only if categories.b4.hardening.test.jsx failed again in CI: raise that
     test's findBy timeout. Otherwise leave it.
R3-10 Hash-key rotation job (R2-7 was design only): dual-key read window
     using TAX_IDENTIFIER_HASH_KEY_PREVIOUS, a batch re-hash job that is
     resumable and idempotent, an audit entry per batch, and a runbook in
     FINAL_REPORT.md. Never logs plaintext.

Group 3 — close the Doc 03 acceptance matrices (verify first, then build)
For each item: check whether existing code and tests already prove it. If
yes, record the evidence (test names) in ACCEPTANCE_MATRIX.md (R3-16) and
move on. If not, build the missing behaviour and its test.
R3-11 Matrix A payments: P08 out-of-order webhook events processed by object
     state, P11 overpayment (unapplied credit, never silently kept or
     refunded), P14 no double tax when a Stripe automatic-tax setting is on
     (detect and block, or ignore Stripe's tax), P02 incomplete onboarding
     blocks payment links, P05 deauthorization stops new payment sessions.
R3-12 Matrix B tax: D03-T09 recurring invoices re-resolve tax facts at each
     tax point (GAP_MAP "Needs check"); D03-T01 UK reduced/zero/exempt and
     D03-T02 AU GST-free/input-taxed golden cases through the v2 packs (still
     unpublished; test with the pack loaded in tests only).
R3-13 Matrix C India/FX/corrections: D03-T11..T16 India cases against the fake
     IRP (intra/inter-state split, invalid GSTIN, invalid HSN, duplicate
     submit, timeout after accept, cancelled IRN -> credit/debit note) and
     D03-T17/T18 FX hold and 3-decimal currency through quote -> invoice ->
     credit.
R3-14 Matrix D security/release: R02 suspending a live scope blocks new
     documents but still allows credit notes, refunds and voids; S01 IDOR
     tests for every Round 2 endpoint (cross-tenant ids return 404, never
     data).

Group 4 — API and robustness from Doc 02 section 04 (GAP_MAP "Partial")
R3-15 Shared error envelope: {code, message (safe), correlation_id,
     retryable} with 409 / 422 / 503 mapping for the tax and finalize
     endpoints, without changing existing successful responses; contract
     tests; frontend shows the safe message and correlation id.

Group 5 — evidence and guides (no new features)
R3-16 docs/tax-implementation/ACCEPTANCE_MATRIX.md: every Doc 03 test (P01-P14,
     D03-T01-T20, S01-S05, R01-R03) and handoff test (ARCH-T01-T20) with
     status (PROVEN / PARTIAL / NOT PROVEN / NEEDS VENDOR / NEEDS PEOPLE),
     the test names that prove it, and what is missing. This is the G4
     (Engineering + QA) evidence pack.
R3-17 docs/tax-implementation/TENANT_TAX_GUIDE.md: a plain-language guide for
     tenants (Org Admin / Billing Admin): legal entities, registrations,
     activations, approval by Zoiko, product classification, customer tax
     evidence, regime switch, Exceptions, accounting export, Stripe,
     India e-invoicing; with the screen paths. No internal details.
R3-18 docs/tax-implementation/SUPER_ADMIN_TAX_GUIDE.md: the same for Zoiko's
     roles (tax_reviewer, tax_publisher, tenant_tax_approver,
     release_signatory, reliability_operator, platform_administrator): what
     each does, which screens, MFA, the last-holder rule, flag modes,
     grandfather exceptions.
R3-19 docs/tax-implementation/LEGACY_TAX_PHASE_OUT.md (was R3-5): a proposal
     for the Tax Lead on moving legacy manual tax into certified scopes.
R3-20 End-to-end browser checks with Playwright (frontend, against the local
     dev servers and the seed from R3-9): Org Admin sets up an entity,
     registration and activation; Tenant Tax Approver approves; Billing
     Admin issues a governed invoice and a credit note; an invoice blocked by
     a missing fact appears in Exceptions. Add axe accessibility checks on
     each new screen (closes the browser part of R2-13). Runs locally;
     document how to run it; do not add it to CI yet.

### B7. End of day: verify, commit, back up
1. Full verification of tax/round3 (Phase 2 of MASTER_PROMPT.md: backend
   with -n 2, frontend with the CI command), triage against tax/p0-gaps.
2. Refresh PROGRESS.md, GAP_MAP.md and FINAL_REPORT.md for Round 3.
3. Commit tax/round3 as one commit per item (file-level staging is fine;
   say so in the messages), check import app.main and a single alembic head
   after each.
4. Push tax/round3 to origin as a backup branch. Do NOT open a PR; Round 3
   goes into a PR only after PR #174 is merged.
5. Send the end-of-day report.

### End of day report (reply in this format)
- Release 1: status and verification results (from what I told you)
- PR #174: merged-with-main yes/no, CI result
- Documents written (paths) and commits pushed (hashes, branch)
- Round 3: each item DONE / PARTIAL / NOT STARTED, with test counts
- Acceptance matrix totals: PROVEN / PARTIAL / NOT PROVEN / NEEDS VENDOR /
  NEEDS PEOPLE
- Migrations added in Round 3 (to review)
- Blockers and decisions needed from me
