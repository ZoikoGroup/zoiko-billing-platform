**ZOIKO BILLING  /  ENGINEERING ****&**** FINANCE**

**ZOIKO TECH INC.  /  OFFICE OF THE GLOBAL CTO**

Global Tax Close-out &
Production Launch Directive

Zoiko Billing  •  Standalone global billing platform  •  Engineering decision pack

| **Document control** | **Decision status** |
| --- | --- |
| **ZB-TAX-CL-001 │ Version 1.0** | Recommended for management approval; not a release authorization |
| **27 November 2026 │ American English** | Engineering, Finance, Tax, Legal, Security, QA, Product and Release Management |
| **Predecessor** | Global Tax Intelligence & Determination Framework v1.0 (3 November 2026), recovered summary only |

## Executive decision

Proceed with the existing hybrid architecture, preserving native tax determination and external provider routing. Select Avalara AvaTax as the preferred North American provider for commercial negotiation and sandbox proof; retain Vertex as the fallback and Stripe Tax as a cost/fit comparator. Launch the UK and Australia first if their own gates pass; prepare all countries in parallel and release paid functionality only for certified scopes.

| **CRITICAL DISTINCTION** |
| --- |
| **Global platform availability is not global tax certification. A publicly accessible website, demo or permitted non-transactional workspace must never imply that automated tax calculation, collection, invoice issuance or filing is supported everywhere.** |

## Four questions — four decisions

| **Engineering question** | **Recommended disposition** |
| --- | --- |
| **01  US / Canada provider** | AvaTax first; CFO/Procurement contract, Legal review, CTO acceptance. |
| **02  Official tax sources** | CFO appoints Group Indirect Tax Lead; regional specialists approve jurisdiction packs. India included in global scope. |
| **03  Seller registration IDs** | Finance/Tax supplies verified issuer-specific records; tenants supply their own IDs for their sales. |
| **04  Launch order** | UK and Australia pilot in parallel; North America, EU, India and further jurisdictions follow independent gates. |

Evidence limitation: no complete signed architecture files or repository were retrieved; the earlier framework is available as a recalled summary. Reconcile against actual signed requirements before changing code. No vendor contract, named tax lead, registrations or live tax tests have been verified.

**GLOBAL CTO  /  01**

# Commercial and product boundaries

## 1.1 Two legally separate billing contexts

| **Context** | **Owner and treatment** |
| --- | --- |
| **Zoiko subscription / usage fees** | The actual contracting Zoiko legal entity is the seller. Group Finance owns registrations, nexus, invoicing, returns and remittance. Zoiko Billing is the system used to calculate and record the tax. |
| **Tenant invoices to end customers** | The tenant’s legal seller entity supplies its own registration, product codes, collection policy and evidence. Tax calculation is performed for that seller, not using Zoiko’s registrations. |
| **Marketplace / reseller / MoR** | Not assumed. Legal must assess whether the actual flow makes Zoiko a deemed supplier, marketplace facilitator or merchant of record. Do not turn on a different liability model without approval. |

## 1.2 Preserve the existing architecture

- Zoiko Billing owns general commercial indirect-tax determination, invoices, adjustments, tax subledger and provider routing. Zoiko Tax remains telecom-specific; no new mandatory dependency or expansion of its product thesis. Telecom tenant requests requiring sector levies must be separately scoped and certified, not approximated by generic sales tax.

- Zoiko Pay or another PSP handles payment execution; it must not recalculate a finalized Zoiko Billing tax amount. Accounting integration receives immutable, balanced postings, not independent tax guesses.

- Support standalone customers and governed cross-product integrations (including HR and Payroll where authorized); their data and statutory payroll taxes are outside this indirect-tax module.

## 1.3 Scope of the first certified pack

Recommended first cohort: direct SaaS subscriptions, seat and usage charges, approved discounts, prorations, credit notes and refunds, in explicitly certified seller/customer scenarios. B2B and B2C must be gated separately. Goods, regulated services, telecom levies, customs, excise, withholding, payroll tax, marketplace liability and statutory e-invoicing outside certified scenarios are excluded until their own packs pass.

## 1.4 Close-out without unnecessary rework

