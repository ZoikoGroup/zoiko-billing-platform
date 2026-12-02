**ZOIKO BILLING  /  GLOBAL TAX INTELLIGENCE  /  ENGINEERING DECISION**

**ZOIKO GROUP / ZOIKO TECH INC.**

**GLOBAL PRODUCT ENGINEERING  •  FINANCIAL CONTROLS  •  TAX GOVERNANCE**

Global Tax Intelligence
& Determination Framework

Engineering query closure • Architecture decision • Source verification • Operational controls • Implementation handoff

| **EXECUTIVE AUTHORIZATION RECOMMENDATION** APPROVE the global tax reference registry and jurisdiction-governed tax orchestration layer. DO NOT approve worldwide automatic tax computation until each jurisdiction and transaction class has passed the stated validation and release gates. |
| --- |

| **DOCUMENT CONTROL** | **APPROVED / PROPOSED RECORD** |
| --- | --- |
| Reference | ZB-TAX-ARCH-001 |
| Version and date | v1.0 • 03 November 2026 |
| Decision owner | Product / Finance / Tax Compliance / CTO |
| Applicability | Zoiko Billing Standalone; extensible through approved interfaces to Zoiko One |
| Audience | Backend, frontend, integrations, data, security, SRE, QA, finance and product leads |
| Status | Proposed management/architecture decision; engineering design handoff, not legal clearance |
| Classification | Confidential — internal delivery and management |

**Visual identity note: **Colors and typographic brand lockup follow the publicly released Zoiko Billing branding; this document’s square icon is a purpose-built document motif, NOT a verified official favicon. Replace the lockup/motif with approved original logo/favicon assets in the controlled brand pack before formal publication. [S17]

# 01  Board-level engineering decision

| **DECISION IN ONE SENTENCE** Build a global, evidence-backed tax-rate catalog and a provider-neutral tax determination contract; activate accurate tax calculation only market by market, with verified legal scope, effective dates, approved source provenance and explicit failure behavior. |
| --- |

•  Yes: maintain country, state/province, city, district and special-zone data where published and technically supportable.

•  Yes: store tax type, components, product/service classification, effective period, source URL, legal citation, review/approval and data lineage.

•  Yes: permit official government/authority data ingestion through licensed APIs, published datasets and controlled manual legal review.

•  Yes: support external specialist tax engines for US local tax, cross-border goods and complex verticals; provider choice must be tenant/legal-entity scoped.

•  No: do not claim that a verified rate table, a government webpage or an AI-generated summary is a complete legal tax determination.

•  No: do not automatically classify “rate not found” as 0%, exempt, outside scope or tax-free.

•  No: do not allow platform super administrators default access to tenant invoices, customers, tax IDs or sales records.

# 02  Existing Zoiko Billing architecture — alignment

This recommendation extends the established multi-tenant, agency-ready, entity-aware, processor-neutral billing architecture rather than creating a parallel billing or accounting platform. It uses the approved charge → invoice → payment → reconciliation → preserved record lifecycle and the already-described tax source, evidence and jurisdiction configuration seam. [S1–S3]

| **EXISTING PRODUCT CONTRACT** | **TAX EXTENSION / NON-NEGOTIABLE BOUNDARY** |
| --- | --- |
| Independent SaaS and connected mode | One tax domain service/API; no dependency on Zoiko One subscriptions, Zoiko Tax or ZoikoSuite to issue an otherwise valid standalone invoice. |
| Customer, contract, charges, usage, subscriptions | Tax request receives versioned products, classifications, amounts, discounts, seller entity, buyer evidence and applicable dates; it never re-prices commercial contracts. |
| Immutable issued invoices and corrections | Persist exact tax quote/snapshot, rate/policy/provider versions and components; corrections use linked credit/debit notes or lawful replacement workflows. |
| Multi-entity and multi-currency | Tax registrations, seller establishments, nexus and remittance responsibilities belong to the issuing legal entity, not automatically to the whole tenant. |
| Configurable market availability | A market can be referenced globally yet disabled for production tax determination until validated; language and currency never imply tax support. |
| Security and tenant privacy | Global public authority-source records are separate from private tenant facts; support access is scoped, approved, logged and temporary. |

## Architecture boundary and accounting consequence

Zoiko Billing remains the system of record for invoicing and associated tax amounts; an approved external tax provider may be the determination authority for a transaction but must not directly mutate Zoiko Billing domain databases. Reporting/export to accounting systems is downstream, reconcilable and evidence-linked. The tax ledger must preserve output tax/control accounts and credit-note reversals, without pretending that tax collection equals tax remittance or that tax-included revenue equals net revenue.

# 03  Five-platform competitor and design benchmark

Peer set selected for relevance to global recurring, invoice and subscription billing. It is a functional benchmark, not a verified ordinal “top five by revenue” ranking. Vendor statements describe their advertised capabilities and do not independently establish statutory compliance.

