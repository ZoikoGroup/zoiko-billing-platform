**ZOIKO BILLING   /   ENGINEERING DESIGN AUTHORITY**

**DOCUMENT 02  /  01**

# Global Tax Engine &
Payment Integration

Detailed Engineering Implementation Specification  |  December 1, 2026

| **Document control** | **Value** |
| --- | --- |
| Reference / status | ZB-TAX-IMP-002 · V1.0 · Proposed for Founder/CTO approval |
| Parent directive | ZB-TAX-CL-001 V2.0, December 1, 2026; supersedes conflicting V1.0 guidance only where approved |
| Scope | Standalone global Zoiko Billing; indirect tax, invoices, payments, external tax and statutory invoice adapters |
| Audience | Backend, frontend, mobile, QA, DevOps, Security and Finance/Tax |
| Delivery rule | Map existing code first. Implement only missing controls. No new platform, ledger or dashboard by default. |

## The architecture in one sentence

Zoiko owns the invoice and fiscal snapshot; an approved native engine or one external tax provider determines each tax scope; the payment processor executes payment; an approved statutory gateway registers documents where required. All results reconcile to one authoritative receivables ledger.

## How to use this specification

Pages 2–4: reconcile the code, data and APIs. Pages 5–8: implement tax, money, invoice and rule controls. Pages 9–12: integrate payments, AvaTax, India and statutory FX. Pages 13–15: UI, security, testing and handoff. Document 03 will separately govern jurisdiction certification and production release evidence.

## Read before coding

All table names, endpoints, payloads, state names and sample values in this document are proposed logical contracts. Match them to existing services and naming conventions. No schema, framework, repository, provider credential, tax registration or signed commercial contract has been verified. The parent V2.0 directive was inspected directly; no claim of production readiness is made.

Approval does not activate live taxes, payments or statutory issuance. Every new capability defaults OFF until the relevant legal, financial, tax, security and release approvals are evidenced.

**DOCUMENT 02  /  02**

# Implementation sequence & boundaries

Start here. Assign a named engineer and reviewer to every work item.

| **Work package** | **Deliverable / dependency** |
| --- | --- |
| I01 • Baseline inventory | Map existing tables, routes, jobs, IAM, invoices, payments, tax UI, ledger and integrations. Record existing test evidence and gaps. |
| I02 • Core contracts | Scoped seller registry, tax facts, immutable quote/snapshot, money math and idempotency; use existing storage/ledger. |
| I03 • Rules + native engine | Approved pack loader, place-of-supply resolver, tax component evaluator, statutory FX and evidence. UK/AU fixtures first. |
| I04 • Payments | Connect sandbox, authorized account mapping, hosted checkout, webhook inbox, payment allocation and settlement reconciliation. |
| I05 • External tax | Provider-neutral adapter, AvaTax sandbox contract, lifecycle and recovery; live needs signed embedded rights. |
| I06 • India statutory | GST pack, applicability, IRP gateway interface, signed response and correction flow. Sandbox only until approved. |
| I07 • Integration hardening | Reuse settings/invoice screens, authorization, redaction, retries, metrics, migration, negative tests and demo evidence. |

## Authoritative ownership

Tenant is the customer organization; seller is the actual legal invoice issuer and may differ from tenant. A tenant can have multiple sellers and establishments. Zoiko’s own subscriptions belong to a separate internal seller domain. Tenant sales are not Group revenue. Legal must ratify liability and payment model; software status alone does not eliminate marketplace or statutory obligations.

## Do not create parallel systems

Existing invoice service owns fiscal documents; tax service supplies decisions; receivables/ledger owns balances; PSP owns processor state; statutory gateway owns authority acknowledgments. HR/Payroll may send authorized source events only. Never let an HR event or AI suggestion create a tax rule or post an invoice without the existing commercial approval.

## Branch / migration rule

Use additive migrations, backward-compatible contracts, fixtures and feature flags. Baseline historical invoice totals before migration; backfill references without recalculation. Keep old read paths until parity and restore tests pass. No destructive migration or live provider writes during sandbox work.

**DOCUMENT 02  /  03**

# Logical data model

Use composite tenant-scoped keys, foreign keys and row-level authorization; global reference data is read-only to tenants.