Map each requirement in this directive to the existing backend service, schema, API, frontend route, ADR and test. Reuse current components. Add only missing adapters, controlled configuration, evidence capture, release gates or corrections. No rewrite, parallel ledger, second tax dashboard or duplicated country codebase. Record conflicts for CTO/Tax resolution; do not silently supersede the signed architecture.

**GLOBAL CTO  /  02**

# Five-platform competitive benchmark

Continuity cohort from the November 3 framework; five leading relevant platforms, not a claimed objective worldwide market-share ranking. Public product documentation reviewed November 27, 2026; no authenticated tenant testing.

| **Platform** | **Observed public capability** | **Implication for Zoiko Billing** |
| --- | --- | --- |
| **Stripe Billing / Tax [1]** | Automated tax, product codes, registration-aware calculation, reporting and external-payment API. | Retain payment-neutral tax adapter; avoid duplicate taxes at Stripe checkout. |
| **Zuora [2]** | Native tax settings plus direct Avalara and configurable third-party tax engines; configurable dates. | Closest architectural precedent: multiple engines, tax-code mapping and effective-date selection. |
| **Chargebee [3]** | Native manual / uploaded rates and third-party tax integrations including Avalara. | Country-specific configuration is valid; enforce approval and no silent default tax. |
| **Recurly [4]** | Built-in Avalara-powered tax, with own Avalara or Vertex integration for advanced needs. | Provide baseline tax and optional enterprise integrations without losing invoice authority. |
| **Paddle [5]** | Merchant of record handles tax for qualifying digital product transactions it sells. | Different legal model; do not adopt as general tenant tax engine. |

## Critical analysis and refined direction

The market validates a hybrid approach, but not the proposition that downloading a national rate table provides complete compliance. The differentiator should be governed tax decisions with reproducible evidence, tenant-level entity isolation, transaction lifecycle integrity, and explicit jurisdiction activation—not a claim of universal automated compliance.

Native tax is economical for a limited, approved transaction scope. External engines are appropriate where local sourcing, exemptions, nexus and multiple tax authorities create high maintenance cost. Neither model removes the legal seller’s obligations. Do not build five provider integrations simply to achieve competitor parity.

| **RECOMMENDED DESIGN AUTHORITY** |
| --- |
| **One internal tax decision contract; one provider adapter initially; one signed market pack per certified scope; one invoice and ledger authority. Preserve the ability to switch providers prospectively without changing historical tax evidence.** |

**GLOBAL CTO  /  03**

# Provider decision and procurement

| **Candidate** | **Recommendation / reason** |
| --- | --- |
| **Avalara AvaTax [6–8]** | Preferred. REST lifecycle covers calculation, address resolution, commitment, adjustment, void, refunds and audit; established billing integrations. Verify exact US/Canada modules and tenant licensing. |
| **Vertex O Series [9]** | Enterprise alternative. Deep jurisdiction assignment and indirect-tax support including GST/HST/PST/QST in online-commerce offering. Obtain comparable quote if AvaTax fails commercial or technical gates. |
| **Stripe Tax [1,10]** | Useful comparison / potential narrow own-subscription option. Standalone APIs support non-Stripe payments; assess platform connected-account arrangements, coverage, cost and transaction lifecycle. No assumed gateway lock-in. |
| **Other providers** | Consider Anrok or other SaaS specialists only if contracted scope is materially narrower or first choices fail. Do not build a second live adapter at launch. |

## 3.1 Contract ownership and terms

Proposed accountable owner: Group CFO or designated Finance Director; Procurement negotiates, Group Legal reviews the MSA, DPA and licensing, and Security validates handling of personal data. CTO owns technical acceptance. An authorized signatory executes for the approved contracting entity (proposed Zoiko Tech Inc., subject to legal confirmation). Engineering does not sign or purchase independently.

- Request an embedded/OEM or authorized partner arrangement covering third-party tenants, independent legal sellers, per-tenant company/account isolation, customer onboarding, own-account/BYOC option, and rights to store and export tax evidence. A single-merchant retail subscription is not presumed sufficient.

