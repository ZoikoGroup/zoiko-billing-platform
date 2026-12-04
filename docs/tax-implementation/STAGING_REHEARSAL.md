# Staging rehearsal of the combined release (ref `main`, 22 migrations)

Run this BEFORE the production deploy (RELEASE_RUNBOOK.md). It rehearses everything production will do: the key pre-check, `alembic upgrade head` over all 22 migrations (`c4d5e6f7a8b9` -> `f1a3c5e7b9d2`), the downgrade and upgrade of the high-risk ones, and the screens. Staging only; never production. Claude does not run it; DevOps and a reviewer do. Nothing here needs real customer data, and no real secret value should be written into this file.

## 1. Preconditions
Staging secrets and variables, by name only (GitHub environment "staging"):
- Secrets: `STAGING_SSH_HOST`, `STAGING_SSH_USER`, `STAGING_SSH_KEY`, `STAGING_BILLING_DATABASE_URL`, `STAGING_BILLING_SECRET_KEY`, `STAGING_MFA_ENCRYPTION_KEY`, `STAGING_TAX_PROVIDER_ENCRYPTION_KEY`, `STAGING_TAX_PROVIDER_PSEUDONYM_KEY`, `STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY`, `STAGING_TAX_IDENTIFIER_HASH_KEY`, `STAGING_STRIPE_SECRET_KEY` and `STAGING_STRIPE_PUBLISHABLE_KEY` (test keys only; the workflow refuses `sk_live_`).
- Variables: `STAGING_FRONTEND_URL`, `STAGING_API_BASE_URL`, `STAGING_SECURITY_CONTACT_EMAIL`, optionally `STAGING_TAX_PROVIDER_SECRET_STORE`.
- The staging identifier pair is DIFFERENT from production's. Staging host is not the production host (the workflow refuses if equal). What staging needs from admins is also in backend/docs/TAX_PHASE6.md ("What our admin must provision").
- [ ] Staging database backup taken first (snapshot or `pg_dump`); name/time: ______
- [ ] The staging database holds realistic data (a copy of anonymised production, or the rehearsal seed). The rehearsal means little on an empty database: you need existing customer tax IDs, seller entities, organizations with a `tax_no`, invoices with items, and money values with 2 and 3 decimals.
- [ ] Note the starting revision: `alembic current` = ______ (expect `c4d5e6f7a8b9` if staging mirrors production; if it is already ahead, say so).

## 2. Deploy main to staging
GitHub -> Actions -> "Deploy Zoiko Billing Staging" -> Run workflow. Branch: `main` or `tax/deploy-keys` (the workflow file comes from the branch you choose; both carry the key pre-check). Input `ref` = `main`. `seed_rehearsal` = true (idempotent: creates the test tenant and users). Watch the log: key pre-check passes, `alembic upgrade head` finishes, services restart, no `::error::`.
- [ ] Deploy green. Commit deployed: ______ (must equal origin/main).
- [ ] `alembic current` = `f1a3c5e7b9d2 (head)`; `alembic heads` shows one head.