| **PLATFORM** | **PUBLICLY DOCUMENTED TAX APPROACH** | **LESSON FOR ZOIKO BILLING** |
| --- | --- | --- |
| Stripe Billing / Stripe Tax | Automated indirect-tax calculation by tax category and location; separate manual tax-rate approach; obligation monitoring and reporting. [S4] | Keep manual rates explicitly distinct from verified automated determination; do not lock billing to one payment provider. |
| Zuora | Configurable tax engine and direct/marketplace tax apps; Avalara, Vertex, ONESOURCE, Sovos and others. [S5] | Provider-neutral orchestration, flexible mappings, quote/commit/void consistency and orphan transaction cleanup. |
| Chargebee | Manual rates, CSV input or external tax integrations; inclusive/exclusive pricing; tax profiles. [S6] | Offer governed manual configuration and integrations; prohibit silently unsafe manual fallback. |
| Recurly | Built-in Avalara-backed taxes in supported regions; own Avalara or Vertex for advanced scope. [S7] | Publish exact provider/market coverage and escalation paths for exceptional transactions. |
| Paddle | Merchant-of-record model takes seller-side tax obligations for supported digital-product sales. [S8] | Do not mistake MoR obligations transfer for the ordinary merchant-as-seller SaaS model of Zoiko Billing. |

| **COMPETITIVE CONCLUSION** The serious competitive standard is a governed tax orchestration service with current data, precise applicability, lifecycle integration and evidence — not a large spreadsheet containing national standard rates. |
| --- |

# 04  Correct scope: what “global tax rates” does and does not mean

| **IN SCOPE — REFERENCE / DETERMINATION** | **SEPARATE MODULE OR SPECIALIST SCOPE** |
| --- | --- |
| VAT, GST, sales and use taxes, HST/PST/QST where appropriate | Corporation tax, personal income tax, payroll withholding and payroll social contributions. |
| National, regional, municipal, district and overlapping components | Customs duties, import tariffs and trade measures unless approved in a separate landed-cost service. |
| Standard, reduced, zero, exempt, reverse-charge, outside-scope treatments | Excise, telecommunications, lodging, environmental and industry-specific regimes until dedicated rule packs pass validation. |
| Product taxability, buyer status, seller obligations, taxable bases and dates | Statutory filing, payment, registration applications and tax advice, unless separately contracted/authorized. |
| Official information source references and evidence snapshot | Global “compliance certification” or government endorsement claims. |

Zero-rated, exempt, out-of-scope, reverse charged and not taxable because no registration/obligation was established must be distinct legal outcomes. UNKNOWN is never equivalent to any of them. Some governments publish reference information but only the statute or official legal notice is authoritative; for example the European Commission warns that TEDB content is non-binding. [S9–S10]

# 05  Operating modes and market activation

| **MODE** | **PURPOSE** | **INVOICE BEHAVIOR** |
| --- | --- | --- |
| REFERENCE_ONLY | Rates displayed with sources for research and setup. | Cannot calculate/approve a tax-bearing production invoice. |
| TENANT_CONFIG_APPROVED | Tenant-selected rates/tax codes reviewed against permitted authority rules; low-complexity use. | Can calculate only within explicitly approved entity, category and jurisdiction scope. |
| NATIVE_RULEPACK_APPROVED | Zoiko-owned deterministic tax rules with legal validation and maintained tests. | Can calculate within pack coverage, observing date, buyer, product and location. |
| PROVIDER_APPROVED | Licensed external engine acts as tax determination authority. | Use normalized provider quote/commit/void lifecycle and full evidence. |
| UNSUPPORTED / SUSPENDED | Source missing, stale, revoked, conflicting, unsupported or provider unavailable. | Issue is blocked; draft may be saved with actionable diagnostics. |

Each jurisdiction + tax type + transaction class + seller legal entity receives an explicit activation record. Global reference availability and production calculation availability are DIFFERENT flags. Do not accidentally grant automatic tax capability based on subscription plan alone.

# 06  Authority, collection and licensing policy

## 6.1  Ranked source hierarchy

01   Primary legal instruments: statutes, regulations, gazette notifications, official administrative decisions, with effective-date and transitional-provision references.

02   Official authority machine-readable services/datasets (published rate tables, boundary maps and tax-code datasets) under documented permitted-use terms.

03   Official ministry/administration guidance, explanatory manuals and public FAQs; review against legal instruments when interpretation matters.

04   Licensed specialist tax provider data and calculation outputs, with contractual coverage, SLA, audit and liability treatment.

05   Secondary commentary only as research signals; never sufficient alone to release an authoritative production rate.

## 6.2  Acquisition methods

