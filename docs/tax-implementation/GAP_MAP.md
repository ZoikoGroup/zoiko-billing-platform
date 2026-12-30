# Zoiko Billing — Tax & Payments Spec vs. Repo Gap Map

Dec 1, 2026 · repo commit `8f15a36` (main)

## Summary

Of about 150 traced requirements, roughly 83 are done, 24 partial and 40 missing; the core governed tax engine matches the handoff spec, while India/IRP, statutory FX, real provider adapters and Doc 03's certification register are the large gaps. (These counts are the 2026-12-02 baseline. After Round 1 and Round 2 the rows below carry the current Done / Partial markers; the baseline counts were not recomputed.)

| Area | Done | Partial | Missing |
| --- | --- | --- | --- |
| Registry and data model | 10 | 1 | 1 |
| Determination and API | 9 | 2 | 1 |
| Fiscal lifecycle and money | 6 | 3 | 3 |
| Rule packs and markets | 4 | 2 | 3 |
| Provider adapters | 6 | 0 | 3 |
| Stripe and payments | 6 | 4 | 4 |
| India GST and IRP | 0 | 0 | 9 |
| Statutory FX and verification | 1 | 1 | 7 |
| Source monitoring and retro | 9 | 1 | 0 |
| Frontend | 10 | 0 | 4 |
| Security | 5 | 2 | 2 |
| QA ARCH-T01–T20 (handoff) | 15 | 5 | 0 |
| Release gates and register | 2 | 3 | 3 |

Counts are rows in this document; 5 further rows are marked "needs check" or "risk".

Three findings need action before more feature work:

- The open.er-api FX service must be fenced off from tax before any cross-border scope is enabled.
- Customer tax IDs and seller registration numbers are stored in plaintext.
- The handoff and Doc 03 both use test IDs T01–T20 for different tests; evidence will be misfiled unless they are prefixed. DONE (P0-11): handoff tests are `ARCH-T01…T20` in tax tests; Doc 03 tests are `D03-T01…T20` (no test uses a Doc 03 ID yet).

Round 3 update (2026-12-04): see ACCEPTANCE_MATRIX.md (Doc 03 and handoff tests: PROVEN 40, PARTIAL 19, NOT PROVEN 1, NEEDS VENDOR 1, NEEDS PEOPLE 1) and FINAL_REPORT.md. Closed or narrowed in Round 3: billing-configuration identifiers encrypted (R3-2), hash-key rotation (R3-10), unmatched-scope backfill UI (R3-1), accounting export screen (R3-6), merged Stripe screen (R3-7). Still missing: SEZ/export relief logic, real vendor adapters, people-dependent sign-offs.

## Sources and method

Every requirement below was traced from five specs (see `specs/`) to code in `ZoikoGroup/zoiko-billing-platform` at commit `8f15a36` (main, 2026-12-01).

| Spec | Reference | Focus |
| --- | --- | --- |
| Global Tax Engineering Handoff | ZB-TAX-ARCH-001 v1.0 | Architecture decision, data model, QA tests T01–T20 |
| Doc 02 — Global Tax Engine & Payment Integration | Doc 02 | API, algorithm, money, lifecycle, Stripe, India, FX |
| Doc 03 — Jurisdiction Certification & Release Playbook | Doc 03 | Activation register, 8 gates, acceptance matrices A–D |
| Global Tax Close-out | Global CTO close-out | Seller registrations, provider procurement, launch |
| Global Engineering Close-out | ZB-TAX-CL-001 v2.0 (EC) | Nine decisions, Connect, webhooks, release waves |

Status codes: **Done** — code and tests exist that meet the requirement. **Partial** — code exists but misses part of the spec, or has no test. **Missing** — nothing in the repo implements it. **Open** — not a code task (a person, contract, credential or approval).

Evidence is from reading source files and test names, not from running the test suite. "Done" means the code is there and tested by name; it is not a release certification.

## Tax reference registry and data model

The registry and bitemporal model are essentially done; no official-source parser is registered, so every rate still enters by hand.

