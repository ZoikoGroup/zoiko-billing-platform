# Master prompt: 8 December 2026 — afternoon

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-08_PM.md. In a NEW
chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-08_PM.md,
    MASTER_PROMPT_2026-12-08.md (Rules section) and NEXT_MAJOR_TASKS.md
    fully, then carry out this afternoon prompt from start to finish
    without stopping between parts unless a STOP rule says so.

All Rules from MASTER_PROMPT_2026-12-08.md apply unchanged (tax/p0-gaps
only, never main, localhost DB only, never read backend/.env, no secrets,
no full local suite — targeted tests only, CI is the full run, PROGRESS.md
after each part, STOP rules). Do not touch the two old stashes
(feature/global-tax, nikhil).

Status at 13:10: morning Parts 0–D done and pushed (last 30f4c96).
Register 210 records: TESTED 117 / IN_PROGRESS 40 / BLOCKED 36 / OPEN 17.
Matrix: PROVEN 48 / PARTIAL 4 / NEEDS PEOPLE 3 / NEEDS VENDOR 6 /
NOT PROVEN 1.

---

## Part 0: Level with main + CI check

1. `git fetch origin`; `git merge origin/main` (no rebase; STOP on
   conflicts in someone else's migrations). Run `test_alembic_graph.py`
   (exactly one head) and the test files for any area the merge touched.
2. CI: `gh` is not installed. If the user has pasted the result of CI for
   30f4c96 into the chat, use it; otherwise state "CI unknown" and carry on
   — the push at the end of Part B will be checked by the user.

Commit (merge commit). Push.

## Part A: Finish the open engineering items of Tasks 11 and 12

1. Task 12 metrics not done yet: provider latency and verification-outage
   metrics per scope (same pattern as the existing ones; thresholds
   provisional, no invented numbers). Tests.
2. Reconciliation period close: implement the spec 05 rule as a
   maker-checker action — a period with unresolved financial
   discrepancies cannot close unless a second authorised user records a
   documented, audited override (MFA). Default: blocked. Tests for block,
   override, same-user refused, cross-tenant refused. Mark the register
   row TESTED; the business policy decision stays OPEN for Finance.
3. P13: build the balance-transaction / fee / payout reconciliation logic
   against test-mode-shaped fixtures (clearly labelled synthetic), so only
   the real sandbox data is missing. Keep the row NEEDS VENDOR with the
   exact evidence needed.

Commit: `feat(ops,payments): latency/verification metrics, period-close maker-checker, P13 reconciliation`.

## Part B: Task 13 — Market capability registry + tax reporting screens

Do Task 13 from NEXT_MAJOR_TASKS.md. Check what exists first and extend it
(no duplicate modules). Seed all countries as "catalogued" only.
Reporting: tax liabilities by seller / authority / currency / period,
failed calculation queue, effective rule history, export evidence;
tenant-scoped; tax shown as liability not revenue.
Commits per sub-part. **Push after Part B.**

## Part C: Task 3 — Certification enforcement rollout readiness

Do Task 3 from NEXT_MAJOR_TASKS.md. Do NOT change any flag's mode.
Commit: `feat(cert): would-have-blocked report, grandfathering dry-run, flag rollout runbook`.

## Part D: India items not built (only if room)

From the register: India export / SEZ relief and OIDAR are not built.
Build the engine paths fail-closed with the fixture slots used in
Part B of the morning (Tax-Lead-signed golden data drops in later): export
of services needs evidence (LUT/bond, foreign currency receipt) or the
invoice is held; SEZ supply needs SEZ unit evidence; OIDAR B2C to
unregistered Indian buyers routes to the OIDAR regime. Rows stay NEEDS
PEOPLE until signed fixtures exist. If no room, list as not started.

## Part E: Refresh docs, push, report

1. Regenerate CLOSEOUT_REGISTER.md narrative text (not just totals):
   blockers by market, Task 11/12 status, Part B items — must match the
   rows. Update ACCEPTANCE_MATRIX totals, PROGRESS.md and the status
   column of NEXT_MAJOR_TASKS.md.
2. `npm run build`. Push `tax/p0-gaps`.
3. Final report: commits; register totals before/after; matrix totals
   before/after; what Task 13 and Task 3 added (screens + who can see
   them); parts not done; numbered actions for people. Remind the user to
   check the CI result on the Actions page for the final commit.
