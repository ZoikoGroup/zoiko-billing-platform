**ZOIKO BILLING   /   OFFICE OF THE GLOBAL CTO**

**CONTROLLED ENGINEERING HANDOFF  /  GLOBAL BILLING**

Global Engineering
Close-out & Launch Directive

Payments • indirect tax • statutory invoicing • country activation

| **Document control** | **Value** |
| --- | --- |
| **Reference** | ZB-TAX-CL-001 · Version 2.0 · December 1, 2026 |
| **Status** | Recommended CTO directive — management approval and named owners required |
| **Baseline** | Nov 27, 2026 Global Tax Close-out v1.0; engineering’s nine-item follow-up |
| **Audience** | Backend, frontend, mobile, QA, DevOps, Finance, Tax, Legal and Security |
| **Scope** | Standalone global, multi-industry Zoiko Billing; not telecom-specific Zoiko Tax |

## Executive decision

Continue the existing hybrid architecture. Complete payment onboarding and a governed tax engine in parallel. Make the platform globally configurable; activate actual invoicing, tax automation, payments and statutory reporting only for the seller, market and transaction scopes that have passed their independent gates. Do not wait for every country to be certified.

| **The one rule every engineer must understand** |
| --- |
| **The legal seller is responsible for its tax unless applicable law assigns liability elsewhere. Zoiko Billing calculates, records and assists; it never silently assumes liability, invents a rate, changes a posted invoice or marks an unpaid invoice as paid.** |

## How to use this document

Start with the decision register on page 2. Implement pages 4–10 against existing services and screens, run the acceptance suite on page 11, then obtain the approvals on page 12. References follow. All example names, states, paths and test numbers are illustrative implementation contracts, not evidence of deployed code.

Evidence boundary: the prior Word directive was recovered and reviewed. Full signed architecture, code, Stripe Dashboard, tenant configurations and provider contracts were not available. Management has previously reported live implementation; that statement does not prove these new integrations or tax gates have passed.

**ENGINEERING CLOSE-OUT  /  02**

# Nine decisions & ownership

All decisions below are proposed for management ratification. “Open” means evidence is still required; it does not mean engineering must stop unrelated work.

| **ID / decision** | **Accountable owner and deliverable** | **Engineering status** |
| --- | --- | --- |
| **01 Connect** | Payments owner + DevOps: chosen API flow, test/live account configuration, endpoint evidence. | Build/test now; live off. |
| **02 Tax authority** | CFO: named qualified Indirect Tax Lead, deputy and local advisers; signed delegation. | Build approval workflow. |
| **03 Tax vendor** | CFO/Procurement: AvaTax first, Vertex fallback, Stripe Tax comparator; signed embedded rights. Legal/Security/CTO review. | Adapter + mock now. |
| **04 Own registrations** | Entity Controller: verified seller ID, scheme, collection obligation, effective dates and evidence. | Build registry; no dummy IDs. |
| **05 Legal model** | Group Legal: signed contracting entity and actual liability/payment-flow opinion; approve tenant terms. | Model tenant as seller, subject to review. |
| **06 India** | CFO/Tax: ClearTax preferred RFI; Masters India alternative; PAN-level applicability and exemption evidence. | GST pack + IRP sandbox. |
| **07 API accounts** | DevOps owner: HMRC app, ABN GUID, authority-access inventory; optional VAT Sense procurement. | Build adapters; flag credentials missing. |
| **08 Tax FX** | Tax Lead + Finance: approved source/method/date per jurisdiction and supply class. | Implement FX policy; hold unknown. |
| **09 Release** | Release manager: signed scope evidence from Tax, Finance, QA, Security and CTO; Legal/Procurement clearance where needed. | No production activation until pass. |

## Delivery priority (proposed)

P0: payment isolation, webhook verification, legal liability model, seller registry, manual-mode safeguards and release flags. P1: UK/Australia native packs, North American provider proof, India pack and statutory FX. P2: EU and remaining countries through the same reusable framework. P0 is a dependency priority, not a promised delivery date.

**ENGINEERING CLOSE-OUT  /  03**

# Competitive floor & design review