- Require signed coverage matrix: US state, local, district, home-rule and relevant special jurisdictions; Canadian GST/HST, BC PST, SK PST, MB RST, QST; SaaS and pilot tenant categories; exemptions, tax-inclusive pricing, credits, filing products and limitations.

- Obtain sandbox, SLA and incident escalation, rate limits, latency, pricing per transaction/quote/refund/entity, overage, annual minimum, filing fees, update cadence, support, liability limits, data residency/subprocessors, exit and export rights. No price or contract assumed.

## 3.2 Commercial gate

Score contract/legal fit and coverage as mandatory pass/fail, then compare accuracy, integration lifecycle, TCO at three volume scenarios, security and operations. If no embedded agreement, use permitted seller-owned accounts only or hold affected tenant transactions. No dual-provider tax calculations on a single live invoice.

**GLOBAL CTO  /  04**

# Official sources and country scope

Group CFO must nominate a named Group Indirect Tax Lead (or appoint an external qualified indirect-tax adviser if the post is vacant). The lead approves legal interpretations and rule packs; country specialists review local exceptions. Engineering maintains source retrieval and tests, not legal opinions.

| **Market / source authority** | **Required approval scope** |
| --- | --- |
| **UK — HMRC, VAT Act, VAT Notices [11–12]** | 20% standard rate reference; place of supply, B2B/B2C, reverse charge, registration, tax points, invoices, MTD/returns where applicable. |
| **Australia — ATO, GST legislation [13]** | 10% standard GST reference; resident vs nonresident, GST-registered business evidence, simplified vs standard registration and document rules. |
| **Canada — CRA; Revenu Québec; BC, MB, SK [14–16]** | Normal/simplified regimes, place of supply, separate provincial sales taxes and registration; validate exemptions and digital services. |
| **US — state/local tax authorities; SST [17]** | Physical/economic nexus, state/local sourcing, SaaS classification, exemption certificates, home-rule coverage. No universal threshold. |
| **EU — EC VAT/TEDB, OSS, VIES; national authorities [18–19]** | 27 member-state rules; B2B reverse charge where applicable; B2C destination VAT; Union/non-Union OSS eligibility and national e-invoicing. |
| **India — CBIC, GST portal, acts and notifications [20]** | Included. IGST/CGST/SGST/UTGST, SAC/HSN, domestic and cross-border OIDAR, registered vs unregistered recipients, invoice and e-invoice applicability. |

## 4.1 Global expansion

Prepare all jurisdictions in a canonical inventory, including territories and subnational authorities where relevant. Proposed next markets: New Zealand, Singapore, UAE, Saudi Arabia, Japan, South Korea, Switzerland, Norway, South Africa, Mexico and Brazil, then demand-led expansion. These are priorities, not verified launch approvals. No country excluded permanently merely because it needs a provider.

## 4.2 Publication controls

Record legal source and official URL, authority, legal citation, publication date, validity interval, retrieval timestamp, checksum/evidence archive, coverage, review date, approver and status. Law and effective amendments outrank guidance; conflicts escalate to Tax. Observe source reuse terms; no unauthorized scraping or redistribution. Automated monitoring stages diffs only; dual approval and regression tests precede activation. Monitor urgent changes daily, review stale records on a risk-based schedule.

**GLOBAL CTO  /  05**

# Seller and registration master data

## 5.1 Who supplies the tax IDs?

Group Finance / Entity Controller provides the legal seller register, official registration confirmations and effective dates for Zoiko’s own fees. The Tax Lead validates collection obligations and registration type; Legal confirms the contracting entity. For tenant invoices, authorized tenant finance administrators supply evidence for their own seller entities, subject to validation and approval. Zoiko’s ID must never be substituted.

| **Market** | **Evidence and identifiers (where applicable)** |
| --- | --- |
| **UK** | VAT registration number and effective date; HMRC confirmation; company registration number is not a VAT ID. |
| **Australia** | ABN and GST registration evidence, or ATO reference number (ARN) under simplified registration; document obligations differ. |
| **US** | State/local sales tax permits or accounts and nexus decisions; EIN alone is not a sales-tax permit. |
| **Canada** | BN and GST/HST RT account or applicable simplified regime identifier; separate PST/RST/QST registrations as required. |
| **EU** | Member-state VAT IDs and OSS identification details where applicable; VIES checks for eligible EU VAT numbers, not a blanket exemption. |
| **India** | GSTIN by relevant registration/state, or applicable nonresident OIDAR registration; validated recipient GSTIN where needed. |

