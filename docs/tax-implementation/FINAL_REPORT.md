# Global Tax & Payments: final report (2026-12-02)

Branch feature/global-tax. All changes are UNCOMMITTED in the working tree (the only commit on top of origin/nikhil is a73e8d5, the FX fence test). Nothing was pushed. Detail per item is in PROGRESS.md; decisions D1-D6 are there too.

## Status
All 27 backlog items are implemented: P0 (11), P1 (9, with "Ledger decision" replaced by Accounting export), P2 (7). "DONE" means built and tested locally on SQLite with fakes. It does not mean certified or live: every external vendor switch is OFF, every new rule pack is unpublished pending Tax Lead approval, and no migration has been run on Postgres.

| Area | Items | Status |
| --- | --- | --- |
| Secrets and identifiers | P0-2 encrypted + masked tax IDs, P0-3 prod boot guard and no signing fallbacks, P0-4 CI logs scanned (nothing sensitive) and removed | DONE |
| Stripe and webhooks | P0-5 one-time OAuth state, P0-6 durable inbox + worker + DLQ + replay, P0-7 unique key + livemode, P0-8 missing handlers | DONE |
| Governance | P0-9 tenant_tax_approver, P0-10 certification register (6 flags OFF, G1-G8, release_signatory), P0-11 ARCH-T prefixes, D6 navigation | DONE |
| Tax engine | P1-1 statutory FX policy + snapshot + hold, P1-2 AvaTax adapter, P1-3 persisted operations | DONE |
| India and documents | P1-4 GST pack/GSTIN/HSN-SAC, P1-5 IRP contract + fake, P1-6 debit notes + numbering | DONE |
| Accounting and Stripe | P1-7 accounting export (ZoikoSuite first), P1-8 Account Links + payout/fee reconciliation, P1-9 HMRC/ABN adapters | DONE |
| Expansion | P2-1 HMRC/ATO/CRA parsers + licences, P2-2 licence freeze, P2-3 EU (VIES, OSS, reverse charge), P2-4 UK/AU categories, P2-5 0/3-decimal money, P2-6 Vertex + Stripe Tax comparator, P2-7 restore drill + WCAG audit | DONE |
| BLOCKED / PARTIAL | none by status; see "Needs people or contracts" | - |

## Test results
- Backend, full suite (tests --ignore=tests/ai_assistant; SQLite; unreachable local Postgres URL with connect_timeout=2): 3056 passed, 81 skipped, 8 failed (40 min).
  - 4 failures were caused by this work and are fixed: three/four import-cycle tests in test_tax_import_cycle.py (the P1-9 model moved to tax/verification_models.py) and the phase0 route-scope test (it now knows the four tenant_tax_approver routes). Re-run and passing: test_tax_import_cycle.py, test_tax_verification_services.py, test_tax_eu_vat.py, test_tax_phase0_legal_entities.py.
  - 4 failures are NOT caused by this work; they fail identically on the untouched baseline commit (checked in a throwaway worktree): tests/privacy/test_tax_phase4d0_gates.py::test_coverage_needs_a_signed_in_user and tests/test_email_t0_security.py::test_ops_t0_alerts_route_to_internal_channels (need a reachable Postgres), and tests/test_stripe_plane2.py TestStripeConnect x2 (backend/.env contains STRIPE_CONNECT_CLIENT_ID).
  - The full suite was not re-run after the two fixes; only the affected files were.
- Not runnable locally (CI on a draft PR must run them): the alembic upgrade/downgrade round trip for all new migrations, every *_pg.py test (including tests/test_tax_debit_numbering_pg.py), the race tests, and the MFA tests test_tax_phase5d2_tenant_mfa.py and test_tax_phase5d_f_mfa_hardening.py (edited for the approver change; they hang on a DB connect locally).
- Frontend: vitest 228 files, 1547 tests, all passed.
- Mutation checks were done for the guards in each batch (see PROGRESS.md).
- backend/evidence/privacy_control_report.json was restored after the runs.