Five leading relevant platforms retained from v1.0 for continuity. This is a public documentation benchmark, not a global market-share ranking or private architecture audit. [1–5]

| **Platform / verified pattern** | **Required Zoiko response** |
| --- | --- |
| **Stripe: Connect and tax liability configuration** | Separate seller identity, PSP payments and fiscal decisions; support authorized processor-specific integrations. |
| **Zuora: configurable native and external tax engines, company codes** | Use provider-neutral tax routing and seller-specific company mappings; avoid provider lock-in. |
| **Chargebee: manually configured tax and integrated providers** | Allow controlled tenant rates and certified automation; prevent overlapping calculation mechanisms. |
| **Recurly: built-in tax with Avalara/Vertex options** | Support lifecycle operations and evidence; reconcile adjustments and refunds rather than just quotes. |
| **Paddle: reseller / merchant of record for digital products** | Do not copy MoR liability; serve broader tenant industries with clear tax ownership. |

## Critical review and incorporated improvements

- Accuracy: a country and product name do not determine tax. Add seller establishments, registration obligations, place of supply, buyer evidence, supply classification, exemptions and tax point.

- Financial integrity: one immutable fiscal snapshot, one invoice authority, one payment authority, one balanced ledger. No duplicate Stripe or provider invoice tax.

- Global architecture: split geographic availability, transaction eligibility, local e-invoice certification, payment capability and filings. One “country live” switch is too coarse.

- Differentiation target: a portable decision receipt, effective-dated approval and replay, jurisdiction coverage matrix, exportable audit evidence and controlled HR/Payroll-to-billing integrations. Do not claim competitors lack these unless separately verified.

- Reliability and security: treat third-party calls as fallible; preserve scope, idempotency, evidence and recovery. Do not publish unverified uptime, accuracy or country counts.

Design choice: reuse the existing tax, invoice, settings, payments and admin surfaces; no second ledger, duplicate dashboard, mandatory Zoiko Tax dependency or five parallel vendor builds.

**ENGINEERING CLOSE-OUT  /  04**

# Stripe Connect: configure & onboard

Question 1 • Payment connectivity is independent of tax-provider procurement. Stripe’s public guidance favors Connect Onboarding for new platforms. [1,6–9]

## A. Determine which integration exists

Inspect the repo and Stripe platform settings. If the existing supported OAuth flow is already implemented for attaching independent accounts, retain it after proof. For new onboarding, use the supported Accounts v2 flow (or v1 controller properties if required by confirmed capabilities) with Stripe-hosted onboarding. Do not mix account API versions or silently migrate existing connected accounts.

## B. Existing OAuth only: obtain ca_ client ID

- Authorized Stripe admin opens Connect OAuth settings: dashboard.stripe.com/settings/connect/onboarding-options/oauth. Enable approved OAuth flow; register exact HTTPS redirect URI; copy separate sandbox/live client IDs. A ca_ ID is a public application identifier, not a secret key.

- Server creates one-time expiring state bound to authenticated user, tenant, seller, environment and redirect. Redirect to Stripe authorization with response_type=code, client_id, scope=read_write, state and registered redirect_uri. Never accept an account ID supplied by the browser as proof.

- Callback verifies and consumes state, exchanges code server-side at Stripe’s OAuth token endpoint, stores returned acct_ reference against the approved seller, checks account ownership and status. Never expose secret keys, tokens or authorization codes in logs. Handle deny, expired state, account conflict and disconnect.

## C. New onboarding route

Create or link the seller’s supported connected-account configuration under server authority. Generate a short-lived Account Link with return and refresh URLs. Redirect only the authenticated seller representative. On return, query current requirements and capabilities; return URL is not proof of completed KYC or payment eligibility. Regenerate expired links safely. Confirm country and cross-border eligibility with Stripe.

## D. Recommended payment flow

Prefer direct charges on the tenant connected account, subject to Stripe contract and Legal approval. The seller receives funds through its PSP; no platform custody, destination charges, separate transfers, application fees or automatic fund movement without separate approval. For Zoiko’s own subscription fees use its approved separate merchant account and legal seller. Stripe account configuration is not itself a legal liability ruling.