## 5.2 Required entity registration schema

tenant_id, seller_entity_id, registered_legal_name, jurisdiction_id, tax_type, registration_scheme, registration_number, effective_from/to, verification_status, evidence_ref, collection_obligation, filing_owner, return_frequency, provider_company_ref, approval_id, reviewed_at. Store sensitive fields securely; apply maker/checker and effective-dated versions. Do not overwrite old records.

## 5.3 Missing registration is not a zero-rate rule

Distinguish registered, registration pending, not required (approved legal basis), suspended and unknown. If collection is required but registration or authority to collect is missing, hold the affected transaction for review; do not issue an invalid tax invoice. If collection is not legally required, record the explicit reason and evidence. Never invent IDs, use dummy IDs in production, or require every seller to have a registration in every market.

**GLOBAL CTO  /  06**

# Engineering implementation contract

## 6.1 Server-authoritative lifecycle

| **Step** | **Required behavior** |
| --- | --- |
| **Resolve scope** | Authenticate tenant and seller; classify product and transaction; determine tax date, customer status, location/evidence, registration/obligation, currency, discounts, inclusive/exclusive price. |
| **Determine** | Route by seller + jurisdiction + tax type + scenario + approved pack version; select native or authorized provider. Use fixed-decimal arithmetic and statutory rounding; tax on tax only when legally required. |
| **Quote** | Persist quote ID, input hash, expiry, decision version, totals and reason codes. Recalculate on changed material facts, expired quote or relevant rule change; require renewed confirmation if total changes. |
| **Finalize** | Atomic local invoice, tax snapshot, ledger and outbox; unique invoice and provider document IDs. Commit provider document at approved statutory event, not automatically on payment success. Manage pending external sync explicitly. |
| **Correct** | Drafts may be voided as permitted. Finalized documents use lawful credit/debit notes, linked refunds and provider adjustments; retain original tax point and version where required. Never rewrite posted history. |
| **Reconcile** | Match invoice/credit totals to provider records, payment/refund events, tax payable and return exports. Retry by stable idempotency key; query provider after uncertain outcome; quarantine unmatched differences. |

## 6.2 Minimum canonical decision contract

Request: tenant/seller IDs, buyer location evidence, buyer tax status and validation, line ID/code/amount/quantity, currency, discounts, tax date, supply type and transaction reference. Response: determination ID, authority/jurisdiction components, taxable base, rate, amount, rounding, liability party, reason, registration and rule/provider version, provider reference, evidence hash and status.

States: TAXABLE, ZERO_RATED, EXEMPT, REVERSE_CHARGE, OUT_OF_SCOPE, NOT_COLLECTED_WITH_BASIS, UNSUPPORTED, REVIEW_REQUIRED, PROVIDER_UNAVAILABLE. Separate legal treatment from workflow state; never conflate null/error with zero. Use approved deterministic inputs; AI may assist research but cannot approve or calculate live fiscal decisions.

## 6.3 Failure and fallback

Use timeout, bounded retries, circuit breaker, idempotency and a review queue. No fallback to a guessed rate, last customer’s result or stale provider response. An alternate native/provider route requires separately certified equivalence and explicit routing approval; otherwise hold only affected new taxable transactions. Permit authorized recovery and statutory corrections.

**GLOBAL CTO  /  07**

# Frontend, security and operating controls

## 7.1 Reconcile existing screens — no duplicate modules