| **METHOD** | **ACCEPTANCE CONDITIONS** |
| --- | --- |
| Official API / data feed | Document endpoint owner, authorization, schema, license, change policy, service quotas, rate-limit compliance, signed/hashed source payload. |
| Official downloadable publication | Store original artifact, source metadata, SHA-256 hash, format/parser version and jurisdiction scope; recheck edition/version and legal status. |
| Manual verified extraction | Two-person independent review; capture legal citation and screenshots/PDF excerpts when permitted; record exact interpretation notes and gaps. |
| Commercial provider feed | Contracted redistribution/storage rights, retention limits, data residency, output evidence rights, supported tax types and outage procedures. |
| Crawler / scraper | NOT authorized by default. Legal/privacy/security assessment, site terms, robots policy, rate limiting and freshness limitations required before use. |
| AI assistance | May detect changes or summarize proposed updates; never act as source-of-truth, publish rates, or approve interpretations without human controls. |

## 6.3  Practical jurisdiction source examples

| **MARKET** | **PRIMARY OFFICIAL STARTING POINT** | **KEY LIMITATION** |
| --- | --- | --- |
| UK | HMRC rates, goods/services classifications and time-of-supply guidance. [S11] | Reduced/zero/exempt classifications and transitional rules need product-level review. |
| EU | National legislation + EC VAT rates/TEDB reference and Member State tax agencies. [S9–S10] | TEDB is non-binding; national legal publications control; VAT place-of-supply/OSS rules matter. |
| USA | State revenue departments and sub-state published rates/boundaries, e.g., NY, TX, WA. [S13–S15] | No single federal sales-tax rate; address and district precision, sourcing, nexus and exemptions. |
| Canada | CRA GST/HST + provincial authorities for PST/QST. [S12] | Place-of-supply, tax combinations, product and buyer status vary by province. |
| Australia | Australian Taxation Office GST guidance and law. [S16] | Rate alone does not establish GST registration, taxable supply or exemption. |
| India | CBIC GST rate notifications / IGST-CGST-SGST and product schedules. [S18] | Classification, inter/intra-state, cess and frequently amended notifications require rules. |
| Other markets | Competent national/regional tax authority and legally effective publications. | Expand using a documented jurisdiction inventory rather than assumed coverage. |

# 07  Canonical tax reference and provenance model

Implement one shared, versioned rate/reference catalog with tenant-isolated obligation and transaction data. Rates are facts; applicability is a separate rule/policy object; obligations and registrations belong to the seller. Use decimal fixed-point amounts and rates, never binary floats.

| **OBJECT** | **MANDATORY CORE FIELDS / RULES** |
| --- | --- |
| Jurisdiction | id, ISO country, ISO subdivision where applicable, official tax area identifier, parent hierarchy, geospatial boundary reference/version, name, timezone. |
| TaxType / TaxComponent | VAT/GST/sales/use/PST/etc.; authority, compounding order, additive/interdependent component, taxable base rule, reporting code. |
| RateVersion | tax_code, product classification scope, jurisdiction, rate_percent as DECIMAL, valid_from / valid_to, published_at, observed_at, status, predecessor/successor. |
| LegalSourceRevision | source authority, permanent URL, document/version ID, title, citation, retrieval timestamp, SHA-256, language, redistribution permission, reviewer. |
| RulePack | rule pack version, legal interpretation, place-of-supply logic, buyer classification, exemptions, reverse-charge logic, rounding, supported activities. |
| LegalEntityTaxProfile | tenant_id, seller_entity_id, establishment/registration IDs, nexus/obligation states, filing jurisdictions, effective dates, confidentiality class. |
| BuyerTaxEvidence | customer/entity ID, address evidence, tax ID verification response, exemption certificate scope, verification timestamp, expiry and permissible retention. |
| TaxQuote / TaxSnapshot | invoice draft ID, tax date, tax point rationale, line-level taxable basis, components, legal reason, provider/version ID, raw response hash, outcome. |
| ChangeApproval / Exception | proposed change, detector, source comparison, maker, checker, legal approval, test results, impacted documents, publication time, remediation link. |

## Bitemporal integrity rule

The service must support valid time (when the tax rule legally applies) and knowledge time (when Zoiko learned/published the rule). A retroactive authority notice must not delete or rewrite the earlier state of knowledge. Keep announced_at, published_at, valid_from, valid_to, observed_at, approved_at and activated_at separately. “Latest” is never sufficient to recreate a historical invoice.

| **DATABASE CONSTRAINTS** Prevent overlapping ACTIVE effective intervals for the same precise rate key and applicable scope; support exceptions only for legally cumulative components or expressly modeled competing regimes. Persist every adjustment as a new version, never UPDATE a historical tax snapshot in place. |
| --- |

# 08  Tax determination — deterministic calculation contract

## 8.1  Required ordered decision steps

01   Resolve tenant and issuing legal entity, tax registration/obligation, merchant-of-record status and country/establishment context.

02   Resolve transaction type, invoice/tax-point date, product/service tax code, fulfillment and supply locations, source of address evidence.

03   Resolve customer B2B/B2C status, validated IDs, applicable exemptions/certificates, transaction threshold status and buyer relationship.

04   Select explicitly approved tax engine per entity + jurisdiction + class; check provider coverage and effective version before quote.