| **Entity** | **Minimum fields and invariants** |
| --- | --- |
| seller / establishment | tenant_id, seller_id, legal_name, country, address_version, legal_entity_ref; establishment_id, jurisdiction, valid interval; verified identity evidence. |
| registration / obligation | seller_id, scheme, jurisdiction, encrypted number, status, valid_from/to, verification_ref, obligation_type and collection policy. Registration ≠ obligation. |
| buyer / supply facts | buyer_id, business status + evidence, billing/ship/use location versions, tax IDs, exemption evidence; product tax_class + version, supply type and fulfillment facts. |
| rule_pack / source | pack_id, jurisdiction, scope, version, legal valid_from/to, published_at, approval_id, source_hash, classification map, place/FX/rounding policy versions. |
| tax_quote / decision | quote_id, seller_id, document revision, input_hash, currency, tax_point, expires_at, pack versions, route, per-line component bases/rates/amounts, reason codes, evidence_ref, status. |
| invoice / fiscal snapshot | invoice_id, seller, sequence/number, fiscal year, revision, status, tax_snapshot_id, totals, issue/tax dates, currency; immutable after issue. Correction links original. |
| provider_mapping / operation | seller, provider, environment, company/account ref, credential vault ref, allowed scope; operation_id, request_hash, external_ref, status, retry/recovery state. |
| payment / allocation / journal | payment_id, PSP account and intent/charge refs, currency, amount/status; allocations by invoice, refund/dispute refs, journal transaction and unique source event. |
| inbox / outbox / audit | event_id + provider/account/env, verified payload ref, processing state; outbox operation key; actor, action, target, before/after hash, correlation ID, time. |

## Constraints engineers must enforce

Unique invoice number by approved seller/series/period; unique provider document code by mapped company; unique PSP object per account/environment; unique journal source key; composite foreign keys cannot cross sellers or tenants. Effective rules use half-open intervals [from,to) and prohibit conflicting active overlaps in the same precedence scope. Store UTC instants plus legal local date/time zone. Store tax IDs encrypted and masked in UI.

**DOCUMENT 02  /  04**

# API contract & error semantics

Illustrative internal REST paths; adapt to the actual framework. Never accept tenant identity from an untrusted body.

| **Operation** | **Request → response / authorization** |
| --- | --- |
| POST /tax/quotes | seller_id, invoice draft ID + revision, tax_point, fact refs → quote_id, status, components, totals, expiry, reason codes. Invoice editor scoped to seller. |
| POST /invoices/{id}/finalize | expected_revision, quote_id; Idempotency-Key → issued / pending statutory / held, document ref. Invoice issuer role. |
| POST /invoices/{id}/payment-session | amount or approved full balance; expected revision → PSP checkout URL/session ref. Authorized payer; server computes amount. |
| POST /payments/connect/start | seller_id → hosted link; privileged seller representative. Callback resolves one-time state server-side. |
| POST /webhooks/stripe/connect | Raw signed bytes → 2xx only after durable inbox; separate platform endpoint. No browser/session identity. |
| POST /invoices/{id}/credit-notes | original line refs, quantities/amounts, reason, idempotency → correction document state; approval per policy. |
| POST /tax/rule-packs/{id}/approve | expected version, effective date, evidence ref → approval record; Tax reviewer, separate from author. |
| GET /operations/{id} | Scoped operation state, safe error, next action, correlation ID; never expose raw credentials/provider payload. |

## Example: quote response (synthetic GBP fixture)

{"quote_id":"q_demo", "revision":7, "status":"READY",

 "currency":"GBP", "route":"NATIVE", "pack":"GB-demo-v1",

 "lines":[{"line_id":"l1","net_minor":10000,"tax_minor":2000,

   "components":[{"type":"VAT","rate":"0.20","base_minor":10000,

   "amount_minor":2000,"reason":"STANDARD_FIXTURE"}]}],

 "total_minor":12000,"expires_at":"2026-12-01T12:00:00Z"}

Errors: 400 malformed request; 401 unauthenticated; 403 unauthorized (or 404 to avoid disclosure); 409 stale revision/idempotency hash mismatch; 422 missing evidence or unsupported scope; 429 rate limit; 503 transient provider outage. Return code, safe message, correlation_id and retryability. A pending external write returns 202 + operation ID; do not report success or repeat blindly.