| **Existing surface / capability** | **Minimum acceptance requirements** |
| --- | --- |
| **Seller / tax settings** | Legal entity switcher, verified registrations, effective dates, tax mode and authorized provider connection. Mask credentials; show readiness and pending approval. |
| **Customer / product** | Tax location and business status; validated tax IDs and exemptions; mapped product tax classification. Missing data produces actionable errors. |
| **Quote / checkout / invoice** | Backend-calculated net, tax by component where required, gross, inclusive/exclusive labels, lawful reason and invoice fields. No client-side tax arithmetic or duplicate PSP tax. |
| **Credit / refund** | Reference original invoice and tax; show pending/succeeded/failed refund separate from credit note and fiscal adjustment. |
| **Admin / reporting** | Tax liabilities by seller, authority, currency and period; export evidence, provider reconciliation, failed calculation queue and effective rule history. No cross-tenant visibility by default. |

## 7.2 Security and privacy

- Enforce tenant and seller scopes on API, persistence, cache, asynchronous jobs, provider credentials, audit logs and exports. Test direct object reference and privilege escalation. Global operator sees operational metadata only by default; financial/customer access needs separately authorized, time-limited, audited elevation.

- Keep provider secrets in managed vault, rotate, segregate sandbox/production, encrypt data at rest/in transit, minimize transmitted personal data, and redact sensitive logs. Apply region-specific retention, lawful transfers, deletion restrictions and finance-record legal holds.

- Finance/Tax maker-checker approves rate changes and seller registrations; separate technical deployments from fiscal activation. Store append-only evidence and event history. No secret or tax registration embedded in mobile/web code.

## 7.3 Financial and compliance boundaries

Tax collected is a liability, not revenue. Preserve transaction and reporting currencies, approved FX source and conversion date. Refunds and chargebacks are distinct events; tax treatment follows legal rules. Return preparation, registration and remittance are separate capabilities, not implied by calculation. Filing responsibility and any outsourced authority must be documented for each seller. Mandatory e-invoice clearance/reporting is an independent release gate where applicable.

**GLOBAL CTO  /  08**

# Launch sequence and release controls

| **Wave** | **Activation condition** |
| --- | --- |
| **0 — now** | Deploy/reuse global configuration, sandbox and approved demo access; no live invoice or paid onboarding for uncertified seller/scenario. Start procurement and country pack review concurrently. |
| **1 — UK ****&**** Australia** | Native pilot for approved direct SaaS cohorts. No external provider legally assumed necessary, but native accuracy, issuer registration/obligation, invoice and reporting evidence mandatory. Each country may launch independently. |
| **2 — US ****&**** Canada** | AvaTax contract and credential isolation; region/seller coverage matrix, taxability, registration/nexus, lifecycle and reconciliation tests. Activate supported states/provinces only; no blanket North America switch. |
| **3 — EU ****&**** India** | EU member-state packs and OSS/local obligations; India GST/OIDAR and e-invoicing assessment. Both run in parallel; release whichever certified first. |
| **4 — worldwide** | Continue market packs based on demand and complexity. Provider support or official rates alone do not grant release. Expand transaction classes independently. |

## 8.1 Market capability registry

Use country + subjurisdiction + seller + product/transaction type + B2B/B2C + legal model + effective interval. Capability states: catalogued, sandbox, pilot-approved, live-approved, suspended. Track separately signup, Zoiko own-fee billing, tenant manual invoicing (only where lawfully scoped), automated tax, e-invoicing, return/export and payment availability. Block unsupported cross-border transactions using actual seller/supply facts, not IP or country selection alone.

## 8.2 Release gates (all applicable must pass)

G1: signed source/rule and liability matrix; G2: verified registration or legal not-required basis; G3: approved provider contract/coverage if routed externally; G4: golden tests + full financial reconciliation; G5: tax invoice/credit and statutory reporting requirements; G6: tenant/security and privacy tests; G7: operational runbook, monitored pilot, rollback and support; G8: joint Tax, Finance, QA, Security and CTO sign-off with Product/Release owner activation. Any unresolved material failure blocks affected scope only.

| **NO GLOBAL BIG-BANG** |
| --- |
| **Enable the platform globally only to the extent lawful. Stage public market claims and paid activation by certified capability; never imply all countries are live merely because the country selector includes them. Roll back through scope-specific flags, preserve posted invoices and support statutory correction obligations.** |

**GLOBAL CTO  /  09**

# QA evidence and close-out acceptance

The following proposed minimum tests must be mapped to actual requirements and executed using approved expected outcomes. Legal facts and fixtures must be signed by Tax; vendor comparisons are not an independent oracle.