| Requirement (spec ref) | Repo evidence | Status |
| --- | --- | --- |
| Jurisdiction hierarchy, ISO codes, timezone, boundary ref/version (ARCH §07) | `tax/registry_models.py` `TaxJurisdiction` | Done |
| TaxType, TaxComponent, compounding/cumulative components (ARCH §07) | `TaxTypeDefinition`, `TaxComponent` | Done |
| RateVersion as DECIMAL, never float (ARCH §07, Doc 02 §06) | `RATE = Numeric(9, 6)` | Done |
| Bitemporal fields (ARCH §07) | `TaxRateVersion` columns | Done |
| No overlapping ACTIVE intervals (ARCH §07, T02) | Postgres constraint `ex_tax_rate_versions_active_overlap` | Done (Postgres only; SQLite dev has no guard) |
| LegalSourceRevision with URL, citation, SHA-256, redistribution permission | `TaxLegalSourceRevision`, `TaxSourceArtifact` | Done |
| Maker-checker approval (ARCH §10.1 step 5) | `registry_service.py` `_assert_not_maker` | Done |
| AI may propose, human must adopt (ARCH §6.2, §12.2) | `registry_service.py` adoption step | Done |
| LegalEntityTaxProfile, registrations, legal basis | `SellerLegalEntity`, `EntityTaxRegistration`, `EntityTaxLegalBasis` | Done |
| BuyerTaxEvidence: addresses, tax IDs, exemption certificates | `CustomerTaxAddress`, `CustomerTaxId`, `CustomerExemptionCertificate` | Done |
| Official feed ingestion UK/EU/ATO/CRA/US (ARCH §14 phase 1) | `source_parsers.py`: `SOURCE_PARSERS = {}` | **Missing** |
| Rate-limit, licence and robots checks (ARCH §6.2) | `TaxSourceHost` exists; unused | Partial |

## Tax determination and API

| Requirement (spec ref) | Repo evidence | Status |
| --- | --- | --- |
| Five operating modes (ARCH §05) | `TaxOperatingMode` | Done |
| Per entity + jurisdiction + tax type + class activation (ARCH §05) | `EntityTaxActivation`, `/tax/activations` | Done |
| Quote states + 7 exception states (ARCH §8.2) | `TaxQuoteStatus` | Done |
| NOT_DETERMINED is an error, never 0% (T01) | `TaxOutcome`, `is_determined()` | Done |
| "No collection" outcome (Doc 02 §05) | `NON_TAXABLE_BY_RULE` | Done (naming) |
| Ordered decision steps 01–08 | `determination_service.py`, `address_resolver.py`, `classification_service.py` | Done |
| Quote invalidated on changes (T19) | `issuance_gate.py` fingerprint → STALE | Done |
| GET jurisdictions and rates as reference only | `registry_router.py` | Done |
| POST quotes with Idempotency-Key | `tax/router.py` `/quotes` | Done |
| Explicit `/quotes/{id}/commit`, `/documents/{id}/void`, `/adjust` | Commit inside invoice issue; void via outbox | Partial |
| `POST /invoices/{id}/finalize` with `expected_revision`, 202 + operation ID (Doc 02 §04) | `billing/routers/invoice_router.py` + `InvoiceService.finalize_with_operation`; `invoices.revision` (R2-4). Opt-in by sending expected_revision; callers without it unchanged. quote_id and Idempotency-Key not yet used | Done (opt-in) |
| Shared error envelope; 409/422/503 mapping (Doc 02 §04) | `correlation_id` used; no envelope | Partial |
| Recurring invoices re-resolve facts at each tax point | Not confirmed | Needs check |

## Fiscal document lifecycle and money

| Requirement (spec ref) | Repo evidence | Status |
| --- | --- | --- |
| Committed quote frozen (T04) | `TaxRecordFrozenError` | Done |
| Issued invoice carries locked tax snapshot | `invoices.tax_quote_id` | Done |
| Outbox with UNCERTAIN lookup before retry (T10) | `OutboxState`, `provider_issuance.py` | Done |
| Two-person provider void (EC §07) | void-request / void-approve + MFA | Done |
| Credit note references original; capped at 100% (T15) | `governed_credit_service.py` | Done |
| Named rounding policies | `RoundingMode` | Done |
| FINALIZING → STATUTORY_PENDING → ISSUED, HELD (Doc 02 §07) | `tax_operations` + GET /operations/{id} | **Done** (STATUTORY_PENDING not yet set by any flow) |
| Debit notes | `governed_debit_service.py`, tax from original snapshot (P1-6); list/detail/create/PDF screens and routes (R2-12) | **Done** |
| Invoice number unique per seller/series/period | Debit notes: per seller/series/period gap-free (P1-6); invoices and credit notes still per organization | Partial |
| 0- and 3-decimal currencies | `Money(15,3)` columns (P2-5 documents/tax/payments; R2-6 quotation, contract, subscription, discount and price columns, migration d0f2b4c6e8a1; R2-15 customer, dunning, collections, promise, revenue recognition, migration f1a3c5e7b9d2; new-document guard billing/utils/currency_guard.py), ISO 4217 table in tax/currencies.py; CLF/UYW (4) refused; write-time rounding per row currency (core/money_type.register_money_rounding) | Done |
| Accounting export (replaces ledger; decision 3) | `accounting_export_*`, ZoikoSuite sink contract + file sink (P1-7) | **Done** (no live ZoikoSuite transport) |
| India split-GST money fixture | `test_tax_india_gst.py` (90.00 + 90.00; IGST 180.00) | Done |

