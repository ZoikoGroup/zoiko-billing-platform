# Master prompt: 7–8 December 2026

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-07.md. Then, in a NEW
Claude chat in VS Code, paste only:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-07.md and
    docs/tax-implementation/NEXT_MAJOR_TASKS.md fully, then carry out the
    master prompt from start to finish without stopping between parts
    unless a STOP rule below says so.

---

## Rules (apply to every part)

- Branch: work only on the existing branch `tax/p0-gaps`. Never create a
  branch, never checkout/commit/push/merge `main`, never open or merge a
  PR, never force-push, never rebase.
- Database: localhost Postgres only. Never use the DATABASE_URL in
  `backend/.env`, never connect to any remote or production database.
- Production: never touch the VM, production, GitHub secrets/settings, or
  run deploy workflows.
- Secrets: never generate, print, log, commit or copy real keys. Never read
  key values out of `backend/.env` into chat or files. Tests use their own
  throwaway test keys.
- Never commit `backend/.env`, `backend/evidence/privacy_control_report.json`,
  `specs/originals/`, or any `NEXT_MAJOR_TASKS (1).md`-style duplicate.
- Testing: do NOT run the full suite after each part. Run only the specific
  test files you touched while working. Run the FULL suite ONCE at the end
  (Part F).
- Commits: one commit per part, clear message, on `tax/p0-gaps`. Push
  `tax/p0-gaps` only, once, at the end (Part G).
