# Combined release runbook (22 migrations): production deploy of main f2f6b52

Status: prepared 2026-12-04. Production is at alembic `c4d5e6f7a8b9`. Main holds Round 1 (PR #172) and Round 2 (PR #174): 22 migrations in one chain, head `f1a3c5e7b9d2`, none applied in production yet. Merging the `tax/deploy-keys` PR starts the production deploy of ALL of them. Nothing in this document is run by Claude; people run the release.

**Updated 7 Dec 2026 (deploy flow v2): section 2 below is replaced by the flow in "2. What the deploy does" and the failure table in section 5 follows it. The 4 Dec lesson: the key check used to run on the server after the code was replaced, so a missing key left new code on disk against an un-migrated database and a later restart broke login for every organization user (INCIDENT_2026-12-04_ORG_ADMIN_LOGIN.md).**

Related: STAGING_REHEARSAL.md (do first), PR_DEPLOY_KEYS.md (PR text), RESTORE_DRILL.md, FINAL_REPORT.md (release plan, go-live runbook), backend/docs/TAX_RECONCILIATION_WORKER.md.

## 1. Before you start (pre-deploy checklist)
Tick every line; if one cannot be ticked, do not merge.
- [ ] Staging rehearsal of ref `main` passed and its results table is filled in (STAGING_REHEARSAL.md), including the downgrade/upgrade of the high-risk migrations.
- [ ] CI is green on main: backend-tests, frontend-tests, the Postgres round trip, the `*_pg.py` and race tests.
- [ ] Branch protection on main is on (see "Repository admin settings" below). The repository variable `BACKEND_HEALTH_PORT` is optional (the smoke test also discovers the port from the unit, `backend/.env`, or the listening socket; set it only to override).
- [ ] Keys: `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` were generated on a trusted machine (never in chat or CI logs), are in the vault with a second approved backup copy, and are installed in GitHub Actions secrets of the same names (ONLY there: the deploy writes them into the server `backend/.env` and overwrites whatever is in it; never hand-edit secrets in the VM `.env`, a key that exists only on the VM is lost with the VM and the pre-flight refuses to deploy without the secret). The encryption key is different from `MFA_ENCRYPTION_KEY` and from both `TAX_PROVIDER_*` keys. The staging pair is a different pair. If the keys are lost after the migration, encrypted tax IDs cannot be recovered; never change them later.
- [ ] `BILLING_SECRET_KEY` is set on the production server (production boot refuses without it). It is not in the workflow's secret list, so the server environment must hold it.
- [ ] Fresh production database backup taken (snapshot or `pg_dump`), completion confirmed, its name and time written in the release log. You know how to restore it (section 5) and have read the restore note for the revision triggers in RESTORE_DRILL.md.
- [ ] At least two people are chosen for the `tenant_tax_approver` role (so one can cover for the other; not the people who publish tax rules), both with MFA enrolled for more than the cooling-off period (`TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS`).
- [ ] Rugvedh is told: his trial and plan-management changes (PR #171) go live in this deploy.
- [ ] Support is told: Super Admins no longer approve tenants' refunds, write-offs or credit notes (the tenant's Finance Approvers do); new documents in some currencies are refused (`CURRENCY_NOT_SUPPORTED_YET`, see FINAL_REPORT.md).
- [ ] A person is named to watch the deploy log and a second person to run the post-deploy checks (section 3).
- [ ] Vendor switches stay OFF (HMRC, ABN, VIES, IRP, Stripe Tax comparator), new rule packs stay unpublished, certification flags start in audit mode (E_INVOICE enforces). Nothing in this release turns a vendor on.
- [ ] Pick a quiet window. The two money-column migrations (`d0f2b4c6e8a1`, `f1a3c5e7b9d2`, plus Round 1's `e4a6b8c0d2f5`) rewrite large tables; the rehearsal measured how long that takes (note the number here: ______).

## 2. What the deploy does, step by step (`.github/workflows/deploy.yml`)
Trigger: a push to main (a merged PR) or "Run workflow". Only one deploy runs at a time (`production-deploy` concurrency group). Two jobs; the second starts only if the first passes.

**Job 1, `preflight` (on the GitHub runner; the server is not contacted).** Runs `backend/scripts/deploy_preflight.py all` on the exact commit being deployed. Any failure stops the workflow here and production stays 100% on the old version.
1. Secrets: `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` must be present and non-empty (the log prints `NAME: SET` or `NAME: MISSING`, never a value). The encryption key must be a valid Fernet key (checked in memory, never printed) and must differ from the hash key. `BILLING_SECRET_KEY` is reported SET/MISSING; MISSING is only a warning for now because that key is still kept in the VM environment (when it is moved into GitHub secrets, make it required in `DEFAULT_REQUIRED` in the script).
2. Exactly one Alembic head in the new code, read from the migration files (also run as an early step of CI and in `tests/test_alembic_graph.py`).
3. The commit has a green CI run (`backend-tests` and `frontend-tests`), asked of the GitHub API with the run's `GITHUB_TOKEN`. CI does not run on pushes to main, so a merge commit is judged by the check runs of its pull request head (second parent). Unknown, unfinished or failed means refuse.

**Job 2, `deploy` (SSH to the VM, `set -euo pipefail`).**
1. Before anything changes: the two tax keys are checked again; the current commit hash is saved as the rollback target (`PREV_BACKEND_SHA`).
2. Backend, in `/var/www/zoiko-billing-backend/app`: log and discard drift, fetch main over HTTPS with the run's read-only token, `git reset --hard origin/main`, verify HEAD equals origin/main.
3. Write the Stripe secrets (when provided) and the two tax keys (always, from the secrets) into `backend/.env` (values never echoed); `chmod 600`.
4. `pip install -r requirements.txt` (retried once), then the key validity check (`validate_keys_at_startup`).
5. `alembic upgrade head`: one transaction on Postgres, so a failure leaves the database unchanged. On success the script records the head the new code expects.
6. Seeds (idempotent), worker unit installed, `zoiko-billing-backend` restarted (must be active), worker restarted (must be active after 5 s).
7. Smoke test (waits up to 4 minutes for the backend to start): `/ready` returns 200 and reports `schema.current` equal to the expected head; an unauthenticated `POST /api/auth/login` with a made-up user returns a 4xx (not a 5xx). The port is resolved by `backend/scripts/backend_port.sh`: the repository variable `BACKEND_HEALTH_PORT` if set, else `--port`/`--bind`/`APP_PORT`/`PORT` from the systemd unit, else `backend/.env`, else the socket held by the unit's main process. The deploy fails only if all of those are unavailable.
8. Frontend, in `/var/www/zoiko-billing-platform/app`: sync, `npm ci`, `npm run build`, verify `dist/index.html`, stage and atomically swap into `html/` (old hashed assets kept 14 days).
Your log should end with "Deploy complete."

**Rollback rule (why):** before step 5 commits, the files on the server are put back on the saved commit (and the old requirements reinstalled) and the OLD process, which was never restarted, keeps serving: new code is never left on disk against an old database. After step 5 commits, nothing is rolled back: the database is on the new schema and only the new code matches it; rolling the files back would run old code against a new schema (for example, old code reading encrypted columns as plain text), which is riskier than fixing forward. Instead the log prints what to do (section 5). The database is never downgraded automatically.

The staging workflow (`deploy-staging.yml`) follows the same pattern with its own `STAGING_*` secrets; "CI green" is only a warning there because staging deploys arbitrary refs for rehearsal, and its smoke test is skipped with a warning only if the backend port cannot be discovered (same `backend_port.sh`).

## Repository admin settings (must be turned on by a repo admin; Claude cannot and did not change them)
Settings, Branches, rule for `main`:
- Require a pull request before merging, with **1 approving review**; dismiss stale approvals on new commits.
- Require status checks to pass: `backend-tests` and `frontend-tests` (workflow "CI — Test Gate"); require branches to be up to date before merging (this catches a second migration fork).
- Do not allow bypassing the rules (include administrators); block force pushes and deletion.
- Settings, Variables: `BACKEND_HEALTH_PORT` (optional override; the smoke test discovers the backend port itself).
- Settings, Secrets: confirm `TAX_IDENTIFIER_ENCRYPTION_KEY`, `TAX_IDENTIFIER_HASH_KEY` exist. Optional now: `BILLING_SECRET_KEY` (no value is shared anywhere). No new secret names are required.
- **Secrets are only set in GitHub Actions secrets, never hand-edited in the VM `.env`.** Production keys are backed up in the vault, with two people who can open it.

## 3. Post-deploy checks (run all; record pass/fail)
Use a Super Admin and an Org Admin test account. Nothing here needs a real customer's data.
Platform:
- [ ] `GET /ready` returns 200. Both systemd units are active: `zoiko-billing-backend`, `zoiko-billing-tax-worker`.
- [ ] `alembic current` on the server prints the head of the deployed code (the deploy log shows "Alembic head the new code expects"; `/ready` reports it as `schema.current`).
- [ ] No error spike in the backend and worker logs for 15 minutes.
Org Admin (an existing tenant):
- [ ] Existing invoices, payments and customers open normally; amounts show their usual decimals (a KWD amount shows 3 decimals, GBP 2).
- [ ] Billing, Tax, Tax Governance opens. A registration number or customer tax ID shows masked (last 4 only), never the full value.
- [ ] A draft invoice shows a tax quote or a clear "tax not determined" reason (never a silent 0%).
- [ ] Organization Admin pages open: Accounting Export, Stripe Onboarding, Payout Reconciliation (they may say "not connected"; that is expected).
- [ ] A Stripe payment page opens for an unpaid invoice (do not pay).
Super Admin:
- [ ] Super Admin, Platform, Platform Roles opens (platform administrator only).
- [ ] Super Admin, Platform, Certification modes lists the six flags: PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, REPORTING in audit; E_INVOICE in enforce. Do NOT change a mode today.
- [ ] After section 4: Tax & Compliance menu shows Tenant Approvals, Compliance Dashboard, Certification & Release to the roles that should see them.
Data:
- [ ] On a copy or with a read-only DBA query: `organizations.tax_no`, `seller_legal_entities.primary_tax_id` and `billing_configurations.tax_number` hold values starting with `enc:v1:` or are empty; `invoices.revision` is an integer on every invoice.

## 4. Assign the first tenant_tax_approver
Nobody can approve a tenant's tax activation, regime change, legal basis or e-invoice obligation until one active Super Admin holds `tenant_tax_approver`. Who: a platform administrator, assigning to a DIFFERENT person (self-assignment is refused). Needs a fresh MFA step-up for both people. Prefer the Platform Roles screen; the same call as the API (placeholders only; never paste real IDs or tokens into a ticket):
1. Find the target's user id: `GET /api/super-admin/users?role=super_admin&search=<email>` with `Authorization: Bearer <PLATFORM_ADMIN_ACCESS_TOKEN>`; read `id`.
2. Assign:
```
curl -X PUT "https://<api-host>/api/super-admin/users/<TARGET_USER_ID>/platform-role?platform_role=tenant_tax_approver" \
  -H "Authorization: Bearer <PLATFORM_ADMIN_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"code": "<CURRENT_6_DIGIT_MFA_CODE>", "reason": "Go-live: first tenant tax approver"}'
```
   Success: 200 `{"message": "Platform role for <email> set to tenant_tax_approver."}`. Without a code the call returns 400 `TAX_REGISTRY_STEP_UP_REQUIRED`; resend with `code` or `recovery_code`.
3. Confirm: `GET /api/super-admin/users/<TARGET_USER_ID>/platform-role` returns `platform_role: "tenant_tax_approver"`, and the audit log (`GET /api/super-admin/audit-logs?entity_type=User&actor_id=<PLATFORM_ADMIN_USER_ID>`) shows the update with `metadata.step_up: true`.
4. Repeat for the second approver. The new approver signs in and sees "Tenant Approvals".
The last holder of `tenant_tax_approver` (or of a release-signatory gate with a pending sign-off) cannot be removed while items wait: 409 `LAST_TENANT_TAX_APPROVER` / `LAST_RELEASE_SIGNATORY`. Assign a second holder first.

## 5. If something goes wrong
Do NOT re-run the deploy blindly. Read where it stopped (the `::group::` and `::error::` lines), then:
| Where it stopped | State of production | What to do |
|---|---|---|
| `preflight` job (secret MISSING, bad Fernet key, several Alembic heads, CI not green or unknown) | Untouched: the server was never contacted | Read the `::error::` lines. Add the missing secret (names are printed), re-parent the migration onto the latest head, or wait for/fix CI. Then re-run. |
| `deploy` job, before the migration (key check, sync, `.env`, pip, key validity, `alembic upgrade head`) | Database unchanged (one transaction). The script restores the files to the saved commit; the old process was not restarted and keeps serving | Fix the cause and re-run. If the log says the restore could not run, check `git -C /var/www/zoiko-billing-backend/app rev-parse HEAD` against the "Previous backend commit" line in the log. |
| After the migration committed (seeds, worker, backend restart, `/ready` or revision or login smoke test) | Database is on the new schema; new code is on disk; nothing rolled back | Do NOT re-run blindly. `systemctl status zoiko-billing-backend`; `journalctl -u zoiko-billing-backend -n 100`. A `database revision ... is not the expected ...` smoke failure means the app is not talking to the migrated database or an older process still runs. A login `5xx` means login is broken: read the traceback in the journal. If it cannot be fixed forward quickly, use the restore path below. |
| Frontend build or swap failed | Backend is new and healthy; the old frontend still serves (the swap is atomic) | Fix the build error and re-run; backend and frontend deploys are idempotent. |
Restore path (the database was changed and the application is broken):
1. Announce downtime. Stop `zoiko-billing-backend` and `zoiko-billing-tax-worker`.
2. Restore the backup from section 1 into the production database (snapshot restore, or `pg_restore`). A data-only restore re-fires the new invoice triggers and inflates `invoices.revision`: restore with triggers off (`pg_restore --disable-triggers` as a superuser, or `SET session_replication_role = replica` for the load) as described in RESTORE_DRILL.md. Restoring the whole database (schema and data) from a snapshot does not have this problem.
3. Revert the merge on main with a revert PR (GitHub, the merged PR page, "Revert"). The revert PR needs its own review. Merging it triggers a deploy of the old code, which is why the database must be restored FIRST to `c4d5e6f7a8b9`.
4. Run the post-deploy checks that apply to the old version, and write what happened.
`alembic downgrade` is a last resort and only for the migrations whose downgrade the rehearsal proved; the money-column downgrades refuse when any value has a nonzero third decimal, and the encryption downgrades need both keys.

## 6. Who to tell afterwards
- Support: the Super Admin refund/write-off/credit-note change, masked tax IDs everywhere, currency refusals, new Org Admin screens.
- Rugvedh: his PR #171 changes are live.
- Tenants: only if a visible change affects them (masked tax IDs, new Accounting Export, Stripe pages); no downtime is expected apart from the restart.
- The Tax Lead: certification flags are in audit mode; the plan to move legacy manual tax into certified scopes is an open decision (LEGACY_TAX_PHASE_OUT.md when written).
- Security: keys are installed and backed up; where the backup copy lives.
Write the release log entry: date, merge commit, backup name, who ran it, results of section 3.

## `expected_revision` on finalize: when it becomes mandatory (ARCH-09-API, decided 9 Dec, pending CTO confirmation)
Today it is optional on `POST /billing/invoices/{id}/finalize` and `POST /api/v1/tax/invoices/{id}/commit`. A call without it logs a warning (`zoiko_billing.invoice.finalize_revision`) and is counted (`core/revision_metrics.py`, in-process). Make it mandatory in a release that follows one full release in which the "without revision" share is near zero for every integration: announce the date, make the field required on both routes, return 422 naming the fix, and update the frontend and API docs in the same release. The CTO sets the date. Details: ROUND3_RELEASE_PACK.md section 7.