| **Configuration handoff (example names; do not paste credentials into chat)** |
| --- |
| **STRIPE_ENV; STRIPE_PLATFORM_SECRET_REF; STRIPE_CONNECT_CLIENT_ID (OAuth only); STRIPE_WEBHOOK_PLATFORM_SECRET_REF; STRIPE_WEBHOOK_CONNECT_SECRET_REF; allowed callback URLs; API version. Secure vault references only for secrets.** |

**ENGINEERING CLOSE-OUT  /  05**

# Stripe webhooks & payment lifecycle

Question 1 continued • The actual production webhook subscription cannot be confirmed without Dashboard or deployment evidence. The following is the acceptance procedure. [6–9]

## 1. Set up event destinations

In Stripe Workbench / Developers → Webhooks (or Event destinations), configure platform-account events separately from connected-account events. Select Events on connected accounts for the Connect destination, pin the supported event schema/API version, and use the appropriate signature secret per destination and environment. For v1 events use event.account; for v2 use documented event context and fetch semantics. Do not assume both schemas are identical.

| **Event family (v1 examples)** | **Required handler** |
| --- | --- |
| **account.updated; account.application.deauthorized** | Refresh requirements/capabilities; disable new charges on loss of authorization. Preserve history and recovery path. |
| **payment_intent.succeeded; payment_intent.payment_failed; payment_intent.processing** | Retrieve object in correct account context; validate amount/currency/invoice and allocate only confirmed funds. |
| **checkout.session.completed; checkout.session.async_payment_succeeded / failed** | Use only if Checkout selected. A completed session alone is not payment confirmation for delayed methods. |
| **charge.refunded; refund.created / updated / failed; charge.dispute.created / closed** | Record actual refund/dispute state and reconcile; statutory credit note is separate. |
| **payout.paid / failed; balance.available** | If supported and needed: reconcile connected-account settlement and fees, not invoice payment status. |

## 2. Process securely and exactly once at business level

Verify Stripe-Signature against the unmodified raw body with official SDK and timestamp tolerance. Reject invalid signatures. Persist event and outbox/job durably before returning 2xx. Unique key: provider + environment + account context + event ID; business operations also use stable idempotency keys. Validate livemode; quarantine unknown account mappings and mismatched totals; never resolve tenant solely from metadata. Duplicate and out-of-order events must not regress states or post twice. Query Stripe after uncertain outcomes. Use bounded retries, dead-letter queue and replay authorization.

## 3. Prove it works

Provide redacted endpoint settings, subscribed event list, sandbox test with real connected account context, valid signature receipt, duplicate replay, delayed method, failed payment, partial refund, disconnect, and cross-tenant negative test. Reconcile invoice, payment, Stripe balance transaction, fees, refunds and settlement; maintain exceptions. Never mark paid from browser redirect. Live activation requires finance reconciliation and security sign-off.

**ENGINEERING CLOSE-OUT  /  06**

# Legal seller, registrations & provider

Questions 2–5 • Separate the identity of a company buying Zoiko Billing from the entity issuing an invoice to its own customer.

| **Context** | **Seller and responsibility** |
| --- | --- |
| **Zoiko subscription** | Legal confirms contracting/issuing entity (Zoiko Tech Inc. is a proposal, not confirmed). Finance provides its registrations, PSP and ledger. Zoiko pays/remits its own taxes as legally required. |
| **Tenant customer sale** | Tenant’s legal seller, own tax IDs, bank/PSP and liability. Tenant authorized finance admin maintains master data; Zoiko provides calculation, records and agreed services. |
| **Exceptional liability** | Marketplace facilitator, deemed supplier, withholding, agent, payments regulation or MoR exceptions require separate legal analysis; not excluded merely by contract language. |

## Registration data and validation

Store tenant_id, seller_entity_id, legal name/address, establishments, jurisdiction, tax type, scheme, tax ID, effective_from/to, verification status, source evidence, collection obligation, review date, filing owner and approval. Statuses: verified / pending / not required with approved legal basis / suspended / unknown. Never substitute Zoiko’s VAT number for tenant IDs. ABN is not proof of active GST registration; EIN is not a state sales tax permit. Support multiple GSTINs, EU VAT IDs, US state permits and separate Canadian provincial registrations.

