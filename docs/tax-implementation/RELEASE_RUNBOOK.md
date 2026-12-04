# Combined release runbook (22 migrations): production deploy of main f2f6b52

Status: prepared 2026-12-04. Production is at alembic `c4d5e6f7a8b9`. Main holds Round 1 (PR #172) and Round 2 (PR #174): 22 migrations in one chain, head `f1a3c5e7b9d2`, none applied in production yet. Merging the `tax/deploy-keys` PR starts the production deploy of ALL of them. Nothing in this document is run by Claude; people run the release.

Related: STAGING_REHEARSAL.md (do first), PR_DEPLOY_KEYS.md (PR text), RESTORE_DRILL.md, FINAL_REPORT.md (release plan, go-live runbook), backend/docs/TAX_RECONCILIATION_WORKER.md.

## 1. Before you start (pre-deploy checklist)
Tick every line; if one cannot be ticked, do not merge.
- [ ] Staging rehearsal of ref `main` passed and its results table is filled in (STAGING_REHEARSAL.md), including the downgrade/upgrade of the high-risk migrations.
- [ ] CI is green on main: backend-tests, frontend-tests, the Postgres round trip, the `*_pg.py` and race tests.
- [ ] Branch protection on main is on (required checks, one approving review).
- [ ] Keys: `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY` were generated on a trusted machine (never in chat or CI logs), are in the vault with a second approved backup copy, and are installed in ONE of: GitHub Actions secrets of the same names, or the production server's `backend/.env`. The encryption key is different from `MFA_ENCRYPTION_KEY` and from both `TAX_PROVIDER_*` keys. The staging pair is a different pair. If the keys are lost after the migration, encrypted tax IDs cannot be recovered; never change them later.
- [ ] `BILLING_SECRET_KEY` is set on the production server (production boot refuses without it). It is not in the workflow's secret list, so the server environment must hold it.
- [ ] Fresh production database backup taken (snapshot or `pg_dump`), completion confirmed, its name and time written in the release log. You know how to restore it (section 5) and have read the restore note for the revision triggers in RESTORE_DRILL.md.
- [ ] At least two people are chosen for the `tenant_tax_approver` role (so one can cover for the other; not the people who publish tax rules), both with MFA enrolled for more than the cooling-off period (`TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS`).
- [ ] Rugvedh is told: his trial and plan-management changes (PR #171) go live in this deploy.
- [ ] Support is told: Super Admins no longer approve tenants' refunds, write-offs or credit notes (the tenant's Finance Approvers do); new documents in some currencies are refused (`CURRENCY_NOT_SUPPORTED_YET`, see FINAL_REPORT.md).
- [ ] A person is named to watch the deploy log and a second person to run the post-deploy checks (section 3).
- [ ] Vendor switches stay OFF (HMRC, ABN, VIES, IRP, Stripe Tax comparator), new rule packs stay unpublished, certification flags start in audit mode (E_INVOICE enforces). Nothing in this release turns a vendor on.
- [ ] Pick a quiet window. The two money-column migrations (`d0f2b4c6e8a1`, `f1a3c5e7b9d2`, plus Round 1's `e4a6b8c0d2f5`) rewrite large tables; the rehearsal measured how long that takes (note the number here: ______).

## 2. What the deploy does, step by step (`.github/workflows/deploy.yml`)
Trigger: a push to main (a merged PR) or "Run workflow". Only one deploy runs at a time (`production-deploy` concurrency group). The job SSHes to the VM and runs, with `set -euo pipefail` (any failure stops it):
1. Backend, in `/var/www/zoiko-billing-backend/app`: log and discard any drift, fetch main over HTTPS with the run's read-only token, `git reset --hard origin/main`, verify HEAD equals origin/main.
2. Write the Stripe secrets (when provided) into `backend/.env` (values never echoed).
3. Tax identifier keys: for each of the two keys, write the GitHub secret into `backend/.env` when set; keep the existing `.env` value when the secret is empty; if either key is still missing, stop HERE with `::error::<KEY> is not set ...`, before anything changes. `chmod 600 .env`.
4. `pip install -r requirements.txt` (retried once).
5. Key validity pre-check: `python -c "from app.modules.tax.identifier_crypto import validate_keys_at_startup as v; v()"`. A key that is not a valid Fernet key, or equals the MFA key, stops the deploy here with a readable message, before migrations.
6. `alembic upgrade head`: applies all 22 migrations. `alembic/env.py` runs the upgrade inside one `begin_transaction()` (no per-migration transactions), so on Postgres a failure in any migration rolls the whole upgrade back and the database stays at `c4d5e6f7a8b9`. Confirm this during the rehearsal: a migration that commits on its own (check the `e1a7c3d9b5f2` retention-trigger pause) would break the all-or-nothing assumption.
7. Seeds (idempotent): commercial plans, entitlement definitions, public knowledge base.
8. Tax reconciliation worker: render and install the systemd unit `zoiko-billing-tax-worker`, set `TAX_PROVIDER_RECONCILIATION_MODE=worker`, restart `zoiko-billing-backend` (must be active), restart the worker (must be active after 5 s; a stopped worker fails closed and blocks provider issuing).
9. If the repository variable `BACKEND_HEALTH_PORT` is set: poll `/ready` up to 6 times; otherwise the check is `systemctl is-active` only. (Setting `BACKEND_HEALTH_PORT` is recommended so the deploy checks HTTP readiness.)
10. Frontend, in `/var/www/zoiko-billing-platform/app`: sync to main, `npm ci`, `npm run build`, verify `dist/index.html`, stage and atomically swap into `html/` (old hashed assets kept 14 days so open tabs still load their chunks).
Your log should end with "Deploy complete."

## 3. Post-deploy checks (run all; record pass/fail)
Use a Super Admin and an Org Admin test account. Nothing here needs a real customer's data.
Platform:
- [ ] `GET /ready` returns 200. Both systemd units are active: `zoiko-billing-backend`, `zoiko-billing-tax-worker`.
- [ ] `alembic current` on the server prints `f1a3c5e7b9d2 (head)`.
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
| Sync, `.env`, key check, pip, key pre-check | Nothing changed (old code still running) | Fix the cause (missing key, bad key, network) and re-run the deploy. |
| `alembic upgrade head` failed | The upgrade runs in one transaction on Postgres: nothing changed, old code still running (confirm with `alembic current` = `c4d5e6f7a8b9`) | Send the failing revision and the last 30 log lines. Fix forward on a branch; do not edit the database by hand. |
| After migrations: seed, worker, service restart or `/ready` failed | Database is at head, new code may be down | Try `sudo systemctl restart zoiko-billing-backend`, read `journalctl -u zoiko-billing-backend -n 100`. If it cannot be recovered quickly, go to the restore path below. |
| Frontend build or swap failed | Backend is new; the old frontend still serves (the swap is atomic) | Re-run the deploy after fixing the build error; backend and frontend deploys are idempotent. |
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
