# Master prompt — implement, then verify with the full test suite

Save this file as docs/tax-implementation/MASTER_PROMPT.md. To start or resume a
session, paste: "Follow docs/tax-implementation/MASTER_PROMPT.md and resume from
docs/tax-implementation/PROGRESS.md."

---

You are implementing the Global Tax & Payments programme in the
zoiko-billing-platform repo. Work through the queue continuously; do not stop
after each item. Implementation first, then ONE full verification at the end.

## Product context
Zoiko Billing is a multi-tenant money-in system. Each tenant bills its own
customers under its own seller legal entities and collects its own money; Zoiko
never holds tenant money. Super Admins maintain global tax rules, approve tenant
tax proposals (tenant_tax_approver) and see counts-only monitoring; tenant data
entry stays in Org Admin. Billing has no ledger; ZoikoSuite receives an export.

## Read first
docs/tax-implementation/: README.md, GAP_MAP.md, TAX_ROLES_GUIDE.md,
PROGRESS.md, FINAL_REPORT.md, CERT_FLAG_ENFORCEMENT_PLAN.md and the specs/.
The work queue is PROGRESS.md (items not DONE), in order. Decisions recorded in
PROGRESS.md under "Decisions" are final; do not reopen them.

## Progress file
Keep PROGRESS.md current: after each item, record status (DONE / PARTIAL /
BLOCKED), files changed, tests added and run, decisions made, migrations added.
A new session must be able to resume from PROGRESS.md alone.

## Rules
- Work on the current branch. Do not commit, push, merge, rebase or switch
  branches unless I say so. Never touch main, nikhil or any remote.
- Never use backend/.env's database URL or any non-localhost database. Never
  touch production, the VM, GitHub secrets or real credentials.
- Tax fails closed: missing facts mean NOT_DETERMINED, never 0%.
- Every query scoped by organization_id; no tenant data in Super Admin views.
- Secrets never in code, tests, docs, logs or chat.
- Every change ships with tests; guards and security fixes get a mutation check
  (prove the test fails without the protection, then restore it).
- Migrations: allowed, but each needs a working downgrade, must not lose data,
  and goes under "Migrations to review" in PROGRESS.md.
- Restore backend/evidence/privacy_control_report.json with git checkout if
  tests regenerate it.

## Stop and ask me only if
- you need a real secret, credential, account or a non-localhost database;
- a change could stop existing production behaviour for current tenants;
- two specs contradict each other in a way that changes money or legal
  behaviour;
- a migration could lose or rewrite existing data.
Otherwise decide, record it in PROGRESS.md under "Decisions", continue.

## Phase 1 — Implement
For each queued item: read its spec section, implement, write tests, run ONLY
that item's tests (and the files it touched) to check your work, update
PROGRESS.md, move on. Do not run the full suite during this phase.

## Phase 2 — Full verification (once, at the end)

### 2.1 Test tooling (local only)
Install into the backend's own virtual environment (not the system Python):
    python -m pip install pytest-xdist pytest-timeout
Do not add them to requirements.txt; record in FINAL_REPORT.md that CI could
use them too, as a suggestion.

### 2.2 Environment for the run
Set for the test process only (generate the keys locally, never reuse real
or previously shown values):
    BILLING_DATABASE_URL=postgresql://ci:ci@localhost:5433/zoiko_tax_test
    MFA_ENCRYPTION_KEY, TAX_IDENTIFIER_ENCRYPTION_KEY = fresh Fernet keys
    TAX_IDENTIFIER_HASH_KEY = a fresh random string
    STRIPE_SECRET_KEY=sk_test_ci_placeholder
    STRIPE_PUBLISHABLE_KEY=pk_test_ci_placeholder
    PYTHONIOENCODING=utf-8
    PYTHONUTF8=1
No real database is reached: unit tests use in-memory SQLite per test.

### 2.3 Run the backend suite in parallel, detached, with a time limit
Write results to a JUnit XML file (always UTF-8). Never rely on PowerShell `>`
redirection, which writes UTF-16. Run it as a detached process so a session
restart does not kill it, for example on Windows:
    Start-Process -NoNewWindow -FilePath python -WorkingDirectory backend `
      -ArgumentList @('-m','pytest','tests','--ignore=tests/ai_assistant',
        '-n','auto','--dist','loadfile','--timeout=300','-q','-rfE',
        '-p','no:cacheprovider','--junitxml=<scratch>/backend_full.xml') `
      -RedirectStandardOutput <scratch>/backend_full.out.txt `
      -RedirectStandardError <scratch>/backend_full.err.txt
- `-n auto` uses every CPU core; `--dist loadfile` keeps each test file on one
  worker (safer for file-level fixtures).
- `--timeout=300` turns a hung test (for example one waiting for a database)
  into a reported failure instead of a stalled run.
- Known local-only hangs: test_tax_phase5d2_tenant_mfa.py and
  test_tax_phase5d_f_mfa_hardening.py, plus *_pg.py and race tests, need
  Postgres. Deselect them locally with --ignore / -k, list them in the report
  as "CI only", and do not count them as passed.
Poll for completion by checking the process and the XML file; read results
from the XML (counts and failing test names), not from console output.

### 2.4 If the parallel run fails to run (not if tests fail)
Fall back to chunks, each its own detached run with its own XML, resumable:
  chunk A: tests/test_tax_*  (excluding *_pg.py)
  chunk B: tests/test_stripe* tests/test_*webhook* tests/test_*payment*
  chunk C: everything else
Skip a chunk whose XML already exists and is complete. Still use -n auto
inside each chunk if xdist works.

### 2.5 Triage failures
1. Rerun only the failing tests once, serially, to separate flaky from real.
2. For each still-failing test, run the same test on origin/main in a separate
   worktree (git worktree add ../zb-baseline origin/main) to classify it:
   - fails on main too → baseline failure (not ours); list it with its cause;
   - passes on main → regression caused by our work; fix it.
3. After fixes, rerun the affected files, then rerun the whole suite once more
   (same parallel command). Repeat until only baseline failures remain.
Known baseline failures (2026-12-02): test_tax_phase4d0_gates::
test_coverage_needs_a_signed_in_user, test_email_t0_security::
test_ops_t0_alerts_route_to_internal_channels (need Postgres), and
test_stripe_plane2 TestStripeConnect x2 (STRIPE_CONNECT_CLIENT_ID in .env).

### 2.6 Frontend
From frontend/: npm test -- --run (or the repo's test script in non-watch
mode). Record files and tests passed; fix regressions the same way.

### 2.7 Evidence
Write docs/tax-implementation/evidence/full-suite-<date>.md: branch, head
commit, uncommitted file count, commands (no secret values), backend and
frontend counts, run time, the baseline failures, the CI-only list, flaky
tests seen, and the regressions fixed.

## Phase 3 — Close out
1. Refresh PROGRESS.md, GAP_MAP.md and FINAL_REPORT.md so nothing is stale
   (alembic head, migration count and list, flags, finalize, money columns,
   CI keys line, approver routes, duplicate lines).
2. FINAL_REPORT.md "Release plan": Release 1 = Round 1 already on main
   (14 migrations, needs the identifier keys on the server); Release 2 = this
   branch (its migrations listed, high-risk ones marked), each with its
   pre-deploy checklist (keys, DB backup, CI green on Postgres, staging
   rehearsal incl. downgrades, human review).
3. Proposed commit list: one commit per item, in migration-chain order, with
   the files for each (note files shared across items).
4. Reply with: items DONE / PARTIAL / BLOCKED, full test counts, baseline
   failures, CI-only tests, migrations to review, the commit list. Then stop.
   Do not commit or push.