Decision: no ledger in Billing; per-tenant accounting export instead (P1-7).

## Rule packs and markets

| Market | Repo evidence | Status |
| --- | --- | --- |
| UK native pack | `rule_packs/gb_vat.py` | Done for domestic standard-rated services |
| Australia native pack | `rule_packs/au_gst.py` | Done for scope |
| Canada via provider (T06) | `test_tax_phase4b_canada.py` — fake provider | Partial |
| US via provider + resolver (T07, T14) | `test_tax_phase4c_us.py` — fakes | Partial |
| EU OSS, reverse charge, VIES (T08) | None | **Missing** |
| India GST | `rule_packs/in_gst.py` (unpublished: needs registry rates and approval) | Partial |
| Cross-border/B2B in UK/AU | Returns NOT_DETERMINED (safe) | Missing by design |
| Pack approval + golden tests | `TaxRulePackVersion`, `regression/runner.py` | Done |
| Shadow compare | `shadow_service.py` | Done |

## External provider adapters

Contract, secrets, circuit breaker and conformance kit exist; `PROVIDER_REGISTRY` is empty.

| Requirement | Repo evidence | Status |
| --- | --- | --- |
| Provider-neutral interface | `provider_contract.py` `ProviderAdapter` | Done |
| Payload minimisation | `ALLOWED_BUYER_FIELDS`, `ALLOWED_LINE_FIELDS` | Done |
| Credentials in vault | `TaxProviderSecret`, `secret_store.py` | Done |
| Circuit breaker and health | `TaxProviderCircuit`, `TaxJobHeartbeat` | Done |
| Conformance suite | `tests/tax_provider_conformance/` | Done |
| AvaTax sandbox adapter | `avatax_adapter.py`, fake transport + fixtures, live OFF | **Partial** (no live sandbox run) |
| Vertex fallback | tax/vertex_adapter.py (sandbox adapter, fake transport, synthetic fixtures, live OFF, conformance passes; P2-6) | Done (adapter); contract open |
| Stripe Tax comparator | tax/stripe_tax_comparator.py (records differences only, fake client, flag off; P2-6) | Done (fake client); no live client |

## Stripe Connect, webhooks and payment reconciliation

| Requirement (EC ref) | Repo evidence | Status |
| --- | --- | --- |
| Direct charges with `Stripe-Account` | `stripe_service.py` | Done |
| Separate platform/tenant webhook endpoints and secrets | two endpoints | Done |
| OAuth flow, ca_ per environment | `get_onboarding_url`, `complete_oauth` | Done |
| OAuth state one-time and bound to user/seller/env | One-time nonce (hash stored), bound to user, org, seller, env, redirect; expiry | Done |
| Account Links onboarding | None | **Missing** |
| Signature on raw body | `construct_event` | Done |
| Durable inbox, DLQ, replay | stripe_events inbox, worker, dead-letter, audited replay (reliability_operator) | Done |
| Uniqueness on provider + env + account + event ID | unique key provider+env+account_key+event_id | Done |
| `livemode` validation | rejected 400 on mismatch | Done |
| Main event handlers | present | Done |
| deauthorized, processing, async checkout, refund.created/failed | `stripe_service.py` handlers (P0-8) | Done |
| Payout, balance transaction, fee reconciliation | `stripe_account_link_service.py` (P1-8) | **Done** (R2-5: Org Admin screens for onboarding status and mismatches; payout.paid/failed webhooks) |
| Daily reconciliation queue | tax only | Partial |
| Refund separate from credit note | yes | Done |

## India GST and IRP

