# Zoiko Billing — next major tasks (from 5 December 2026)

Save as docs/tax-implementation/NEXT_MAJOR_TASKS.md.

Order matters. Tasks 0 and 1 come first because production is affected and
the Round 3 branch cannot merge until its migration fork is fixed. After that,
run the tasks in the order below, one chat per task, starting every chat with:

    Follow docs/tax-implementation/MASTER_PROMPT.md rules. Today's task is
    "<task name>" in docs/tax-implementation/NEXT_MAJOR_TASKS.md.

Branch rule for every task: work only on the existing branch tax/p0-gaps
(bring it level with origin/main first with `git merge origin/main`). Never
create a branch, never touch main, never open or merge a PR, never force-push.
Analysis-only tasks write docs and change no code.

| # | Task | Type | Depends on | Rough effort (Claude time + review) |
|---|------|------|-----------|------|
| 0 | Production login incident | Read-only analysis | — | 1 h |
| 1 | Round 3 merge readiness (migration fork) | Code | — | 1–2 h |
| 2 | Close the acceptance-matrix gaps | Code + tests | 1 | 1–2 days |
| 3 | Certification enforcement rollout readiness | Code + docs | 1 | 1 day |
| 4 | Release safety: deploy pre-flight and smoke tests | CI/CD + docs | 1 | 0.5–1 day |
| 5 | Vendor readiness kits | Code + docs | 1 | 1 day |
| 6 | Architecture v2.0 gap map (billing beyond tax) | Read-only analysis | — | 0.5 day |
| 7 | Invoice approval workflow | Code | 6 + your approval | 2–3 days |
| 8 | ZoikoSuite connection | Code | ZoikoSuite team answers Q1–Q4 | 1–2 days |
| 9 | Live vendor integration (per vendor) | Code | contract + sandbox credentials | 1–2 days each |

Tasks 0 and 1 are written out in full below; run those first.

---

## Task 0 — Production org admin login incident (read-only analysis)

```
Task 0: find the most likely cause of the production login problem and
write it up. READ-ONLY: change no code, no commits except the one findings
doc. You have no access to production, the VM, GitHub secrets or the
production database, and must not try to get it.

Symptom (from the product owner, 5 Dec 2026): on app.zoikobilling.com,
Organization Admin users cannot log in / cannot get into their org. It
started on 5 December. It is not yet confirmed whether Super Admin login
still works. Production deploys on push to main via
.github/workflows/deploy.yml (git reset --hard -> pip install ->
alembic upgrade head -> systemctl restart zoiko-billing-backend). Deploys
ran on Thu 4 Dec ~18:43 IST and Fri 5 Dec ~14:40 and ~16:52 IST.

Steps:
1. git fetch origin. List every commit that reached origin/main between
   3 Dec and now (git log origin/main --since=2026-12-03 --stat), with
   PR numbers and authors. Note which touch: auth/login, MFA/step-up,
   dependencies.py (_get_org_gate), trial/subscription lifecycle,
   startup_guards.py, config.py, migrations, frontend login/route guards.
2. Check these hypotheses in the code on origin/main, in this order, and
   for each say SUPPORTED / RULED OUT / CANNOT TELL FROM CODE with file:line
   evidence:
   H1 Trial enforcement (PR #171): enforce_trial_lifecycle_for_org runs on
      every org request inside _get_org_gate in dependencies.py, and
      ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT defaults to True
      (backend/app/config.py ~line 396). Would existing prod orgs with no
      trial/subscription row, an expired trial, or null dates be
      suspended/blocked or raise an exception? What HTTP status and message
      would the org admin see? Would Super Admin be unaffected?
   H2 Startup guard: startup_guards.py requires TAX_IDENTIFIER_ENCRYPTION_KEY,
      TAX_IDENTIFIER_HASH_KEY and BILLING_SECRET_KEY in production. If one
      is missing the service fails to boot -> everyone fails (including
      Super Admin). If the key VALUE differs from the one used to encrypt
      existing rows -> decrypt errors only on endpoints that read tax ids
      (which ones run during org admin login / first dashboard load?).
   H3 Half-finished deploy: migration failed mid-way, or alembic has two
      heads (b4f2d6a8c1e3 vs b5d7f9a1c3e6 both on f1a3c5e7b9d2 — check
      whether both are on main or only one). What does deploy.yml do if
      alembic upgrade fails — does it still restart on old code/new code?
   H4 Anything else you find in step 1 (frontend route guard, token/claims
      change, CORS, role checks for org_admin).
3. Rank the hypotheses by likelihood with reasons.
4. Write the exact READ-ONLY commands DevOps should run on the server to
   confirm (no edits): systemctl status zoiko-billing-backend;
   journalctl -u zoiko-billing-backend --since "2026-12-05" | tail -300;
   cd /var/www/zoiko-billing-backend/app/backend && alembic current &&
   alembic heads; git log -1 --oneline; plus env-var PRESENCE checks that
   print only SET/MISSING, never the value. And what to look for in the
   browser Network tab (the failing request, its status and JSON body).
5. Write the safe mitigation for each confirmed cause, smallest first
   (e.g. H1: set ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT=false in the prod env
   and restart — must be agreed with Rugvedh who owns PR #171), and the
   proper code fix as a follow-up (do NOT implement it).
6. Save as docs/tax-implementation/INCIDENT_2026-12-05_ORG_ADMIN_LOGIN.md
   and commit only that file on tax/p0-gaps. Do not push to main.

Final report: commits on main since 3 Dec (one line each), hypothesis table,
top cause, the DevOps commands, the mitigation, and what you still need
from a human.
```