**DOCUMENT 02  /  05**

# Tax determination algorithm

Deterministic rules only. A country, product name and billing address alone cannot decide tax.

## Inputs: validate before determining

Resolve seller and establishments, registrations and collection obligations, supply classification, transaction type, buyer status, exemption/zero-rating evidence, ship-from/to and service location evidence, tax point and currency. For recurring invoices, re-resolve the current lawful facts at each tax point. Separate invoicing currency from statutory reporting currency.

## Routing and evaluation

determine(draft, actor):

  seller = authorize_and_resolve_seller(actor, draft.seller)

  facts = freeze_validated_facts(draft, seller)

  point = resolve_tax_point(facts, approved_policy)

  scope = resolve_place_of_supply(facts, point)

  require_certified_scope(seller, scope, facts.transaction_type)

  pack = select_approved_effective_pack(scope, point, facts)

  require_valid_evidence_and_fx(facts, pack)

  route = choose_one_engine_per_tax_scope(pack, seller)

  result = route.calculate(facts, pack)  # no hidden fallback

  validate_components_and_rounding(result, facts, pack)

  return persist_immutable_quote(facts, result, pack, route)

## Outcome semantics

| **Result** | **What it means / behavior** |
| --- | --- |
| TAXABLE | Approved rate(s), taxable base and jurisdiction components. May include compound taxes. |
| ZERO_RATED / EXEMPT | Distinct lawful treatments, explicit rule and evidence. Do not use these to represent unknown. |
| REVERSE_CHARGE / OUT_OF_SCOPE | Explicit legal basis, invoice text and reporting classification; liability may be buyer-side. |
| NO_COLLECTION | Document why seller is not required to collect; not the same as exemption. |
| REVIEW_REQUIRED / UNAVAILABLE | Missing evidence, unsupported product, ambiguous location, stale FX, provider error. Hold finalization; show action. |

Tenant-managed mode is allowed only for an approved seller/scenario with authorized explicit rates, required evidence and statutory controls. Never substitute it automatically for provider failure. A suggested rate must not override a validated exemption or missing registration.

**DOCUMENT 02  /  06**

# Money arithmetic & worked examples

All examples are synthetic engineering fixtures, not tax advice or approved country packs.

## Implementation rules

Use arbitrary/fixed-precision decimal arithmetic (e.g. DECIMAL(38,12) subject to overflow tests), not binary floating point. Preserve precise intermediate quantity × unit price, discounts, allocation and component bases. Represent final invoice amounts in integer minor units with currency exponent. Preserve provider precision and statutory reporting precision separately. Round only at the approved line/document/component stage, with named rounding rule and deterministic residual allocation. PSP currency rules may differ from ISO defaults.

| **Fixture** | **Expected result** |
| --- | --- |
| Exclusive VAT, GBP | 100.00 net × 20% = 20.00 tax; gross 120.00. |
| Inclusive VAT, GBP | 120.00 gross ÷ 1.20 = 100.00 net; tax = 20.00. Never add VAT again. |
| India split GST, INR | 1,000.00 base; intra-state fixture 9% CGST + 9% SGST = 90.00 + 90.00; total 1,180.00. Inter-state fixture IGST 18% = 180.00. |
| Document discount | Two lines 60.00 + 40.00; 10.00 discount prorated 6.00 + 4.00; taxable bases 54.00 + 36.00; at 20%, tax 10.80 + 7.20; gross 108.00. |
| Rounding boundary | Three 0.03 lines × 20% = 0.006 each. Half-up line method tax 0.03; document method 0.02. Both are distinct policies; never mix. |
| Partial credit | Original net 100.00, tax 20.00. Approved 25% proportional return: net credit 25.00, tax credit 5.00, total credit 30.00. Use original lawful basis and cap cumulative credits. |

## Reconciliation invariants

For exclusive tax: gross = net + seller-collected tax + approved non-tax charges. For inclusive tax: extract tax, do not add it again. Sum line totals must equal document totals, component sums equal tax totals, and ledger debit sum equals credit sum per currency/book. When taxes compound or have different bases, evaluate the ordered component graph; reject cycles. Never use a simple gross/(1+sum of rates) for every inclusive scenario.

Refund movement is not a credit note. A credit note adjusts receivables and tax; a PSP refund returns funds. Link them but keep independent states.