## Provider recommendation and procurement

Keep AvaTax as preferred US/Canada candidate; Vertex as fallback; Stripe Tax as a narrower comparator or separately approved option for own SaaS fees/connected accounts. Procurement must obtain an OEM/embedded or permitted seller-owned contract, exact tax/territory/product coverage, per-seller company isolation, pricing and volume scenarios, SLA, update policy, DPA, retention/export, security and exit rights. Confirm GST/HST, QST, PST/RST, US local/home-rule sourcing and exemptions. No assumption that a single-merchant account serves all tenants. [10]

Use one approved authority for each seller/jurisdiction/scenario. Map internal seller to provider company code; calculate quote, create fiscal document, commit at configured tax event, adjust/credit, retrieve and reconcile. AvaTax example: SalesOrder estimate; SalesInvoice uncommitted then commit; refund/ReturnInvoice as appropriate. Never use create-or-adjust to mutate a posted invoice indiscriminately. External provider rules may change independently; require impact monitoring, canaries and scope suspension, not a false promise to approve every vendor rate before it updates.

**ENGINEERING CLOSE-OUT  /  07**

# Tax engine: from invoice to decision

Question 8 and proposed auto-suggestion • Tax depends on legal facts, not just the organization country, customer country and product.

## Server-authoritative pipeline (reuse existing services)

| **Step** | **Implementation contract** |
| --- | --- |
| **1 Resolve facts** | Authenticate tenant and seller. Establish supplier registration/establishment, buyer business status and evidence, bill/ship/use location as legally relevant, product SAC/HSN/tax code, supply type, tax point, currency, discounts, exemptions and liability party. |
| **2 Select rule** | Resolve legal jurisdiction and scope; find approved version effective at tax point. Choose NATIVE_APPROVED, PROVIDER_APPROVED or TENANT_MANAGED. If missing/conflicting, REVIEW_REQUIRED; do not treat unknown as zero. |
| **3 Calculate** | Fixed-decimal values; per-line or invoice rounding as law requires, inclusive/exclusive prices, allocated discounts, tax-on-tax only if mandated. Provider amount is normalized, not recalculated by frontend. |
| **4 Quote** | Persist input hash, rule/provider version, decision ID, amounts, evidence, expiry. Changes to relevant inputs or tax rule invalidate quote; require reconfirmation if amount changes. |
| **5 Finalize** | Check invoice eligibility, mandatory e-invoice prerequisites, approved route and quote. Persist immutable invoice and tax snapshot plus balanced ledger and outbox atomically where possible. Track external acknowledgement separately. |
| **6 Correct / reconcile** | Use linked credit/debit notes, reversals and refunds as legally appropriate. Match provider, invoice, payment, GL and reporting totals; preserve history and exception evidence. |

## Minimum determination receipt

tenant_id, seller_id, invoice/line ID, transaction/quote ID, tax point, legal treatment, workflow state, component jurisdiction/type/rate/base/amount, currency/FX policy, registration, source/rule version or provider reference, evidence hash, calculation/rounding method and timestamps. Legal treatment: taxable, zero-rated, exempt, reverse charge, outside scope, not collected with basis. Workflow: draft, review, calculated, committed/pending sync, failed. Separate the two; “failed” is not a tax category.

## Manual mode is not a compliance bypass

Permit only explicitly eligible tenant-managed scenarios with authorized rate owner, effective dates, documented rationale and clear invoice labeling where lawful. Enforce statutory fields, registrations and e-invoice mandates regardless of tax mode. No fallback on vendor failure; hold affected drafts unless a separately approved alternate route exists. No silent switch to manual. A legal invoice is not a sandbox artifact.

**ENGINEERING CLOSE-OUT  /  08**

# India GST pack & statutory invoicing

Question 6 • India is in scope. Use ClearTax (Defmacro) as preferred procurement candidate: GSTN lists it as both a GSP and an IRP. Masters India is also listed as a GSP; verify its contracted IRP route. [11–14]

## Eligibility is seller-specific, not a Zoiko-wide switch

