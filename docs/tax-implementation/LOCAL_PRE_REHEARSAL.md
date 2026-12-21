# Local pre-rehearsal of RELEASE_PACK_2026-12.md section 5 (items 1 to 41)

Written for: the owner of tax/p0-gaps and the person who will run the real staging rehearsal.

**Date:** 21 December 2026. **Branch:** tax/p0-gaps at the head named in git (local only, nothing pushed). **Mode:** local only, synthetic data, no push, no GitHub changes.

## How this was done, and what it is not
- The staging rehearsal is a person clicking through a deployed staging system. That cannot be done here (no staging, no browser session, no MFA device, no SMTP, no PDF viewer).
- Instead, every item was mapped to the automated tests that drive the real application code (FastAPI TestClient and the real services) against the synthetic fixtures and SQLite, with all rollout flags at their default (OFF); flag-specific items (26 regime migration, 25 rollout controls, 27 ZoikoSuite export, the 18 Dec flags) were also exercised with the flag ON by their tests. Screen items were checked with the frontend vitest tests.
- Result: **no failure was found, so no code change was needed.** This does NOT replace the staging rehearsal: items marked PARTIAL or with a note still need a person on staging (rendered PDF, real SMTP, browser sign-in with MFA, screenshots).
- Local smoke: `/ready` answered 200; an unauthenticated request to a billing route answered 401; `POST /auth/login` with an unknown synthetic email answered 404 (a 4xx, as the checklist requires; note a 404 for an unknown user is a pre-existing choice, not changed). `alembic heads` = one head `b3d5f7a9c1e2`; test_alembic_graph 5 passed.

## Batches run (targeted tests only)

| Batch | Items | Result |
|---|---|---|
| G1 | 1, 14, 15, 17, 18, 19 | 111 passed |
| G2 | 2 to 6, 13, 22 | 142 passed |
| G3 | 7 to 10 | 104 passed |
| G4 | 11, 12, 16, 20, 21 | 78 passed |
| G5 | 23 to 29 | 323 passed, 1 skipped |
| G6 | 30 to 34 | 67 passed |
| G7 | 35 to 39, 41 | 79 passed |
| Frontend (vitest, 9 files) | 6, 16, 23 to 25, 27, 34, 35, 40, 41 | 68 passed |

## Per item