---

## Task 1 — Round 3 merge readiness (migration fork)

```
Task 1: make tax/p0-gaps mergeable with main and stop migration forks
from happening again.

Background: Rugvedh's migration on main was renamed to revision
b4f2d6a8c1e3 (down_revision f1a3c5e7b9d2). Our Round 3 migration
b5d7f9a1c3e6 on tax/p0-gaps also has down_revision f1a3c5e7b9d2, so after
merging main there are TWO alembic heads, and deploy.yml's
`alembic upgrade head` would fail on production.

Steps:
1. git fetch origin; on tax/p0-gaps run git merge origin/main (no rebase,
   no force-push). Resolve conflicts keeping both sides' intent; list
   every conflict and how you resolved it.
2. Run alembic heads and alembic history | head -20. Confirm the fork.
3. Re-parent OUR migration: in b5d7f9a1c3e6 set
   down_revision = "b4f2d6a8c1e3". Do NOT edit Rugvedh's migration or any
   migration already on main. Check the upgrade/downgrade bodies don't
   depend on the old order (same tables/columns touched?).
4. Add backend/tests/test_alembic_graph.py that loads the alembic
   ScriptDirectory and asserts: exactly one head; no duplicate revision
   ids; every down_revision exists; no two migrations share a
   down_revision unless it is an explicit merge migration. Make it run in
   the normal suite (SQLite is fine — it reads files, not a DB).
5. Migration round trip on local Postgres only (localhost, never the URL
   in backend/.env): alembic upgrade head -> downgrade a7c4e1b9d3f0 ->
   upgrade head. Then the PG-only and race tests with TAX_PG_TEST_URL set
   to the local DB, TAX_PG_TESTS_REQUIRED=1, TAX_PG_RACE_COMMITS=1.
6. Run the full suite ONCE at the end:
   pytest -n 2 --dist loadfile --timeout 300 --junitxml=reports/junit.xml
   plus the frontend build/tests.
7. Commit on tax/p0-gaps with a clear message and push tax/p0-gaps only.
   Never push to main, never open/merge a PR.

Final report: merge conflicts and resolutions, alembic heads output
before/after, round-trip result, test counts (passed/failed/skipped),
commit hashes, CI status link for the pushed commit.
```

---

## Task 2 — Close the acceptance-matrix gaps