**DOCUMENT 02  /  07**

# Fiscal document lifecycle

Keep tax state, fiscal issue state, payment state and reporting state separate.

| **State / transition** | **Guard and durable action** |
| --- | --- |
| DRAFT → QUOTED | Authorized edit; valid facts and approved pack; persist quote with revision and hash. Any material edit invalidates quote. |
| QUOTED → FINALIZING | Lock draft or compare-and-swap revision. Check scope flags, quote expiry and tax-point rules; re-quote and obtain review if totals change. Reserve unique number according to local policy. |
| FINALIZING → STATUTORY_PENDING | Where authority registration is mandatory: persist frozen payload and operation in same transaction as outbox. No final invoice/payment link released prematurely. |
| FINALIZING / STATUTORY_PENDING → ISSUED | All applicable statutory prerequisites pass; atomically persist fiscal snapshot, issue status, ledger entry or existing posting outbox with unique key. Publish PDF from snapshot only. |
| ISSUED → correction | Issue credit/debit note or lawful cancellation linked to original. Never overwrite posted amounts or reuse invalidated numbers. Reconcile tax provider and IRP separately. |
| Any pre-issue → HELD | Validation fail, unknown provider outcome or legal blocker. Preserve reservation/evidence; operator resolves or formally voids as permitted. |

## Transactional integrity

External calls cannot be inside a database transaction for atomic remote commit. Use durable outbox + idempotent worker + inbox. Store operation ID before calling provider. On uncertain response, retrieve external state using mapped business reference before retry. Local posting and invoice status must be atomic, or a visible nonterminal posting state must be reconciled before customer release. No distributed “exactly once” claim: enforce effectively-once financial effects.

## Tax provider commit policy

Choose the statutory recognition/commit event with Finance/Tax. Do not assume invoice payment is always the tax point. A post-issue provider commit failure enters reconciliation exception state; if a jurisdiction requires successful registration before legal issue, block issuance instead. Preserve documents, correction history and evidence for statutory retention.

**DOCUMENT 02  /  08**

# Rule registry & native country packs

Source ingestion is not authorization. Every new or corrected rule requires signed approval and effective-date control.

## Registry pipeline

Fetch approved public/contract sources → store source reference, retrieval date, immutable content hash and relevant excerpt → normalize into proposed rule diff → validate jurisdiction, tax type, legal effective dates, precedence, classification and required evidence → run golden fixtures → independent Tax approval → publish immutable version → activate only certified scope. Never let a scraping job change live rates. Retroactive corrections require controlled legal correction workflow, not bulk historical repricing.

| **Pack section** | **Required configuration** |
| --- | --- |
| Coverage | Country, subjurisdiction, seller type, supply type, B2B/B2C, domestic/export/import, industry exclusions, supported schemes and document types. |
| Determination | Place of supply, establishment priority, evidence, registration/threshold obligations, tax point, classification, ordered component bases, exemptions and reverse charge. |
| Money & documents | Inclusive/exclusive display, currency exponent and rounding, statutory FX policy, tax legends, numbering, invoice fields, credit/cancellation rules. |
| Compliance | Verification adapters, statutory invoice gateway, reporting period/format and retention; effective-dated mandate applicability. |
| Approval | Source IDs, content hashes, author, reviewer, valid interval, approved timestamp, fixture suite, deployment reference and rollback eligibility. |

## Initial pack behavior

UK: validate VAT obligations, supply classification, place of supply, customer evidence and invoice requirements. Australia: validate GST registration/obligation, supply connection and GST-free/input-taxed treatment. EU: country-level rules, VIES verification and applicable OSS/local reporting; no universal EU rate. US/Canada: provider routing only for certified obligations and coverage. India: separate domestic, cross-border and statutory document applicability. All other countries remain inventory/configuration only until signed.

If a rule expires or its coverage is unknown, stop affected automation; continue lawful unrelated scopes. Reverting software never reactivates an expired legal rate.

**DOCUMENT 02  /  09**

# Stripe Connect & checkout

Implement against the existing supported API version. Examples below use v1 direct-charge semantics; Accounts v2 requires its own mapped contracts. [1–4]

## Onboarding: step by step

