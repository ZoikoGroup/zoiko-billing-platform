# Incident analysis: Organization Admin cannot log in or reach the org (app.zoikobilling.com, reported 5 Dec 2026, fixed 7 Dec 2026)

**Status: RESOLVED (7 Dec 2026).** Formerly named `INCIDENT_2026-12-05_ORG_ADMIN_LOGIN.md` (renamed because the deploys were on Thu 3 / Fri 4 Dec). The sections below are the original pre-confirmation analysis (Task 0, read-only, written before server access); the resolution comes first.

## 0. Resolution

### Confirmed root cause
The deploy job (`deploy.yml`) ran `git reset --hard` to the new code on the VM, then the key check `validate_keys_at_startup` raised `IdentifierKeyError: TAX_IDENTIFIER_ENCRYPTION_KEY is not set` and the job exited 1 **before** `alembic upgrade head` and before the restart. The old process kept serving, but the new code was already on disk. A later restart loaded the new code against the un-migrated database (`organizations.tax_no_hash` and `tax_no_last4` were missing), so every user that has an organization failed at login while Super Admin (no organization row) kept working. This is hypothesis H3-b in the analysis below, reached through the key check that H2 describes.

### Fix
New production-only keys were created and added as GitHub Actions secrets (values were never shared with anyone and appear in no document), a database backup was taken, the deploy was re-run and finished green.

### Timeline (IST)
| When | Event |
|---|---|
| 3 Dec 08:23 | deploy of #172 |
| 3 Dec 18:43 | deploy of #174 |
| 4 Dec 14:40 | deploy of #173 (keys supplied by the workflow only from here on) |
| 4 Dec 16:52 | deploy of #176 |
| 5 Dec | problem reported |
| 7 Dec | root cause confirmed, keys created, deploy re-run, green |

### Lessons (implemented in Part D of the 7 Dec master prompt, see RELEASE_RUNBOOK.md)
1. Every check must run **before** the code on the server is replaced; a failed check must leave production 100% on the old version.
2. After every restart a smoke test must prove the app is healthy and on the expected database revision.
3. Branch protection on `main`: pull request required, green CI, one approval.
4. Production keys must be backed up in a vault that two people can open. Keys are set only in GitHub Actions secrets, never hand-edited in the VM `.env`.
5. Two Alembic heads on `main` also broke a deploy on 7 Dec (fixed in `0479017`); `test_alembic_graph.py` and the deploy pre-flight now check for it.

---

Task 0 of NEXT_MAJOR_TASKS.md. Read-only analysis of the code on `origin/main` (head `3a25f59`) and the git history. No code was run against production, nothing on the VM, the production database or GitHub secrets was touched, and no code was changed. Every statement below is from the repository; anything that depends on what is actually on the server is marked CANNOT TELL FROM CODE and has a command in section 5.

## 1. Short answer

Three causes fit the symptom. None can be confirmed from the code alone, because the deciding facts (did the migrations run on production, which key values are in the VM `.env`, when was the service last restarted) live on the server.

