> **Superseded by STATUS_2026-12-18.md.** This report is a record of Rounds 1 to 3 as of 4 Dec 2026 and is not current: Round 3 is now part of PR #194 (open, not merged), and the close-out register totals are in CLOSEOUT_REGISTER.md (285 records: 199 TESTED, 86 BLOCKED, none OPEN).

# Global Tax & Payments: final report (refreshed 2026-12-04, Round 3)

Two rounds of work, both merged into main (f2f6b52): **Round 1** (27 backlog items, PR #172, 14 migrations) and **Round 2** (NEXT_PROMPT_P0_GAPS.md items 1-7 and extras R2-8 to R2-18, PR #174 merged 2026-12-03 18:43, 8 migrations). The 22 migrations are not yet applied in production; they ship as ONE combined release started by merging tax/deploy-keys (workflows pass and pre-check the tax identifier keys; decision D-R2-e). Detail per item is in PROGRESS.md; decisions are there too.

## Round 3 (tax/p0-gaps, 2026-12-04): 20 items (18 commits plus the conditional R3-4, not needed, and R3-5 renumbered to R3-19); pushed, no PR
Base origin/main f2f6b52 (Rounds 1 and 2 merged; PR #172, PR #174). The earlier Release 1 and Release 2 are ONE combined release (RELEASE_RUNBOOK.md, STAGING_REHEARSAL.md on tax/deploy-keys). The production deploy result has not been reported to this work; nothing here assumes it.

| Item | What | Status |
| --- | --- | --- |
| R3-1 | Unmatched-scopes panel and backfill on the Certification modes screen | DONE |
| R3-2 | Billing-configuration typed numbers encrypted and masked (migration b5d7f9a1c3e6) | DONE (not run on Postgres) |
| R3-3 | Currency-aware input steps (discount, pricing, product, dunning fee) | DONE; about 15 other forms still use step 0.01 |
| R3-4 | Categories flake fix | NOT NEEDED (conditional item; did not fail in CI) |
| R3-5 | Renumbered to R3-19 in the plan (legacy phase-out proposal) | see R3-19 |
| R3-6 | Accounting Export screen (ZoikoSuite disabled until connected, tenant JSON download) | DONE |
| R3-7 | One merged Stripe screen, menu group Payments & Integrations | DONE (drops OAuth Connect button and extra detail rows) |
| R3-8 | Org Admin navigation group Payments and Integrations | DONE |
| R3-9 | Local demo seed script (refuses non-local databases) | DONE |
| R3-10 | Identifier hash-key rotation: re-hash job and dual-key window | DONE (Postgres and staging rehearsal still to do) |
| R3-11 | Stripe overpayment recorded as the amount actually paid; automatic_tax disabled | DONE (changes payment behaviour) |
| R3-12 | Recurring invoices re-resolve tax at each tax point (tests) | DONE |
| R3-13 | Matrix C evidence: India fake IRP, FX hold, 3-decimal currency | DONE |
| R3-14 | Matrix D: scope suspension, cross-tenant (IDOR) tests; debit-notes list now 404 for another tenant's invoice | PARTIAL (non-tax billing ids not enumerated; stripe payment-methods answers 400 not 404, no data leaked) |
| R3-15 | Error envelope {code, message, correlation_id, retryable} | DONE (REVISION_CONFLICT stays retryable: true, decision needed) |
| R3-16 | Acceptance matrix: PROVEN 40, PARTIAL 19, NOT PROVEN 1, NEEDS VENDOR 1, NEEDS PEOPLE 1 | DONE |
| R3-17 | Tenant tax guide | DONE |
| R3-18 | Super Admin tax guide | DONE |
| R3-19 | Legacy manual tax phase-out proposal | DONE |
| R3-20 | Playwright and axe checks (local only) | DONE |

Round 3 migration: b5d7f9a1c3e6 (single head now). High risk: encrypts five billing_configurations columns in place; keys required at migration time; downgrade decrypts.

Round 3 test results (evidence/full-suite-2026-12-04.md): backend chunked run 3660 tests, 3575 passed, 4 failed (the baseline four), 81 skipped; frontend CI command 260 files, 1837 tests, all passed.

Open items for the user: REVISION_CONFLICT retryable flag; seeded quote on DEMO-GBP-0001 has no rounding_mode so a governed credit note on it is refused; T12 (India SEZ/export relief) stays NOT PROVEN: decision 2026-12-04, needs Tax Lead rules before building (not built); draft invoice PDF in the browser shows masked registration numbers; billing_admin has no menu entry for the merged Stripe screen.

### Round 3 follow-ups (2026-12-04, same branch)
- Postgres tests: `test_tax_debit_numbering_pg.py` import fixed and added to the race command; new `test_invoice_revision_triggers_pg.py` added to the PG list (neither run locally; CI is the first run).
- Legal documents print the seller's and business buyer's FULL tax numbers (invoice, credit note, debit note); new server route `GET /api/v1/tax/credit-notes/{id}/pdf`; the browser invoice preview is labelled and no longer downloads or prints; invoice and credit-note Download use the server PDF. Decision: no endpoint that returns full numbers to the browser.
- Decisions applied: REVISION_CONFLICT retryable=false; payment-methods 404 for another tenant's customer; Stripe menu entry for billing_admin; currency steps on the remaining money forms; DEMO-GBP-0001 quote has rounding_mode half_up.
- T12 (India SEZ/export relief): needs Tax Lead rules before building (not built).
- Verification: backend 3590 passed, 4 baseline failures, 88 skipped; frontend 262 files, 1864 tests passed; Playwright and axe 23 of 23 (local). Evidence: evidence/full-suite-2026-12-04-followups.md.
- Still open: collections/dunning case screens use the organization base currency for their input step; penalty and interest values in dashboard settings stay at step 0.01.

## Status
"DONE" means built and tested locally on SQLite with fakes. It does not mean certified or live: every external vendor switch is OFF, every new rule pack is unpublished pending Tax Lead approval, every certification flag is in audit mode (E_INVOICE enforces), and no migration has been run on Postgres.

### Round 1 (on main): 27 of 27 DONE
| Area | Items |
| --- | --- |
| Secrets and identifiers | P0-2 encrypted + masked tax IDs, P0-3 prod boot guard and no signing fallbacks, P0-4 CI logs scanned and removed |
| Stripe and webhooks | P0-5 one-time OAuth state, P0-6 durable inbox + worker + DLQ + replay, P0-7 unique key + livemode, P0-8 missing handlers |
| Governance | P0-9 tenant_tax_approver, P0-10 certification register (6 flags, G1-G8, release_signatory), P0-11 ARCH-T prefixes, D6 navigation |
| Tax engine | P1-1 statutory FX policy + snapshot + hold, P1-2 AvaTax adapter, P1-3 persisted operations |
| India and documents | P1-4 GST pack/GSTIN/HSN-SAC, P1-5 IRP contract + fake, P1-6 debit notes + numbering |
| Accounting and Stripe | P1-7 accounting export, P1-8 Account Links + payout/fee reconciliation, P1-9 HMRC/ABN adapters |
| Expansion | P2-1 parsers + licences, P2-2 licence freeze, P2-3 EU, P2-4 UK/AU categories, P2-5 0/3-decimal money, P2-6 Vertex + Stripe Tax comparator, P2-7 restore drill + WCAG audit |

### Round 2 (merged, PR #174): 17 DONE, 1 PARTIAL
| Item | What | Status |
| --- | --- | --- |
| R2-1 | Platform Roles screen (every PlatformRole, G1-G8 checklist), MFA step-up, audit, no self-assignment, last-approver guard, go-live runbook | DONE |
| R2-2 | Certification flags enforced: resolver, per-flag off/audit/enforce modes, eight enforcement points, grandfathering by signed exception, read-only DevOps inventory script | DONE |
| R2-3 | Legal-basis approval moves to tenant_tax_approver | DONE |
| R2-4 | Finalize returns an operation (expected_revision, 202, 409 REVISION_CONFLICT) | DONE |
| R2-5 | Stripe onboarding and payout reconciliation screens (Org Admin); payout.paid / payout.failed through the inbox | DONE |
| R2-6 | Contract, quotation, subscription, discount and price columns to the 0/3-decimal model | DONE |
| R2-7 | Hash-key rotation note and re-hash job design | DONE (docs); the job itself is R3-10, see "R2-7 / R3-10" below |
| R2-8 | Last-holder guard on every path that exists (role change, user status, tenant user delete/update) for tenant_tax_approver and release_signatory | DONE |
| R2-9 | SellerLegalEntity.primary_tax_id encrypted and masked | DONE |
| R2-10 | Seller-company picker on invoice create/detail and quote create | DONE |
| R2-11 | "Zoiko tax approver" wording | DONE |
| R2-12 | India and document screens: GSTIN feedback, HSN/SAC, CGST/SGST/IGST split, IRP status, debit notes (list, detail, create, PDF), invoice PDF download | DONE |
| R2-13 | Accessibility fixes and axe checks for the 8 open WCAG items and the Round 2 screens | PARTIAL: measured contrast, target size, reflow, real-browser keyboard walk and screen-reader pass cannot be done in jsdom; no conformance claimed |
| R2-14 | E-invoice obligation approval to tenant_tax_approver; audited view-only evidence for the approver; certification modes screen; organizations.tax_no and billing_configurations.tax_number encrypted | DONE |
| R2-15 | Remaining money columns, Decimal analytics, frontend currency inputs, document-creation currency guard (payment-detail allocate cap follow-up included) | DONE |
| R2-16 | Certification matching: seller required, registration in the match, backfill action, enforce-mode guard | DONE |
| R2-17 | invoices.revision bumped by database triggers for every change, including bulk SQL | DONE |
| R2-18 | Step-up happy-path test in the MFA suites; both MFA suites now run locally | DONE |

Also done in this round: the flaky-test fix for the identifier ciphertext checks (see Test results), and the regressions found by the full run (see Test results).

## Test results
Evidence file: evidence/full-suite-2026-12-03.md. Commands used no secret values (keys generated per run; Postgres URL is a placeholder that is never reached; unit tests use in-memory SQLite).
- Backend, full suite, parallel (`-n 2 --dist loadfile --timeout=300`, JUnit XML; `*_pg.py` excluded): **3405 passed, 4 failed** (the 4 known baseline failures, listed below), 27:01, no test hit the 300 s timeout. The first run had 30 failures: 4 baseline, 3 memory casualties that pass serially, 23 regressions of ours (all fixed). 50 repetitions of the identifier-encryption tests with fresh keys: 50 passed.
- Frontend, full suite (vitest): 245 files, 1738 tests: **1737 passed, 1 failed**, 223 s. The failure is the known load-dependent flake `categories.b4.hardening.test.jsx` (passes 20/20 alone, 5/5 with its folder, 10/10 on origin/main alone); details in `evidence/full-suite-2026-12-03.md`.
- Known baseline failures (4, fail identically on origin/main, not ours): tests/privacy/test_tax_phase4d0_gates.py::test_coverage_needs_a_signed_in_user (503 instead of 401, needs a reachable Postgres), tests/test_email_t0_security.py::test_ops_t0_alerts_route_to_internal_channels (needs Postgres), tests/test_stripe_plane2.py TestStripeConnect x2 (backend/.env holds STRIPE_CONNECT_CLIENT_ID).
- CI only (not run locally, not counted as passed): every `*_pg.py` test, the race tests (TAX_PG_RACE_COMMITS=1), and the alembic upgrade/downgrade round trip for all 22 migrations.
- Regressions our work caused in the first full run, all fixed (first run: 30 failed; 4 baseline, 3 memory casualties of the parallel run that pass serially, 23 ours):
  - 13 tests in tests/privacy/test_tax_certification_register.py (R2-16 made seller_entity_id required; the test helper now creates a real seller entity and uses the closed scope vocabulary);
  - 8 tests in tests/privacy/test_tax_phase7_shadow.py (the R2-2 certification gate ran inside the shadow comparison, whose stand-in activations have no transaction_class; the shadow run now skips the gate, it never issues);
  - tests/test_tax_vertex_and_comparator.py (a CLF invoice is now blocked by the R2-15 currency guard; the test opens the guard to test the tax refusal) and tests/test_tax_phase3a_governed.py CLF/UYW cases (same);
  - tests/test_tax_restore_drill.py (the data-only restore re-fired the new invoice triggers and inflated invoices.revision; the harness now loads the rows with the triggers off, see "Restore note" below).
- Flaky test (fixed): short plaintext fragments ("GB", "123") asserted absent from random base64 ciphertext failed by chance (tests/test_tax_identifier_encryption.py and the R2-9 and R2-14 test files). Replaced by checks that cannot fail by chance. 50-run repetition: see the evidence file.
- Timeouts: no test reached the 300-second limit. The serial runs that stalled near 14% and 55% were killed by a session restart, and the 8-worker run ran out of memory (about 1 GB per worker; 0.9 GB free of 7.8 GB); 2 workers were used.
- Suggestion (not done): CI could use pytest-xdist and pytest-timeout the same way. They were installed in the local backend venv only, not in requirements.txt.
- backend/evidence/privacy_control_report.json is regenerated by the suite; it was restored with git checkout and is not part of any commit.
- Mutation checks were done for every guard (see the per-item sections in PROGRESS.md).

## Release plan: ONE combined release (updated 2026-12-04)
Production is at c4d5e6f7a8b9. Round 1 (PR #172) and Round 2 (PR #174, merged 2026-12-03 18:43) are both on main (f2f6b52). None of their 22 migrations has been applied in production (the first deploy of Round 1 stopped at e1a7c3d9b5f2 because the identifier keys were missing on the VM). The earlier "Release 1" and "Release 2" are therefore one combined release: merging tax/deploy-keys into main starts the production deploy of ALL 22 migrations at once. Step-by-step: RELEASE_RUNBOOK.md. Staging rehearsal: STAGING_REHEARSAL.md (ref main). PR text: PR_DEPLOY_KEYS.md.

Migration chain (single head f1a3c5e7b9d2), after c4d5e6f7a8b9:
- Round 1 (14): e1a7c3d9b5f2, f2b8d4e6a1c3, a3c5e7f9b1d4, b4d6f8a0c2e5, c5e7a9b1d3f6, d6f8b0c2e4a7, e7a9c1d3f5b8, f8b0d2e4a6c9, a9c1e3b5d7f2, b1d3f5a7c9e2, c2e4a6b8d0f3, d3f5a7b9c1e4, e4a6b8c0d2f5, f6b8d0e2a4c7.
- Round 2 (8): a7c9e1f3b5d8 (R2-2), b8d0f2a4c6e1 (R2-4), d0f2b4c6e8a1 (R2-6), c9e1a3b5d7f0 (R2-9), e3a5c7d9f1b4 (R2-16), f7a9c1e3b5d0 (R2-17), b4e6a8c0d2f3 (R2-14), f1a3c5e7b9d2 (R2-15).

High risk (review and rehearse first):
- e1a7c3d9b5f2: encrypts existing tax IDs in place, pauses a retention trigger during the backfill, needs both keys.
- f2b8d4e6a1c3: rewrites stripe_events keys.
- e4a6b8c0d2f5: widens 55 money columns with a table rewrite; downgrade refuses on a third decimal.
- d0f2b4c6e8a1 (29 columns) and f1a3c5e7b9d2 (17 columns): NUMERIC(14,2) to NUMERIC(15,3) with a table rewrite; downgrades refuse on a nonzero third decimal.
- c9e1a3b5d7f0 and b4e6a8c0d2f3: encrypt existing plaintext in place (seller primary tax IDs; organizations.tax_no and the billing_configurations.tax_number copy); need both keys; fail before any change when a key is missing; downgrades decrypt back.
- f7a9c1e3b5d0: Postgres triggers own invoices.revision; a data-only restore fires them (see Restore note).
Lower risk: a7c9e1f3b5d8 (one column, one table, six platform_settings keys; the seed INSERT casts its parameters since 3e9bdab), b8d0f2a4c6e1 (invoices.revision with a constant default), e3a5c7d9f1b4 (one nullable FK column), and the remaining Round 1 migrations.

Pre-deploy checklist (all must be ticked):
- [ ] TAX_IDENTIFIER_ENCRYPTION_KEY and TAX_IDENTIFIER_HASH_KEY created on a trusted machine, stored in the vault with a second approved backup copy, and installed (GitHub secrets, or the server's backend/.env). The encryption key differs from MFA_ENCRYPTION_KEY. Losing them makes encrypted tax IDs unrecoverable. Staging uses a DIFFERENT pair (STAGING_TAX_IDENTIFIER_*).
- [ ] BILLING_SECRET_KEY confirmed in production and staging (production boot refuses without it).
- [ ] Fresh production database backup taken, its name and time noted, and the restore procedure read (RESTORE_DRILL.md, including the revision-trigger restore note).
- [ ] Staging rehearsal of all 22 migrations from ref main passed (STAGING_REHEARSAL.md), including downgrade and re-upgrade of the high-risk ones.
- [ ] CI green on main: backend-tests, frontend-tests, Postgres round trip, *_pg.py and race tests.
- [ ] Branch protection on main (required checks and one approving review).
- [ ] At least two people chosen for tenant_tax_approver (not the people who publish tax rules).
- [ ] Rugvedh told (PR #171 trial and plan-management changes go live); support told (Super Admins no longer approve tenants' refunds, write-offs or credit notes).
- [ ] Vendor switches OFF, new packs unpublished, certification flags in audit mode (E_INVOICE enforces) at deploy.
- [ ] Moving any flag from audit to enforce is a separate approved step after the deploy, one flag at a time, only after grandfathered scopes exist (R2-2 section). The currency guard is understood: new documents in currencies other than the 2-decimal ISO currencies, JPY and KWD are refused with CURRENCY_NOT_SUPPORTED_YET.
- [ ] After deploy: assign the first tenant_tax_approver (Go-live runbook below); nothing can be approved until one exists.

### Restore note (found while fixing the restore drill)
invoices.revision is owned by triggers (R2-17). A data-only restore re-fires the invoice_items triggers and would raise every restored invoice's revision, so clients holding an old expected_revision would get 409. Restore with triggers off (pg_restore --disable-triggers as a superuser, or SET session_replication_role = replica for the load) so the saved revision is kept. The drill harness (tests/restore_drill) now loads rows with the SQLite triggers dropped and recreates them afterwards. RESTORE_DRILL.md carries the same note.

## Secrets the deploy workflows need (names only)
- deploy.yml (production): TAX_IDENTIFIER_ENCRYPTION_KEY, TAX_IDENTIFIER_HASH_KEY (tax/deploy-keys). Check that BILLING_SECRET_KEY reaches the production environment too.
- deploy-staging.yml: STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY, STAGING_TAX_IDENTIFIER_HASH_KEY.
- CI workflow: sets throwaway CI-only values for the two keys (placeholders).
- Optional, only when the matching feature is turned on: ACCOUNTING_EXPORT_DIR (a path, not a secret). Real vendor credentials will each need their own secret name when contracts exist.

## New environment variables and settings
- TAX_IDENTIFIER_ENCRYPTION_KEY and TAX_IDENTIFIER_HASH_KEY (required in production; the boot guard refuses without them), TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS (rotation), TAX_IDENTIFIER_HASH_KEY_PREVIOUS (R3-10, hash-key rotation window only).
- HMRC_VAT_VERIFY_ENABLED, ABN_LOOKUP_ENABLED, VIES_VERIFY_ENABLED, STRIPE_TAX_COMPARATOR_ENABLED, IRP_LIVE_ENABLED, ACCOUNTING_EXPORT_DIR. All switches default OFF. BILLING_SECRET_KEY is mandatory in production.
- R2-2: TAX_CERT_ENFORCE_<FLAG> (FLAG = PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING; off | audit | enforce), an emergency override that wins over the stored mode. Normal changes: PUT /api/v1/super-admin/tax-certification/modes/{flag} or the Certification modes screen. New platform_settings keys (migration a7c9e1f3b5d8): tax_cert_enforce_payments, _tax_native, _tax_provider, _tenant_managed, _e_invoice, _reporting (defaults audit, E_INVOICE enforce).
- Test tooling only (not in requirements.txt): pytest-xdist, pytest-timeout.

## Open decisions and known gaps
Decided by the user on 2026-12-03 and now implemented: e-invoice obligation approval to the Zoiko approver (D-R2-a), approver evidence view (D-R2-b), flag-mode panel (D-R2-c), organizations.tax_no encryption (D-R2-d), tax/deploy-keys own PR first (D-R2-e). Still open:
- Tax Lead: plan to phase legacy manual tax into certified scopes (legacy manual finalize is only audit-logged; gating it would block all existing invoicing). Review the closed scope vocabulary (CERT_FLAG_ENFORCEMENT_PLAN.md).
- Certification: the unmatched-scopes list and backfill action have a platform-administrator panel on the Certification modes screen since R3-1 (the DevOps inventory script remains). Existing scopes that have a seller but no registration stop matching registration-using requests until the backfill sets it. No flag may leave audit mode until grandfathered scopes exist.
- Money: customer balance, dunning, collections, revenue-recognition columns are widened (R2-15) and the discount, pricing, product and dunning-fee forms take their input step and validation from the currency since R3-3 (contract, quotation, subscription, customer credit-limit, settings and payment-wizard amount fields still use 0.01); the Postgres rewrite of the 46 widened columns is untested; currencies outside the covered list are blocked.
- Billing configuration: the typed numbers (gst, vat, pan, tin, business registration) are encrypted and masked since R3-2 (migration b5d7f9a1c3e6, not yet reviewed or run on Postgres). The draft invoice PDF preview in the browser prints the masked value (the server PDF prints the real one).
- Finalize: quote_id and Idempotency-Key from Doc 02 are not used; the 200 response does not include the operation id; invoice edit routes do not accept expected_revision.
- Hash key rotation: the re-hash job and dual-key window exist since R3-10 (runbook below; Postgres run and a staging rehearsal still to do); HMRC/ATO/CRA/Vertex/AvaTax fixtures are synthetic; client-side draft PDF preview has no GST split or IRN; debit-note IRN and debit-note email are not built; the web screen shows the signed QR as text (the PDF draws it).
- Accessibility (R2-13 PARTIAL): items that need a real browser or a person (measured contrast, target size, reflow, keyboard walk, screen-reader pass, plain-language review) stay open in WCAG_AUDIT.md; no conformance is claimed.
- Postgres: all 22 migrations, the revision triggers and the *_pg.py and race tests have only run on SQLite so far.

## Needs people or contracts (not faked)
- Tax Lead: approve and publish the new packs (India, EU OSS and reverse charge, UK/AU v2) and enter registry rates; approved statutory FX source and method; EUR 10,000 OSS threshold; phase-in plan for legacy manual tax.
- Finance / Group Legal: ZoikoSuite export contract.
- Vendors: real AvaTax, Vertex and Stripe Tax credentials and recorded sandbox fixtures; ClearTax or Masters India IRP; HMRC application, ABN GUID, VIES access; licence terms for HMRC, ATO and CRA.
- Entity Controller: real seller registrations.
- Mr Lennox: record the Tenant Tax Approver amendment in the close-out register.
- Release: G1-G8 evidence and named signatories.
- Security / DevOps: identifier keys in the vault and on the server, STAGING_TAX_IDENTIFIER_* secrets.
- Accessibility: someone to do the real-browser and screen-reader pass.

## Proposed commit plan (nothing committed; one commit per item, in migration-chain order)
Files are interleaved across items (shared routers, models, services, navigation, PROGRESS/GAP_MAP), so per-item staging needs `git add -p`. Migration commits must keep chain order, which is why R2-14 and R2-15 come last. backend/evidence/privacy_control_report.json and backend/.env are never staged. NEXT_PROMPT_P0_GAPS.md and CERT_FLAG_ENFORCEMENT_PLAN.md are untracked docs: include them in the first commit that needs them.
1. R2-1 Platform Roles: super_admin/platform_role_service.py, router, PlatformRolesPage + service + tests, roles.js, BillingShell, App.jsx.
2. R2-2 Certification enforcement (+ a7c9e1f3b5d8): certification_resolver/enforcement/models/service/router, determination_service, issuance_gate, provider_issuance, einvoice_service, payment/stripe/invoice/export services, capabilities, enums, scripts/cert_flag_inventory.py, CertificationScreen, shadow_service skip, tests.
3. R2-3 Legal-basis approver: tax/router.py, tenant_approvals.py, ObligationScreens, TenantApprovalsScreen, TAX_ROLES_GUIDE.md, tests.
4. R2-4 Finalize operation (+ b8d0f2a4c6e1): invoice_router/service, schemas, exceptions, invoice-detail, tests. (The ORM hook it added is replaced in R2-17.)
5. R2-5 Stripe screens and payout events: stripe_account_link service/router, stripe_service, StripeOnboardingPage, PayoutReconciliationPage, service, tests.
6. R2-6 Money columns (+ d0f2b4c6e8a1): money_type.py, billing/models.py, currency_utils.format_amount, calculation/invoice/contract/payment/pricing/quote/credit/refund/write-off services, reminder task, tests.
7. R2-7 Key rotation note: FINAL_REPORT.md section only.
8. R2-8 Last-holder guard: platform_role_service.guard_last_holder, user_admin_service, auth/router, tests.
9. R2-9 Seller primary tax ID (+ c9e1a3b5d7f0): tax/models.py, schemas, legal_entity_service, EntityScreens, tests.
10. R2-10 Seller picker: billing/tax/seller-entity-picker, draft-seller-entity-card, invoice wizard, invoice detail, quotation-create, quote schemas, tests.
11. R2-11 Wording: exception_service, legal_entity_service message, governed-tax-status.jsx, test.
12. R2-12 India and document screens: indiaGst.js, GstinInput, IndiaScreens, governed-tax-panel, debit-notes screens, tax router (debit-note and invoice PDF routes), document_statutory.py, pdf_service, tests.
13. R2-13 Accessibility: Round2Screens.a11y.test, BillingShell.a11y.test, shared components, WCAG_AUDIT.md.
14. R2-16 Certification matching (+ e3a5c7d9f1b4): certification resolver/service/router/models, determination_service, inventory script, CertificationScreen, tests (including the register test fix).
15. R2-17 Invoice revision triggers (+ f7a9c1e3b5d0): billing/models.py triggers, invoice_service, tests, tests/restore_drill change, RESTORE_DRILL.md note.
16. R2-14 Approver evidence, modes screen, tax_no (+ b4e6a8c0d2f3): tenant_approvals, tax router (obligation approve/reject, evidence routes), certification modes screen and nav, organization/billing-config encryption, PDF, tests.
17. R2-15 Finish 3-decimal money (+ f1a3c5e7b9d2): currency_guard.py, currency_utils (money_json, split_amount), revenue/customer/dunning/collections/analytics services, frontend utils/currency.js and input steps, payment-detail follow-up and its test, tests.
18. R2-18 MFA suite step-up test: tests/privacy/test_tax_phase5d2_tenant_mfa.py.
19. Test fix: identifier ciphertext checks (the three test files), test_tax_vertex_and_comparator and test_tax_phase3a_governed currency-guard opens (these two may be squashed into R2-15).
20. Docs refresh: PROGRESS.md, GAP_MAP.md, FINAL_REPORT.md, evidence/full-suite-2026-12-03.md.

## Go-live runbook: assign the first tenant_tax_approver

Nobody can approve a tenant's tax activation, regime change, legal basis or e-invoice obligation until one active Super Admin holds the `tenant_tax_approver` platform role. After the Platform Roles screen ships (Super Admin, Platform, Platform Roles) use it; it calls the same endpoint as below. Use placeholders only here; never paste real user IDs or tokens into this document or a ticket.

Who: a platform administrator (the only role holding `platform_role.manage`). The target must be a different person: assigning `tenant_tax_approver`, `tax_publisher` or `release_signatory` to yourself is refused.

MFA: the change needs a fresh MFA step-up (the same one used for tax approvals). Both people need MFA enrolled, the caller's factor must be older than the cooling-off period (TAX_STEP_UP_NEW_FACTOR_DELAY_HOURS), and TAX_REGISTRY_STEP_UP_REQUIRED must stay true in production. Without a code the call returns 400 with error code `TAX_REGISTRY_STEP_UP_REQUIRED`; resend it with `code` (authenticator) or `recovery_code`.

1. Find the target's user ID: `GET /api/super-admin/users?role=super_admin&search=<email>` (Authorization: Bearer <platform-admin-access-token>). Read `id` from the matching row.
2. Assign the role:

```
curl -X PUT "https://<api-host>/api/super-admin/users/<TARGET_USER_ID>/platform-role?platform_role=tenant_tax_approver"   -H "Authorization: Bearer <PLATFORM_ADMIN_ACCESS_TOKEN>"   -H "Content-Type: application/json"   -d '{"code": "<CURRENT_6_DIGIT_MFA_CODE>", "reason": "Go-live: first tenant tax approver"}'
```

   Success: 200 `{"message": "Platform role for <email> set to tenant_tax_approver."}`. For `release_signatory` add `"gates": ["G1", "G2"]` (any of G1 to G8) to the body; the screen does the same with a checklist.
3. Confirm: `GET /api/super-admin/users/<TARGET_USER_ID>/platform-role` returns `platform_role: "tenant_tax_approver"`. Confirm in the audit log: `GET /api/super-admin/audit-logs?entity_type=User&actor_id=<PLATFORM_ADMIN_USER_ID>` shows an `update` entry with `entity_id` = the target, `old_values.platform_role` and `new_values.platform_role = "tenant_tax_approver"`, the actor, the reason, and `metadata.step_up: true`.
4. The new approver signs in, sees "Tenant Approvals" in the Super Admin menu, and decides proposals (each decision needs MFA).

Guards to expect: the last active tenant_tax_approver cannot be removed, deactivated or have the role changed while activations, regime changes, legal bases or e-invoice obligations are waiting (409 `LAST_TENANT_TAX_APPROVER`); the same for the last release_signatory holding a gate with a pending sign-off (409 `LAST_RELEASE_SIGNATORY`). Assign a second holder first. There is no Super Admin user delete or suspend endpoint today; any new one must call `guard_last_holder`.

## R2-2: certification flag enforcement (open item for the Tax Lead)

Certification flags are enforced (see CERT_FLAG_ENFORCEMENT_PLAN.md, "Step B as built"). Every flag starts in audit mode (it logs what it would have blocked and lets the request through) except E_INVOICE, which enforces from the start because nothing uses it live yet. Moving a flag to enforce is done one flag at a time by a platform administrator (MFA step-up, a reason, an audit entry): PUT /api/v1/super-admin/tax-certification/modes/{flag}, or the Certification modes screen at /super-admin/certification-modes (platform_administrator only); release_signatory, tax_publisher and auditor see the modes read-only on Certification & Release. The move to enforce is refused (409 CERT_SCOPES_UNMATCHED) while any scope has no seller (R2-16). Before any flag leaves audit mode, DevOps runs backend/scripts/cert_flag_inventory.py (read-only, SELECT only, explicit --database-url) so grandfathered scopes can be prepared for tenants that are live today. Recommended order: E_INVOICE (already), REPORTING, TAX_PROVIDER, TAX_NATIVE, TENANT_MANAGED, PAYMENTS last.

Matching rule (R2-16): a request matches a scope by exact equality on the internal seller entity id, jurisdiction, scenario, tax route, FX policy, payment model, document capability, pack version and the internal registration id. A scope bound to a registration serves only requests using it; a scope with none serves only requests that have none (payment, export, legal-basis tax). No wildcards; no match is CERT_NO_SCOPE (blocks in enforce mode, logged in audit mode).

Open item for the Tax Lead: plan to phase legacy manual tax into certified scopes. Legacy manual tax (the default for existing seller entities) is only audit-logged at invoice finalize; it is not gated by TENANT_MANAGED, because gating it would block all existing invoicing. Doc 02 says tenant-managed mode needs an approved seller and scenario, so the Tax Lead should plan how each legacy seller moves into a certified TENANT_MANAGED scope (or onto a governed engine), and by when.

## R2-7 / R3-10: identifier key rotation

**TAX_IDENTIFIER_HASH_KEY can be rotated since R3-10** (dual-key read window plus a resumable, idempotent re-hash job). The lookup hashes (value_hash on customer tax IDs, registration_number_hash on seller registrations, primary_tax_id_hash on seller legal entities, tax_no_hash on organizations, and seller_gstin_hash on India e-invoice records) are HMAC-SHA256 values computed with this key, organisation-scoped. billing_configurations has no hash column (the typed registration numbers added in R3-2 are looked up nowhere, so they carry only the encrypted value).

TAX_IDENTIFIER_ENCRYPTION_KEY has a partial path: TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS lets the app decrypt older envelopes while new writes use the new key. There is still no job that re-encrypts old rows, so the previous encryption key must be kept until one exists. The re-hash job below does NOT change ciphertext.

### How it works
- New setting TAX_IDENTIFIER_HASH_KEY_PREVIOUS (empty outside a rotation). While it is set, identifier_crypto accepts a stored hash made with either key: `identifier_hash_candidates` (current first, then previous), `identifier_hash_matches` (constant-time) and `identifier_hash_clause` (a SQL `IN` filter; always combined with an organization_id filter). New writes always use the current key.
- Job: backend/scripts/rehash_tax_identifiers.py (service: app/modules/tax/identifier_rehash.py). Tables: customer_tax_ids, entity_tax_registrations, seller_legal_entities, organizations, einvoice_records. It walks each table by primary key in batches (default 500), decrypts the identifier, writes the hash under the current key and the last 4 characters, and skips rows that are already current. Each batch commits on its own.
- Safety: it refuses to run unless the previous key is set and different from the current key (nothing changed); the default is a dry run (counts only); it needs `--database-url` (no default, backend/.env is never read for the URL); keys come from the environment, never from the command line.
- Audit and logs: one platform audit entry (entity type tax_identifier_hash_rotation, action update) at start, at finish and on failure, with counts and the error class only; one log line per batch with counts only. No identifier, hash or key is ever written to a log or an audit entry.
- Resume: `--checkpoint-file` holds {table: last primary key done} (ids only), rewritten after every batch. After a crash or a stop, run the same command again: finished batches are skipped, and rows already current are never written again.

### Runbook (DevOps; production only after staging has been rehearsed)
1. Staging first, on a copy of production-like data. Take a database backup before every run and test the restore (RESTORE_DRILL.md).
2. Generate the new key (`python -c "import secrets;print(secrets.token_urlsafe(32))"`), store it in the vault and in a second approved location. Do not delete the old one.
3. Open the window: set TAX_IDENTIFIER_HASH_KEY_PREVIOUS = the old key and TAX_IDENTIFIER_HASH_KEY = the new key on every app instance and on the host that runs the job; restart the app. Lookups now accept either key.
4. Dry run: `python -m scripts.rehash_tax_identifiers --database-url <url>` (counts: rows, updated, from_previous_key, unknown_source). `unknown_source` should be 0; a non-zero value means some rows were hashed with a key that is neither (investigate before applying; the job still repairs them because it recomputes from the decrypted identifier).
5. Apply: `python -m scripts.rehash_tax_identifiers --database-url <url> --apply --checkpoint-file rehash.json`. If it stops, run the same command again.
6. Verify: `python -m scripts.rehash_tax_identifiers --database-url <url> --verify` (read-only). Exit code 0 and `stale=0` for every table means every hash is on the current key. Any stale row: run step 5 again.
7. Exit: only after step 6 is clean, remove TAX_IDENTIFIER_HASH_KEY_PREVIOUS from every instance and restart (window closed). Run `--verify` once more. Keep the old key in the vault for the retention period of the backups taken before the rotation (a restored backup holds old-key hashes; re-open the window and re-run the job after such a restore).
8. Failure: the audit trail shows `failure` with the error class. A wrong or missing encryption key fails the job before any later batch; fix the keys and run again. Nothing needs to be undone: rows are either on the old or the new hash, and both are accepted while the window is open. To abandon the rotation, restore TAX_IDENTIFIER_HASH_KEY to the old value only if no row was re-hashed, otherwise keep the new key and finish the job.
9. Do not run the job without a window open, and do not change the hash key without it: with no previous key every stored hash stops matching.

### Not covered
Re-encryption of envelopes with a new encryption key (no job yet); billing_customers.gst_number, vat_number, pan, tin and tax_id (plaintext customer columns, as before); organizations.registration_number (plaintext). The Postgres behaviour of the job is untested locally (SQLite with fakes only).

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
5. Never change either value afterwards without the rotation procedure (TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS for the encryption key). To change the hash key use the rotation window and the re-hash job described above (R3-10); changing it without them breaks duplicate detection and lookups.