1. Payments owner checks existing Stripe integration, supported countries and account model. For existing OAuth obtain sandbox/live ca_ IDs, register exact HTTPS callback, issue one-use state bound to tenant/seller/user/env and exchange code server-side. Store returned stripe_user_id. New platforms use supported hosted Connect Onboarding; create/link account and Account Link under authenticated authority. Never use a return URL as verification.

2. Fetch account requirements/capabilities after onboarding and on account change. Distinguish CONNECTED, RESTRICTED, READY and DISCONNECTED. Enable payment methods only if account capabilities, charge eligibility and approved merchant configuration allow them. Map one authorized seller/account relationship with explicit sharing policy; do not trust client-supplied acct_.

3. For the approved direct-charge model, create a hosted Checkout Session on the connected account using server-side credentials and account context. Use finalized invoice balance/currency from server. No Stripe automatic_tax or added tax when Zoiko already finalized tax. Do not create a second fiscal invoice through Checkout.

# illustrative Stripe v1 SDK pseudocode, not executable

session = stripe.checkout.sessions.create({

  mode: "payment", line_items: approved_amount_items,

  automatic_tax: {enabled: false},

  payment_intent_data: {metadata: {payment_ref: opaque_id}},

  success_url: approved_return_url, cancel_url: approved_cancel_url

}, {stripeAccount: mapped_acct, idempotencyKey: operation_uuid})

Persist session/intent refs against a payment attempt; do not use metadata alone to establish ownership. Match amount, currency, account, environment, invoice and operation. Hosted success only means redirect occurred. Retrieve processor state or process verified event; mark paid only after allocation of confirmed funds.

## Configuration checklist

Separate sandbox/live secrets, signing secrets per event destination, Connect IDs if OAuth, allowed redirect URLs, API/schema versions, seller mappings and permitted capabilities. Store credentials in vault; give least-privilege access. No application fees or destination charges until separately approved. Prevent simultaneous checkout attempts from exceeding permitted balance; handle late/duplicate payments as unapplied credit or approved refund.

**DOCUMENT 02  /  10**

# Webhook processing & reconciliation

The webhook is an untrusted network request until verified. [1–4]

receive(raw_bytes, signature, destination):

  event = verify_stripe_signature(raw_bytes, signature, secret_ref)

  assert_environment_and_schema(event, destination)

  durable_insert_inbox(unique_provider_account_event_key, event)

  return HTTP_200  # duplicate already stored also returns 200

worker(event):

  mapping = resolve_verified_account_context(event)

  if not mapping: quarantine(event); return

  obj = retrieve_authoritative_object_if_needed(event, mapping)

  validate_known_attempt_amount_currency_and_owner(obj)

  in_transaction: apply_valid_transition_once(); post_once()

  acknowledge_job()

| **Event / data (v1 examples)** | **Required effect** |
| --- | --- |
| account.updated / deauthorized | Refresh capabilities; block new charges when restricted or disconnected. Preserve history and support authorized reconciliation. |
| payment_intent.succeeded | Match known attempt and verified captured/succeeded amount; allocate once. Partial payment leaves balance. Checkout completion is not independent payment evidence. |
| payment_intent.payment_failed / canceled | Update attempt; do not reverse a confirmed payment due to stale event. Async methods remain pending until confirmed. |
| refund / charge.refunded; dispute events | Fetch canonical refund/dispute objects and reconcile status changes. Do not double-book a refund from overlapping event families. |
| balance transactions / payout events | Match gross, fees, net, settlement currency, FX and payout. Unmatched items enter exception queue; not new sales. |

## Worked ledger fixture: GBP 120.00

Issue: Dr receivables 120; Cr revenue 100; Cr VAT payable 20. Capture: Dr PSP clearing 120; Cr receivables 120. Fee 3: Dr fee expense 3; Cr PSP clearing 3. Payout 117: Dr bank 117; Cr PSP clearing 117. All entries balance; PSP clearing zero after matching. Actual chart of accounts and recognition timing require Finance approval. Never post tenant turnover into Zoiko Group’s own books.

Unknown event type: durably record and ignore safely. Unknown account/attempt: quarantine and alert. Retry transient errors with bounded exponential backoff; duplicate-safe operator replay. Reconcile API/settlement reports daily and before closing periods.

**DOCUMENT 02  /  11**

