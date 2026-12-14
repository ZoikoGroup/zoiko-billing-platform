# Tax conformance review: ZB-TAX-IMP-002 (spec 02) and ZB-TAX-CL-001 V2.0 (spec 05)
Date: 14 December 2026. Branch `tax/p0-gaps`. Method: every section of spec 02 and every decision, page and acceptance item of spec 05 was walked against the code, tests and CLOSEOUT_REGISTER (210 rows). Evidence column = file and test as recorded in the register; this review re-checked that every referenced test file still exists (a stale reference is flagged). Statuses are engineering evidence only: nothing here is APPROVED or LIVE, and no person or date has been invented.
## 1. Result in one table
Register: 210 rows, TESTED 141, BLOCKED 69 (every BLOCKED row names the exact input and owner role in the register). The nine items the review was asked to look at specially are in section 3. Gaps found and what was done about them are in section 5.
## 2. Spec 02 (ZB-TAX-IMP-002) section by section
### 2.1 Work packages I01–I07
| Package | Deliverable (spec 02 p.2) | Register rows | Status |
|---|---|---|---|
| I01 Baseline inventory | Map tables, routes, jobs, IAM, invoices, payments, UI, ledger, integrations; record test evidence and gaps | GAP_MAP.md; ARCH-01..ARCH-04 rows; this review | ARCH-05-MODES: TESTED |
| I02 Core contracts | Seller registry, tax facts, immutable quote/snapshot, money math, idempotency | E02-MODEL, E02-MONEY, E02-LIFECYCLE | E02-MODEL: TESTED, E02-MONEY: TESTED, E02-LIFECYCLE: TESTED |
| I03 Rules + native engine | Pack loader, place of supply, component evaluator, statutory FX, evidence; UK/AU first | E02-ALGO, E02-PACKS, E02-FX | E02-ALGO: TESTED, E02-PACKS: BLOCKED, E02-FX: BLOCKED |
| I04 Payments | Connect sandbox, account mapping, hosted checkout, webhook inbox, allocation, settlement reconciliation | E02-STRIPE-CONNECT, E02-WEBHOOK (Stripe owner; not touched today) | E02-STRIPE-CONNECT: TESTED, E02-WEBHOOK: BLOCKED |
| I05 External tax | Provider-neutral adapter, AvaTax sandbox, lifecycle and recovery; live needs signed embedded rights | E02-ADAPTER, C04-PROVIDER | E02-ADAPTER: BLOCKED, C04-PROVIDER: BLOCKED |
| I06 India statutory | GST pack, applicability, IRP interface, signed response, correction; sandbox only | E02-INDIA | E02-INDIA: BLOCKED |
| I07 Integration hardening | Reuse screens, authorization, redaction, retries, metrics, migration, negative tests, demo evidence | E02-UI-OPS, E02-DONE | E02-UI-OPS: TESTED, E02-DONE: BLOCKED |

### 2.2 Spec 02 pages (E02 rows)
| Spec ref | Register row | Requirement | Evidence (file / test) | Status | Where code differs or is limited |
|---|---|---|---|---|---|
| 02 Engine+Payments Logical data model | E02-MODEL | Entities, registrations, buyer evidence, quotes, decisions, documents, outbox, constraints | test_governed_numbering.py; test_governed_numbering_migration.py; privacy/test_governed_numbering_api.py; test_governed_numbering_pg.py (CI) | TESTED | none for engineering: governed sellers number invoices and credit notes per seller entity + series + period (migration a4c6e8b0d2f3, unique partial indexes, per-seller series and period settings). Dec |
| 02 Engine+Payments API contract & error semantics | E02-API | Shared error envelope; 409/422/503 mapping; REVISION_CONFLICT non-retryable | privacy/test_error_envelope_r315.py | TESTED |  |
| 02 Engine+Payments Determination algorithm | E02-ALGO | Validate inputs, route, evaluate, outcome semantics | test_tax_phase3a_governed.py | TESTED |  |
| 02 Engine+Payments Money arithmetic | E02-MONEY | Fixed decimals, 0/2/3-decimal currencies, named rounding modes, reconciliation invariants | test_tax_money_decimals.py; test_tax_matrix_c_r313.py::test_t18_kwd_quote_invoice_and_credit_keep_three_decimals | TESTED | CLF/UYW (4-decimal) refused (CURRENCY_NOT_SUPPORTED_YET) |
| 02 Engine+Payments Fiscal document lifecycle | E02-LIFECYCLE | Draft, FINALIZING, STATUTORY_PENDING, ISSUED, HELD; credit and debit notes linked to original | test_tax_phase3a_governed.py::test_arch_t15_*; privacy/test_finalize_operation.py | TESTED |  |
| 02 Engine+Payments Rule registry & native packs | E02-PACKS | UK and AU native packs (v2 incl. reduced/zero/exempt), EU OSS pack, India pack; golden regression | test_tax_phase3b_packs.py; test_tax_eu_vat.py; test_tax_india_gst.py | BLOCKED | v2 packs are unpublished (loaded only in tests); India pack unpublished; no signed rates |
| 02 Engine+Payments Stripe Connect & checkout | E02-STRIPE-CONNECT | Direct charges with Stripe-Account; OAuth with bound one-time state; Account Links; Connect-ready gating | test_stripe_oauth_state.py; test_stripe_account_links.py; test_stripe_connect_callback_sdk15.py | TESTED | No live ca_ client ID or real connected-account run |
| 02 Engine+Payments Webhook processing & reconciliation | E02-WEBHOOK | Raw-body signature, durable inbox before 2xx, unique key, DLQ, replay, handlers, payout/fee reconciliation | test_stripe_webhook_inbox.py; test_stripe_payout_events.py; test_payments_matrix_r311.py; test_stripe_controls_p01_p14.py; test_stripe_p13_reconciliation.py | BLOCKED | balance.available handling is a Stripe-owner decision; sandbox run needs Stripe test access. Stripe files are not touched here |
| 02 Engine+Payments External tax provider adapter | E02-ADAPTER | AvaTax sandbox adapter, Vertex adapter, Stripe Tax comparator; one authority per scope | tax_provider_conformance suite | BLOCKED | Fakes only, live OFF; PROVIDER_REGISTRY entries not contract-backed |
| 02 Engine+Payments India GST & IRP gateway | E02-INDIA | GST pack, GSTIN checksum, IRP generate/verify/issue, cancel window, timeout lookup before retry | test_tax_india_einvoice.py; test_tax_india_gst.py; test_vendor_contracts.py (IRP); vendors/IRP.md | BLOCKED | Fake IRP only; no real GSP adapter; B2C QR, credit/debit-note IRN, e-way bill and deadline alerts missing; SEZ/export relief not built |
| 02 Engine+Payments Statutory FX & authority checks | E02-FX | FX policy per jurisdiction/supply/currency, hold on missing/stale, HMRC VAT and ABN adapters, VIES, open.er-api fenced | test_tax_fx_policy.py; test_tax_fx_fence.py | BLOCKED | Approved FX policy data per jurisdiction, the goods vs services split, and India Rule 34 policy |
| 02 Engine+Payments UI, security & operational resilience | E02-UI-OPS | Operational health, reliability and failure handling | privacy/test_ops_health_task12.py; test_ops_metrics_part_a.py | TESTED | Operations health page with provider latency and verification-outage metrics built; alert thresholds are provisional until set from a real workload baseline (people) |
| 02 Engine+Payments Definition of implementation done | E02-DONE | Per-spec definition-of-done checklist | CLOSEOUT_REGISTER.md | BLOCKED | Closes when every other register row is TESTED or its people input is supplied |