Notification 10/2023–Central Tax reduced the mandate threshold to aggregate turnover exceeding INR 5 crore from August 1, 2023, for applicable registered persons; assess PAN-level aggregate turnover in any preceding financial year from 2017–18, exemptions and covered documents. At exactly INR 5 crore, Tax must resolve wording against operative notification and portal eligibility. From April 1, 2025, AATO INR 10 crore and above is subject to a 30-day IRP reporting restriction. These are separate thresholds; revalidate current law before activation. Ordinary B2C invoices are not generally IRN documents; separate QR rules may apply.

Record PAN-level AATO evidence by financial year, GSTIN and state, registration type, exempt category/legal basis, applicable B2B/export/debit/credit document scope, effective dates, IRP authorization and approval. Unknown applicability blocks mandatory document finalization; the tenant cannot self-select “not required” without evidence.

## Tax selection — illustrative only; not universal rates

| **Scenario** | **Expected route after approved place-of-supply rule** |
| --- | --- |
| **Intra-state supply** | CGST + SGST (or UTGST where applicable). Example taxable INR 1,000 at approved total 18%: INR 90 + INR 90 = INR 1,180 total. |
| **Inter-state supply** | IGST. Same illustrative taxable base and rate: INR 180 IGST = INR 1,180 total. |
| **Export / SEZ** | Zero-rated only when statutory conditions and evidence qualify; LUT/bond without payment or approved payment/refund route as applicable. Foreign address alone is insufficient. |
| **OIDAR / foreign supplier** | Separate nonresident regime and buyer registration status; do not reuse domestic GST logic blindly. |

## IRP sequence: generate → verify → issue

Validate GSTIN status, place of supply, document number/date, item classification, tax totals and notified schema. Reserve unique document identity; send through authorized GSP/IRP with seller consent and credentials. Receive IRN, acknowledgement number/time, signed invoice/QR; verify and persist authentic response, render required QR/fields only then issue final tax invoice. On timeout query existing document/IRN before retry; never invent QR/IRN or issue a mandatory invoice without registration. Cancellation generally within 24 hours subject to IRP rules; after that use approved statutory correction and returns process. Track deadlines, rejection reasons, credit/debit notes, reconciliation and audit.

**ENGINEERING CLOSE-OUT  /  09**

# Official sources & API account setup

Question 7 • Distinguish legal source, data-monitoring service and taxpayer validation. An API success does not establish tax treatment or registration obligation.

| **Service / access** | **Action and acceptance** |
| --- | --- |
| **HMRC UK VAT check [15]** | DevOps registers organization app at Developer Hub; subscribes to Check a UK VAT number API v2; complete sandbox and production access requirements. Use documented authentication/headers; store response/time/reference where permitted. VAT check is not MTD filing. |
| **ABN Lookup [16]** | Register for web services, accept agreement, obtain GUID via official process. Test ABN legal identity and GST registration periods. Mask GUID and credentials; compare status at tax point. |
| **EU VIES / TEDB [17]** | Public authority services; no paid account assumed for public queries. Use documented interface and terms, verify availability/rate limits; VIES status is not proof of all exemption conditions. TEDB informs rates; local law and invoice rules control. |
| **VAT Sense [18]** | Optional licensed monitoring/validation comparator; Procurement validates use/redistribution terms, rate limits, privacy and coverage. Never sole legal authority. Store provenance and compare against official sources. |
| **India GSTN / GSP / IRP [11–14]** | Contract approved provider, obtain sandbox and scoped production credentials/consents per GSTIN; verify API entitlements for GSTIN lookup, IRN, cancellation, retrieval and signed QR. |
| **US / Canada** | Use state/local tax departments, CRA, Revenu Québec and provincial authorities plus certified provider. No universal government API. Register exact authority links in each pack. |
| **All other countries** | Use national tax authority, official legislation/gazette, statutory invoicing authority and local specialist. No unsupported scraping or guessed data. |

## Source governance