05   Apply place-of-supply, taxability, zero/reverse-charge, sourcing and combined-component rules; calculate on correct taxable bases.

06   Apply inclusive/exclusive price treatment, discount and shipping allocation, currency precision and jurisdiction-specific rounding.

07   Persist quote, component lines, source/legal references, unique idempotency key, calculation timestamp, expiry and result state.

08   Before invoice issue, revalidate material changes and commit with invoice lifecycle using outbox/saga compensation as necessary.

## 8.2  Status model and stop conditions

Recommended quote states: DRAFT → QUOTED → VALIDATED → COMMITTED; exceptions: NEEDS_EVIDENCE, UNSUPPORTED, STALE, PROVIDER_UNAVAILABLE, REVIEW_REQUIRED, EXPIRED, VOIDED. Tax results must expose an explicit taxable outcome: STANDARD, REDUCED, ZERO_RATED, EXEMPT, REVERSE_CHARGE, OUT_OF_SCOPE, NON_TAXABLE_BY_RULE; NOT_DETERMINED is a separate error state.

Fail closed for any unknown product classification, unresolved buyer/seller jurisdiction, inconsistent registration fact, missing rate data, expired exemption evidence, provider contradiction, stale pack, unknown tax date or unsupported tax complexity. Business-critical continuity may save a DRAFT and send to the tax exception workbench; issuance is blocked until resolved.

## 8.3  Audit-level worked examples (not legal conclusions)

| **SCENARIO** | **EXPECTED ENGINE BEHAVIOR** |
| --- | --- |
| UK taxable domestic service — illustrative £100 net, standard VAT | Verified UK rate 20% yields £20 tax / £120 gross if transaction meets standard-rate criteria; store date and classification. [S11] |
| Canada: Ontario vs British Columbia delivery | Do not use a single Canadian “GST rate”: determine place of supply and independently applicable provincial components; CRA lists Ontario 13% HST and BC GST plus PST regime. [S12] |
| New York delivery into an overlapping district | Use validated delivery address and proper state/local jurisdiction; ZIP code-only may not establish correct tax area. [S13] |
| EU cross-border B2B service | Validate required facts and rules; do not apply 0% merely because a VAT ID string is present. [S9] |
| Earlier invoice corrected after a later rate change | Original invoice retains its committed quote; calculate credit note/adjustment under applicable historical correction and tax-point rules. |

# 09  Proposed component architecture and API contracts

| **PLATFORM FLOW** Price/Contract/Usage → Draft charge → Tax Context Builder → Tax Orchestrator → (Approved native rule pack OR licensed provider) → Normalized quote + evidence → Invoice approval/issue → Immutable tax snapshot → Credits / reporting / reconciliation. |
| --- |

| **SERVICE / BOUNDARY** | **RESPONSIBILITY** |
| --- | --- |
| Tax Reference Registry | Authority sources, tax types, rate versions, legal links and bounded API for approved reference queries. |
| Source Ingestion & Change Monitor | Official feeds and monitored publications; ingestion staging, validation and approval queue. No direct write to active production tables. |
| Tax Policy & Availability Registry | Market-level supported classes, provider order, approvals, legal interpretations, licensing and allowed availability. |
| Tax Context Builder | Seller entity, customer evidence, classified lines, dates, currency, addresses, price semantics; no duplicate customer master. |
| Tax Determination Orchestrator | Deterministic routing, idempotent quote, normalized data, version pinning, timeout and unknown handling. |
| Provider Adapters | Stripe Tax / Avalara / Vertex / other evaluated providers via a standard interface; adapters isolated from invoice data stores. |
| Invoice & Credit Domain | Only the billing domain issues/finalizes/adjusts invoices; it persists locked tax snapshots and produces journal/export events. |
| Tax Control Center (UX) | Reference browser, entity obligations, exceptions, provider health, rate revisions and approvals. |
| Audit/Evidence Vault | Read-only snapshots, source hashes, legal citations, inputs, output, approvals and corrections with tenant/region policy. |

## 9.1  Minimal API surface

•  GET /v1/tax/jurisdictions?country=… — reference discovery with support and source-freshness status.

•  GET /v1/tax/rates?jurisdiction_id=…&tax_code=…&as_of=… — reference lookup only; never “amount owed” determination.

•  POST /v1/tax/quotes — versioned quotation with seller_entity_id, lines, customer evidence pointers, delivery/billing addresses, tax_date, currency and pricing_mode.

•  GET /v1/tax/quotes/{quote_id} — normalized components, status, provider/source versions, expiry and explainability.

•  POST /v1/tax/quotes/{quote_id}/commit — invoked only by authorized invoice issue domain, idempotent and reconciled with provider.

•  POST /v1/tax/documents/{id}/void and /adjust — authorized correction lifecycle, explicit original-document reference.

•  GET /v1/tax/source-revisions/{id} — privileged evidence lookup; no customer tax ID or invoice data on public registry endpoints.

## 9.2  Interface contract requirements