## Before merge
- [ ] Production and staging tax-identifier keys (TAX_IDENTIFIER_ENCRYPTION_KEY, TAX_IDENTIFIER_HASH_KEY) created in the vault and backed up in a second approved location. Losing them makes the encrypted tax IDs unrecoverable. The encryption key must differ from MFA_ENCRYPTION_KEY.
- [ ] Staging rehearsal of all 14 migrations (upgrade to head), including a downgrade and re-upgrade of e1a7c3d9b5f2, f2b8d4e6a1c3 and e4a6b8c0d2f5, on a copy of realistic data.
- [ ] CI green on the draft PR, including the alembic round trip, the Postgres-only tax tests, the race tests, and the two MFA tests that cannot run locally (test_tax_phase5d2_tenant_mfa.py, test_tax_phase5d_f_mfa_hardening.py).
- [ ] Human review (someone other than the author) of the three high-risk migrations, the India GST / IRP work, and the Tenant Tax Approver change (P0-9).
- [ ] P1-5 decision pending: move obligation approval to tenant_tax_approver (today it is a tenant maker-checker).
- [ ] Confirm BILLING_SECRET_KEY is set in the production and staging environments; production boot now refuses without it.
- [ ] Vendor switches stay OFF and new packs stay unpublished at merge; enabling any of them is a separate, approved step.