# External tax provider adapter

AvaTax preferred candidate, not an executed contract. Vertex fallback; Stripe Tax comparator. No hard-coded vendor dependency. [5–7]

## Internal adapter contract

capabilities(scope) -> supported_operations

quote(frozen_facts, operation_id) -> normalized_tax_result

record(fiscal_snapshot, operation_id) -> external_document_ref

commit(external_ref, operation_id) -> state

lookup(mapped_company, document_code, document_type) -> state

correct(original_ref, credit_snapshot, operation_id) -> state

void(external_ref, reason, operation_id) -> state

Return normalized components, provider tax amounts, currency, authority details where supplied, external refs, warnings, request/response digests and status. Preserve provider-specific evidence without exposing it to other tenants. Distinguish unsupported from unavailable; no fabricated component detail.

| **AvaTax mapping** | **Implementation instruction** |
| --- | --- |
| Company + transaction code | Map each seller to approved companyCode and nexus/registration setup; stable non-PII transaction code per fiscal document. Use provider account/company/environment scope. |
| Estimate | CreateTransaction type SalesOrder (temporary estimate); use classified lines, addresses, customer code, date, currency and exemption evidence. Validate results against approved fixture. |
| Fiscal record | SalesInvoice with commit=false when two-stage flow approved; reconcile quote vs fiscal tax before issue. CommitTransaction at approved recognition point; exact SDK/schema pinned. |
| Correction | RefundTransaction produces ReturnInvoice; use documented void/adjust only where legally permitted. Preserve original and link correction; avoid unreviewed create-or-adjust overwrites. |
| Timeout / mismatch | Lookup by company + code + type; compare hash and totals. If existing matches, recover; if differs, hold. Do not create another code to escape an ambiguous outcome. |

Procurement must confirm embedded multi-tenant licensing, country/product coverage, credential scope, data residency, subprocessors, usage limits, support, audit export and termination portability. Use mock adapters to continue work. Contract certification requires live-equivalent sandbox tests; no production credentials in tickets.

**DOCUMENT 02  /  12**

# India GST & statutory invoice gateway

India pack must be legally approved before use; the IRP is a separate adapter from the tax calculation engine. [8–10]

## Determine applicability

Collect seller PAN-level aggregate turnover evidence by relevant financial years, GSTIN, establishment/state, notified exclusions, supply type and buyer status. Tax Lead approves effective-dated e-invoice obligation, covered document types and reporting deadlines. Do not determine mandate from tenant revenue alone. Determine place of supply and approved treatment: intra-state CGST + SGST/UTGST as applicable, inter-state IGST, export/SEZ treatment with required evidence. Apply HSN/SAC and cess only where required.

## IRP workflow (via selected authorized GSP/IRP)

validate notified_schema_version and applicable seller mandate

reserve permitted document identity; freeze statutory payload

persist operation(seller GSTIN, FY, doc type, doc number)

submit Generate IRN using approved gateway credentials

if timeout: Get IRN by Document Details before resubmission

if rejected: hold; correct pre-issue facts under numbering policy

if accepted: validate signed invoice/QR and returned identity

persist IRN, AckNo, AckDt, signed payload, QR, response digest

issue final invoice only after all applicable gates pass

Map notified schema fields including document type/number/date, supplier/recipient GSTIN/address, place of supply, HSN/SAC, quantities, assessable value, tax components and totals; validate against provider schema. Render authority-signed QR, not an internally generated substitute. IRP cancellation and e-way bill restrictions are independently gated; after permitted cancellation window use approved credit/debit note or statutory correction. No edits to registered invoice payload, no reused canceled IRN document identity.

## GSTIN verification and deadlines

Validate syntax/checksum locally, then authoritative status via permitted GSP/authority lookup; record verification time, returned status and source. Unavailable ≠ invalid. Maintain mandate/late-reporting windows as dated rules (including applicable 30-day restrictions), alert approaching deadlines, never backdate to bypass a rejection. Sandbox tests must include duplicate submission, timeout after acceptance, invalid HSN, cancelled IRN and signed QR mismatch.

ClearTax preferred evaluation, Masters India fallback; no vendor selected or credentials supplied. Confirm authorization, schema versions, sandbox and taxpayer consent with Procurement/Tax.