```
Task: close the gaps in docs/tax-implementation/ACCEPTANCE_MATRIX.md.
Today it has 40 PROVEN, 19 PARTIAL, 1 NOT PROVEN (T12, needs Tax Lead rules),
1 NEEDS VENDOR, 1 NEEDS PEOPLE.

For every PARTIAL row, in the matrix order (Matrix A payments, B tax facts,
C India/FX/corrections, D security/release, then handoff ARCH-T rows):
1. Read the spec text for that test (specs/03 for P/D03-T/S/R rows,
   specs/01 section 13.1 for ARCH-T rows) and the row's "what is missing".
2. If missing behaviour is code: build it, fail-closed, tenant-scoped, with
   tests that prove exactly the spec's wording. If it is only a missing test:
   write the test.
3. If it truly needs a vendor, real credentials, a Tax Lead rule or a person,
   change the row to NEEDS VENDOR / NEEDS PEOPLE with the exact input needed
   and who owns it. Never fake it with a fixture presented as real.
4. Update the row to PROVEN with the test names, or explain why not.
Also finish R3-14: enumerate every non-tax billing endpoint that takes an id
(invoices, payments, customers, products, subscriptions, credit notes,
quotes, contracts, dunning, reports) and add cross-tenant tests: another
tenant's id must return 404 with no data and no existence signal.
At the end: full verification (MASTER_PROMPT Phase 2), matrix totals in
FINAL_REPORT.md, one commit per matrix group, push tax/p0-gaps.
Report: before/after totals, rows still not PROVEN and what each needs.
```

---

## Task 3 — Certification enforcement rollout readiness

```
Task: make it safe for operations to move the six certification flags
(PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING)
from audit to enforce, one at a time, later. Do NOT change any flag's mode.
Build:
1. "Would have blocked" report: a Super Admin screen (Certification & Release,
   read-only for release_signatory, tax_publisher, auditor) showing, per flag
   and per day, how many requests audit mode would have blocked, grouped by
   reason and by tenant (tenant name and counts only, no customer data).
   Backend: aggregate from the existing audit records; add an index if
   needed (migration planned and reviewed first).
2. Grandfathering preparation: an admin action (platform_administrator,
   MFA, audited, dry-run by default) that proposes GRANDFATHERED scopes for
   tenants that are live today (from the inventory script's output format),
   showing exactly what it would create; creating them still needs the two
   signatures defined in CERT_FLAG_ENFORCEMENT_PLAN.md.
3. docs/tax-implementation/FLAG_ROLLOUT_RUNBOOK.md: per flag, the
   entry criteria (zero unexpected would-blocks for N days, grandfathered
   scopes signed, owners informed), how to switch to enforce, what to watch
   in the first hour and first day, and how to switch back.
Tests: report counts match audit records; tenant isolation; the dry-run
creates nothing; non-admins refused. Full verification, commits, push.
```

---

## Task 4 — Release safety: deploy pre-flight and smoke tests

```
Task: stop broken deploys before they reach production. Three merges on
3-4 December each deployed to production automatically; one introduced a
duplicate migration ID. Change .github/workflows (ci.yml, deploy.yml,
deploy-staging.yml) and add docs; do not touch production or secrets.
1. CI: run backend/tests/test_alembic_graph.py (from Task 1) as an early,
   fast step so a migration fork fails the PR in seconds.
2. deploy.yml pre-flight, before git reset on the server: refuse to deploy if
   the commit's CI did not pass, if alembic has more than one head, or if the
   required secrets are missing (names only, never values). Print a clear
   reason.
3. deploy.yml post-deploy smoke test after the service restart: /ready, a
   login as a dedicated smoke-test user from secrets (names only), one
   Super Admin page and one Org Admin page returning 200; on failure, mark
   the deploy failed and print where to look (do not auto-rollback data).
4. docs/tax-implementation/RELEASE_PROCESS.md: branch protection settings to
   enable on main (required checks, 1 review, no direct pushes), the release
   checklist, migration coordination rules between developers (generate IDs
   with `alembic revision`, re-parent onto the latest head before merging,
   never edit a migration already in production), and who to call.
Test the workflow logic with the repo's existing workflow tests (add tests
for the new pre-flight script). Commit, push tax/p0-gaps.
```

---

## Task 5 — Vendor readiness kits