Use immutable client request ID, request hash, tenant/entity authentication, documented versioned taxonomy, UTC timestamps plus local legal tax date, supported geographic precision, structured error codes, per-line tax components, explanation codes, provider correlation ID, deadline and circuit breaker. A quote cannot be committed with altered lines, entity, address, tax date or currency without recalculation. Never retry a timed-out provider COMMIT blindly; first reconcile its remote state.

## 9.3  External provider transaction lifecycle

Separate non-binding estimate from legally committed tax transaction. Use a transactional outbox / state machine for invoice issue and external commit, with idempotency and compensation for orphan external tax documents. If the remote provider succeeds while invoice issuance fails, reconciliation must detect and void/reverse the remote artifact when lawful. Supplier SLAs and response storage rights are a procurement prerequisite.

# 10  Source-change monitoring, verification and publishing

## 10.1  Change pipeline

01   Detect: subscribe to official updates, licensed feeds and scheduled checks; record publication timestamp and raw evidence.

02   Stage: parse and normalize, retaining the untouched raw document and prior published active version.

03   Diff: identify jurisdiction, tax type, product scope, new rate, effective dates, dependencies and transitional exceptions.

04   Validate: machine checks for malformed IDs, gaps/overlaps, rate bounds, boundary geography and conflicted source revisions.

05   Review: independent tax reviewer + finance reviewer approve legal meaning and supplier obligations; third specialist on contradictions.

06   Test: run golden cases, historical regression, multi-entity cases, boundary changes and shadow compare against current engine.

07   Publish: sign/version the rule pack, schedule activation for legal effective time and update the market availability registry.

08   Monitor: reconcile live invoices, alert anomalies and offer targeted remediation without silent historical mutation.

## 10.2  Risk-based review cadence — proposed internal SLA, not a regulatory mandate

| **SOURCE / MARKET RISK** | **TARGET MONITORING / CONTROL** |
| --- | --- |
| High volatility: US city/district rates, changing GST schedules | At least daily change detection where feasible; pre-effective-date checks; explicit quarterly boundary datasets where published. |
| Established national VAT/GST official feeds | Daily/weekly detection as source permits; 30-day formal validation and immediately on official alert. |
| Legal amendments / imminent effective changes | Event-driven high-priority ticket, named owner, effective-time release plan and retroactivity test. |
| Inactive or research-only jurisdictions | Quarterly revalidation or documented jurisdiction-specific policy; display “not cleared for billing”. |
| Provider service/contract change | 24×7 operational monitoring, provider notice handling, SLA/circuit-breaker alerting and vendor coverage recheck. |

Proposed engineering SLOs are internal targets to be approved: no critical unverified rate reaches production; 100% production tax decisions contain traceable version/evidence; 100% unknown outcomes are explicit exceptions; all changes have two-party approval; market coverage remains disabled until golden tests pass.

## 10.3  Retroactive changes and emergency rollback

A legal change announced today may apply yesterday or next month. Rebuild affected transaction sets in analysis mode, produce discrepancy reports, decide lawful adjustments/credits and communicate to affected tenants. Rollback must restore the prior approved rule-pack pointer, not delete newly detected evidence or reopen committed invoices automatically.

# 11  Frontend and user experience specification

| **UI DESTINATION** | **REQUIRED CONTENT / BEHAVIOR** |
| --- | --- |
| Settings → Taxes → Overview | Seller entity switcher; active tax mode, supported jurisdictions, registration status, exceptions and last refresh with provenance. |
| Taxes → Jurisdictions & Rates | Country/subnational explorer; status, tax type, product scope, from/to dates, official source, reviewed-by and “reference only” badge. |
| Taxes → Entity Registrations | Registration/nexus, seller establishments, certificate references, verification expiries; private and entity-scoped. |
| Taxes → Product Classification | Map SKU/service to tax code with review workflow, ownership, change history and bulk impact preview. |
| Taxes → Provider Connections | Scoped provider credentials via secret vault, health, permissions, regional coverage, test connection and safe mode selection. |
| Taxes → Change Review | Old/new comparison, effective date, authority citation, conflict alerts, impacted draft invoices, approvals and audit. |
| Taxes → Exceptions | Specific reason to stop issuance, missing fields, responsible owner, resolution and re-quote controls. |
| Invoice editor/approval | Net, tax component-by-component, gross, tax date, legal treatment, quote freshness, source/engine label and issue-blocking warnings. |
| Invoice/credit-note detail | Immutable snapshot, original rule/rate, zero/exempt justification, adjustment chain and printable support evidence. |

## 11.1  Interaction and accessibility rules

•  Do not force every customer through a global rate catalogue; default to their legal entity and enabled jurisdictions.

•  Use progressive disclosure: ordinary invoicing displays tax result + explanation; complex details are accessible on demand.

•  Allow side-by-side rate revision review; visualize future effective changes but do not imply a draft has the final tax result.