## 3. Migration ladder (on the staging server, in `backend/`, venv active)
Alembic can only walk the chain, so downgrading a migration also undoes every later one. Walk DOWN from the head one revision at a time, checking at each high-risk step, then walk back UP. Take the checks in section 4 as a "before" snapshot at the head first. Chain from the head (each downgrade goes to the revision shown):
| Step | Command | Undoes | Check after downgrade (section 4 ids) |
|---|---|---|---|
| 1 | `alembic downgrade b4e6a8c0d2f3` | f1a3c5e7b9d2 (17 money columns) | D1 (values unchanged, still 3 decimals where they had them) |
| 2 | `alembic downgrade f7a9c1e3b5d0` | b4e6a8c0d2f3 (encrypts `organizations.tax_no`, `billing_configurations.tax_number`) | D2 (tax_no readable again, plaintext restored) |
| 3 | `alembic downgrade e3a5c7d9f1b4` | f7a9c1e3b5d0 (revision triggers) | D5 (triggers gone, `invoices.revision` kept) |
| 4 | `alembic downgrade c9e1a3b5d7f0` | e3a5c7d9f1b4 (registration column) | row counts |
| 5 | `alembic downgrade d0f2b4c6e8a1` | c9e1a3b5d7f0 (seller primary tax ID) | D3 (decrypts back) |
| 6 | `alembic downgrade b8d0f2a4c6e1` | d0f2b4c6e8a1 (29 money columns) | D1 |
| 7 | `alembic downgrade a7c9e1f3b5d8` | b8d0f2a4c6e1 (invoices.revision) | row counts |
| 8 | `alembic downgrade f6b8d0e2a4c7` | a7c9e1f3b5d8 (cert flags, settings) | row counts |
| 9 | `alembic downgrade e4a6b8c0d2f5` | f6b8d0e2a4c7 | row counts |
| 10 | `alembic downgrade d3f5a7b9c1e4` | e4a6b8c0d2f5 (55 money columns) | D1 |
| 11 | `alembic downgrade f2b8d4e6a1c3` | every revision after f2b8d4e6a1c3 down to a3c5e7f9b1d4 (the remaining Round 1 migrations) | row counts |
| 12 | `alembic downgrade e1a7c3d9b5f2` | f2b8d4e6a1c3 (stripe_events keys) | D4 (webhook rows intact) |
| 13 | `alembic downgrade c4d5e6f7a8b9` | e1a7c3d9b5f2 (tax IDs decrypted back) | D3 (IDs readable, equal to the starting snapshot) |
Then walk back up: `alembic upgrade e1a7c3d9b5f2`, then `f2b8d4e6a1c3`, and so on, or simply `alembic upgrade head` (state the result) and re-run the checks. At minimum do steps 1-3, 5, 6 and 13 and the full upgrade after each of them. If a downgrade REFUSES (a money value with a nonzero third decimal, or a missing key), that is the designed guard, not a failure: record the message. Never run the ladder on production.
- [ ] Ladder completed down to `c4d5e6f7a8b9` and back up to `f1a3c5e7b9d2`. Time of each money-column rewrite (steps 1, 6, 10 up and down): ______
- [ ] After the last upgrade, `alembic current` = `f1a3c5e7b9d2 (head)`.

## 4. Data checks (read-only queries by a DBA; do not paste real values into this file)
- D1 Money: pick a KWD invoice and a GBP invoice. Totals keep 3 decimals for KWD and 2 for GBP before and after each step. `select count(*)` of rows per money table is unchanged. A sample customer balance, dunning amount and revenue value are identical to the snapshot.
- D2 `organizations.tax_no` and `billing_configurations.tax_number` begin with `enc:v1:` after upgrade (or are empty); the API shows the masked form (last 4 only); after downgrade the plaintext is back.
- D3 Encrypted columns hold ciphertext after upgrade (`customer_tax_ids`, `entity_tax_registrations`, `seller_legal_entities.primary_tax_id`); one sample decrypts through the app (open the customer tax ID screen) and equals the pre-upgrade value; the hash columns (`value_hash`, `registration_number_hash`, `primary_tax_id_hash`, `tax_no_hash`) are filled.
- D4 `stripe_events` row count and the unique keys are unchanged; a replayed test event is not processed twice.
- D5 Revision triggers: `update invoice_items set <a column> = <same value> where invoice_id = <test invoice>` inside a rolled-back transaction bumps `invoices.revision`; a bulk update of several invoices bumps each. `invoices.revision` after a data restore is checked per RESTORE_DRILL.md.
- D6 Certification: `select key, value from platform_settings where key like 'tax_cert_enforce_%'` returns six rows (five audit, E_INVOICE enforce). `tax_certification_scopes.seller_entity_id` may be null on pre-existing scopes (backfill is a later item).
- D7 API: a customer tax ID in an API response is masked; the full value never appears in logs (`journalctl`/log files searched for the test value).