```
Task: make each external vendor quick to switch on once its contract and
sandbox credentials arrive, without needing them now. Vendors: AvaTax,
Vertex, Stripe Tax (comparator), India IRP provider (ClearTax or Masters
India), HMRC VAT API, ABN Lookup, VIES, ZoikoSuite.
For each vendor:
1. A contract test suite that runs against the fake today and against the
   real sandbox when VENDOR_SANDBOX=1 and the credentials are present
   (skipped otherwise, never failing CI): the same assertions both ways.
2. A recorder: when run against the sandbox, it saves real replies as
   fixtures (secrets and personal data redacted) to replace the synthetic
   ones, with a checklist of scenarios to record (success, invalid input,
   duplicate, timeout, outage).
3. docs/tax-implementation/vendors/<VENDOR>.md: what to request from the
   vendor (account type, sandbox, keys, IP allow-list, data-processing
   terms), which secret names to create (names only), the switch to turn on,
   the go-live checks, and the owner.
Do not add real credentials or call any vendor. Tests: the contract suites
pass against the fakes; sandbox mode is skipped cleanly without
credentials. Commit, push tax/p0-gaps.
```

---

## Task 6 — Architecture v2.0 gap map (billing beyond tax)

```
Task (analysis only, no code changes): compare the Zoiko Billing Back-End
Architecture v2.0 with the code on origin/main, the same way GAP_MAP.md did
for tax. Source: the architecture document (I will paste or attach it if it
is not in the repo; ask me). Cover every module and rule it names:
customer billing accounts and billing profiles, contracts, price books and
price versioning, usage/metered billing and rating, invoice lifecycle
(Draft -> Validation -> Approval -> Final), approval rules and limits,
maker-checker, credit notes / adjustments / reversals, dunning and
collections, payments via ZoikoPay, accounting export to ZoikoSuite,
integrations (Zoiko Projects milestones, Inventory), AI limits, security and
audit. For each requirement: repo evidence (file/line), status (DONE /
PARTIAL / MISSING / OPEN-needs decision), and the effort to close.
Write docs/billing-architecture/ARCH_V2_GAP_MAP.md with a summary, the
tables, and a prioritized backlog (P0/P1/P2). Highlight conflicts between the
architecture and current reality (for example ZoikoPay vs Stripe Connect).
Commit the document only, push tax/p0-gaps. Report the summary.
```

---

## Task 7 — Invoice approval workflow (only after Task 6 and my approval)

```
Task: implement the invoice lifecycle from the Architecture v2.0 if Task 6
confirmed it is missing: Draft -> Validation -> Pending approval -> Approved
-> Final (issued), with rejection back to Draft. Read ARCH_V2_GAP_MAP.md and
the architecture's approval rules first, then show me a design (states,
who can approve, thresholds, interaction with governed tax quotes,
finalize operations, revision checks, credit notes, recurring invoices,
existing invoices' migration) and STOP for my approval.
After approval: implement with maker-checker (approver != creator), MFA where
the architecture requires it, audit entries, tenant isolation, a setting to
turn approval on per organization (default off, so current tenants are not
disrupted), screens for approvers, and tests for every transition and every
refusal. Migration planned first with downgrade. Full verification, commits,
push tax/p0-gaps.
```

---

## Task 8 — ZoikoSuite connection (when the ZoikoSuite team has answered)

```
Task: build the real ZoikoSuite connection using the answers recorded in the
ZoikoSuite review document (questions 1-4 at least) and the API spec and
sandbox the ZoikoSuite team provided. Replace the placeholder entry format
with the real one, add the tenant-to-ZoikoSuite-company link and the
connection screen (per the agreed authentication model), implement the
transport with retries and per-record results, record real sandbox replies
as fixtures, and keep the connection switched off in production until the
go-live checks in the review document pass. Tests against the fake and,
with credentials, the sandbox. Commit, push tax/p0-gaps.
```

---

## Task 9 — Live vendor integration (one vendor per run)

```
Task: switch <VENDOR> from fake to its real sandbox using
docs/tax-implementation/vendors/<VENDOR>.md. Credentials are now in the
secret store under the names listed there (never print them). Run the
contract suite against the sandbox, record real replies with the recorder,
replace synthetic fixtures, fix every difference between fake and real
behaviour, and update ACCEPTANCE_MATRIX.md rows that depended on this vendor.
Keep the production switch off. Commit, push tax/p0-gaps, and list what the
go-live checks still need from people.
```