•  Never use color as the only meaning of stale, blocked, approved or provider-offline status; meet WCAG 2.2 AA interaction goals.

•  Do not expose tenant tax IDs or invoice line data in global administrative views or unauthenticated source browsers.

# 12  Security, privacy, operational risk and commercial controls

## 12.1  Tenant isolation and privileged administration

Global tax-law reference records may be shared; tenant account, registration, invoice, exemption, tax ID and obligation records must be logically and cryptographically protected according to tenant/entity access policies. Platform super administrators do not have standing read access to tenants’ tax data. Exceptional support access is JIT, approved by an appropriate tenant-side authority, purpose- and time-limited, with MFA, recording/audit and revocation. This reflects Zoiko Billing’s existing tenant-privacy management policy.

## 12.2  Safety and control register

| **RISK / FAILURE** | **MANDATORY MITIGATION** |
| --- | --- |
| Unlicensed use of official datasets | Legal terms and permitted reuse review; stop ingestion on restriction breach. |
| Wrong jurisdiction or location | High-quality validated address and boundary resolution; stop ambiguous district determination. |
| Stale rates or wrong tax date | Effective-dated approved versions, pre-issue freshness checks and quarantine states. |
| Wrong exemption or reverse charge | Evidence/expiry checks, explicit legal reason and no automatic 0% default. |
| Vendor outage or stale quote | Circuit breaker, error reason, draft-only hold, provider state reconciliation; no unapproved silent fallback. |
| Tenant admin cross-access | RBAC + ABAC + entity scope, row-level controls, secrets isolation, redacted logs, JIT support. |
| Incorrect GL/reporting amounts | Separate net revenue, tax liability and gross receivable; reconcile by component, currency, credit chain. |
| AI hallucination in rate update | AI can propose; deterministic validation and authorized human approval publish. |
| Price plan artificially weakens compliance | Coverage/entitlements restrict advanced functionality, never suppress safety checks or invent zero tax. |

## 12.3  Finance/accounting treatment

Every posted invoice should reconcile: gross receivable = net consideration + tax charged + other separately characterized charge components, subject to lawful inclusive pricing and rounding. Tax liability reporting must segregate tax types, legal entities, jurisdictions, tax dates, realized and unrealized transactions, credits and FX. Withheld tax, reverse-charge accounting and seller tax remittance are NOT the same as a customer-facing sales-tax line. Tax handling must be separately validated against each tenant’s accounting policy and ERP mapping.

# 13  Engineering acceptance tests and release gates

## 13.1  Falsifiable QA test catalogue

| **ID** | **MINIMUM TEST / EXPECTED RESULT** |
| --- | --- |
| T01 | A missing rate or unresolved address returns NOT_DETERMINED; production invoice issue fails; never 0%. |
| T02 | Overlapping rules with same key are rejected unless modeled as legally cumulative components. |
| T03 | Effective-date boundary exactly before/after midnight applies the correct jurisdiction-local legal date. |
| T04 | Retroactively published source creates a new knowledge revision; historical issued invoice remains unchanged. |
| T05 | UK standard-rate scenario agrees with official reference for qualifying transaction and preserves rate/source version. |
| T06 | Canada Ontario/BC scenario correctly distinguishes GST/HST/PST/places of supply. |
| T07 | US same ZIP, different district boundary resolves to appropriate authority or blocks if ambiguous. |
| T08 | EU B2B tax ID unavailable/invalid does not automatically result in 0%; appropriate validated treatment required. |
| T09 | Inclusive/exclusive, discount allocation, multi-line rounding and credit note balances reconcile to cent precision. |
| T10 | Provider timeout after remote success does not duplicate commit; reconciliation resolves uncertain transaction. |
| T11 | Source ingestion conflict remains unpublished and triggers reviewer escalation; previous approved pack retained. |
| T12 | Disabled tax jurisdiction cannot be activated merely through UI toggle, currency or tenant plan upgrade. |
| T13 | Unapproved global support user cannot view tenant tax IDs, invoice tax lines or exemption evidence. |
| T14 | Expired exception/registration/certificate triggers review and correct issue block. |
| T15 | Credit note references original calculation; if new rules apply to corrections, lawful policy determines outcome. |
| T16 | Source license revocation freezes affected feed and routes decisions to approved alternative without false compliance claim. |
| T17 | Timezone/DST and leap-date cases preserve valid-time and transaction date correctly. |
| T18 | Negative amounts/refunds preserve charge direction, tax treatment and reconciliation. |
| T19 | Tax code mapping changes invalidate stale quotes and force recalculation before issue. |
| T20 | High-volume batch simulations preserve tenant isolation, idempotency and deterministic line-level evidence. |

## 13.2  Market launch gates — all must pass

01   Legal authority and usage-rights mapped for each source, rate type and supported product class.

02   Approved source provenance, freshness policy and effective-dated history.

03   Jurisdiction resolution, registered seller obligation and product/buyer determination tested.

04   Golden tests signed off by Tax/Finance and QA; no critical correctness or tenancy defects.