Store source_id, authority, legal reference, URL, retrieval timestamp, publication and effective dates, jurisdiction, tax class, coverage, evidence/hash, last successful check, terms and reviewer. Every change is staged, diffed, tested, reviewed and approved before native activation. Use public data within permitted terms. For third-party validation: VALID / INVALID / UNAVAILABLE / NOT_SUPPORTED / REVIEW_REQUIRED, with verification time and error reason. Service outage must not become INVALID or tax-free. Apply retention and data minimization.

**ENGINEERING CLOSE-OUT  /  10**

# Statutory FX & rate change controls

Question 8 • Keep exchange rate purposes separate. A public or central-bank rate is not automatically the correct statutory conversion rate. [19–21]

| **Purpose** | **Policy** |
| --- | --- |
| **Display / estimate** | open.er-api may be used only for indicative display under its terms, with source and timestamp. Never use for statutory value by default. |
| **Statutory tax** | Per-jurisdiction, seller scheme and supply-class policy selects legally permitted method and conversion date. UK: permitted market/ HMRC period method as applicable. Australia: ATO-approved conversion methodology. EU: national/OSS rules; ECB where legally prescribed or permitted. |
| **India GST** | CGST Rule 34: goods use CBIC Customs-notified rate at applicable time of supply; services use GAAP-determined applicable exchange rate at time of supply. Tax and Finance approve accounting-consistent source. RBI/FBIL reference data may be appropriate only under approved method; no universal hardcode. |
| **Ledger / settlement** | Ledger functional currency policy and actual PSP settlement rate are separate; record realized FX differences and fees, never rewrite tax amount from settlement FX. |

## FX contract and failure handling

Store currency pair and quote direction, source ID, publication and effective timestamps, tax point and local time zone, approved method/version, rate as fixed decimal, raw evidence hash, invoice/line references and rounding. Define weekends, holidays, missing currency, corrections and triangulation only via approved policy. No future rates or silent fallback; hold affected draft if required rate is missing. Keep original FX on posted invoice; apply correction rules for credits. Source corrections create new versions, never overwrite original evidence.

## Native tax update lifecycle

DETECTED → PROPOSED → TAX_REVIEW → QA_PASSED → APPROVED → SCHEDULED → ACTIVE → SUPERSEDED. Tax Lead signs interpretation and effective interval; QA independently tests; authorized release service activates only signed artifacts. Reject overlap/gaps for same jurisdiction, product and treatment. Future-dated rules must not apply early. Backdated legal changes require impact analysis and lawful adjustment workflow, not mutation of posted invoices. If an effective rule is missing or overdue, restrict impacted transactions and alert Tax/Finance.

Monitor official sources and provider release notes daily where feasible, record feed failures and last successful review, and alert on impending changes. Rate changes in a certified external provider are handled through contract, monitoring, regression samples and controlled route suspension, rather than claiming they can always be manually pre-approved.

**ENGINEERING CLOSE-OUT  /  11**

# Engineering acceptance & recovery

Run against sandbox and staging before enabling any production scope. Each test requires expected result, actual result, evidence reference, build/version, tester and independent reviewer.

| **Tests** | **Pass criteria** |
| --- | --- |
| **P01–P05: Connect** | OAuth state mismatch/replay rejected; hosted return not ready until capabilities; cross-seller mapping denied; sandbox/live separation; disconnected account stops new charges. |
| **P06–P10: events** | Invalid signature rejected; duplicate posts once; out-of-order state safe; async failure not paid; real connected-account context captured and verified. |
| **P11–P14: financial** | Partial/overpayment allocation controlled; partial refund and dispute reconcile; fee and payout match; no duplicate invoice/Stripe tax. |
| **T01–T05: tax facts** | UK inclusive/exclusive, AU GST status, valid/invalid/unavailable VIES, US nexus/local address, CA provincial obligations all match approved golden fixtures. |
| **T06–T10: rule lifecycle** | Rate boundary before/after, overlapping rules rejected, missing effective pack blocked, recurring renewal recalculated, quote changes require review. |
| **T11–T15: India** | Intra/interstate/UTGST fixtures; export evidence missing blocked; PAN threshold/exemption decision; IRP timeout retrieve before retry; rejected IRN cannot issue final. |
| **T16–T20: FX and correction** | Goods vs service FX, missing source held, reverse direction/rounding, credit note uses lawful original tax basis, historical invoice replay identical. |
| **S01–S05: controls** | Cross-tenant read/write/cache/job denied; privileged access time-limited and audited; secrets/log redaction; provider outage no zero/manual fallback; backup restore/reconciliation. |
| **R01–R03: release** | One scoped activation only; kill switch stops new affected transactions but retains correction/reporting; pending provider job recovered without duplicate fiscal record. |

