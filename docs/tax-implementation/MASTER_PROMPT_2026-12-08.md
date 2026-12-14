# Master prompt: 8 December 2026

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-08.md (and replace
NEXT_MAJOR_TASKS.md with the updated version). Then, in a NEW Claude chat in
VS Code, paste only:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-08.md and
    docs/tax-implementation/NEXT_MAJOR_TASKS.md fully, then carry out the
    master prompt from start to finish without stopping between parts
    unless a STOP rule says so.

Before sending: close any backend/.env tab in the editor and check that no
".env" chip is attached above the message box.

---

## Rules (every part)

- Branch: only `tax/p0-gaps`. Never create a branch, never touch `main`,
  never open/merge a PR, never force-push or rebase.
- Database: localhost only. Never use the DATABASE_URL from `backend/.env`.
  Never open or read `backend/.env` values into chat, logs or files.
- Never touch production, the VM, GitHub secrets/settings, or run deploy
  workflows. Never generate, print or commit real keys. Stripe: test-mode
  shapes only, never live keys.
- Never commit `backend/.env`, `backend/evidence/privacy_control_report.json`,
  `specs/originals/`, or duplicate copies of docs.
- Specs are the source of truth: docs/tax-implementation/specs/01–05.
  Reuse existing modules and screens; no new architecture, no duplicate
  modules (spec 04 §7.1). Fail closed. Tenant-scoped everywhere.
- Never invent people's names, dates, credentials or "approved" status.
  Engineering can reach TESTED at most; APPROVED/LIVE need human sign-off.
- **Testing (new rule): do NOT run the full suite locally.** While working,
  run only the test files you created or changed (`pytest <files> -q`).
  The full suite runs in GitHub CI after the push. No polling loops that
  wait for chunked suites.
- One commit per part, clear message. Push `tax/p0-gaps` once at the end
  of each two parts (so work is safe if the chat stops), and at the end.
- After each part add 2–3 lines to `docs/tax-implementation/PROGRESS.md`
  (done / files / open items) so a new chat can resume.
- STOP and report if: a conflict touches someone else's migration; a
  change needs editing a migration already on main; anything needs
  production, secrets or a human decision you can't record as OPEN.

---

## Part 0: Finish yesterday (15 min max)

1. `git fetch origin`; `git checkout tax/p0-gaps`; `git status`.
2. Check yesterday's run finished: are Parts B (incident doc), C (graph
   check) and D (deploy pre-flight/rollback/smoke test) committed? Is the
   branch pushed (`git status -sb` shows not ahead)? If not pushed, push
   `tax/p0-gaps` now.
3. Stripe Connect fix: was it committed, or is it in `git stash list` as
   "wip stripe-connect sdk15 fix"? If stashed: `git stash pop`, run its
   test file + the two Stripe Connect tests; commit if they pass, otherwise
   leave uncommitted and say so. It feeds Part C.
4. Check the GitHub CI result of the latest pushed commit (`gh run list -b
   tax/p0-gaps -L 3`). If red: list failing tests, fix ones caused by our
   changes (targeted re-runs only), note pre-existing ones with evidence.
5. `git merge origin/main` (no rebase). Run `test_alembic_graph.py`.
6. Report the results in PROGRESS.md, then continue.

## Part A: Task 10 — Close-out register (docs only)

Do Task 10 from NEXT_MAJOR_TASKS.md exactly. This is the deliverable both
close-out documents demand and it tells us what is really left, so do it
carefully: one record per requirement across all five specs, owner ROLES
(no names), statuses OPEN/BLOCKED/IN_PROGRESS/TESTED (no APPROVED/LIVE
without sign-off evidence), the nine-item decisions register, blockers by
market (UK, AU, US, CA, EU, IN), and the three separate milestones.
Commit: `docs: consolidated close-out register (specs 01-05)`.

## Part B: Task 2 — Acceptance-matrix gaps (incl. close-out test IDs)

Do Task 2 from NEXT_MAJOR_TASKS.md, including the new part: add spec 05
P01–P14 / T01–T20 / S01–S05 / R01–R03 and spec 04 T01–T30 as rows, mapped to
existing tests where the behaviour is the same. Work in matrix order; close
PARTIAL rows that are pure engineering; build fixture slots + harness for
rows that need Tax-Lead-signed golden data and mark them NEEDS PEOPLE;
finish R3-14 cross-tenant tests for all non-tax billing endpoints that take
an id. Leave the P01–P14 payment rows to Part C.
Update CLOSEOUT_REGISTER statuses from the results.
One commit per matrix group. **Push after Part B.**

## Part C: Task 11 — Stripe Connect webhooks & payment lifecycle

Do Task 11 from NEXT_MAJOR_TASKS.md: inventory, close every control gap
with tests (P01–P14 + cross-tenant negatives), map them into the matrix and
register, and write STRIPE_SANDBOX_EVIDENCE.md (the test-mode runbook a
human will follow). No live keys, no calls to Stripe.
Commit: `feat(payments): Stripe Connect webhook/lifecycle controls P01-P14`.

## Part D: Task 12 — Operational readiness (only if the chat still has room)

Do Task 12 from NEXT_MAJOR_TASKS.md. If there is not enough room, skip it
and list it as not started.
Commit: `feat(ops): per-scope health metrics, alert thresholds, drills`.

## Part E: Push, CI and report

1. Frontend: `npm run build` only (frontend tests run in CI).
2. `git push origin tax/p0-gaps`; wait for CI; if red, fix ours with
   targeted re-runs and push again (max 2 rounds), else report.
3. Final report, short, in this order:
   - Part 0 findings (yesterday's push/CI, Stripe fix outcome).
   - Commits (hash + one line).
   - Close-out register: totals by status; blockers by market (one line
     each); top 10 engineering items remaining.
   - Acceptance matrix: before/after totals (PROVEN / PARTIAL / NEEDS
     PEOPLE / NEEDS VENDOR / NOT PROVEN).
   - Stripe P01–P14: status per test; what the human sandbox run needs.
   - CI result of the final commit (link), any pre-existing failures.
   - Parts not done and why.
   - Numbered decisions/actions needed from me or management.