## 3. The nine items asked for specially
| # | Requirement | Spec ref | Code (where it is enforced) | Test evidence | Status | Difference / note |
|---|---|---|---|---|---|---|
| 1 | No zero-rate fallback anywhere | 02 p.5 'Outcome semantics'; 05 'one rule'; ARCH-18-NOGO | determination_service.py returns NOT_DETERMINED when no approved rate; India engine fails closed for export/SEZ/OIDAR; provider outage holds | test_tax_phase3a_governed.py::test_arch_t01_*, ::test_arch_t08_*; test_tax_treatments.py::test_missing_registry_row_is_not_determined_never_zero; test_tax_india_failclosed.py; test_tax_fx_fence.py | TESTED | none; a zero rate appears only as an explicit ZERO_RATED / EXEMPT rule with evidence |
| 2 | Immutable issued snapshot | 02 p.3 (invoice / fiscal snapshot), p.7; 05 'never changes a posted invoice' | quote_models.py registers frozen-column guards (`register_tenant_record_guard`) on TaxQuote (mutable only for status fields), TaxQuoteLine, TaxQuoteComponent and CreditNoteTaxLine | Replay and drift tests existed (test_tax_phase7_anomalies.py drift test; test_tax_matrix_b_r316.py D03-T20) but **no test attempted to change a frozen snapshot row directly** | TESTED after Part 2 | GAP G1 closed in Part 2: `test_tax_snapshot_immutable.py` |
| 3 | Quote → snapshot lifecycle | 02 p.7 (DRAFT→QUOTED→FINALIZING→ISSUED/HELD) | determination_service.py, operation_service.py, invoice_router.commit_invoice | test_tax_phase3a_governed.py::test_arch_t19_*, privacy/test_finalize_operation.py, test_tax_commit_void_adjust.py | TESTED | none |
| 4 | Statutory FX | 02 p.13; 05 decision 08 | determination_service._statutory_fx, fx_service.py, fx_models.TaxFxPolicy (draft/approved/retired) | test_tax_fx_policy.py, test_tax_fx_fence.py | TESTED (engine); BLOCKED (policy values) | Tax Lead must approve source, method and date per jurisdiction (CL-S10-FX, E02-FX); unknown stays undetermined |
| 5 | India IRP retrieve-before-retry | 02 p.12; 05 India page | irp_contract.py (`get_irn_by_document`), einvoice_service.py | test_tax_india_einvoice.py::test_timeout_after_acceptance_recovers_by_lookup_without_resubmitting, ::test_authority_unreachable_for_lookup_blocks_resubmission | TESTED (fake IRP) | Real IRP behaviour NEEDS VENDOR (CL-T14 sandbox) |
| 6 | Credit notes use the original tax basis | 02 p.6 'Partial credit'; ARCH-T15 | governed_credit_service.py reverses amounts from the original snapshot, same rounding mode | test_tax_phase3a_governed.py::test_arch_t15_credit_uses_the_original_calculation_after_a_rate_change, ::test_arch_t09_credits_reconcile_to_the_cent | TESTED | none |
| 7 | Historical replay identical | 05 acceptance D03-T20 | stored snapshot is the only source for PDF/view/export | test_tax_matrix_b_r316.py::test_d03_t20_*; test_tax_phase4a_outbox.py::test_arch_t16_* | TESTED | Part 3 adds the same proof for `issued_tax_facts` |
| 8 | Kill switch keeps corrections and reporting | 03 R02; 05 kill-switch row | certification_enforcement + scope suspension: new documents blocked; credit/debit/void and refunds of cleared payments allowed | privacy/test_scope_suspension_r314.py::test_r02_* | TESTED | none |
| 9 | Never mark an unpaid invoice as paid | 05 'one rule'; CL-P09 | stripe_service: `checkout.session.completed` is ignored unless payment_status is paid or no_payment_required; async failure never clears a payment | test_stripe_webhook_inbox.py::test_async_payment_failed_marks_payment_failed_but_never_a_cleared_one; **the ignored-unpaid branch had no dedicated test** | TESTED after Part 2 | GAP G2 closed in Part 2: `test_checkout_unpaid_never_paid.py` (new test file; no Stripe source file edited) |

## 4. Spec 05 (ZB-TAX-CL-001 V2.0): every register row
Order: decisions (Close-out s02), then pages 4–11 and the acceptance suite. Rows come straight from CLOSEOUT_REGISTER.csv.