Built in P1-4/P1-5 (fakes, live OFF): GST pack with SAC, GSTIN checksum, IRP contract + fake, IRN/QR/ack, cancel window, STATUTORY_PENDING, obligations. UI built in R2-12 (GSTIN checksum feedback, HSN/SAC, CGST/SGST/IGST split on the invoice panel and PDFs, IRP status/IRN/ack/signed QR, debit notes list/detail/create/PDF). Still missing: real GSP adapter, B2C QR, IRN for credit/debit notes, e-way bill, deadline alerts. Original list: e-invoice applicability from PAN turnover; CGST/SGST/UTGST/IGST place-of-supply; HSN/SAC; GSTIN checksum + lookup; IRP generate / get-by-document / signed QR; STATUTORY_PENDING; IRN cancel window; sandbox failure tests; INR fixture (1,000.00 → 90.00 + 90.00 or IGST 180.00). Build the IRP gateway against a contract with a fake until ClearTax / Masters India is chosen.

### India source gaps (DEC-2026-12-29-IN-PARTB)

Owner of every row: Rugvedh. SOURCE FOUND means the document is in `SOURCE_REGISTER.md` as DRAFT and waits for the Tax Lead's review.

| Id | What was or is missing | Status |
| --- | --- | --- |
| IN-GAP-01 | Start date of Finance Act 2023 ss 160-162 | SOURCE FOUND: 1 October 2023 (IN-24 p.2) |
| IN-GAP-02 | Start date of the IGST (Amendment) Act 2023 | SOURCE FOUND: 1 October 2023 (IN-25 p.14) |
| IN-GAP-03 | Start date of Finance Act 2026 s 157, which omits IGST s 13(8)(b), intermediary services | Recorded as DRAFT: from 30.03.2026. Main evidence: the Act received assent on 30 March 2026 and makes only ss 153-155 wait for a notification (IN-01f p.1). Support: CBIC's page (IN-W08) |
| IN-GAP-04 | Changes to CGST rule 46 after 26 December 2022 | SOURCE FOUND: 38/2023-CT, 51/2023-CT, 20/2024-CT (IN-26, IN-25, IN-27); current text on CBIC's page (IN-W07) |
| IN-GAP-05 | Current consolidated CGST and IGST Acts as one document | NEEDS SOURCE. CBIC shows current text section by section; its PDFs stop at 2022 and 2020 |
| IN-GAP-06 | Annexure to 11/2017-CTR | SOURCE FOUND (IN-29), as first issued. NEEDS SOURCE: any later change to the Annexure |
| IN-GAP-07 | E-invoice master codes and validation rules | SOURCE FOUND as web pages (IN-W04, IN-W05, IN-W06). NEEDS SOURCE: which IGST rate to send for EXPWOP |
| IN-GAP-08 | E-invoice threshold changes between 70/2020-CT and 10/2023-CT | SOURCE FOUND: IN-31 and IN-33 to IN-36. Every amendment to 13/2020-CT up to 04/2026-CT is now held |
| IN-GAP-09 | E-invoice form version 1.2. IN-28 p.98: "In the principal rules, in FORM GST INV-01 with effect from 1st day of January, 2027"; for the words, brackets and figure “Schema (Version 1.1)”, the words, brackets and figure “Schema (Version 1.2)” | OPEN, **P0 before live e-invoicing is ever switched on**. Built: the version is the setting `INDIA_EINVOICE_SCHEMA_VERSION` (default 1.2), read only with `india_einvoice_inv01_v12` ON; with it OFF the payload still says 1.1. Decided (DEC-2026-12-29-IN-EINV-V12): live e-invoicing stays off until NIC or GSTN confirms in writing which version the portal accepts. NOT FOUND IN SOURCES, still open: (1) the date the portal accepts or requires 1.2 (NIC still says 1.1, IN-W04), and whether the version follows the invoice date or the sending date; (2) a full version 1.2 schema file from GSTN or NIC; (3) the Gazette copy of IN-28 |
| IN-GAP-10 | Rule 46(s) declaration. Exact text, start date, reading and exempt categories are below | P1, after the pilot. No app change now: two pre-checks in `docs/tax/IN_PRODUCTION_SETUP.md` keep out companies that would need it. A tax adviser must confirm the reading before any Indian company above Rs 5 crore is onboarded |
| IN-GAP-11 | The e-invoice we build is not a complete FORM GST INV-01, in version 1.1 or 1.2. Of the 27 fields a supplier must always fill in, 13 are missing and 1 is in a different shape: `sources/IN28_INV01_V12_COMPARISON.csv` | BUILT behind `india_einvoice_inv01_v12`, OFF by default (DEC-2026-12-29-IN-EINV-V12). Still OPEN, **P0 before live e-invoicing is ever switched on**: the official test portal has not accepted the form yet. With the flag OFF the form is still incomplete. No invoice is affected today: live e-invoicing is off and there is no portal connection |
| IN-GAP-12 | No job re-encrypts stored values after `TAX_IDENTIFIER_ENCRYPTION_KEY` is changed, so the previous key can never be removed and the key can be changed only once | OPEN, P1. Needed before a second key change. Steps today: `OPERATIONS_RUNBOOK.md`, "Changing the tax identifier encryption key" |
| IN-GAP-13 | SGST rate notification of the pilot company's State (IN-12) | NOT FOUND, P0 before an India pilot. There is no Indian pilot company yet, so no State is chosen. Every sale within a State stays held (Tax Lead, 30 Dec 2026). Golden case DRAFT-INB5-005 has no expected value for this reason |
| IN-GAP-14 | UTGST Act 2017 (IN-08): the levy section behind the UTGST rate notification | NOT FOUND in the originals held. The pack relies on the CGST Act's definition of Union territory (IN-01a p.14) and on IN-10 for the rate |
| IN-GAP-15 | Special places of supply, IGST Act s 12(3) to (14): property, events, training, transport, telecommunication and others | OPEN, P1. The pack holds telecommunication, internet access and broadcasting codes (s 12(11)) with a plain message. It applies the general rule to every other service it taxes and can't recognise the rest. Setup step 7 keeps such companies out of the pilot |
| IN-GAP-16 | The current rate of services outside serial 21(ii) (Heading 9983) and serial 22(ii) (Heading 9984) | PARTLY CLOSED, P2. Heading 9984 is released since 30 December 2026 (DEC-2026-12-29-IN-B5, decision 15), except e-books. No current consolidated text was found on the CBIC or GST Council sites: CGST and IGST stop at 1 April 2019 (IN-41, IN-42), UTGST at 25 January 2018 (IN-43). They show that serial 22 was replaced in July 2018: e-books 2.5% CGST and 5% IGST, everything else 9% and 18%. **CGST:** every amendment to 06/2026 is held and none changes serial 22 after that (IN-44, IN-04-amend-1 to 3). Two of them, 17/2018 and 30/2018, name an earlier one instead of the one issued the same day. **IGST and UTGST:** complete too since 30 December 2026 (IN-45, IN-46): serial 22(ii) is 18% and 9% from 27 July 2018 and nothing changes it up to 06/2026. The July 2018 same-day pairs are accepted (decision 14). **Still open:** every other heading has no confirmed current rate and is held. Telecommunication, internet access and broadcasting are held for another reason: IGST Act s 12(11) gives them their own place of supply |
| IN-GAP-17 | Redistribution permission for the Indian originals | DECIDED, DRAFT: "Internal evidence copy, not redistributed" (Tax Lead, 30 Dec 2026). The sources can be captured. **P0 before a rate is approved in production:** legal confirms the wording |
| IN-GAP-18 | The regression set has no Indian cases, so the regression report for the India pack has 0 cases | OPEN, P2. Adding cases changes the fixture hash and makes every UK or Australian report that is waiting for approval out of date, so it waits for a quiet moment |
| IN-GAP-19 | What rules 46 and 53(1A) ask for on the Indian invoice, credit note and debit note (IN-21 p.43 and p.48) | CLOSED for Indian companies on automatic GST: "Tax Invoice", place of supply, reverse charge statement, State of an unregistered buyer, SAC, and on the credit note the rate, the split and the buyer's GSTIN. The debit note prints the place of supply and the statement in place of the signature. `test_in_full_journey.py`. For the accountant: the statement printed in place of the signature. Not covered: an Indian company that types its tax by hand keeps its old documents |
| IN-GAP-20 | A company's number series can be changed only in "Set up a country", which doesn't offer India. A second Indian company in one organization shares `IV` and `CN` with the first, so it can't move to automatic tax | CLOSED, 30 Dec 2026. "Set up a country" offers India, asks each further Indian company for its own series and suggests free ones (`I2`, `C2`). Test: `test_in_country_setup.py` |
| IN-GAP-21 | The seller's GSTIN and the SAC were printed from fields nothing compared with the registration and the classification | CLOSED for Indian companies on automatic GST: issue is blocked when the company's GSTIN is missing, invalid, of another State than the company's own, or not the one in its active registration on the tax date. The SAC printed is the one the tax was worked out with |