**DOCUMENT 02  /  13**

# Statutory FX & authority checks

Financial display rates and tax conversion rates are different data products. Use approved effective-dated policies.

| **FX policy field** | **Rule** |
| --- | --- |
| Scope | Jurisdiction, transaction type, supply category, tax/reporting currency, seller/scheme, legal source and version. |
| Source / date | Approved authority feed or permitted accounting method; tax-point date, timezone, publication lag, weekend/holiday rule and permitted fallback. No default commercial FX. |
| Quote convention | Store base, quote, rate as decimal string, source timestamp, retrieval time and proof. Explicit multiply/divide direction; precision and rounding policy. |
| Evidence | Snapshot original currency and amount, converted base/tax, policy version, rate ID and source hash. Reuse lawful original basis for corrections where required. |
| Exception | Missing/stale rate or prohibited fallback → hold for Tax review. Never silently substitute open.er-api. |

Synthetic FX example: USD 100.00 × 1.25 CAD/USD = CAD 125.00; at fixture tax 5% = CAD 6.25. Reverse direction divides by 1.25. This is not an official rate or tax determination. India CGST Rule 34 distinguishes goods (notified Customs rate) from services (applicable accounting principles at time of supply); validate consolidated law and Tax-approved method before use. ECB reference rates are not automatically the statutory choice for every EUR market.

## Authority verification adapters

| **Service** | **Operational rule** |
| --- | --- |
| HMRC VAT API / ABN Lookup | Register authorized apps/GUID; preserve environment and authentication. ABN existence alone is not proof of GST registration at the tax point. |
| VIES / TEDB | Use official published access/interfaces subject to limits. Record validation request ID where available; TEDB/rates are reference, not complete place-of-supply rules. |
| VAT Sense / commercial sources | Optional secondary monitoring/verification, subject to license; never supersedes official legal evidence. |

Normalize VERIFIED, NOT_VALID, UNAVAILABLE, EXPIRED and REVIEW_REQUIRED with checked_at, as-of date if supported, source and evidence reference. Apply approved freshness windows; never treat an outage as invalidity or automatic exemption. [11–14]

**DOCUMENT 02  /  14**

# UI, security & operational resilience

Extend existing dashboard and mobile surfaces; use the same server APIs for every client.

| **Existing surface** | **Required UI behavior** |
| --- | --- |
| Organization / seller settings | Select authorized seller; show verified registration, establishment, obligation and integration state. Mask IDs, show verification timestamp and required action. |
| Invoice editor / preview | Show per-line tax, inclusive/exclusive mode, reasons and source/pack reference for permitted users. Review stale quote; disable finalization on actionable blocker. |
| Payment settings / customer pay | Connect via authorized redirect; display requirements and status. Server-calculated balance; never show success from return URL alone. Accessible error and retry guidance. |
| Tax operations / admin | Proposed rule diff, fixture results, effective date, independent approval; scope status, redacted evidence, exception queue. No new dashboard unless verified gap. |
| Issued invoice / credit note | Immutable PDF/details, signed QR where required, correction link, independent payment and reporting statuses. |

## Security invariants

Authorize every API, job, cache key, object-storage path and provider account by server-resolved tenant/seller. Use row-level controls where supported plus service-level authorization. Super Admin has no unrestricted tenant financial access: time-limited, purpose-bound, approved break-glass with audit; no raw secret retrieval. Separate rule author/approver, payment/refund authority and release authority. Hosted PSP collection avoids handling PAN/CVC; confirm PCI scope, not automatic exemption. Encrypt PII and vault secrets, rotate keys, log redacted structured events, restrict egress and verify vendor TLS.

## Reliability and failure handling

Set bounded deadlines and circuit breakers per provider/scope. Retry safe reads and confirmed retryable writes with stable operation keys. After unknown write result, reconcile first; Stripe v1 idempotency retention is finite, so do not retry after expiry without lookup. Dead-letter queue retains correlation and authorized replay. Monitor backlog age, quote failures, uncertain writes, mismatched amounts, IRP deadline, FX staleness and cross-tenant denials. Backup/restore drill must preserve journal, snapshot, operation and dedupe records together.

**DOCUMENT 02  /  15**

# Developer acceptance & handoff

Component checks complement the parent directive; full jurisdiction release certification belongs in Document 03.