## Operational readiness and support

Define metrics per scope: quote errors, provider latency, webhook backlog/age, unmatched monetary items, IRP pending/rejected age, missing effective rules, verification outage and FX staleness. Set alert thresholds with real workload baselines. Every exception has owner, severity, evidence and next action; financial discrepancies prevent closing the reconciliation period until resolved or explicitly documented and authorized. Run recovery drills, least-privilege access, encrypted vault and restore tests; no production load/availability claims without measured evidence.

**ENGINEERING CLOSE-OUT  /  12**

# Launch gates & close-out workflow

Question 9 • Keep global commercial ambition while protecting customers from unsupported tax and payments. Country selection is not evidence of certification.

## Release waves — independent and parallel preparation

| **Wave** | **Scope / gate** |
| --- | --- |
| **0: now** | Global account configuration, sandbox, non-transactional/demo access where lawful. Build all country inventory and capability registry. Manual invoicing only if certified for the specific seller/scenario and legal conditions. |
| **1: UK + Australia** | Native direct SaaS pilot after legal seller, registrations, tax/FX packs, invoice fields, reconciliation and QA approval. Each independently releasable; payments only if Connect scope certified. |
| **2: US + Canada** | AvaTax contract/coverage and provider lifecycle, nexus and provincial evidence. Activate only approved states/local jurisdictions and seller scenarios. |
| **3: EU + India** | EU country packs, local invoicing/OSS and FX. India domestic and cross-border GST, GSTIN validation and IRP where mandatory. Either may launch earlier if certified. |
| **4: worldwide** | Inventory every country/territory; prioritize by customer demand, complexity and regulatory readiness. Never market unsupported calculation, e-invoicing or filing as live. |

## Release gate checklist (all applicable gates must pass)

G1 Legal: seller, tenant terms, liability, processor/contract scope. G2 Finance: registration and merchant/ledger mapping. G3 Tax: signed rule, FX, validation and statutory document scope. G4 Engineering/QA: traceability and golden/negative tests. G5 Security: tenancy, access, credentials, event integrity. G6 Operations: reconciliation, monitoring, support, backups, incident and rollback runbook. G7 Procurement: signed vendor rights where applicable. G8 CTO + release manager: sign and execute scoped activation.

## Close-out register and definition of done

One record per requirement: ID, owner (named), scope, existing component/API/UI, dependency, priority, status (OPEN/BLOCKED/IN_PROGRESS/TESTED/APPROVED/LIVE), evidence, due date assigned by owner, decision, reviewer and release ID. Report blockers by scope. Technical completion, certified readiness and live operation are separate milestones. No fake dates or credentials. Scope flags default OFF for unapproved functionality; independently control PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING. Emergency suspension cannot delete posted records or obstruct lawful corrections.

| **Instruction to engineering** |
| --- |
| **Start code reconciliation and sandbox work now. Submit the nine-item register with evidence and named owners. Request only missing approvals/credentials through authorized channels. Do not build a new architecture or activate unsupported live tax.** |

**ENGINEERING CLOSE-OUT  /  13**

# Source register & approval record

Public documentation reviewed for this directive on December 1, 2026. Verify exact versions, legal text, product coverage and access conditions before release. URLs below identify source pages; no authenticated platform inspection was conducted.

[1] Stripe Tax for Connect — https://docs.stripe.com/tax/connect

[2] Zuora tax settings — https://docs.zuora.com/en/zuora-billing/set-up-zuora-billing/configure-billing-settings/tax-settings

[3] Chargebee tax overview — https://www.chargebee.com/docs/billing/2.0/taxes/tax-overview

[4] Recurly sales taxes — https://docs.recurly.com/recurly-subscriptions/docs/tax/edit