| Spec ref | Register row | Requirement | Evidence (file / test) | Status | Where code differs or is limited |
|---|---|---|---|---|---|
| 05 Engineering Close-out s4 B | CL-S04-OAUTH | OAuth: one-time state bound to user/tenant/seller/env/redirect; code exchanged server-side; deny/expired/conflict/disconnect handled | test_stripe_oauth_state.py; test_stripe_connect_callback_sdk15.py | TESTED |  |
| 05 Engineering Close-out s4 C | CL-S04-LINKS | Hosted onboarding with short-lived Account Link; return URL is not proof; regenerate safely | test_stripe_account_links.py | TESTED | Accounts v2 flow not adopted (v1 Standard/OAuth retained, per spec A) |
| 05 Engineering Close-out s4 D | CL-S04-FLOW | Direct charges on the tenant account; no custody, destination charges or application fees without approval | test_stripe_plane2.py | BLOCKED | Legal/Stripe contract approval of the payment flow (decision 01/05) |
| 05 Engineering Close-out s5 table | CL-S05-EVENTS | Handlers for account.updated, deauthorized, payment_intent.*, checkout.session.* (async), charge.refunded, refund.*, dispute.*, payout.*, balance.avai | test_stripe_webhook_inbox.py; test_stripe_payout_events.py; test_stripe_p13_reconciliation.py | BLOCKED | Same as E02-WEBHOOK |
| 05 Engineering Close-out s5 s2 | CL-S05-SECURE | Raw-body signature with tolerance, separate secrets, durable inbox, unique key, livemode, quarantine, retries, DLQ, authorised replay | test_stripe_plane2.py::TestWebhookSecurity; test_stripe_webhook_inbox.py; test_stripe_controls_p01_p14.py | TESTED | none (per-destination secret and timestamp tolerance covered by signed test payloads) |
| 05 Engineering Close-out s5 s3 | CL-S05-PROVE | Redacted endpoint settings, sandbox run with real connected-account context, replay, delayed, failed, partial refund, disconnect, cross-tenant | - | BLOCKED | Runbook written (13 steps, table empty); needs a human with Stripe test-mode access |
| 05 Engineering Close-out s6 | CL-S06-SELLER | Seller roles by context; registration data model and statuses; ABN is not GST proof, EIN is not a permit | privacy/test_legal_basis_approver.py | BLOCKED | Same as C04-SELLER-REG |
| 05 Engineering Close-out s6 | CL-S06-PROVIDER | One approved authority per seller/jurisdiction/scenario; company-code mapping; uncommitted then commit; no create-or-adjust of posted | test_tax_phase4a_outbox.py | BLOCKED | Live provider off |
| 05 Engineering Close-out s7 | CL-S07-PIPELINE | Six-step server pipeline, determination receipt, manual mode not a compliance bypass | test_tax_phase3a_governed.py; test_tax_phase2_policy.py | TESTED |  |
| 05 Engineering Close-out s8 | CL-S08-INDIA | India: PAN-level AATO eligibility, place-of-supply split, export/SEZ, OIDAR, IRP sequence | test_tax_india_einvoice.py; test_tax_india_gst.py; test_tax_india_failclosed.py; privacy/test_india_evidence_api.py | BLOCKED | PAN threshold computation not built; export, SEZ and OIDAR now FAIL CLOSED (INDIA_*_RULES_NOT_APPROVED); tenant API and screen record the evidence and a Buyer-is-SEZ Yes/No answer (Yes holds the invoi |
| 05 Engineering Close-out s9 | CL-S09-SOURCES | API accounts: HMRC, ABN GUID, VIES/TEDB, VAT Sense, GSTN; source governance statuses VALID/INVALID/UNAVAILABLE/NOT_SUPPORTED/REVIEW_REQUIRED | test_tax_eu_vat.py; test_vendor_contracts.py; vendors/HMRC.md, ABN.md, VIES.md | BLOCKED | Contract suites and kits for HMRC, ABN and VIES done (fakes; sandbox skips cleanly); credentials not issued |
| 05 Engineering Close-out s10 | CL-S10-FX | FX purposes separate; per-jurisdiction statutory policy; no future rates or silent fallback; India Rule 34 | test_tax_fx_policy.py | BLOCKED | Same as E02-FX |
| 05 Engineering Close-out s10 | CL-S10-LIFECYCLE | Native tax update lifecycle DETECTED..SUPERSEDED, overlap/gap rejection, missing-rule alert | test_tax_phase1_registry.py::test_arch_t02_*; privacy/test_tax_phase8_scheduled_activation.py | TESTED |  |
| 05 Engineering Close-out s11 ops readiness | CL-S11-OPS | Per-scope metrics, alert thresholds, exceptions with owner/severity/evidence, period close blocked by discrepancies, recovery drills | privacy/test_ops_health_task12.py; test_ops_metrics_part_a.py; privacy/test_recon_period_close.py | TESTED | Metrics page, provisional thresholds and period-close maker-checker built; recovery drills are a people exercise |
| 05 Engineering Close-out s12 | CL-S12-WAVES | Release waves 0-4 and gates G1-G8; six flags independent; suspension never deletes posted records | privacy/test_scope_suspension_r314.py | TESTED | none (mechanism) |
| 05 Engineering Close-out s12 register | CL-S12-REGISTER | This consolidated register with named owners, due dates by owner | this document | BLOCKED | Named owners and due dates are people input |
| 05 Engineering Close-out s11 | CL-P01 | OAuth state mismatch/replay rejected | ACCEPTANCE_MATRIX.md D03-P01 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P02 | Hosted return not ready until capabilities | ACCEPTANCE_MATRIX.md D03-P02 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P03 | Cross-seller mapping denied | ACCEPTANCE_MATRIX.md D03-P03 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P04 | Sandbox/live separation | ACCEPTANCE_MATRIX.md D03-P04 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P05 | Disconnected account stops new charges | ACCEPTANCE_MATRIX.md D03-P05 | TESTED | no test that history and credit notes stay available after deauthorization (card refunds cannot go to a disconnected account; manual refunds and credit notes are not account-gated but untested here) |
| 05 Engineering Close-out s11 | CL-P06 | Invalid signature rejected | ACCEPTANCE_MATRIX.md D03-P06 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P07 | Duplicate posts once | ACCEPTANCE_MATRIX.md D03-P07 | TESTED |  |
| 05 Engineering Close-out s11 | CL-P08 | Out-of-order state safe | ACCEPTANCE_MATRIX.md D03-P08 | TESTED | handlers decide from local object state; no live retrieve of Stripe's authoritative state |
| 05 Engineering Close-out s11 | CL-P09 | Async failure not paid | ACCEPTANCE_MATRIX.md D03-P09 | TESTED | checkout.session.completed with an unpaid payment_status is ignored (no payment, AR stays outstanding); that branch has no dedicated test |
| 05 Engineering Close-out s11 | CL-P10 | Real connected-account context captured and verified | ACCEPTANCE_MATRIX.md D03-P10 | BLOCKED | a real connected-account sandbox event needs a Stripe test account |
| 05 Engineering Close-out s11 | CL-P11 | Partial/overpayment allocation controlled | ACCEPTANCE_MATRIX.md D03-P11 | TESTED | no UI test of the unapplied list |
| 05 Engineering Close-out s11 | CL-P12 | Partial refund and dispute reconcile | ACCEPTANCE_MATRIX.md D03-P12 | TESTED | test_stripe_controls_p01_p14.py |
| 05 Engineering Close-out s11 | CL-P13 | Fee and payout match | ACCEPTANCE_MATRIX.md D03-P13 | BLOCKED | logic built and tested on synthetic fixtures; real test-mode balance transactions and settlement timing still needed |
| 05 Engineering Close-out s11 | CL-P14 | No duplicate invoice/Stripe tax | ACCEPTANCE_MATRIX.md D03-P14 | TESTED | account-level Stripe Tax setting not readable without a live key (neutralised per session) |
| 05 Engineering Close-out s11 | CL-T01 | UK inclusive/exclusive vs golden fixtures | ACCEPTANCE_MATRIX.md D03-T01 | TESTED | inclusive-price UK case not asserted |
| 05 Engineering Close-out s11 | CL-T02 | AU GST status | ACCEPTANCE_MATRIX.md D03-T02 | TESTED | the hold is proven on the country-agnostic context layer and the ABN adapter against fakes; a real ABN lookup needs the ABN GUID (NEEDS VENDOR) |
| 05 Engineering Close-out s11 | CL-T03 | VIES valid/invalid/unavailable | ACCEPTANCE_MATRIX.md D03-T03 | TESTED |  |
| 05 Engineering Close-out s11 | CL-T04 | US nexus/local address | ACCEPTANCE_MATRIX.md D03-T04 | BLOCKED | exact provider results need a live provider (NEEDS VENDOR); ambiguity and certificates proven |
| 05 Engineering Close-out s11 | CL-T05 | CA provincial obligations | ACCEPTANCE_MATRIX.md D03-T05 | BLOCKED | Canada runs through the provider connection only; compound-tax (QC) values need vendor |
| 05 Engineering Close-out s11 | CL-T06 | Rate boundary before/after | ACCEPTANCE_MATRIX.md D03-T06 | TESTED |  |
| 05 Engineering Close-out s11 | CL-T07 | Overlapping rules rejected | ACCEPTANCE_MATRIX.md D03-T07 | TESTED | none (see D03-T07) |
| 05 Engineering Close-out s11 | CL-T08 | Missing effective pack blocked | ACCEPTANCE_MATRIX.md D03-T08 | TESTED | none material |
| 05 Engineering Close-out s11 | CL-T09 | Recurring renewal recalculated | ACCEPTANCE_MATRIX.md D03-T09 | TESTED | generate_invoice itself not driven end to end |
| 05 Engineering Close-out s11 | CL-T10 | Quote changes require review | ACCEPTANCE_MATRIX.md D03-T10 | TESTED | none (a pack-version change is covered by D03-R01 scope matching) |
| 05 Engineering Close-out s11 | CL-T11 | India intra/inter/UTGST fixtures | ACCEPTANCE_MATRIX.md D03-T11 | TESTED | rates and place-of-supply values are fixtures, not signed law (NEEDS PEOPLE for sign-off) |
| 05 Engineering Close-out s11 | CL-T12 | Export evidence missing blocked | ACCEPTANCE_MATRIX.md D03-T12 | BLOCKED | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_R |
| 05 Engineering Close-out s11 | CL-T13 | PAN threshold/exemption decision | ACCEPTANCE_MATRIX.md D03-T13 | BLOCKED | PAN-level turnover threshold computation needs the Tax Lead's signed law and evidence format; the obligation approval mechanism is proven |
| 05 Engineering Close-out s11 | CL-T14 | IRP timeout: retrieve before retry | ACCEPTANCE_MATRIX.md D03-T14 | TESTED | real GSP/IRP sandbox (NEEDS VENDOR) |
| 05 Engineering Close-out s11 | CL-T15 | Rejected IRN cannot issue final | ACCEPTANCE_MATRIX.md D03-T15 | TESTED | deadline-exceeded timer and escalation alert not asserted; real QR verification (NEEDS VENDOR) |
| 05 Engineering Close-out s11 | CL-T16 | Goods vs service FX | ACCEPTANCE_MATRIX.md D03-T16 | BLOCKED | no supply-class dimension in FX policy; the Tax Lead must decide goods vs services source/date per jurisdiction (decision 08); fixture slot tests/fixtures/golden_signed/ |
| 05 Engineering Close-out s11 | CL-T17 | Missing FX source held | ACCEPTANCE_MATRIX.md D03-T17 | TESTED | holiday calendar covered only via weekend rule and fallback window |
| 05 Engineering Close-out s11 | CL-T18 | Reverse direction/rounding | ACCEPTANCE_MATRIX.md D03-T18 | TESTED |  |
| 05 Engineering Close-out s11 | CL-T19 | Credit note uses lawful original tax basis | ACCEPTANCE_MATRIX.md D03-T19 | TESTED | Billing keeps no ledger (decision P1-7), so there is no journal to link; the posting route is the accounting export (file sink only). Lawful basis per market is the Tax Lead's signed rule (NEEDS PEOPL |
| 05 Engineering Close-out s11 | CL-T20 | Historical invoice replay identical | ACCEPTANCE_MATRIX.md D03-T20 | TESTED | byte-identity of a re-rendered PDF is not asserted (the tax record it renders from is) |
| 05 Engineering Close-out s11 | CL-S01 | Cross-tenant read/write/cache/job denied | ACCEPTANCE_MATRIX.md D03-S01 | TESTED | none (see D03-S01) |
| 05 Engineering Close-out s11 | CL-S02 | Privileged access time-limited and audited | ACCEPTANCE_MATRIX.md D03-S02 | TESTED |  |
| 05 Engineering Close-out s11 | CL-S03 | Secrets/log redaction | ACCEPTANCE_MATRIX.md D03-S03 | BLOCKED | NEEDS PEOPLE: Security lead supplies vault permission review and rotation evidence for the tax identifier keys and provider secrets |
| 05 Engineering Close-out s11 | CL-S04 | Provider outage: no zero/manual fallback | ACCEPTANCE_MATRIX.md D03-S04 | BLOCKED | proven with fakes; live provider or authority outage NEEDS VENDOR |
| 05 Engineering Close-out s11 | CL-S05 | Backup restore/reconciliation | ACCEPTANCE_MATRIX.md D03-S05 | BLOCKED | a restore drill needs real backup and restore infrastructure; replay and dedupe proven locally (ARCH-T10, P07) |
| 05 Engineering Close-out s11 | CL-R01 | One scoped activation only | ACCEPTANCE_MATRIX.md D03-R01 | TESTED | per-flag endpoint wiring is in privacy/test_cert_flag_enforcement.py (all flags in audit mode, none enforcing) |
| 05 Engineering Close-out s11 | CL-R02 | Kill switch keeps correction/reporting | ACCEPTANCE_MATRIX.md D03-R02 | TESTED | reporting/export screens of historical data after suspension not asserted |
| 05 Engineering Close-out s11 | CL-R03 | Pending provider job recovered without duplicate fiscal record | ACCEPTANCE_MATRIX.md D03-R03 | TESTED | real provider (NEEDS VENDOR) |

### Rows from specs 01, 03 and 04 that the same sections rely on
| Spec ref | Register row | Requirement | Evidence (file / test) | Status | Where code differs or is limited |
|---|---|---|---|---|---|
| 01 ARCH-001 s05 | ARCH-05-MODES | Five operating modes; per entity+jurisdiction+tax type+class activation | test_tax_phase2_policy.py::test_arch_t12_*; test_tax_phase4a2.py::test_enabling_governed_is_also_two_person | TESTED |  |
| 01 ARCH-001 s07 | ARCH-07-REG | Jurisdiction/tax type/component registry, DECIMAL rates, bitemporal versions, no overlapping ACTIVE intervals | test_tax_phase1_registry.py::test_arch_t02_*; test_tax_phase3b_pg.py (CI only) | TESTED | Overlap guard is a Postgres constraint (SQLite has none) |
| 01 ARCH-001 s07 | ARCH-07-SRC | Legal source revision with URL, citation, SHA-256, redistribution permission | test_tax_phase1_registry.py::test_arch_t04_*, ::test_arch_t11_* | TESTED |  |
| 01 ARCH-001 s06 | ARCH-06-FEEDS | Official source retrieval (HMRC, ATO, CRA, EU, US) staged as diffs only; licence and robots checks | test_tax_phase1_registry.py::test_arch_t16*; test_tax_phase4a_outbox.py::test_arch_t16_* | BLOCKED | Tax Lead approves the live sources and supplies sample documents; EU and US parsers cannot be written without them. Parsers for HMRC/ATO/CRA exist |
| 01 ARCH-001 s10 | ARCH-10-PIPE | Change pipeline: detect, stage, diff, review, golden/shadow, scheduled activation, retro, rollback | privacy/test_tax_phase6_monitoring.py; privacy/test_tax_phase7_shadow.py; privacy/test_tax_phase8_rollback.py; privacy/test_tax_phase8_scheduled_activation.py | TESTED |  |
| 01 ARCH-001 s08 | ARCH-08-DETERMINE | Deterministic ordered determination; NOT_DETERMINED is never 0% | test_tax_phase3a_governed.py::test_arch_t01_*, ::test_arch_t08_* | TESTED |  |
| 01 ARCH-001 s08 | ARCH-08-QUOTE | Persisted quote: input hash, expiry, rule version; stale on changed inputs | test_tax_quote_staleness.py; test_tax_phase3a_governed.py::test_arch_t19_*; test_tax_matrix_b_r316.py::test_d03_t10_* | TESTED | none: price, date, currency and address changes each block finalize (and a fresh quote finalizes). Note: an invoice with no seller entity falls to the legacy path (decision Q6) |
| 01 ARCH-001 s09 | ARCH-09-API | API: quotes with Idempotency-Key; commit/void/adjust; finalize with expected_revision and operation | privacy/test_tax_commit_void_adjust.py | TESTED | none: separate commit, void and adjust endpoints added under /api/v1/tax/invoices/{id}/ (the billing routes still work); expected_revision stays optional with a warning log and a metric, to become man |
| 01 ARCH-001 s09.3 | ARCH-09-PROVIDER | Provider-neutral adapter, payload minimisation, vault secrets, circuit breaker, conformance suite | tax_provider_conformance suite; test_vendor_contracts.py (AvaTax, Vertex; sandbox skips cleanly); vendors/AVATAX.md, VERTEX.md; test_tax_phase4a_outbox.py::test_arch_t10_* | TESTED | Fake transport only; live OFF |
| 01 ARCH-001 s11 | ARCH-11-UI | Tax Control Center screens (entities, registrations, activations, quotes, exceptions, sources, FX, certification) | frontend vitest suites (MarketCapabilitiesPage, WouldHaveBlockedPage, LiabilityScreens, IndiaEvidence, TaxGovernance) | TESTED | none: Market capabilities, Would-have-blocked, and the tenant Tax liabilities, Rule history, Failed calculations and India evidence screens are built |
| 01 ARCH-001 s11.1 | ARCH-11-A11Y | WCAG 2.2 AA | frontend/e2e/a11y.e2e.js (19 axe scans) | BLOCKED | Browser accessibility audit (contrast, reflow, screen reader) and conformance claim |
| 01 ARCH-001 s12.1 | ARCH-12-TENANT | Tenant isolation, JIT support access, MFA step-up, aggregate-only platform metrics | privacy/test_idor_r314.py; privacy/test_idor_billing_r314b.py; test_tax_tenant_isolation_guards.py | TESTED | none: cache, object storage and workers are guarded or tested (test_tax_tenant_isolation_guards.py); the three child-list routes now answer 404 for another tenant's parent (decided 9 Dec, pending CTO  |
| 01 ARCH-001 s12.2 | ARCH-12-SECRETS | Tax IDs and registration numbers encrypted; no secrets in logs; no insecure fallback keys | privacy/test_log_redaction.py; test_deploy_preflight.py | BLOCKED | Vault permission and rotation evidence |
| 01 ARCH-001 s12.3 | ARCH-12-LEDGER | Tax collected is a liability; balanced postings go to the accounting system | privacy/test_accounting_export_api.py | BLOCKED | No live ZoikoSuite transport (file sink only); contract suite and kit (vendors/ZOIKOSUITE.md) done against the fake |
| 01 ARCH-001 s13.2 | ARCH-13-GATES | Market launch gates G1-G8 with signatories | privacy/test_tax_certification_register.py; privacy/test_tax_phase4d0_gates.py | TESTED | Build/config hashes recorded, not verified against CI; no gate has a signature in the repo evidence |
| 01 ARCH-001 s18 | ARCH-18-NOGO | Implementation prohibitions: no rate invented, no zero fallback, no posted-invoice mutation, no second ledger | test_tax_fx_fence.py; test_tax_phase3a_governed.py::test_arch_t01_* | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T01 | Missing rate / unresolved address is NOT_DETERMINED | ACCEPTANCE_MATRIX.md ARCH-T01 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T02 | Overlapping rules rejected | ACCEPTANCE_MATRIX.md ARCH-T02 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T03 | Local-midnight effective boundary | ACCEPTANCE_MATRIX.md ARCH-T03 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T04 | Retroactive source: new revision, history unchanged | ACCEPTANCE_MATRIX.md ARCH-T04 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T05 | UK standard rate with rate/source version | ACCEPTANCE_MATRIX.md ARCH-T05 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T06 | Canada Ontario/BC GST/HST/PST | ACCEPTANCE_MATRIX.md ARCH-T06 | BLOCKED | provider-backed; real values NEEDS VENDOR |
| 01 ARCH-001 s13.1 | ARCH-T07 | US same ZIP, different district | ACCEPTANCE_MATRIX.md ARCH-T07 | BLOCKED | fake address resolver; real resolver NEEDS VENDOR |
| 01 ARCH-001 s13.1 | ARCH-T08 | EU unverified tax ID never 0% | ACCEPTANCE_MATRIX.md ARCH-T08 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T09 | Inclusive/exclusive, discount, rounding, credit balances | ACCEPTANCE_MATRIX.md ARCH-T09 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T10 | Provider timeout after remote success | ACCEPTANCE_MATRIX.md ARCH-T10 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T11 | Source conflict stays unpublished | ACCEPTANCE_MATRIX.md ARCH-T11 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T12 | Disabled jurisdiction cannot be activated by toggle | ACCEPTANCE_MATRIX.md ARCH-T12 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T13 | Unapproved support user cannot see tenant tax data | ACCEPTANCE_MATRIX.md ARCH-T13 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T14 | Expired exception/certificate blocks issue | ACCEPTANCE_MATRIX.md ARCH-T14 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T15 | Credit note references original calculation | ACCEPTANCE_MATRIX.md ARCH-T15 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T16 | Source licence revocation freezes feed | ACCEPTANCE_MATRIX.md ARCH-T16 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T17 | Timezone/DST and leap date | ACCEPTANCE_MATRIX.md ARCH-T17 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T18 | Negative amounts and refunds | ACCEPTANCE_MATRIX.md ARCH-T18 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T19 | Tax-code change invalidates stale quote | ACCEPTANCE_MATRIX.md ARCH-T19 | TESTED |  |
| 01 ARCH-001 s13.1 | ARCH-T20 | Batch isolation and idempotency | ACCEPTANCE_MATRIX.md ARCH-T20 | TESTED |  |
| 03 Certification Activation register | D03-REGISTER | One controlled record per scope; states INVENTORY..LIVE (+BLOCKED, SUSPENDED); six flags default OFF | privacy/test_tax_certification_register.py; privacy/test_cert_scope_matching_r216.py | TESTED |  |
| 03 Certification Capability flags | D03-FLAGS | PAYMENTS/TAX_NATIVE/TAX_PROVIDER/TENANT_MANAGED/E_INVOICE/REPORTING: off/audit/enforce, GRANDFATHERED exceptions | privacy/test_cert_flag_enforcement.py; privacy/test_would_have_blocked.py | TESTED | Every flag is in audit except E_INVOICE (enforce, by design); none was moved by this work. Would-have-blocked report, grandfathering dry-run and FLAG_ROLLOUT_RUNBOOK.md built. Moving a flag and signin |
| 03 Certification Eight release gates | D03-GATES | G1-G8 with evidence, signed N/A and expiry; release_signatory role | privacy/test_tax_phase4d0_gates.py (mechanism only) | BLOCKED | No gate signature exists for any scope in the evidence reviewed |
| 03 Certification Financial assurance & reconciliation | D03-FIN-ASSURANCE | Daily reconciliation queue: invoice, payment, balance transaction, fee, refund, payout; exceptions with owner | test_stripe_account_links.py::test_a_clean_payout_matches_gross_fee_and_net; test_stripe_p13_reconciliation.py; privacy/test_recon_period_close.py | TESTED | Payment side now reconciles fee, payout, refund and dispute adjustments and flags unsettled payments; period close needs a checker for unresolved discrepancies (built). Real balance transactions and t |
| 03 Certification Pilot execution & cutover | D03-PILOT | Change window, pilot guardrails, deploy pre-flight, rollback | test_deploy_preflight.py | TESTED | Pilot guardrail numbers are proposals needing approval |
| 03 Certification Monitoring, suspension & rollback | D03-MONITOR | Alerts, scoped suspension keeps corrections, rollback sequence | privacy/test_scope_suspension_r314.py; privacy/test_ops_health_task12.py | TESTED | Operations health page built; thresholds provisional; the rollback drill is a people exercise |
| 03 Certification Sign-off & final close-out | D03-SIGNOFF | Signed release checklist per scope | - | BLOCKED | No signatures |
| 04 Global Close-out s1.1 | C04-BOUNDARY | Two legally separate contexts: Zoiko own fees vs tenant invoices; tenant is the seller; no MoR assumed | privacy/test_legal_basis_approver.py | BLOCKED | Legal model opinion (decision 05) not recorded |
| 04 Global Close-out s1.4 | C04-REUSE | Reuse existing services; no parallel ledger, second dashboard or duplicated country code | GAP_MAP.md | TESTED |  |
| 04 Global Close-out s3 | C04-PROVIDER | AvaTax preferred, Vertex fallback, Stripe Tax comparator; embedded/OEM rights and coverage matrix | - | BLOCKED | No signed contract, coverage matrix, sandbox or SLA |
| 04 Global Close-out s4 | C04-SOURCES | Official-source register with legal citation, dates, checksum, reviewer; staged diffs; dual approval | test_tax_phase1_registry.py | BLOCKED | Tax Lead has not approved any source pack |
| 04 Global Close-out s4.1 | C04-EXPANSION | Canonical inventory of every country and territory; expansion markets prioritised | privacy/test_market_capabilities.py | TESTED | Built: every country and territory is catalogued for every capability by default; states above that come only from the certification register |
| 04 Global Close-out s5 | C04-SELLER-REG | Seller registration master data with verification status, effective dating, maker-checker; never Zoiko's ID | privacy/test_legal_basis_approver.py; test_tax_phase4a2.py | BLOCKED | No verified real registration supplied |
| 04 Global Close-out s5.3 | C04-MISSING-REG | Missing registration is never a zero-rate rule; hold or record approved not-required basis | test_tax_phase3a_governed.py::test_arch_t08_* | TESTED |  |
| 04 Global Close-out s6 | C04-LIFECYCLE | Server-authoritative lifecycle, canonical decision contract, failure and fallback (no guessed rate) | test_tax_phase4a_outbox.py::test_arch_t10_* | TESTED |  |
| 04 Global Close-out s7.1 | C04-UI-SELLER | Seller/tax settings screen: entity switcher, registrations, effective dates, readiness | frontend vitest | TESTED | none for engineering: the entity screen shows each seller's effective activations (governed-issuing readiness). Verified registrations are CFO data (C04-SELLER-REG) |
| 04 Global Close-out s7.1 | C04-UI-CUSTOMER | Customer/product tax data screens with actionable errors | frontend vitest | TESTED | none known |
| 04 Global Close-out s7.1 | C04-UI-INVOICE | Quote/invoice: backend-calculated net/tax/gross, no client tax arithmetic | frontend vitest; e2e tax-flows | TESTED | none known |
| 04 Global Close-out s7.1 | C04-UI-CREDIT | Credit/refund screens: refund status separate from credit note | test_stripe_plane2.py::TestRefundAllocatedPayment | TESTED | none known |
| 04 Global Close-out s7.1 / s8.1 | C04-UI-REPORT | Reporting: tax liabilities by seller, authority, currency, period; export evidence; failed calculation queue; rule history | privacy/test_tax_liability_report.py; privacy/test_tax_phase8_reports_hub.py; frontend LiabilityScreens.test.jsx | TESTED | none: tenant screens for liabilities, rule history and the failed-calculation queue are built |
| 04 Global Close-out s7.2 | C04-SECURITY | Tenant+seller scopes on API, cache, jobs, credentials, audit, exports; vault; retention | privacy/test_idor_r314.py; privacy/test_idor_billing_r314b.py; test_tax_tenant_isolation_guards.py | TESTED | none: cache, object storage and workers are guarded or tested (test_tax_tenant_isolation_guards.py); the three child-list routes now answer 404 for another tenant's parent (decided 9 Dec, pending CTO  |
| 04 Global Close-out s7.3 | C04-LIABILITY | Tax collected shown as liability not revenue; FX source/date preserved; refunds and chargebacks distinct | privacy/test_tax_liability_report.py; test_stripe_plane2_phase_gaps.py::TestLostDisputeAdjustment | TESTED | none (liability report labelled a liability, not revenue; credit notes count once issued; FX source and date preserved as quoted) |
| 04 Global Close-out s8 | C04-WAVES | Wave sequence, no global big-bang, scope flags OFF by default | privacy/test_tax_certification_register.py | TESTED | none (mechanism); activation is people work |
| 04 Global Close-out s8.1 | C04-CAP-REG | Market capability registry (country+sub+seller+product+B2B/B2C+legal model+interval; 5 states; 7 capability tracks) | privacy/test_market_capabilities.py | TESTED | Built from the certification register; no separate store. Seller, product and legal-model dimensions of the key follow the register scope key |
| 04 Global Close-out s9.1/9.2 | C04-ACCEPT | 100% golden pass for the enabled scope, zero unexplained reconciliation difference, evidence pack per run | ACCEPTANCE_MATRIX.md | BLOCKED | Signed golden fixtures missing |
| 04 Global Close-out A01 | C04-A01 | Nominate Tax Lead, Entity Controllers, contract signatory; supply seller register | - | BLOCKED | People input |
| 04 Global Close-out A02 | C04-A02 | AvaTax embedded-platform RFI; Vertex quote; legal/security review | - | BLOCKED | People input |
| 04 Global Close-out A03 | C04-A03 | Approve UK and AU packs first, then US/CA/EU/IN; sign golden fixtures | - | BLOCKED | People input |
| 04 Global Close-out A05 | C04-A05 | QA/Security independent review of evidence | - | BLOCKED | People input |
| 04 Global Close-out A06 | C04-A06 | Pilot tenants and release sequence | - | BLOCKED | People input |
| 04 Global Close-out A07 | C04-A07 | Market go/no-go sign-offs (G8) | - | BLOCKED | People input |
| 03 Playbook matrix A | D03-P01 | OAuth invalid state and replay | ACCEPTANCE_MATRIX.md P01 | TESTED |  |
| 03 Playbook matrix A | D03-P02 | Incomplete onboarding return | ACCEPTANCE_MATRIX.md P02 | TESTED |  |
| 03 Playbook matrix A | D03-P03 | Account already assigned to another seller | ACCEPTANCE_MATRIX.md P03 | TESTED |  |
| 03 Playbook matrix A | D03-P04 | Test credentials/event on the live route | ACCEPTANCE_MATRIX.md P04 | TESTED |  |
| 03 Playbook matrix A | D03-P05 | Deauthorize or lose charge capability | ACCEPTANCE_MATRIX.md P05 | TESTED | none for engineering |
| 03 Playbook matrix A | D03-P06 | Altered body or wrong webhook signature | ACCEPTANCE_MATRIX.md P06 | TESTED |  |
| 03 Playbook matrix A | D03-P07 | Replayed and distinct events for one payment | ACCEPTANCE_MATRIX.md P07 | TESTED |  |
| 03 Playbook matrix A | D03-P08 | Old event after newer success | ACCEPTANCE_MATRIX.md P08 | TESTED | handlers decide from local object state; no live retrieve of Stripe's authoritative state |
| 03 Playbook matrix A | D03-P09 | Delayed method then async failure | ACCEPTANCE_MATRIX.md P09 | TESTED | checkout.session.completed with an unpaid payment_status is ignored (no payment, AR stays outstanding); covered by test_stripe_controls_p01_p14.py (unpaid session records nothing) |
| 03 Playbook matrix A | D03-P10 | Real connected-account sandbox event | ACCEPTANCE_MATRIX.md P10 | BLOCKED | a real connected-account sandbox event needs a Stripe test account |
| 03 Playbook matrix A | D03-P11 | Partial then overpayment | ACCEPTANCE_MATRIX.md P11 | TESTED | no UI test of the unapplied list |
| 03 Playbook matrix A | D03-P12 | Partial refund and dispute open/close | ACCEPTANCE_MATRIX.md P12 | TESTED | real Stripe objects are P10 (vendor) |
| 03 Playbook matrix A | D03-P13 | Processor fee and payout reconcile | ACCEPTANCE_MATRIX.md P13 | BLOCKED | engineering done. Needs real test-mode data: balance transactions and payouts from a test connected account with a real fee, a refund, a dispute adjustment and a payout, plus the account's real settle |
| 03 Playbook matrix A | D03-P14 | Zoiko tax plus PSP automatic tax | ACCEPTANCE_MATRIX.md P14 | TESTED | account-level Stripe Tax setting not readable without a live key (neutralised per session) |
| 03 Playbook matrix B/C | D03-T01 | UK standard/reduced/exempt, inclusive/exclusive | ACCEPTANCE_MATRIX.md D03-T01 | TESTED | inclusive-price UK case not asserted |
| 03 Playbook matrix B/C | D03-T02 | Australia GST-free / input-taxed, lookup unavailable | ACCEPTANCE_MATRIX.md D03-T02 | TESTED | the hold is proven on the country-agnostic context layer and the ABN adapter against fakes; a real ABN lookup needs the ABN GUID (NEEDS VENDOR) |
| 03 Playbook matrix B/C | D03-T03 | VIES valid, invalid, unavailable | ACCEPTANCE_MATRIX.md D03-T03 | TESTED |  |
| 03 Playbook matrix B/C | D03-T04 | US obligation, address ambiguity, exempt product | ACCEPTANCE_MATRIX.md D03-T04 | BLOCKED | exact provider results need a live provider (NEEDS VENDOR); ambiguity and certificates proven |
| 03 Playbook matrix B/C | D03-T05 | Canada federal/provincial, compound tax | ACCEPTANCE_MATRIX.md D03-T05 | BLOCKED | Canada runs through the provider connection only; compound-tax (QC) values need vendor |
| 03 Playbook matrix B/C | D03-T06 | Effective-rate boundary | ACCEPTANCE_MATRIX.md D03-T06 | TESTED |  |
| 03 Playbook matrix B/C | D03-T07 | Overlapping equal-precedence rules; self-approval | ACCEPTANCE_MATRIX.md D03-T07 | TESTED |  |
| 03 Playbook matrix B/C | D03-T08 | Pack removed, rule expired or FX missing | ACCEPTANCE_MATRIX.md D03-T08 | TESTED | none material |
| 03 Playbook matrix B/C | D03-T09 | Recurring renewal re-resolves facts | ACCEPTANCE_MATRIX.md D03-T09 | TESTED | generate_invoice itself not driven end to end |
| 03 Playbook matrix B/C | D03-T10 | Material change after quote; stale finalize | ACCEPTANCE_MATRIX.md D03-T10 | TESTED | none (a pack-version change is covered by D03-R01 scope matching) |
| 03 Playbook matrix B/C | D03-T11 | India intra-state, inter-state, UTGST | ACCEPTANCE_MATRIX.md D03-T11 | TESTED | rates and place-of-supply values are fixtures, not signed law (NEEDS PEOPLE for sign-off) |
| 03 Playbook matrix B/C | D03-T12 | Export/SEZ with and without evidence | ACCEPTANCE_MATRIX.md D03-T12 | BLOCKED | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_R |
| 03 Playbook matrix B/C | D03-T13 | PAN turnover threshold and mandate | ACCEPTANCE_MATRIX.md D03-T13 | BLOCKED | PAN-level turnover threshold computation needs the Tax Lead's signed law and evidence format; the obligation approval mechanism is proven |
| 03 Playbook matrix B/C | D03-T14 | IRP accepts, response lost, worker restarts | ACCEPTANCE_MATRIX.md D03-T14 | TESTED | real GSP/IRP sandbox (NEEDS VENDOR) |
| 03 Playbook matrix B/C | D03-T15 | IRP rejects, deadline exceeded, QR fails | ACCEPTANCE_MATRIX.md D03-T15 | TESTED | deadline-exceeded timer and escalation alert not asserted; real QR verification (NEEDS VENDOR) |
| 03 Playbook matrix B/C | D03-T16 | India goods vs services FX source/date | ACCEPTANCE_MATRIX.md D03-T16 | BLOCKED | no supply-class dimension in FX policy; the Tax Lead must decide goods vs services source/date per jurisdiction (decision 08); fixture slot tests/fixtures/golden_signed/ |
| 03 Playbook matrix B/C | D03-T17 | FX missing, stale, holiday | ACCEPTANCE_MATRIX.md D03-T17 | TESTED | holiday calendar covered only via weekend rule and fallback window |
| 03 Playbook matrix B/C | D03-T18 | Reverse conversion, exponent, rounding | ACCEPTANCE_MATRIX.md D03-T18 | TESTED |  |
| 03 Playbook matrix B/C | D03-T19 | Credit note after rate change; PSP refund | ACCEPTANCE_MATRIX.md D03-T19 | TESTED | Billing keeps no ledger (decision P1-7), so there is no journal to link; the posting route is the accounting export (file sink only). Lawful basis per market is the Tax Lead's signed rule (NEEDS PEOPL |
| 03 Playbook matrix B/C | D03-T20 | Historical re-render after rule/FX/provider update | ACCEPTANCE_MATRIX.md D03-T20 | TESTED | byte-identity of a re-rendered PDF is not asserted (the tax record it renders from is) |
| 03 Playbook matrix D | D03-S01 | Cross-tenant substitution (API, exports, cache, storage, workers) | ACCEPTANCE_MATRIX.md D03-S01 | TESTED | none (decided 9 Dec, pending CTO confirmation) |
| 03 Playbook matrix D | D03-S02 | Super Admin default deny; time-bound access | ACCEPTANCE_MATRIX.md D03-S02 | TESTED |  |
| 03 Playbook matrix D | D03-S03 | Secrets/PII in logs, traces, CI artifacts | ACCEPTANCE_MATRIX.md D03-S03 | BLOCKED | NEEDS PEOPLE: Security lead supplies vault permission review and rotation evidence for the tax identifier keys and provider secrets |
| 03 Playbook matrix D | D03-S04 | Provider timeout, invalid payload, authority down | ACCEPTANCE_MATRIX.md D03-S04 | BLOCKED | proven with fakes; live provider or authority outage NEEDS VENDOR |
| 03 Playbook matrix D | D03-S05 | Restore backup and replay events | ACCEPTANCE_MATRIX.md D03-S05 | BLOCKED | a restore drill needs real backup and restore infrastructure; replay and dedupe proven locally (ARCH-T10, P07) |
| 03 Playbook matrix D | D03-R01 | Approved scope only; adjacent seller/market denied | ACCEPTANCE_MATRIX.md D03-R01 | TESTED | per-flag endpoint wiring is in privacy/test_cert_flag_enforcement.py (all flags in audit mode, none enforcing) |
| 03 Playbook matrix D | D03-R02 | Suspended scope; corrections and reporting remain | ACCEPTANCE_MATRIX.md D03-R02 | TESTED | reporting/export screens of historical data after suspension not asserted |
| 03 Playbook matrix D | D03-R03 | Provider write accepted, worker crashes | ACCEPTANCE_MATRIX.md D03-R03 | TESTED | real provider (NEEDS VENDOR) |
| 04 Global Close-out s9 | C04-T01 | UK standard inclusive/exclusive | D03-T01 | TESTED | inclusive-price UK case not asserted |
| 04 Global Close-out s9 | C04-T02 | UK cross-border B2B | none yet | BLOCKED | NEEDS PEOPLE: Tax Lead signs the UK cross-border B2B reverse-charge rule; today NOT_DETERMINED, never zero |
| 04 Global Close-out s9 | C04-T03 | UK B2C digital, location evidence | none yet | BLOCKED | NEEDS PEOPLE: Tax Lead signs the two-piece location evidence rule for UK digital B2C; unresolved address blocks today (ARCH-T01) |
| 04 Global Close-out s9 | C04-T04 | Australia consumer taxable | test_tax_phase3b_packs.py::test_au_gst_ten_percent_rounded_per_document | TESTED | values are fixtures until the Tax Lead signs them (slot: tests/fixtures/golden_signed/) |
| 04 Global Close-out s9 | C04-T05 | AU GST-registered business evidence and nonresident regime | D03-T02 | BLOCKED | NEEDS PEOPLE: Tax Lead decides the AU non-resident / simplified regime and its evidence |
| 04 Global Close-out s9 | C04-T06 | US SaaS taxable vs not taxable | D03-T04 | BLOCKED | needs a live provider |
| 04 Global Close-out s9 | C04-T07 | US multi-district address | ARCH-T07 | BLOCKED | fake resolver only |
| 04 Global Close-out s9 | C04-T08 | US physical/economic nexus changes | none yet | BLOCKED | NEEDS PEOPLE: Tax Lead decides the US nexus rule and thresholds (stored as registration data) |
| 04 Global Close-out s9 | C04-T09 | US exemption certificate validity | ARCH-T14 | TESTED |  |
| 04 Global Close-out s9 | C04-T10 | US no sales-tax obligation with approved reason | privacy/test_legal_basis_approver.py | BLOCKED | NEEDS PEOPLE: Tax Lead signs the US no-sales-tax-obligation reason and rule; the approved-legal-basis mechanism is proven (test_tax_phase2_policy.py::test_registration_rule_and_structured_legal_basis) |
| 04 Global Close-out s9 | C04-T11 | CA GST/HST place of supply | ARCH-T06 | BLOCKED | provider values |
| 04 Global Close-out s9 | C04-T12 | CA BC/SK PST and MB RST | ARCH-T06 | BLOCKED | provider values |
| 04 Global Close-out s9 | C04-T13 | CA QST | test_tax_phase4b_canada.py::test_arch_t06_plumbing_qst_without_a_qst_registration_is_review_required | BLOCKED | compound QST values need the provider |
| 04 Global Close-out s9 | C04-T14 | CA simplified vs normal registration | none yet | BLOCKED | NEEDS PEOPLE: Tax Lead decides the CA simplified vs normal registration rule; scheme data exists |
| 04 Global Close-out s9 | C04-T15 | CA Nova Scotia historical rate transition | none yet | BLOCKED | needs the Tax Lead's historical rate source; D03-T06 proves the boundary mechanism |
| 04 Global Close-out s9 | C04-T16 | EU VIES valid/invalid/unavailable | D03-T03 | TESTED |  |
| 04 Global Close-out s9 | C04-T17 | EU B2C destination and OSS | test_tax_eu_vat.py | TESTED | none for the OSS destination case (further member-state rates are registry data entered by the Tax Lead) |
| 04 Global Close-out s9 | C04-T18 | India domestic intra/inter-state | D03-T11 | TESTED | fixtures not signed law |
| 04 Global Close-out s9 | C04-T19 | India OIDAR / unregistered buyer | test_tax_india_failclosed.py | BLOCKED | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_R |
| 04 Global Close-out s9 | C04-T20 | Mandatory e-invoice gate | D03-T13, D03-T14 | BLOCKED | NEEDS PEOPLE: Tax Lead supplies the PAN turnover threshold and exemptions |
| 04 Global Close-out s9 | C04-T21 | Recurring renewal across rate change | D03-T09 | TESTED | quote layer; generate_invoice not driven end to end |
| 04 Global Close-out s9 | C04-T22 | Prorations and discounts | ARCH-T09 | TESTED |  |
| 04 Global Close-out s9 | C04-T23 | Rounding and multiple currencies | D03-T18 | TESTED |  |
| 04 Global Close-out s9 | C04-T24 | Partial refunds and credit notes | D03-T19, D03-P12 | TESTED | test_stripe_controls_p01_p14.py |
| 04 Global Close-out s9 | C04-T25 | Tax point versus payment date | none yet | TESTED |  |
| 04 Global Close-out s9 | C04-T26 | Duplicate request/webhook | D03-P07, ARCH-T20 | TESTED |  |
| 04 Global Close-out s9 | C04-T27 | Provider timeout after commit | ARCH-T10 | TESTED | fake provider; real one needs vendor |
| 04 Global Close-out s9 | C04-T28 | Outage / unsupported scope | D03-S04 | BLOCKED | live outage |
| 04 Global Close-out s9 | C04-T29 | Cross-tenant leakage / privilege escalation | D03-S01, D03-S02 | TESTED | none (see D03-S01) |
| 04 Global Close-out s9 | C04-T30 | Historical replay and invoice/GL/provider reconciliation | test_accounting_export_boundary.py; test_accounting_export.py | TESTED | none: decided 9 Dec (pending CTO confirmation): no Billing ledger; the ZoikoSuite export is the boundary; real ZoikoSuite sandbox is a vendor step |

## 5. Gaps found and differences from the specs

| # | Finding | Spec | Engineering can close now? | Action |
|---|---|---|---|---|
| G1 | The frozen-column guard on tax snapshot rows (quote, lines, components, credit-note tax lines) had no test that tries to change a frozen row | 02 p.3, p.7 | Yes | Part 2: `test_tax_snapshot_immutable.py`; new register row **CONF-IMMUTABLE** |
| G2 | Stripe `checkout.session.completed` with an unpaid `payment_status` is ignored (invoice stays unpaid) but that branch had no dedicated test (register row CL-P09 said so) | 05 'one rule' | Yes (test only; the Stripe source is untouched) | Part 2: `test_checkout_unpaid_never_paid.py`; CL-P09 evidence updated |
| G3 | The accounting export keys records by a hash that includes content, re-posts a changed record unconditionally, and has no immutable-tax-facts accessor for downstream consumers | 02 p.6 reconciliation invariants; ZB-ZS-INT-001 | Partly | Part 3 (`issued_tax_facts`) and the ZoikoSuite parts; register rows ZS-INT-xxx |
| D1 | Statutory FX policies exist as an engine and a screen, but no jurisdiction has an approved source/method/date | 05 decision 08 | No | BLOCKED, owner Tax Lead (CL-S10-FX, E02-FX) |
| D2 | Rates, place-of-supply values and country rules are fixtures, not signed law | 02 p.8 | No | BLOCKED, owner Tax Lead (signature) |
| D3 | AvaTax/Vertex adapter proven against a mock only; embedded rights not signed | 02 p.11 | No | BLOCKED, owner CFO / Procurement (C04-PROVIDER) |
| D4 | IRP behaviour proven against a fake IRP only | 02 p.12 | No | BLOCKED, vendor sandbox (CL-T14) |
| D5 | Stripe Connect and webhook rows stay with the Stripe owner (`balance.available`, sandbox run) | 02 p.9–10 | Not touched by rule | BLOCKED, owner Stripe owner (E02-WEBHOOK, CL-S05-EVENTS) |
| D6 | Spec 02 p.3 says unique invoice number "by approved seller/series/period": implemented for GOVERNED sellers only; legacy sellers keep the per-organization number | 02 p.3 constraints | By design (backward compatible) | Decision 2 of 9 Dec; pending Tax Lead / CTO confirmation |
| D7 | Spec 02 p.4 lists `POST /invoices/{id}/finalize` with `expected_revision` mandatory; production keeps it optional with a warning and metric until the clients send it | 02 p.4 | By design (backward compatible) | Decision 1 of 9 Dec; RELEASE_RUNBOOK section says when it becomes mandatory |

No place was found where the code contradicts a rule in specs 02 or 05 in a way that would produce a wrong tax outcome. Where behaviour is stricter or later than the spec, it is listed above (D6, D7).

## 6. Not verified by this review

Live Stripe, live providers, live authority services, signed legal opinions and approved country rules were not available and are not claimed. Everything needing a person or vendor is BLOCKED in the register with the exact input and owner.

## 7. Update, 14 December 2026 (UK / AU drafts)

- **New against the spec:** the source register (spec 05 s9, spec 04 "Direction to engineering") now exists as `sources/SOURCE_REGISTER.md` with 34 rows, all DRAFT. UK sources were read from GOV.UK; **every Australian source is EMPTY** because the ATO and ABR sites refused automated access.
- **New difference D8:** the UK cross-border B2B reverse-charge / out-of-scope rule and the UK B2C digital location-evidence rule are not implemented; the engine returns NOT_DETERMINED (safe, per spec 04 T02/T03) until the Tax Lead decides. Same as C04-T02, C04-T03.
- **New observation O1:** the liability report and the VAT/BAS preview count an APPROVED but not yet issued credit note differently (report: not counted; preview: counted). Recorded in `E2E_DRY_RUN_UK_AU.md`; not changed.
- **Checked this run:** quote to export v2 ties out for UK and AU on fixture rates (`test_e2e_governed_uk_au.py`).
- **Unchanged:** G1 and G2 stay closed (CONF-IMMUTABLE and the unpaid-checkout test).