**Rule 46(s): what it requires and from when (IN-GAP-10)**

- **Requirement** (IN-21 p.43): "a declaration as below, that invoice is not required to be issued in the manner specified under sub-rule (4) of rule 48 , in all cases where an invoice is issued, other than in the manner so specified under the said sub-rule (4) of rule 48 , by the taxpayer having aggregate turnover in any preceding financial year from 2017-18 onwards more than the aggregate turnover as notified under the said sub-rule (4) of rule 48"
- **Words to print** (IN-21 p.43): "I/We hereby declare that though our aggregate turnover in any preceding financial year from 2017-18 onwards is more than the aggregate turnover notified under sub-rule (4) of rule 48 , we are not required to prepare an invoice in terms of the provisions of the said sub-rule."
- **Start:** added by 14/2022-CT, dated 5 July 2022. IN-30 p.1: "Save as otherwise provided in these rules, they shall come into force on the date of their publication in the Official Gazette." Our copy does not show the Gazette date. NEEDS SOURCE: the Gazette copy.
- **Still in force:** CBIC's current rule 46 page has the same clause (IN-W07, support only).
- **Threshold today:** five crore rupees (IN-05b p.1), in any preceding financial year from 2017-18.
- **Who is exempt from e-invoicing:** 13/2020-CT excludes "other than those referred to in sub-rules (2), (3), (4) and (4A) of rule 54 of the said rules" (IN-05a p.1), SEZ units (IN-31 p.1), and government departments and local authorities (IN-32 p.1). Rule 54 (IN-21 p.49) covers insurers, banks, financial institutions and NBFCs; goods transport agencies; passenger transport; and multiplex cinemas.
- **How far the exemption reaches:** the whole entity, whatever it supplies (IN-37 p.3).
- **In the app:** the declaration text was not found. The stored turnover band covers only the preceding year, so it cannot decide who needs the declaration.
- **Reading (Tax Lead, DRAFT, to be confirmed by a tax adviser):** the literal one. Clause (s) says "in all cases where an invoice is issued" outside e-invoicing and does not mention exempt sellers. E-invoicing covers supplies to registered persons and exports (IN-05a). So a seller above the threshold that is not exempt also needs the declaration on its invoices to unregistered customers.