[5] Paddle developer overview — https://developer.paddle.com/get-started/how-paddle-works/

[6] Stripe OAuth (legacy) — https://docs.stripe.com/connect/oauth-standard-accounts

[7] Stripe onboarding / account model — https://docs.stripe.com/connect/standard-accounts

[8] Stripe Connect webhooks — https://docs.stripe.com/connect/webhooks

[9] Stripe direct charges / signature handling — https://docs.stripe.com/connect/direct-charges ; https://docs.stripe.com/webhooks

[10] Avalara transaction API — https://developer.avalara.com/api-reference/avatax/rest/v2/

[11] GSTN authorized GSPs / IRPs — https://www.gstn.org.in/empanelled-gsps ; https://www.gstn.org.in/empanelled-irps

[12] India e-invoice mandate / exemptions — https://einvoice6.gst.gov.in/content/einvoice-mandate/

[13] India IRP 30-day restriction — https://einvoice6.gst.gov.in/content/revised-time-limit-for-e-invoice-reporting-for-businesses-with-aato-of-%E2%82%B910-crores-above/

[14] India e-invoice schema — https://einvoice6.gst.gov.in/content/notified-e-invoice-schema/

[15] HMRC Check UK VAT API v2 — https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-registered-companies-api/2.0

[16] ABN Lookup registration — https://abr.business.gov.au/Documentation/WebServiceRegistration

[17] EU national authorities, VIES and TEDB — https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/vat-rates/country-specific-information-vat_en

[18] VAT Sense API — https://vatsense.com/documentation

[19] UK VAT valuation — https://www.gov.uk/guidance/vat-tertiary-legislation/valuation

[20] CGST Rule 34 (consolidated reproduction; validate Gazette) — https://indiacode.ecourtsindia.com/cgst-rules-2017/rule/34/

[21] ECB reference rates — https://data.ecb.europa.eu/key-figures/ecb-interest-rates-and-exchange-rates/exchange-rates

**ENGINEERING CLOSE-OUT  /  14**

# Management approval & next actions

Complete this page in the project close-out register. This document does not appoint people, execute contracts or authorize live payments.

| **Decision / approval** | **Name / evidence / status** |
| --- | --- |
| **Founder / authorized management** | Approve proposed V2.0 decisions or record amendments. OPEN |
| **CFO / Finance** | Nominate Tax Lead; provide legal seller register and PSP ownership; approve procurement budget. Mr Lennox |
| **Group Legal** | Confirm contracting entity, tenant liability and payment model; review contracts. Mr Lennox |
| **Tax Lead** | Approve jurisdiction-specific legal treatment, statutory FX, mandate applicability and source packs. Mr Lennox |
| **Procurement** | Obtain AvaTax/Vertex/Stripe Tax comparator and ClearTax/Masters India terms; confirm licensing. Mr Lennox |
| **Payments / DevOps** | Provide sandbox/live configuration evidence and connected-account event proof, via secure channel. Vishnu and Akshay |
| **Engineering / QA / Security** | Map existing implementation; test and produce release evidence, including tenant isolation. QA Team |
| **CTO / Release Manager** | Approve and activate only fully gated seller/market/scenario. Mr Lennox |

## First five actions for an inexperienced team

1. Create the nine-item register and assign named owners. Mark unknowns as OPEN, not complete.

2. Find existing Stripe flow, capture redacted configuration, and demonstrate a connected-account sandbox event.

3. Map current tax and invoice services against pages 6–10; implement missing guards and test fixtures.

4. Obtain UK/AU seller and tax-pack decisions while North American and India procurement proceeds in parallel.

5. Run the acceptance suite and submit scope-specific release evidence. Do not wait for all countries to finish before releasing certified ones.

## Remaining evidence gaps

No real client ID, webhook signing secret, API key, verified seller registration, named Tax Lead, contract, actual India turnover or production test result was supplied or inspected. Provider and rollout recommendations are subject to authorized approval. Legal and local tax rules must be confirmed with qualified advisers. Branding uses neutral navy/blue document styling consistent with the preceding directive; official artwork was not supplied for this revision.

CONFIDENTIAL  •  ZB-TAX-CL-001  •  V2.0  |