05   Provider contracts, SLAs, failure/rollback process and reconciliations validated where external provider used.

06   UI explains unsupported/stale states; audit evidence is exportable under authorized controls.

07   Jurisdiction availability registry updated ONLY for successfully approved coverage and visible to Sales/Support.

# 14  Delivery roadmap, staffing and ownership

| **PHASE** | **DELIVERABLE / EXIT CRITERION** | **RECOMMENDED OWNER** |
| --- | --- | --- |
| 0 — foundation (0–3 weeks) | Approve taxonomy, service boundary, provenance schema, source licenses, core UX, sample legal-entity facts and 20 golden cases. | CTO + Product + Tax lead + Data architect |
| 1 — reference registry (weeks 4–7) | Ingest legally permissible UK/EU reference material, ATO, CRA and selected US official datasets; immutable staging and reviewer workflow. No global production-calculation claim. | Data engineering + Tax research + Security |
| 2 — bounded determination (weeks 8–12) | Pilot approved UK/Australia simple cases and specialist-provider US/Canada complex cases; quote → invoice → credit and failure recovery tested. | Backend + Integrations + Finance + QA |
| 3 — controlled expansion (post-gate) | Increase supported categories, jurisdictions, entity obligations, e-invoicing interfaces and operational monitoring only when per-market gate passes. | Tax product owner + Regional reviewers + SRE |

Timings are proposed planning targets, not delivery commitments. Tax legal review, provider contracting and approved integration access may extend the schedule. Do not build a country-by-country hand-curated rate service across all countries before validating the underlying source and determination model.

## 14.1  RACI and sign-off model

| **WORKSTREAM** | **ACCOUNTABLE** | **MUST APPROVE** |
| --- | --- | --- |
| Tax reference source and legal applicability | Global Head of Tax / designated qualified tax counsel | Tax reviewer + independent Finance controller |
| Canonical schemas, APIs and engine design | Global CTO / Solutions Architect | Security architecture + backend lead |
| Locality resolution and vendor contracts | Tax integrations owner | Procurement/Legal + provider owner |
| Source change publication | Tax compliance operations lead | Two-person review + release manager |
| Financial posting, credits, reconciliation | Finance systems owner | Accounting control owner + QA |
| Market enablement / claims | Product/Commercial director | Tax/Legal sign-off + QA and Security |

# 15  Critical review: refinements incorporated into final architecture

| **INITIAL TEMPTATION** | **IDENTIFIED DEFECT** | **FINAL REFINEMENT** |
| --- | --- | --- |
| Collect every country’s standard rate | Gives false assurance and misses product, location and obligation rules. | Global registry first; determination and support separately certified. |
| Scrape all government sites nightly | No universal API; terms, access, legal effect and effective-date ambiguity. | Source license + ranked authority + approved ingestion methods. |
| Make the newest rate overwrite the old | Destroys traceability and causes invoice discrepancies. | Immutable bitemporal rate and policy versions with signed evidence. |
| If tax provider fails, use last known/zero | Can produce unlawful undercollection and silent errors. | Fail closed; draft allowed; certified alternative only under explicit scoped approval. |
| Use postcode/ZIP alone | District boundaries, PO boxes and special tax zones can disagree. | Address/boundary confidence and explicit unresolved state. |
| Use one tax registration for each tenant | Legal entity liability and nexus are not group-wide by default. | Entity-specific registrations, source and tax profiles. |
| Automate legal interpretation using AI | Legal source language, exceptions and transition rules are contextual. | AI detection only; qualified human approval of production rules. |
| Claim globally compliant at launch | Country availability and vendor support vary. | Public capability registry with supported/limited/unsupported states. |

# 16  Approved response to send to the engineering team

| **ENGINEERING RESPONSE — MANAGEMENT DIRECTION** YES: design a centralized, globally extensible tax-rate and legal-source repository for Zoiko Billing Standalone. NO: do not implement an unrestricted worldwide automatic tax engine solely from a table of government tax rates. |
| --- |

**Engineering team,** the proposed centralized tax system is approved in principle as a controlled part of Zoiko Billing’s tax architecture. The implementation must distinguish (1) reference rates and authoritative legal sources, (2) rules that determine which tax applies to a specific invoice and (3) third-party tax integrations for complex jurisdictions.

Please build the Global Tax Reference Registry with country/subnational hierarchy, tax type, applicable category, effective dates, historical rates, source citations, evidence, review status and change approval. Use government data where permitted and verified, and do not assume every authority offers an open API or reusable dataset.

Zoiko Billing must determine tax by issuing legal entity, registered obligation, customer, product/service classification, supply location, tax date, exemption evidence, invoice pricing mode and applicable legal rules. Integrate specialist providers such as Avalara, Vertex or an otherwise approved engine where maintaining full native legal rules would be unsafe or commercially inefficient. Keep the provider interface independent of Zoiko Billing’s payment processor.