## Statutory FX and authority verification

The only FX is `billing/services/exchange_rate_service.py` (open.er-api + hardcoded fallback) — **safe today and now enforced**: no tax path imports or calls it, guarded by `backend/tests/test_tax_fx_fence.py`. Done (P1-1): FX policy per jurisdiction/transaction/supply/currency; approved source and date rules; FX snapshot on quote; hold on missing/stale rate. Done (P1-9): HMRC VAT and ABN Lookup adapters behind flags (fakes only). Missing: India Rule 34; VIES adapter. `VerificationStatus` now has NOT_VALID / UNAVAILABLE / EXPIRED / REVIEW_REQUIRED (P1-4).

## Source monitoring, retro and rollback

Done: detect/stage, diff/review, golden/shadow, scheduled activation, aggregate monitoring, review cadence, retro analysis, rollback, remediation. Partial: licence-revocation freeze (repo T16 tests credential revocation instead).

## Frontend and Tax Control Center

All ARCH §11 screens exist; India GSTIN, HSN/SAC, GST split, IRN status and QR, and debit notes were added in R2-12. Certification register / G1–G8 sign-off screen (P0-10), Platform Roles (R2-1) and Certification modes (R2-14) screens exist. Check the FX policy editor and FX evidence rows below for their current status. (Stripe Account Link onboarding and payout mismatches: built in R2-5.) WCAG 2.2 AA audit: internal axe scan and manual review done (P2-7), fixes made, open items in WCAG_AUDIT.md.

## Security and tenant isolation

Done: JIT support access; tenant-scoped tables and IDOR tests; pseudonymised provider payloads; MFA step-up; aggregate metrics. **Missing:** encryption/masking of `CustomerTaxId.value_raw` and `EntityTaxRegistration.registration_number`; backup-restore and replay drill (SQLite drill built, P2-7; Postgres half open). Partial: `"insecure-dev-secret"` fallback; per-environment webhook secrets. Needs check: committed `ci_log.txt`, `ci_log2.txt`.

## QA catalogue ARCH-T01–T20 (handoff §13.1)

All 20 referenced in tests, now prefixed `ARCH-Txx` (P0-11; Doc 03 tests will be `D03-Txx`). Partial: ARCH-T06, ARCH-T07 (fakes), ARCH-T08 (block path only), ARCH-T16 (wrong revocation), ARCH-T20 (no load run). Run `pytest backend/tests -k tax` on Postgres and keep the report as evidence.