| **IDs** | **Acceptance scenarios** |
| --- | --- |
| **T01–T05** | UK standard inclusive/exclusive; UK cross-border B2B; UK B2C digital location evidence; Australia consumer taxable; Australian GST-registered business evidence and nonresident regime. |
| **T06–T10** | US SaaS taxable vs not taxable; multi-district address; physical/economic nexus changes; exemption certificate validity; no sales-tax obligation with approved reason. |
| **T11–T15** | Canada GST/HST place of supply; BC/SK PST and MB RST; QST; simplified vs normal registration; Nova Scotia historical rate transition. |
| **T16–T20** | EU valid/invalid or unavailable VIES; B2C destination and OSS; India domestic intra/interstate; India OIDAR/unregistered buyer; mandatory e-invoice gate. |
| **T21–T25** | Recurring renewal across rate change; prorations/discounts; rounding and multiple currencies; partial refunds and credit notes; tax point versus payment date. |
| **T26–T30** | Duplicate request/webhook; provider timeout after commit; outage/unsupported scope; cross-tenant leakage/privilege escalation; historical replay and invoice/GL/provider reconciliation. |

## 9.1 Proposed acceptance thresholds

100% pass on mandatory signed golden cases for the exact enabled scope; zero unresolved critical/high security or tax correctness defects; zero unexplained monetary reconciliation differences; zero unauthorized cross-tenant access; all statutory invoice/credit scenarios validated. Set load/SLO thresholds from existing approved platform targets; no untested performance claim. Require pilot reconciliation daily and a complete simulated filing cycle, with actual filing tracked when due.

## 9.2 Evidence required

Attach test run IDs, build commit, config/pack hashes, environment, provider sandbox references, expected/actual totals, invoice/credit samples, ledger tie-out, defect dispositions, data isolation tests, signed release checklist and approved rollback drill. Production pilot cannot use dummy registrations or fictional customer tax evidence.

**GLOBAL CTO  /  10**

# Ownership and immediate instructions

| **Action / accountable role** | **Delivery and decision status** |
| --- | --- |
| **A01 — CFO / Finance Director** | Nominate Tax Lead, Entity Controllers and authorized contract signatory; provide verified seller register. Open now. |
| **A02 — Procurement / CFO** | Send AvaTax embedded-platform RFI and request Vertex comparator quote if needed. Legal/Security review; no commitment before approval. |
| **A03 — Group Indirect Tax Lead** | Approve UK and AU packs, then US/CA/EU/India in parallel with local advisers. Maintain dated official-source register and coverage exclusions. |
| **A04 — CTO / Engineering Lead** | Reconcile existing specifications and repo; identify gaps only; implement adapter and native controls as necessary. Report blockers by market, not blanket project delay. |
| **A05 — QA / Security Leads** | Execute evidence matrix, security tests and financial controls; retain traceability and independent review. |
| **A06 — Product / Release Manager** | Prepare lawful public launch and scope flags; agree pilot tenants, support and release sequence; execute only signed activations. |
| **A07 — CFO / Tax / CTO** | Approve actual seller liability and tax pack; authorize market go/no-go with QA and Security attestations. |

## Management approvals outstanding

Named Tax Lead and country reviewers; contracting entity and signatory; commercial provider terms and tenant rights; seller registrations or documented absence of obligation; actual pilot product/customer scope; market-specific release sign-offs. No names, numbers or deadlines have been invented. Proposed roles are not appointments.

## Direction to engineering

Proceed with repository reconciliation, sandbox integration, source registry preparation and testing without waiting for all commercial approvals. Do not turn on paid live transactions that lack the required gates. Return one consolidated close-out register: requirement ID, existing implementation, gap, owner, evidence, status, affected market, dependency and next action. Escalate only material blockers; avoid new specifications where approved equivalents exist.

| **FINAL POSITION** |
| --- |
| **The global platform should not wait for a universal tax launch. The project may be technically closed for certified functionality while additional country activation remains governed operational work. Production readiness must be established through evidence, not inferred from completed screens or documents.** |

**GLOBAL CTO  /  A**