Do not publish unverified or expired rates for automatic billing, and do not convert missing data into zero tax. Preserve complete invoice-level tax snapshots and implement approved credit/adjustment workflows rather than modifying issued invoices. Tenant tax records and financial data remain private from default platform-super-admin access.

Start by delivering: (A) data model and architecture diagram; (B) source registry and ingestion proposal; (C) tax-orchestration API design; (D) jurisdiction activation matrix; (E) UX/wireframe for Tax Settings, Jurisdictions, Change Review and Exceptions; and (F) test evidence for the 20 QA scenarios above. The first production jurisdictions must be selected and approved individually; “global tax compliance” is not an acceptable launch claim without supporting evidence.

**Final decision:** proceed with a phased global reference architecture and risk-managed tax determination service; only release tax calculation by jurisdiction and transaction scope following Tax, Finance, Security and QA sign-off.

# 17  Source register and source-quality notes

Sources checked 03 November 2026. Vendor references are product documentation, not tax-law authority. Official references may themselves be explanatory/non-binding; always verify legal effect in the governing jurisdiction. URLs are included for engineering research and review, not a blanket license to republish full datasets.

**[S1] Zoiko Billing — official product homepage   **[Open verified source](https://www.zoikobilling.com/)

**[S2] Zoiko Billing — Charges and Adjustments   **[Open verified source](https://www.zoikobilling.com/charges-and-adjustments)

**[S3] Zoiko Billing — About / standalone and connected model   **[Open verified source](https://www.zoikobilling.com/about)

**[S4] Stripe — Stripe Tax product and Stripe tax calculation guidance   **[Open verified source](https://stripe.com/tax)

**[S5] Zuora — configurable tax apps and supported vendors   **[Open verified source](https://docs.zuora.com/en/zuora-billing/set-up-zuora-billing/apply-taxes/configurable-tax-apps/overview-of-tax-apps)

**[S6] Chargebee — configuring taxes / manual and provider modes   **[Open verified source](https://www.chargebee.com/docs/billing/2.0/taxes/tax)

**[S7] Recurly — taxes and Avalara/Vertex integration model   **[Open verified source](https://docs.recurly.com/recurly-subscriptions/docs/tax)

**[S8] Paddle — Merchant of Record tax treatment   **[Open verified source](https://www.paddle.com/help/sell/tax/how-paddle-handles-vat-on-your-behalf)

**[S9] European Commission — VAT rates and national choices   **[Open verified source](https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/vat-rates_en)

**[S10] European Commission — Taxes in Europe Database; non-binding warning and service access   **[Open verified source](https://ec.europa.eu/taxation_customs/tedb/index.html)

**[S11] HMRC — VAT rates for goods and services (updated 10 July 2026)   **[Open verified source](https://www.gov.uk/guidance/vat-rates-on-different-goods-and-services)

**[S12] Canada Revenue Agency — Charge and collect GST/HST, provinces   **[Open verified source](https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses/charge-collect-which-rate.html)

**[S13] New York Tax — sales tax rates and address jurisdiction lookup   **[Open verified source](https://www.tax.state.ny.us/bus/st/rates.htm)

**[S14] Washington Department of Revenue — sales tax jurisdiction boundary data   **[Open verified source](https://dor.wa.gov/taxes-rates/sales-tax-jurisdiction-boundaries)

**[S15] Texas Comptroller — local sales and use tax   **[Open verified source](https://comptroller.texas.gov/taxes/sales/faq/local.php)

**[S16] Australian Taxation Office — GST fundamentals   **[Open verified source](https://www.ato.gov.au/api/public/content/0-1e92db95-a75c-4f4e-a3d4-39f43b1a3b25)

**[S17] Zoiko Billing public brand image / announcement, 25 August 2026   **[Open verified source](https://www.issuewire.com/zoiko-billing-enters-commercial-mode-as-global-billing-and-invoicing-platform-for-modern-businesses-1874493498164499)

**[S18] CBIC Government of India — GST goods and services rates   **[Open verified source](https://cbic-gst.gov.in/hindi/gst-goods-services-rates.html)

# 18  Final decision record and implementation prohibitions

•  Architecture decision: APPROVE IN PRINCIPLE, subject to per-jurisdiction activation and management sign-off.

•  No standalone “All Countries Live” switch; coverage is evidence-based and transaction-class-specific.

•  No rates without legal source, effective interval, evidence status, owner and immutable provenance.

•  No reliance on AI-only source collection or tax rule approval.

•  No historical invoice rewriting or blind provider retries.

•  No default super-admin access to confidential tenant tax or financial data.

•  No marketing of a universal compliant global tax engine before proven country-by-country validation.

This specification does not constitute tax or legal advice for any seller; country-specific implementation remains subject to governing law, professional review, customer facts, signed vendor agreements and availability clearance.

**END OF CONTROLLED ENGINEERING HANDOFF**

CONFIDENTIAL • ZB-TAX-ARCH-001 • 03 NOV 2026  |