## Certification register, gates and acceptance matrices (Doc 03)

Done: 7 technical market gates (`GateStatus`, `gates.js`); signed N/A. **Done (P0-10):** register states INVENTORY → BUILD_READY → TESTED → CERTIFIED → PILOT_LIVE → LIVE (+ BLOCKED, SUSPENDED); six capability flags (PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING) default OFF and effective only for a GO scope; signatory gates G1–G8 with evidence, signed N/A and expiry; release_signatory role with per-user gate list; Certification & Release screen. Partial: build/config hashes are recorded, not verified against CI; **Done (R2-2):** the flags are read by the payment, tax (native, provider, tenant-config), e-invoice and accounting-export paths through `certification_resolver.resolve_scope` with per-flag off / audit / enforce modes (all audit except E_INVOICE), GRANDFATHERED signed exceptions and a read-only inventory script; **Done (R2-16):** seller_entity_id is required on a new scope, the request's internal registration id is matched exactly (`registration_entity_id`), old scopes are fixed by an audited MFA backfill (`/unmatched-scopes/identity`), and no flag can move to enforce while a scope lacks its seller; build/config hashes are recorded, not verified against CI.

| Matrix | Covered | Main gaps |
| --- | --- | --- |
| A — Payments P01–P14 | P01 (partly), P03, P06, P07, P12 | P02, P04, P05, P08, P09, P10, P11, P13, P14 |
| B — Tax D03-T01–T10 | D03-T06, D03-T07, D03-T08, D03-T10 | D03-T01, D03-T02, D03-T03, D03-T04/T05 real provider, D03-T09 |
| C — India/FX D03-T11–T20 | D03-T19, D03-T20 | D03-T11–T16 India, D03-T17–T18 FX / 3-decimal |
| D — Security S01–S05, R01–R03 | S01, S02, S04, R01, R03 | S03, S05, R02 |

## Open items that code cannot close

| # | Item | Owner | Gate |
| --- | --- | --- | --- |
| 1 | Stripe ca_ IDs, webhook secrets, redacted settings | Vishnu, Akshay | G2, G4, G5 |
| 2 | Named Tax Lead + deputy, signed delegation | Mr Lennox | G3 |
| 3 | AvaTax contract; Vertex fallback; Stripe Tax comparator | Mr Lennox / Procurement | G7 |
| 4 | Verified seller registrations, no dummy IDs | Entity Controller | G2 |
| 5 | Legal model and payment-flow opinion | Group Legal | G1 |
| 6 | India GSP vendor; PAN turnover evidence | Mr Lennox / Tax | G3, G7 |
| 7 | HMRC app, ABN GUID, VIES access | DevOps | G4, G5, G7 |
| 8 | Approved statutory FX source and method | Tax Lead + Finance | G2, G3 |
| 9 | Signed scope evidence | CTO / Release Manager | G8 |

Plus: approval of the Tenant Tax Approver amendment (see `TAX_ROLES_GUIDE.md`) and the ledger decision.

## Prioritized backlog

### P0 — safety and release control (≈ 2 weeks)

- [x] Fence `exchange_rate_service.py` out of every tax path; test that a tax quote never calls it.
- [x] DONE (P0-2) Encrypt `CustomerTaxId.value_raw` and `EntityTaxRegistration.registration_number`; mask in UI and logs.
- [x] DONE (R2-9) `SellerLegalEntity.primary_tax_id` encrypted (enc:v1:), org-scoped hash + last-4 columns, masked in API/audit/UI; migration c9e1a3b5d7f0 backfills in batches (idempotent, downgrade decrypts).
- [x] DONE (P0-3) Refuse to boot in production when `BILLING_SECRET_KEY` is empty.
- [x] DONE (P0-4, uncommitted) Secret-scan, then remove `ci_log.txt` and `ci_log2.txt` (S03).
- [x] OAuth state: one-time nonce bound to user, org, seller, environment and redirect (P01).
- [x] Webhooks: durable inbox before 2xx, async worker, DLQ, authorised replay.
- [x] Webhooks: unique key on provider + env + account + event ID; check `livemode` (P04).
- [x] Handle `account.application.deauthorized`, `payment_intent.processing`, `checkout.session.async_payment_*`, `refund.created/failed`.
- [x] DONE (P0-9) Tenant Tax Approver role (replaces Finance Approver for tax; see roles guide).
- [x] DONE (R2-1) Platform Roles screen (Super Admin > Platform > Platform Roles): all roles with descriptions, G1-G8 checklist for release_signatory, MFA step-up, no self-assignment of tax roles, last tenant_tax_approver protection, audit entry; go-live runbook in FINAL_REPORT.md.
- [x] DONE (R2-3) Legal-basis approval moves to the Tenant Tax Approver: `/tax/legal-bases/{id}/approve|reject` (MFA, org from the record, not the proposer), Tenant Approvals inbox kind `legal_basis`, dashboard count, tenant text "Waiting for Zoiko tax approval". Pending bases stay decidable (same PROPOSED status). E-invoice obligations left with the tenant maker-checker.
- [x] DONE (R2-4) Finalize returns an operation: expected_revision (409 REVISION_CONFLICT), 202 + operation for STATUTORY_PENDING / provider in flight, `invoices.revision` (migration b8d0f2a4c6e1), UI sends the loaded revision.
- [x] DONE (P0-10) Certification register, six capability flags default OFF, G1–G8 gates with evidence and expiry, register screen.
- [x] DONE (P0-11) Prefix test IDs (`ARCH-T`, `D03-T`).