| **ID / test** | **Expected evidence** |
| --- | --- |
| D01 Schema and isolation | Migration diff + rollback/restore; composite FK and cross-tenant API/job/cache/storage negative tests; old invoice hashes unchanged. |
| D02 Determination | Versioned golden fixtures incl. ambiguous location, exemption, no obligation, reverse charge, compound and inclusive rounding; no zero fallback. |
| D03 Fiscal concurrency | Two simultaneous finalize calls create one fiscal document/journal; stale revision rejected; recurring rate boundary; posted invoice immutable. |
| D04 Stripe | Real sandbox connected event with correct context; signature rejection; duplicate/out-of-order events; late payment, partial payment/refund, dispute, payout match. |
| D05 AvaTax | Mock + approved sandbox estimate/record/commit/correction; response lost after accepted write; stable document code and no duplicate reportable transaction. |
| D06 India / FX | Approved GST fixtures; signed QR and IRN recovery, rejected/late report held; currency direction and statutory FX evidence; authority unavailable held. |
| D07 Rules / operations | Author cannot approve own diff; expiry/overlap blocked; circuit breaker, scoped kill switch, outbox replay and restore preserve financial integrity. |
| D08 UI / handoff | Accessible keyboard/screen-reader workflow, clear error states and mobile parity; trace requirements to PRs, test runs, screenshots and redacted evidence. |

## Definition of implementation done

For every work package I01–I07: named owner, existing component reference, exact gap, PR/build ID, schema/API diff, passing tests, peer review, security evidence, remaining external dependency, scope flags and rollback plan. A mock test is not supplier certification; a sandbox test is not live authorization. Keep test data synthetic. Do not paste keys, registrations or buyer records into the register.

## Management decisions still open

CFO appoints Tax Lead; Finance provides verified registrations and account ownership; Legal approves liability and payment model; Procurement obtains contracts; Payments owner supplies real Stripe configuration and event proof. Release manager holds all affected live flags OFF until parent gates pass. Escalate missing facts instead of guessing.

**DOCUMENT 02  /  16**

# Technical references & approval

Public documentation checked for implementation-specific interfaces on December 1, 2026; parent directive supplies the broader benchmark and source register.

[1] Stripe Connect webhooks (v1/v2 variants)
https://docs.stripe.com/connect/webhooks

[2] Stripe direct charges
https://docs.stripe.com/connect/direct-charges

[3] Stripe idempotent requests
https://docs.stripe.com/api/idempotent_requests

[4] Stripe OAuth / onboarding guidance
https://docs.stripe.com/connect/oauth-standard-accounts

[5] AvaTax REST v2 transaction API
https://developer.avalara.com/api-reference/avatax/rest/v2/

[6] AvaTax reportable transactions
https://developer.avalara.com/avatax/reportable-transactions/

[7] AvaTax refund transaction
https://developer.avalara.com/api-reference/avatax/rest/v2/methods/Transactions/RefundTransaction/

[8] IRIS IRP core APIs
https://einvoice6.gst.gov.in/content/kb/overview-of-core-apis/

[9] IRIS IRP e-invoice FAQ
https://einvoice6.gst.gov.in/content/faq-powered-by-irisirp/

[10] GSTN empanelled GSPs (parent reference)
https://www.gstn.org.in/empanelled-gsps

[11] HMRC Check UK VAT API (parent reference)
https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-registered-companies-api/2.0

[12] ABN Lookup registration (parent reference)
https://abr.business.gov.au/Documentation/WebServiceRegistration

[13] EU VAT country information (parent reference)
https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/vat-rates/country-specific-information-vat_en

[14] ECB reference rates (parent reference)
https://data.ecb.europa.eu/key-figures/ecb-interest-rates-and-exchange-rates/exchange-rates

## Approval and evidence boundary

Founder/CTO: OPEN. Engineering lead: OPEN. Tax/Finance/Legal/Security: OPEN for applicable policies. No repository, private platform, provider contract, actual credentials or verified registrations inspected. Example schemas, APIs and vendor routing are proposed; reconcile before development. Official branding was not supplied; neutral navy/blue styling retained. This document is not a statutory opinion or release authorization.

CONFIDENTIAL  •  ZB-TAX-IMP-002  •  V1.0  |