### Secrets the deploy workflows need (names only)
Update 2026-12-03: after the first production deploy failed at migration e1a7c3d9b5f2 (keys missing on the VM), deploy.yml and deploy-staging.yml were changed to inject these secrets into backend/.env, stop with a clear error if a key is missing, and validate the keys before `alembic upgrade head`.
- deploy.yml (production): TAX_IDENTIFIER_ENCRYPTION_KEY, TAX_IDENTIFIER_HASH_KEY. Check that BILLING_SECRET_KEY reaches the production environment too (it is not in this workflow's secret list; the server environment may supply it).
- deploy-staging.yml: STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY, STAGING_TAX_IDENTIFIER_HASH_KEY (to be passed into its envs list and set_env block, like the existing STAGING_MFA_ENCRYPTION_KEY).
- Optional, only when the matching feature is turned on: ACCOUNTING_EXPORT_DIR (a path, not a secret). The HMRC, ABN, VIES, IRP and Stripe Tax comparator switches stay off and need no secret yet; real vendor credentials will each need their own secret name when contracts exist.
- CI workflow: now sets throwaway CI-only values for the two tax-identifier keys (placeholders, no real data).

## Migrations to review (single head f6b8d0e2a4c7)
Chain from c4d5e6f7a8b9: e1a7c3d9b5f2, f2b8d4e6a1c3, a3c5e7f9b1d4, b4d6f8a0c2e5, c5e7a9b1d3f6, d6f8b0c2e4a7, e7a9c1d3f5b8, f8b0d2e4a6c9, a9c1e3b5d7f2, b1d3f5a7c9e2, c2e4a6b8d0f3, d3f5a7b9c1e4, e4a6b8c0d2f5, f6b8d0e2a4c7. All have downgrades; none was run on Postgres. Highest risk, review first: e1a7c3d9b5f2 (encrypts existing tax IDs in place; pauses a retention trigger during backfill), f2b8d4e6a1c3 (rewrites stripe_events keys), e4a6b8c0d2f5 (widens 55 money columns; downgrade refuses if any value has a third decimal). Details per migration are in PROGRESS.md.

## New environment variables
TAX_IDENTIFIER_ENCRYPTION_KEY and TAX_IDENTIFIER_HASH_KEY (required in production; the boot guard refuses without them; the CI workflow env does not set them yet), TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS (rotation), HMRC_VAT_VERIFY_ENABLED, ABN_LOOKUP_ENABLED, VIES_VERIFY_ENABLED, STRIPE_TAX_COMPARATOR_ENABLED, IRP_LIVE_ENABLED, ACCOUNTING_EXPORT_DIR. All switches default OFF. BILLING_SECRET_KEY is now mandatory in production.

## Needs people or contracts (not faked)
- Tax Lead: approve and publish the new packs (India, EU OSS and reverse charge, UK/AU v2) and enter registry rates; approved statutory FX source and method; EUR 10,000 OSS threshold.
- Finance / Group Legal: ZoikoSuite export contract.
- Vendors: real AvaTax, Vertex and Stripe Tax credentials and recorded sandbox fixtures; ClearTax or Masters India IRP; HMRC application, ABN GUID, VIES access; licence terms for HMRC, ATO and CRA.
- Entity Controller: real seller registrations.
- Mr Lennox: record the Tenant Tax Approver amendment in the close-out register.
- Release: G1-G8 evidence and signatories.
- Security: set the two identifier keys in the vault. No credential needed rotation after the ci_log scan.

## Known gaps and decisions to confirm
- Certification flags exist but no payment, provider, e-invoice or reporting code reads them yet.
- HMRC/ATO/CRA parser fixtures and Vertex/AvaTax fixtures are synthetic; re-fit them to recorded real replies before use.
- The finalize HTTP response does not yet return the operation id; STATUTORY_PENDING is set only by the IRP flow.
- Obligation approval (P1-5) is still a tenant maker-checker: confirm whether it should go to tenant_tax_approver.
- Contract, Quotation, Subscription and price columns still hold 2 decimals (only document, tax, payment and export columns were widened).
- The identifier hash key has no re-hash job for rotation; 8 WCAG items remain open (WCAG_AUDIT.md; no conformance claimed).
- Super Admin user-admin role pickers for tenant_tax_approver and release_signatory were not reviewed.
- PROGRESS.md has a duplicated c2e4a6b8d0f3 migration line and duplicated P1-9 detail (cosmetic).

## Suggested commit plan (one per area; nothing committed yet)
.gitignore already has the docs exception; ci_log.txt and ci_log2.txt are staged for deletion.
1. Docs and baseline: docs/tax-implementation (specs/originals is ignored), evidence, .gitignore.
2. P0 secrets: identifier encryption (+e1a7c3d9b5f2), startup guard, signing fallbacks, ci_log removal.
3. P0 Stripe: OAuth state, webhook inbox, livemode, handlers, Webhook Inbox screen (+f2b8d4e6a1c3).
4. P0 governance: tenant_tax_approver, certification register, Tax & Compliance navigation (+a3c5e7f9b1d4); the ARCH-T renames can be their own commit.
5. P1 engine: FX policy, AvaTax, operations (+b4d6f8a0c2e5, c5e7a9b1d3f6).
6. P1 India and documents: GST pack, IRP, debit notes (+d6f8b0c2e4a7, e7a9c1d3f5b8, f8b0d2e4a6c9).
7. P1 accounting, Stripe and verification: export, Account Links and reconciliation, HMRC/ABN (+a9c1e3b5d7f2, b1d3f5a7c9e2, c2e4a6b8d0f3).
8. P2 sources and regions: licences, freeze, EU, UK/AU (+d3f5a7b9c1e4).
9. P2 money and providers: decimals, Vertex, comparator (+e4a6b8c0d2f5, f6b8d0e2a4c7).
10. P2 drills: restore drill, WCAG audit and tests.

Files are interleaved across items (shared routers, models, navigation), so per-area staging may need `git add -p`; migrations must keep chain order.

## Runbook: create and install the tax identifier keys (one time per environment)
Do this before deploying migration e1a7c3d9b5f2. The migration encrypts existing tax IDs; if the keys are lost afterwards those IDs cannot be recovered.
1. Generate two values on a trusted machine (never in chat or CI logs):
   - encryption key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
   - hash key: `python -c "import secrets; print(secrets.token_urlsafe(32))"`
   The encryption key must differ from MFA_ENCRYPTION_KEY. Use different values for production and staging.
2. Store both in the vault and take a second approved backup.
3. Install them, either way (the deploy now accepts both):
   - GitHub secrets: production `TAX_IDENTIFIER_ENCRYPTION_KEY`, `TAX_IDENTIFIER_HASH_KEY`; staging (environment "staging") `STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY`, `STAGING_TAX_IDENTIFIER_HASH_KEY`; or
   - directly in the VM's `backend/.env` as `TAX_IDENTIFIER_ENCRYPTION_KEY=...` and `TAX_IDENTIFIER_HASH_KEY=...` (the deploy keeps an existing value when the secret is empty).
4. Re-run the deploy. The workflow now fails before migrations, with a message naming the missing key, if either is absent or invalid.
5. Never change either value afterwards without the rotation procedure (TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS for the encryption key). The hash key has no re-hash job yet, so changing it breaks duplicate detection until one exists.