| # | Check | Covered by | Result | Not covered locally |
|---|---|---|---|---|
| 1 | Org Admin MFA sign-in, dashboard loads | G1: test_mfa_service, test_my_capabilities | PASS (API/service level) | The browser sign-in and dashboard render need staging. |
| 2 | Tax Governance: Overview, Legal entities, Registrations load | G2: test_tax_control_center_api, test_tax_phase3a_reports_access | PASS (API) | Screen render not checked. |
| 3 | Tax liabilities table, wording, evidence seal, CSV export + audit | G2: test_tax_liability_report | PASS (API) | Visual wording not checked. |
| 4 | Rule history lists rate versions with valid dates | G2: test_tax_liability_report (rule history) | PASS (API) |  |
| 5 | Failed calculations: reasons, owner, severity, next action | G2: test_tax_liability_report (failed calculations) | PASS (API) |  |
| 6 | Billing Admin does not see the three tax report menu items | G2: test_tax_phase3a_reports_access; frontend useCapabilities test | PASS | Backend 403 and capability list; menu hiding by vitest. |
| 7 | UK governed invoice finalizes with tax lines and full seller number | G3: test_tax_phase3a_governed, test_tax_commit_void_adjust | PASS (API) |  |
| 8 | PDF shows full tax numbers, totals, no 'tax unavailable' | G3: issuance and snapshot tests | PARTIAL | Data used for the PDF is tested; the rendered PDF itself was not opened. Check on staging. |
| 9 | Credit note reverses tax lines; liability drops once issued | G3: test_tax_commit_void_adjust, test_tax_debit_notes; G2 liability report | PASS (API) |  |
| 10 | India export to buyer outside India refused INDIA_EXPORT_RULES_NOT_APPROVED, listed on Exceptions | G3: test_tax_india_failclosed | PASS (API) |  |
| 11 | Payments loads; no live key or secret visible | G4: test_online_payment_readiness; G2 tax log hygiene | PASS (API) | No screen check. |
| 12 | Pay-now link renders; unconnected tenant sees 'not configured' | G4: test_public_links, test_online_payment_readiness | PASS (API) |  |
| 13 | Taxes > Exceptions lists owner, severity, next action | G2: test_tax_control_center_api | PASS (API) |  |
| 14 | Certification & Release loads; flag modes audit except E_INVOICE | G1: test_tax_certification_register, test_cert_flag_enforcement | PASS (API) |  |
| 15 | Would-have-blocked opens for signatory, publisher, auditor; finance read-only cannot | G1: test_would_have_blocked | PASS (API) |  |
| 16 | Market capabilities shows every country as Catalogued | G4: test_market_capabilities; frontend MarketCapabilitiesPage | PASS |  |
| 17 | Operations health for reliability operator and auditor, provisional thresholds labelled | G1: test_tax_operations_api | PASS (API) |  |
| 18 | Grandfathering dry-run returns a preview and creates nothing | G1: test_would_have_blocked / test_cert_flag_enforcement (dry-run) | PASS (API) | MFA prompt not exercised in a browser. |
| 19 | Webhook inbox replay asks for an authenticator code | G1: test_webhook_inbox_access, test_stripe_webhook_inbox | PASS (API) |  |
| 20 | India evidence opens for Org Admin; LUT/bond recorded and listed; Billing Admin does not see it | G4: test_india_evidence_api | PASS (API) |  |
| 21 | SEZ unit: Yes holds quote INDIA_SEZ_RULES_NOT_APPROVED; No clears | G4: test_tax_india_gst; G3 test_tax_india_failclosed | PASS (API) |  |
| 22 | Second tenant sees none of the first tenant's data | G2: test_tax_tenant_isolation_guards, test_idor_r314 | PASS |  |
| 23 | Approvals inbox: create, approve, reject with reason, bell notice, no self-approval | G5: test_fa_inbox, test_fa_self_approval, test_fa_rules_matrix; frontend ApprovalsPage | PASS |  |
| 24 | Inviting a Finance Approver; menu has no create/edit; create URL redirects | G5: test_fa_assign_role, test_fa_permissions; frontend useCapabilities | PASS | Redirect and notice are frontend; menu check by vitest only. |
| 25 | Rollout controls view only; all flags off; Billing Admin cannot open | G5: test_rollout_controls; frontend RolloutControlsPage | PASS | Run with flags OFF; no flag changed. |
| 26 | Regime migration panel hidden, API says not switched on (flag off) | G5: test_tenant_regime_migration | PASS (flag off and on) | Tests cover the off state and the on state locally. |
| 27 | ZoikoSuite export page; manifest; no Matched without read-back | G5: test_accounting_export*, test_zoikosuite_recording; frontend AccountingExportPage | PASS |  |
| 28 | Exceptions page; ZoikoSuite section read-only and empty while recording off | G5: test_zoikosuite_recording; G2 control center | PASS (API) |  |
| 29 | Finance Approver: Accounting export and payout reconciliation yes; Stripe connect/payment settings no; subscriptions read only | G5: test_fa_permissions, test_fa_rules_matrix | PASS |  |
| 30 | No flag: invoice, credit note, payment same as before; nothing in zs_outbox | G6: test_fa_existing_tenants_unchanged, test_zoikosuite_outbox; G7 finalize tests | PASS |  |
| 31 | Deleting a customer with an invoice is refused with the archive message | G6: test_customer_delete_protects_documents | PASS |  |
| 32 | Assistant asked to issue an invoice creates a DRAFT | G6: test_chatbot_action_permissions | PASS |  |
| 33 | Registrations show country and state; underivable ones on review list | G6: test_registration_geo | PASS |  |
| 34 | Disputes read only; auditor excluded; other tenant not found | G6: test_tenant_disputes_view; frontend disputes.test | PASS |  |
| 35 | Finalize twice, two tabs: one document | G7: test_finalize_p3 (3 two-thread SQLite races), invoice-detail.finalize409 (frontend) | PASS on SQLite | PostgreSQL race tests (test_finalize_race_pg.py) were PASSED in CI on 84510a9 but cannot run locally. |
| 36 | Void while editing: stale tab refused INVOICE_STATE_CHANGED | G7: test_invoice_writes_p6 | PASS on SQLite | PostgreSQL races (test_invoice_writes_race_pg.py) PASSED in CI on 182ec31; cannot run locally. |
| 37 | JPY/KWD too many decimals refused; valid amounts accepted | G7: test_money_decimals_server_p2 | PASS |  |
| 38 | FX failure: saved rate used with audit, or FX_RATE_UNAVAILABLE 4xx | G7: test_fx_unavailable, test_fx_unavailable_governed | PASS | Blocking the network in a real environment is a staging step. |
| 39 | Debit note email: PDF / SMTP off 200 / 403 / 404 | G7: test_debit_note_email | PASS | Real SMTP delivery needs staging. |
| 40 | Overage fields hidden | Frontend overage-fields-hidden.test | PASS |  |
| 41 | Tax Lead in-app review: comment / sign / reject by role, audit | G7: test_rule_pack_review, test_tax_lead_review_flow; frontend RulePackReviewPanel | PASS |  |

## Counts
- PASS: 40 (items 1 to 7, 9 to 41; items 1 to 34 and 37 to 41 are API/screen-test level, 35 and 36 on SQLite only).
- PARTIAL: 1 (item 8, rendered PDF).
- FAIL: 0.

## Could not run locally (PostgreSQL or Linux only)
These skip locally and run in CI only; they passed in CI on the dates shown and must be run again in CI when pushing is allowed:
- tests/test_finalize_race_pg.py (3 races; PASSED in CI on 84510a9)
- tests/test_invoice_writes_race_pg.py (4 races; PASSED in CI on 182ec31)
- the other *_pg.py race tests in the ci.yml race list (tax phase 8 retro and source races, debit numbering)
- tests/test_invoice_revision_triggers_pg.py and the other PostgreSQL trigger tests
- local-only known failures: tests/test_tax_phase4a2.py::test_credentials_need_a_dedicated_key and two tests in tests/test_stripe_plane2.py::TestStripeConnect (they fail the same way without these changes; environment).