# Reference register — competitor and provider sources

Public sources reviewed November 27, 2026. References support architecture and published capability, not commercial contract rights, independent certification or live platform tests.

**[1] Stripe Tax — calculation and payment-neutral integration**

https://stripe.com/en-ca/tax

**[2] Zuora — multiple tax engines and marketplace tax integrations**

https://docs.zuora.com/en/zuora-billing/set-up-zuora-billing/configure-billing-settings/tax-settings

**[2a] Zuora — marketplace tax apps**

https://docs.zuora.com/en/zuora-billing/set-up-zuora-billing/apply-taxes/configurable-tax-apps/marketplace-apps

**[3] Chargebee — configuring native and integrated taxes**

https://www.chargebee.com/docs/billing/2.0/taxes/tax

**[4] Recurly — sales taxes and external integrations**

https://docs.recurly.com/recurly-subscriptions/docs/tax/edit

**[5] Paddle — merchant of record model**

https://developer.paddle.com/get-started/how-paddle-works/

**[6] Avalara — AvaTax REST v2 transaction lifecycle**

https://developer.avalara.com/api-reference/avatax/rest/v2/

**[7] Avalara — commit semantics and reporting**

https://developer.avalara.com/products/avatax/api/methods/Transactions/CommitTransaction/

**[8] Avalara — nexus object and legal review**

https://developer.avalara.com/api-reference/avatax/rest/v2/methods/Nexus/GetNexus/

**[9] Vertex — O Series Cloud online commerce supported features**

https://developer.vertexinc.com/vertex-e-commerce/docs/oc-supported-features

**[10] Stripe Tax — public pricing and feature comparison**

https://stripe.com/tax/pricing

**GLOBAL CTO  /  B**

# Reference register — official sources

Seed sources for the controlled registry. Tax Lead must verify current legislation, effective amendments, product-specific applicability and local obligations before approving a production pack.

**[11] HMRC — VAT rates and registration**

https://www.gov.uk/vat-rates

**[11a] HMRC — registration, VAT Notice 700/1**

https://www.gov.uk/government/publications/vat-notice-7001-should-i-be-registered-for-vat/vat-notice-7001-should-i-be-registered-for-vat

**[12] HMRC — place of supply of services, Notice 741A**

https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a

**[13] ATO — GST on imported services and digital products**

https://www.ato.gov.au/businesses-and-organisations/international-tax-for-business/gst-for-non-resident-businesses/gst-on-imported-services-and-digital-products

**[13a] ATO — simplified registration**

https://www.ato.gov.au/businesses-and-organisations/international-tax-for-business/gst-for-non-resident-businesses/gst-registration-for-non-resident-businesses/simplified-gst-registration

**[14] CRA — GST/HST and provincial rate reference**

https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses/charge-collect-which-rate.html

**[14a] CRA — cross-border digital products and services**

https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses/digital-economy-gsthst/charge-collect/cross-border.html

**[15] Revenu Québec — suppliers outside Québec**

https://www.revenuquebec.ca/en/businesses/consumption-taxes/gsthst-and-qst/special-cases-gsthst-and-qst/suppliers-outside-quebec/

**[16] Provincial authorities — verify current BC/MB/SK rules**

https://www2.gov.bc.ca/gov/content/taxes/sales-taxes/provincial-sales-tax  |  https://www.gov.mb.ca/finance/taxation/  |  https://www.saskatchewan.ca/business/taxes-licensing-and-reporting/provincial-taxes-policies-and-bulletins/provincial-sales-tax

**[17] Streamlined Sales Tax — remote sellers; state sources control**

https://www.streamlinedsalestax.org/for-businesses/remote-seller-faqs

**[18] European Commission — VAT rates / TEDB / VIES**

https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/vat-rates_en

**[19] European Commission — OSS scope and registration**

https://vat-one-stop-shop.ec.europa.eu/one-stop-shop_en

**[20] India CBIC — GST acts and official portal**

https://taxinformation.cbic.gov.in/  |  https://www.gst.gov.in/

CONFIDENTIAL  •  ZB-TAX-CL-001  •  v1.0  •  27 NOV 2026   |