### P1 — next certifiable scope (≈ weeks 3–8)

- [x] Statutory FX policy, FX snapshot on quote, hold on missing/stale rate. (P1-1; no approved policy data entered yet)
- [x] AvaTax sandbox adapter in `PROVIDER_REGISTRY`; pass conformance; rerun T06, T07, T14. (P1-2: fake transport, live OFF)
- [x] Persisted FINALIZING / STATUTORY_PENDING / HELD with `/operations/{id}`. (P1-3; STATUTORY_PENDING unused until IRP)
- [x] DONE (P1-4) India GST pack, HSN/SAC, INR fixtures; GSTIN checksum; extended verification statuses (pack unpublished until rates/approval).
- [x] DONE (P1-5) IRP gateway contract with a fake (live OFF, STATUTORY_PENDING flow, fail closed).
- [x] DONE (P1-6) Debit notes; numbering per seller, series and period for debit notes (invoices and credit notes still per organization).
- [x] Accounting export (P1-7).
- [x] Stripe Account Links; payout and fee reconciliation (P1-8).
- [x] HMRC VAT and ABN Lookup adapters behind flags (P1-9).

### Logged later

- [ ] **Run the UK and Australian full-journey tests on PostgreSQL too** (Tax Lead, 29 Dec 2026; after the pilot, not urgent). `tests/privacy/test_uk_d8_full_journey.py` and `test_au_full_journey.py` run on SQLite in CI. The pilot evidence tests already run on PostgreSQL.
- [ ] **Sources need a second-person approval in the app** (Tax Lead, 28 Dec 2026). Today, capturing a source's evidence records the uploader as its reviewer (`registry_service.attach_evidence`) and the source then counts as approved (`policy_service.source_dependency_status`). For the Australian pilot the checker compares the SHA-256 and signs the table in `docs/tax/AU_PRODUCTION_SETUP.md`, step 1.

### P2 — expansion

- [x] HMRC, ATO, CRA source parsers with licence records (P2-1).
- [x] Source licence revocation freeze (P2-2).
- [x] EU: VIES, OSS pack, B2B reverse charge (P2-3).
- [x] UK reduced/zero/exempt; AU GST-free/input-taxed (P2-4, pack v2).
- [x] 0- and 3-decimal currency money columns (P2-5).
- [x] Remaining money columns (quotation, contract, subscription, discount, price) to the 0/3-decimal model (R2-6).
- [x] Customer balances, dunning, collections, promise and revenue-recognition columns to 3 decimals, Decimal analytics, currency-aware frontend inputs, and the new-document currency guard CURRENCY_NOT_SUPPORTED_YET (R2-15; JPY and KWD open, other 0/3/4-decimal currencies blocked).
- [x] Vertex adapter; Stripe Tax comparator (P2-6).
- [x] Backup-restore and replay drill (SQLite done; Postgres/CI half in RESTORE_DRILL.md); WCAG 2.2 AA audit (internal, partial; open items in WCAG_AUDIT.md; no conformance claimed) (P2-7).

- [x] DONE (R2-14) E-invoice obligation approval moves to tenant_tax_approver; audited evidence view for the approver; Certification modes panel for platform_administrator; organizations.tax_no (and the billing-config copy printed on the PDF) encrypted and masked. See PROGRESS.md "Item R2-14 detail".