- STOP and report (don't guess) if: a merge conflict touches migrations
  written by someone else; a change would need editing a migration that is
  already on `main`; anything requires production access or secrets.
- Keep `docs/tax-implementation/PROGRESS.md` updated after each part (two or
  three lines: done / changed files / open items) so work can resume in a
  new chat if this one gets too long.

## Decisions already made (7 Dec, 14:30)

- Part A was done: `tax/p0-gaps` fast-forwarded to `origin/main` (`4461a18`,
  PR #180), no conflicts. Continue from the uncommitted-files decision:
- Uncommitted Stripe Connect fix
  (`backend/app/modules/billing/services/stripe_connect_service.py`,
  `frontend/src/modules/billing/payments/stripe-connect-callback.jsx`,
  `backend/tests/test_stripe_connect_callback_sdk15.py`): run
  `test_stripe_connect_callback_sdk15.py` plus the two Stripe Connect tests
  that fail on main. If they pass, commit the three files as their own
  commit: `fix(stripe-connect): handle stripe-python 15 non-dict OAuth
  responses`. If they fail, do not commit: `git stash push -u -m "wip
  stripe-connect sdk15 fix"` for those three files only, continue, and
  `git stash pop` at the very end (after the push), leaving them
  uncommitted. Report which happened.
- Commit this master prompt file with the Part B docs commit.

---

## Part A: Get level with main

1. `git fetch origin`, `git checkout tax/p0-gaps`, `git status` must be clean
   (stash nothing silently; if dirty, list the files and STOP).
2. `git merge origin/main` (no rebase). Resolve conflicts keeping both sides'
   intent; list every conflict and its resolution. If a conflict is in a
   migration file not written on this branch → STOP.
3. Make sure `docs/tax-implementation/NEXT_MAJOR_TASKS.md` is the latest
   version (it contains full "Task 0" and "Task 1" sections) and that no
   duplicate copies exist elsewhere in `docs/`.

## Part B: Close the incident doc (Task 0 follow-up, docs only)

The production incident is RESOLVED (7 Dec 2026). Update
`docs/tax-implementation/INCIDENT_2026-12-05_ORG_ADMIN_LOGIN.md` (rename it
to `INCIDENT_2026-12-04_ORG_ADMIN_LOGIN.md` since the deploys were on
Thu 3 / Fri 4 Dec; keep a one-line note of the old name):

- Status: RESOLVED.
- Confirmed root cause: deploy.yml ran `git reset --hard` to the new code,
  then the key check
  `validate_keys_at_startup` raised
  `IdentifierKeyError: TAX_IDENTIFIER_ENCRYPTION_KEY is not set` and the
  job exited 1 before `alembic upgrade head` and the restart. The old
  process kept serving; a later restart loaded the new code against the
  un-migrated database (missing organizations.tax_no_hash / tax_no_last4),
  so every user with an organization failed at login while Super Admin
  worked.
- Fix: new production-only keys were created and added as GitHub Actions
  secrets (values never shared), DB backup taken, the deploy re-run, green.
- Timeline in IST: 3 Dec 08:23 (#172), 18:43 (#174); 4 Dec 14:40 (#173),
  16:52 (#176); 5 Dec reported; 7 Dec fixed.
- Lessons → Part D: checks must run BEFORE the code is replaced; smoke
  test after restart; branch protection on main; production keys must be
  backed up in a vault with two people having access.
- Never include any key value.

Commit: `docs: close org admin login incident (root cause: missing tax key at deploy)`.

## Part C: Task 1: migration graph check (fork already fixed)

The fork was already fixed in `0479017`: `b5d7f9a1c3e6` is now parented on
`c5e7a9b1d3f4` (main's head moved). Do NOT re-parent again. On the merged
code: run `backend/tests/test_alembic_graph.py`, record `alembic heads`
(must be exactly one head) and `alembic history | head -15`. The Postgres
round trip and the PG-only/race tests stay CI-only (no Postgres on this
machine; do not install one). In Part G, confirm the CI PG jobs ran on the
pushed commit and report their result.

No commit needed unless something had to change.

## Part D: Task 4: release safety (deploy pre-flight + smoke test)

Do Task 4 from NEXT_MAJOR_TASKS.md, and make sure it covers the 4 Dec
lesson explicitly. In `.github/workflows/deploy.yml` (and the same pattern
in `deploy-staging.yml`):

1. Pre-flight BEFORE any change on the server (before `git reset --hard`):
   - required secrets present and non-empty (check presence only, print
     SET/MISSING, never values): TAX_IDENTIFIER_ENCRYPTION_KEY,
     TAX_IDENTIFIER_HASH_KEY, BILLING_SECRET_KEY and anything else
     startup_guards.py requires; Fernet format check of the encryption key
     without printing it;
   - the commit being deployed has a green CI run (use the GitHub API via
     the workflow's GITHUB_TOKEN; fail closed if unknown);
   - `alembic heads` on the NEW code (checked out in a temp dir on the
     runner, not on the server) returns exactly one head.
   If any check fails → exit before touching the server; production stays
   100% on the old version.
2. On the server: back up the current commit hash; reset; pip install;
   `alembic upgrade head`; restart. If migrate or restart fails → print
   clear instructions and do NOT leave new code running against an old DB
   (either roll the files back to the saved commit and restart, or keep the
   old process; choose the safest and document why).
3. Smoke test after restart: `/health` (or equivalent) returns 200 and the
   app reports the expected alembic revision; one unauthenticated call to
   the login endpoint returns the expected 4xx (not 5xx). Fail the job
   loudly if not.
4. Docs: update `docs/tax-implementation/RELEASE_RUNBOOK.md` with the new
   flow, what each failure means and what to do, the branch-protection
   settings the repo admin must turn on for `main` (PR required, green CI,
   1 approval), and the rule "secrets are only set in GitHub Actions
   secrets, never hand-edited in the VM .env".
5. Tests: add tests for any new Python helper (e.g. a pre-flight script
   under `backend/scripts/`), and validate workflow YAML syntax (actionlint
   if available, otherwise a YAML parse test).

Do NOT run the workflows. Do NOT edit GitHub settings or secrets.

Commit: `ci(deploy): pre-flight checks before code reset, safe rollback, post-deploy smoke test`.

## Part E: SKIPPED

Task 6 (Architecture v2.0 gap map) is skipped: the architecture document is
not available. List it as "not started: needs the architecture document".

## Part F: One full test run

From `backend/`:

    pytest -n 2 --dist loadfile --timeout 300 --junitxml=reports/junit.xml -q

plus the frontend: `npm ci` (if needed), `npm run build`, `npm test` (or
the project's test script). If something fails: fix it if it is caused by
this work (new commit), re-run ONLY the failing files, then re-run the
full suite once more. If a failure is pre-existing on origin/main, do not
fix it: list it in the report with evidence (`git stash`-free: check it
fails on origin/main in a temporary worktree).

## Part G: Push and report

1. `git push origin tax/p0-gaps` (only this branch).
2. Wait for CI on the pushed commit; report its result.
3. Final report, short and in this order:
   - Commits (hash + one line each).
   - Merge conflicts in Part A and how they were resolved.
   - `alembic heads` before/after; round-trip result; PG-only/race counts.
   - What the deploy now checks before/after, and anything the repo admin
     must do (branch protection, any new secret names).
   - Full suite: passed / failed / skipped (backend + frontend); any
     pre-existing failures with evidence.
   - CI status of the pushed commit.
   - Parts not done and why.
   - Decisions or actions needed from me (numbered).