| Rank | Cause | One-line reason |
|---|---|---|
| 1 | H3-b: the code on the VM is ahead of the database (new code, migrations not applied) | `Organization` now maps two new columns; the login query selects them. Every user that has an organization fails at login; Super Admin does not. |
| 2 | H1: trial enforcement (PR #171) locks orgs whose trial ended | By design, not a crash. Login works, then the workspace is locked or returns 403. Calendar fits "from 5 Dec" if many trials ended then. |
| 3 | H2-b: tax identifier key values differ from the ones that encrypted existing rows | Login fails only for orgs that have a tax number stored. |
| 4 | H2-a: service does not boot (key missing) | Would also take Super Admin down. Ruled out if Super Admin still works. |
| - | H3-a: two alembic heads on main | RULED OUT for main (section 3). Still true for `tax/p0-gaps`, which is Task 1. |

The single fastest discriminator is the failing request in the browser (section 5.3): `POST /api/auth/login` returning 500 points to cause 1 or 3; login 200 followed by 403 or a locked-workspace screen points to cause 2; every request failing including Super Admin points to cause 4.

## 2. Commits that reached origin/main since 3 Dec

Times are the commit's own time (+0530). The brief's weekday labels are off by one: 3 Dec 2026 is a Thursday, so the "Thu 4 Dec ~18:43" deploy is the 3 Dec 18:43 merge, and the "Fri 5 Dec" deploys are 4 Dec 14:40 and 16:52. Deploys run on every push to main (`deploy.yml`).

| Merge on main (deploy) | Time | Who | What it carried |
|---|---|---|---|
| #171 `a2e6b50` (reference, before the window) | 2 Dec 18:46 | Nikhil merged Rugvedh's branch | Trial lifecycle on request, lock workspace after trial. Live since 2 Dec if that deploy succeeded. |
| #172 `463de5f` | 3 Dec 08:23 | Nikhil (feature/global-tax) | Round 1: 27 tax items, 14 migrations, `startup_guards.py`, identifier encryption for customer and seller identifiers. `deploy.yml` has no key lines. |
| #174 `f2f6b52` | 3 Dec 18:43 | Nikhil (tax/p0-gaps) | Round 2: 8 more migrations (22 in total after c4d5e6f7a8b9). Includes `b4e6a8c0d2f3`, which adds `organizations.tax_no_hash` and `tax_no_last4` and makes `organizations.tax_no` encrypted. The `Organization` model maps both new columns from this commit on. `deploy.yml` still has no key lines. |
| #173 `3a83978` | 4 Dec 14:40 | Nikhil (tax/deploy-keys) | `deploy.yml` writes `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` from secrets, stops before migrations if they are missing, validates them, then `alembic upgrade head`. Runbook docs. |
| #176 `3a25f59` | 4 Dec 16:52 | Rugvedh | Billing UI overhaul, in-app notifications feed (realtime, attention), migration `b4f2d6a8c1e3` (after a fix `b207ff5` of a duplicate revision id on his branch). |

Commits in the window, one line each: 8531976 (deploy keys), 03a0953 R2-1 platform roles, a0ea910 R2-2 certification enforcement, 4777791 R2-3, 64a2238 R2-4, 780a4ce R2-5, ece3b8c R2-6, c5ee408 R2-8, 18943b3 R2-9, 1b8e6c0 R2-10, 7aa0230 R2-11, a981cd3 R2-12, 4e7478a R2-13, e01f752 R2-14 (organizations.tax_no), 31602a7 R2-15, ab5e563 R2-16, aa0c4bf R2-17, f25177f R2-18, 39d7ec6 and fca03b2 test fixes, 3e9bdab CI fix, 321efae docs, 7079576 deploy-keys merge, f451806 and d6f8042 Rugvedh UI overhaul and merge, b207ff5 alembic head fix, plus the four merge commits above.

Which of them touch the areas named in the task:
- auth/login: none in `auth/service.py` or `auth/router.py` logic; `auth/models.py` adds two `PlatformRole` values (no column).
- MFA/step-up: tax step-up guards only (tax routes).
- `dependencies.py`: +8 lines, only the finance-approver check (Super Admin no longer accepted for tenant finance approvals); `_get_org_gate` and the gates are unchanged since #171.
- trial/subscription lifecycle: not changed in the window; it is #171 (2 Dec).
- `startup_guards.py`: new in #172.
- `config.py`: new tax settings; `ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT` default True is from #171.
- migrations: 22 tax-chain migrations (#172/#174) and `b4f2d6a8c1e3` (#176).
- frontend login and route guards: `BillingShell.jsx` and `useSubscriptionLock.js` come from #171, not from the window; #176 changes notification components only.

## 3. Hypotheses

### H1: trial enforcement (PR #171). SUPPORTED as a cause of locked orgs, but by design and not a crash
Evidence:
- `backend/app/config.py:396`: `ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT: bool = True` (the comment above it still says "OFF by default", which is stale).
- `backend/app/core/dependencies.py:223-241`: `_get_org_gate` calls `enforce_trial_lifecycle_for_org` on every cache miss, then builds the snapshot. The gate is used by `require_active_subscription` (lines ~320-345) and `require_new_revenue_generation_allowed` (~370-385). TTL is `REDIS_GATE_TTL`.
- `backend/app/modules/commercial/trial_lifecycle.py:135-239`: for an org with a commercial account, a TRIALING or PENDING subscription with `trial_ends_at <= now` goes to TRIAL_RECOVERY (read/export only, 14 days), and TRIAL_RECOVERY with `recovery_ends_at <= now` goes to SUSPENDED. An org whose trial was used and has no open subscription is suspended on its last plan (step 0, lines 163-172).
- No-subscription-row, no-commercial-account and null-date orgs are NOT blocked: line 156 returns for no account, line 187 requires `trial_ends_at is not None`, line 218 requires `recovery_ends_at is not None`. A trial with AUTO_CHARGE_ON_EXPIRY or a DOWNGRADE expiry action returns without suspending (lines 188-191). Any exception inside the enforcement is caught, rolled back and logged, and the request continues (lines 236-239), so it cannot take the whole app down.
- What an org admin sees: login itself does not check the subscription (`auth/service.py:260-265` checks only `org.is_active`), so login succeeds. After login, `frontend/src/components/useSubscriptionLock.js` treats status `suspended` or `trial_recovery` as locked and `BillingShell.jsx:666-688` shows a sidebar reading "Account locked" with only the Zoiko Subscription page. API calls through `require_active_subscription` answer HTTP 403 with "Your organization's Zoiko subscription is suspended. Pay the outstanding invoice from the Zoiko Subscription page to regain access."; writes in the recovery window answer 403 "Your trial has ended and your organization is in its read/export-only recovery window...".
- Super Admin is unaffected: both gates return early for the super admin role.
- Why the date might be 5 Dec: the code is live since the 2 Dec deploy (if it succeeded). The lazy enforcement fires on the first request after an org's `trial_ends_at` passes, so every org whose 14-day trial ended on or after about 5 Dec locks from then. Orgs whose trial ended before 2 Dec locked on 2 Dec.
- The flag does not undo a lock: `_org_gate_snapshot` (dependencies.py:178-215) reads the stored subscription status regardless of the flag. Setting the flag false stops NEW transitions only. Orgs already moved to TRIAL_RECOVERY or SUSPENDED stay locked until a Super Admin reactivates them or they pay.
- Verdict: SUPPORTED for locked orgs. CANNOT TELL FROM CODE how many production orgs have an ended trial.

### H2: startup guard and tax identifier keys
H2-a, service does not boot: PLAUSIBLE ONLY IF A KEY IS MISSING.
- `backend/app/main.py:98-101` calls `validate_production_secrets`; `backend/app/core/startup_guards.py:33-41` raises SystemExit when `BILLING_SECRET_KEY` is empty or a placeholder, and in production when `validate_keys_at_startup()` fails (`identifier_crypto.py:81-89`: encryption key and hash key present, valid Fernet, and not equal to `MFA_ENCRYPTION_KEY`).
- "Production" is fail-closed: `secret_store.py:65-72` treats everything as production unless `ENVIRONMENT` or `APP_ENV` is a dev value, or `DEBUG` is true. A VM without those variables is production.
- Effect: the unit fails, restarts and fails; everyone fails, Super Admin included. If Super Admin login still works, H2-a is RULED OUT.

H2-b, keys present but different from the ones that encrypted existing rows: SUPPORTED AS POSSIBLE, CANNOT TELL FROM CODE.
- `identifier_crypto.py:102-109`: `decrypt_identifier` raises `IdentifierKeyError` when the envelope cannot be decrypted with the configured keys.
- `Organization.tax_no` is an `EncryptedIdentifier` column (`organizations/models.py`), so SQLAlchemy decrypts it every time an `Organization` row is loaded. The login does exactly that at `backend/app/modules/auth/service.py:260-262` (`db.query(Organization)...first()`), the org gate does it at `dependencies.py:~192`, and every organization endpoint does too. A row whose `tax_no` is an `enc:v1:` envelope that the current key cannot open turns login into an unhandled exception (HTTP 500) for every user of THAT organization. Orgs with `tax_no` NULL or still plaintext are unaffected, and Super Admin has no organization row to load.
- This needs the migration `b4e6a8c0d2f3` to have run (it encrypts the column), and a later change of the key values. The production team's note that "the values were updated in the VM" is the kind of event that causes it. If the new values were newly created and the migration ran for the first time under them, there is no mismatch.
- Other endpoints that read tax identifiers: customer tax IDs, seller entities (`primary_tax_id`, registrations), e-invoice records, and the invoice PDF seller block. They matter after login, but login itself only needs `Organization`.

### H3: half-finished deploy and alembic heads
H3-a, two alembic heads on main: RULED OUT for main. I computed the migration graph from git for each deploy commit: `f2f6b52` single head `f1a3c5e7b9d2`; `3a83978` single head `f1a3c5e7b9d2`; `3a25f59` single head `b4f2d6a8c1e3` (down revision `f1a3c5e7b9d2`), no duplicate revision ids. The duplicate id (`a7c9e1f3b5d8`) and the resulting two heads existed only on Rugvedh's branch (`d6f8042`) and were fixed in `b207ff5` before #176 merged. `b5d7f9a1c3e6` (Round 3) is only on `tax/p0-gaps`, so merging main into it creates two heads (Task 1), but that has not reached production.

H3-b, new code on disk, old schema in the database: SUPPORTED AS THE MOST LIKELY, CANNOT TELL FROM CODE whether it happened.
- `deploy.yml` (`set -euo pipefail`, line 53): the VM checkout is `git reset --hard origin/main` first (line 122/139), then `pip install`, then `alembic upgrade head` (line 215), then the restart (line 265). If `alembic upgrade head` fails, the script exits before the restart. The running process keeps serving the OLD code from memory, but the files on disk are already the NEW code.
- `alembic/env.py:100-106`: the whole upgrade runs in one `begin_transaction()`, so on PostgreSQL a failed upgrade rolls back every migration of that run and the database stays at its old revision.
- The failure is plausible, because per the session notes the first Round 1 deploy (3 Dec 08:23) failed at `e1a7c3d9b5f2` for lack of the identifier keys, and the `deploy.yml` of the 3 Dec 08:23 and 18:43 deploys has no key handling (it only gained it in #173 on 4 Dec 14:40). Whether the 4 Dec deploys then succeeded depends on whether the GitHub secrets existed. That last point is not in the repository.
- Why that breaks logins: from `f2f6b52` on, the `Organization` model maps `tax_no_hash` and `tax_no_last4` (added by `b4e6a8c0d2f3`). If the service is restarted on that code while the database lacks the columns, the login query `SELECT ... organizations.tax_no_hash ...` raises `UndefinedColumn` (a `ProgrammingError`, which is not caught by the gate's `except sa_exc.OperationalError` at `dependencies.py:~331`, nor by the login). Every user that belongs to an organization fails with HTTP 500: Org Admins, Billing Admins, Finance Approvers, Auditors. Super Admin (no organization) can still log in, although Super Admin pages that list organizations would fail.
- What can restart the service on the new code without a successful deploy: a manual `systemctl restart` after editing the VM `.env` (the production team did update values on the VM), a VM reboot, or a crash restart.
- Both the first deploy that would have applied the schema and any restart in between are facts on the server (section 5).

### H4: other things found in step 1
- No change to the login service logic, the token, claims, CORS, or role checks for org_admin in the window.
- `signing_secret()` (`core/security.py:24-31`, used by quote and invoice public links and Stripe account-link signing) raises when `BILLING_SECRET_KEY` is empty; boot already refuses that in production, so it is not an extra cause.
- #176 (4 Dec 16:52) adds the realtime notifications client and feed. It changes no auth code and failures there would not block login. Not a likely cause; its migration `b4f2d6a8c1e3` (an index) would be part of any failed or partial upgrade run and gets applied with the rest.

## 4. Ranking and reasons
1. H3-b (code ahead of schema): matches "Org Admins fail, Super Admin unknown", matches a restart after the env change, and the repository shows exactly the conditions that produce it (key-less deploy workflow on 3 Dec, a failing first migration, a new model that selects columns the old schema lacks). It also fits "started on 5 December" if the service was restarted then.
2. H1 (trial lock): certain to be happening for some orgs by design, and matches the date by calendar. It shows a lock screen or 403 with a message, not a login failure; the product owner's wording "cannot log in or get into their org" may describe either.
3. H2-b (key mismatch): only orgs with a stored tax number fail, so it explains a partial failure, not all Org Admins. It becomes the top cause if `alembic current` shows head and only some orgs fail.
4. H2-a: disproved quickly by one working Super Admin login.

## 5. Read-only checks for DevOps (run on the server; none of them edits anything)

All commands only read. Do not paste any key value anywhere.

### 5.1 Service and code
```
systemctl status zoiko-billing-backend --no-pager | head -25
systemctl status zoiko-billing-tax-worker --no-pager | head -12
systemctl show zoiko-billing-backend -p ActiveEnterTimestamp -p ExecMainStartTimestamp -p NRestarts
journalctl -u zoiko-billing-backend --since "2026-12-05" --no-pager | tail -300
journalctl -u zoiko-billing-backend --since "2026-12-02" --no-pager \
  | grep -E "UndefinedColumn|tax_no_hash|IdentifierKeyError|cannot be decrypted|must be set in production|SystemExit|Multiple head|Trial lifecycle enforcement failed|Internal Server Error" | tail -60
cd /var/www/zoiko-billing-backend/app/backend && source venv/bin/activate && alembic current && alembic heads
git -C /var/www/zoiko-billing-backend/app log -1 --format='%h %cd %s' --date=iso
```
Read them like this: `alembic current` should print `b4f2d6a8c1e3` (head) if every migration ran. If it prints `c4d5e6f7a8b9`, or anything older than `b4f2d6a8c1e3`, the schema is behind the code (H3-b); the `UndefinedColumn ... tax_no_hash` line in the journal confirms it. If `ExecMainStartTimestamp` is later than the last deploy and `alembic current` is old, the service was restarted on new code by hand or by a reboot.

### 5.2 Environment, presence only (prints SET or MISSING, never a value)
```
cd /var/www/zoiko-billing-backend/app/backend
for k in TAX_IDENTIFIER_ENCRYPTION_KEY TAX_IDENTIFIER_HASH_KEY BILLING_SECRET_KEY MFA_ENCRYPTION_KEY ENVIRONMENT APP_ENV DEBUG; do
  if grep -qE "^${k}=.+" .env; then echo "$k: SET"; else echo "$k: MISSING"; fi
done
grep -E "^ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT=" .env || echo "ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT: not set (code default True)"
```
Only the last line prints a value, and it is a true/false switch, not a secret.

Key decrypt self-test (counts only, no values):
```
source venv/bin/activate && python - <<'EOF'
from sqlalchemy import text
from app.database import engine
from app.modules.tax import identifier_crypto as ic
ok = bad = 0
with engine.connect() as c:
    cols = {r[0] for r in c.execute(text("select column_name from information_schema.columns where table_name='organizations'"))}
    print("organizations.tax_no_hash present:", "tax_no_hash" in cols, "| tax_no_last4 present:", "tax_no_last4" in cols)
    for (v,) in c.execute(text("select tax_no from organizations where tax_no like 'enc:v1:%'")):
        try:
            ic.decrypt_identifier(v); ok += 1
        except Exception:
            bad += 1
print("encrypted tax_no rows decryptable:", ok, "| not decryptable:", bad)
EOF
```
Read it like this: a missing column is H3-b; `not decryptable` above 0 is H2-b.

Trial lock evidence (counts only):
```
psql "$DATABASE_URL_READONLY" -c "select status, count(*) from commercial_subscriptions group by 1 order by 2 desc"
psql "$DATABASE_URL_READONLY" -c "select count(*) from commercial_subscriptions where trial_ends_at between '2026-12-01' and '2026-12-07'"
```
If many subscriptions are `suspended` or `trial_recovery` and their `trial_ends_at` is 21 Nov to 7 Dec, H1 explains the affected orgs.

### 5.3 Browser Network tab (any affected Org Admin)
Open DevTools, Network, tick "Preserve log", and log in. Find `POST /api/auth/login` and note its status and response body (screenshot, hide the password).
- 500 with an internal server error body: H3-b or H2-b (the journal line above tells which).
- 200, then `GET /api/...` returning 403 with "subscription is suspended" or "recovery window": H1.
- 401 "Your organization has been suspended": the organization itself is inactive (`is_active` false), not a code fault.
- Everything including Super Admin fails or the site shows a gateway error: H2-a or a failed restart.

## 6. Safe mitigation per cause, smallest first
Decide with the people named. Nothing here is to be done from this analysis alone, and nothing should be done on production without a database backup.
- H3-b (schema behind the code), smallest to largest:
  1. Re-run the production deploy only after the key presence check in 5.2 shows both tax keys SET, so that `alembic upgrade head` can complete in one transaction and then restart. Follow `RELEASE_RUNBOOK.md` (22 migrations, three of them high risk: `e1a7c3d9b5f2`, `f2b8d4e6a1c3`, `e4a6b8c0d2f5`, and the money-column rewrites). It has not been rehearsed on staging.
  2. If the migrations cannot be applied today, put the VM back on the last code that matches the current schema (the commit deployed before 3 Dec, `a2e6b50` or whatever `alembic current` matches) and restart. This is a rollback of code only; agree it with Nikhil first, and do not apply it if any of the 22 migrations already ran.
  Never edit the alembic version table by hand.
- H1 (trial lock): flipping `ENABLE_COMMERCIAL_TRIAL_ENFORCEMENT=false` in the production `.env` and restarting stops new locks, but it does not unlock orgs already moved to TRIAL_RECOVERY or SUSPENDED (the gate reads the stored status). To unlock an org, a Super Admin reactivates it from Plan Management or the org pays. The switch must be agreed with Rugvedh, who owns PR #171.
- H2-b (key mismatch): restore the ORIGINAL key values from the vault into the VM `.env` and restart. Do not generate new keys and do not re-run migrations to "fix" it: rows encrypted under the lost key cannot be recovered. If the original values are lost, the affected tax numbers have to be re-entered by the tenants, and that is a decision for Nikhil and the Tax Lead.
- H2-a (boot failure): set the missing variable named in the journal and restart; the names are `TAX_IDENTIFIER_ENCRYPTION_KEY`, `TAX_IDENTIFIER_HASH_KEY`, `BILLING_SECRET_KEY`.

## 7. Proper code fixes (follow-ups, NOT implemented here)
1. Make an unreadable identifier never break loading an `Organization`: decrypt lazily at the point of use instead of in `process_result_value`, or return a marker and log, so the login and the gate keep working. Add a boot self-test that tries to decrypt one stored row and refuses to start with a clear message.
2. Make the deploy safe against a code-ahead-of-schema state: run the migration against the target code before the checkout is reset in place (or deploy to a new directory and switch only after the migration), and add a startup check that compares the expected head with `alembic_version` and refuses to serve (`/ready` red) when they differ.
3. Catch `ProgrammingError`/`UndefinedColumn` at the gate and the login with a clear "service updating" response instead of a bare 500.
4. Trial lock: ship a Super Admin report of orgs about to lock, make enforcement opt-in per environment with a dry-run, and fix the stale "OFF by default" comment in `config.py:394`. Reconcile the lock UI with the 403 messages so an Org Admin sees the reason.
5. Task 4 (release pre-flight and smoke tests) covers the CI side: one alembic head, a post-deploy login smoke test for an org admin and a Super Admin.

## 8. What I still need from a human
1. The browser result of 5.3 for one affected Org Admin, and whether a Super Admin can log in.
2. The server results of 5.1 and 5.2 (or just the `alembic current` line and the two "present/decryptable" lines).
3. Whether the GitHub Actions secrets `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` exist, and what the Actions log of the 3 Dec 08:23, 3 Dec 18:43, 4 Dec 14:40 and 4 Dec 16:52 deploys says at the key check and at `alembic upgrade head`.
4. When the VM `.env` was last edited, by whom, and whether the service was restarted by hand afterwards.
5. From Rugvedh: whether the trial lock is meant to apply to existing production orgs on 2 Dec, and whether he agrees to the switch in section 6.