## 5. Screen click-through (staging UI, one pass per role)
Super Admin (give a test Super Admin each role by a platform administrator; MFA enrolled):
- [ ] Platform Roles (`/super-admin/platform-roles`, platform administrator): assign `tenant_tax_approver` to another test user (needs MFA code); self-assignment is blocked; removing the last holder with pending items is refused.
- [ ] Tenant Approvals (`/super-admin/tax-approvals`, tenant_tax_approver): the tabs for activations, regime changes, legal bases, e-invoice obligations; the evidence view for a PENDING item (view-only, audited); approve one, reject one.
- [ ] Compliance Dashboard (`/super-admin/tax-compliance`): counts only, no tenant data.
- [ ] Certification & Release (`/super-admin/tax-certification`, release_signatory / tax_publisher / auditor): scopes with seller and registration, gates G1-G8, flag modes read-only, grandfather panel.
- [ ] Certification modes (`/super-admin/certification-modes`, platform administrator): modes load; DO NOT move a flag to enforce on staging unless the rehearsal plan says so (it is refused with `CERT_SCOPES_UNMATCHED` while a scope has no seller).
- [ ] Webhook Inbox (`/super-admin/webhook-inbox`, reliability_operator): events, replay, dead letters.
Org Admin:
- [ ] Billing, Tax, Tax Governance: new wording ("Zoiko tax approver"), legal entities, registrations (masked), activations, exceptions.
- [ ] Stripe Onboarding, Payout Reconciliation, Accounting Export: they open; the next items are known and scheduled, not missed: Accounting Export shows internal target names (`file_json`, `zoikosuite`) and offers ZoikoSuite while not connected (R3-6); there are two Stripe screens, Org Admin "Stripe Onboarding" and Billing "Payments > Stripe Connect" (R3-7); the Org Admin menu is not yet grouped under "Payments & Integrations" (R3-8).
Billing:
- [ ] Seller company picker on invoice create, invoice detail and quote create.
- [ ] India: GSTIN feedback, HSN/SAC, CGST/SGST/IGST split, IRP status (fake IRP), debit notes (list, detail, create, PDF), invoice PDF download.
- [ ] Finalize an invoice: 202 with an operation, then the finalized invoice; a stale `expected_revision` gives 409 `REVISION_CONFLICT`.
- [ ] Currency guard: a new document in a blocked currency (for example BHD) is refused with `CURRENCY_NOT_SUPPORTED_YET`; a KWD invoice works with 3 decimals.
- [ ] Payment detail: the allocate amount cap follows the currency decimals (KWD 0.001).

## 6. Results table (fill in)
| Area | Pass / fail | Notes |
|---|---|---|
| Deploy from ref main (key pre-check, 22 migrations) | | |
| Ladder: money columns (steps 1, 6, 10) | | duration: |
| Ladder: encryption (steps 2, 5, 13) | | |
| Ladder: triggers (step 3) | | |
| Data checks D1-D7 | | |
| Super Admin screens | | |
| Org Admin screens | | |
| Billing screens | | |
| Logs: no plaintext identifiers, no error spike | | |

## 7. Go / no-go
GO for production only if: the deploy from ref main was green; the full upgrade and the ladder (at least steps 1-3, 5, 6, 13) passed with data checks D1-D7 clean; every screen in section 5 opens for its role; no plaintext tax ID appears in any log; the durations of the money-column rewrites fit the production window; and the reviewer signs below. NO-GO on any data difference after a downgrade/upgrade, any decryption failure, or any failed upgrade step: send the failing revision and the last 30 log lines. A refused downgrade (guard message) is expected and not a NO-GO.
Reviewer: ______  Date: ______  Result: GO / NO-GO
