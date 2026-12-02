**ZOIKO BILLING   /   ENGINEERING ASSURANCE**

DOCUMENT 03  /  01

# Global jurisdiction certification, financial assurance & production release

Executable Engineering Playbook  |  December 1, 2026

| **CONTROL** | **DETAIL** |
| --- | --- |
| **Reference** | ZB-TAX-CERT-003 • Version 1.0 • Document 03 of 03 |
| **Status** | Issued for review; no live activation authority |
| **Parent documents** | 01: ZB-TAX-CL-001 V2.0; 02: ZB-TAX-IMP-002 V1.0 |
| **Audience** | Engineering, QA, Tax, Finance, Security, Legal, Procurement, SRE, Support and CTO |
| **Scope** | Standalone multi-tenant global billing; payments, tax, statutory issuance and financial controls |

## The decision this playbook controls

A market is not ready merely because a tax rate appears in the UI, a payment succeeds in a sandbox, or code has been merged. Release only the specific legal seller, jurisdiction, supply scenario and capability for which every applicable gate is evidenced. Global account availability is distinct from transactional availability.

## How to use this document

| **Pages** | **Deliverable** |
| --- | --- |
| **2–3** | Activation register; eight gate decisions; dependency ownership |
| **4** | Evidence protocol and approved golden fixtures |
| **5–8** | 42 parent test IDs, independently verifiable outcomes |
| **9** | Financial reconciliation and exception control |
| **10** | Resilience, security and pilot release procedures |
| **11** | Monitoring, suspension, rollback and corrective actions |
| **12** | Final sign-off, critical review and source register |

Control: read Documents 01 and 02 first. Reuse their existing contracts, flags and services. This document adds execution and assurance, not new architecture. Proposed numeric operating thresholds require owner approval. All test results and approvals remain OPEN until evidence is supplied.

DOCUMENT 03  /  02

# Activation register & market sequencing

Create one controlled record per release scope, not one blanket country approval.

Scope key = tenant/seller + establishment/registration + jurisdiction + supply and buyer scenario + tax route + currency/FX policy + payment model + document/reporting capability + pack/provider version. Bind to build and configuration versions. Record legal local effective time and UTC execution time. Separate Zoiko subscription sales from tenant sales.

| **Wave / scope** | **Required certification evidence** |
| --- | --- |
| **0 • Global shell** | Account/configuration/sandbox only where lawful. Tenant-managed invoicing requires independently certified scope; no implicit live tax or payment. |
| **1 • UK / Australia** | Each independent: legal seller, obligations, classifications, VAT/GST invoice fields, approved FX, exemptions, authority lookup evidence when needed; Connect separately gated. |
| **2 • US / Canada** | By seller, state/local or federal/provincial regime and scenario. Approved nexus/registration and sourcing; provider contract, company mapping, tax and settlement reconciliation. |
| **3 • EU / India** | EU member-state packs, cross-border B2B/B2C, OSS/local rules and invoicing. India PAN/GSTIN obligations, place of supply, exports, IRP mandate, statutory FX. Either may advance earlier if certified. |
| **4 • Other markets** | Inventory all countries/territories; prioritize demand, legal feasibility and local expertise. No market advertised as automated without evidence. |

## Required fields in each record

Scope ID; named owner; jurisdiction codes; seller and registration references (masked); allowed/excluded transaction types; collection responsibility; tax/FX versions; provider and account references; statutory capability; six flag decisions; test run IDs; G1–G8 approval references; effective interval; release ID; rollback owner; review/expiry date; exception links.

## Permitted state changes

INVENTORY → BUILD_READY → TESTED → CERTIFIED → PILOT_LIVE → LIVE. Any state may become BLOCKED; live scope may become SUSPENDED. Reopen approval on material change. These are proposed register labels, mapped to the existing OPEN/BLOCKED/IN_PROGRESS/TESTED/APPROVED/LIVE states in Document 01; do not build a second state machine.

All six existing capabilities default OFF in new scopes: PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING. Enable only approved routes; never silently switch tax authority. One tax engine per tax scope, and statutory issuance dependencies enforced before finalization.

DOCUMENT 03  /  03

# Eight mandatory release gates

Every applicable gate must pass. A signed N/A with rationale is permitted only for truly inapplicable requirements.

| **Gate / accountable signatory** | **Evidence to attach / hard stop** |
| --- | --- |
| **G1 • Legal** | Approved issuer, contracting entity, tenant terms, tax liability allocation, payment model, regional restrictions. Stop if seller or liability unresolved. |
| **G2 • Finance** | Verified seller registrations and effective dates, PSP/account ownership, chart mapping, tax liabilities, ledger and settlement proof. Stop for missing or inconsistent obligations. |
| **G3 • Tax Lead** | Signed effective pack and source record, classification, place of supply, FX, rounding, mandate scope and golden results. Stop for unsupported or unapproved legal treatment. |
| **G4 • Engineering + QA** | Build/config IDs, I01–I07 traceability, D01–D08 and all applicable P/T/S/R tests passing. QA independent of implementation author. Stop for untested critical paths. |
| **G5 • Security** | Tenant isolation, secrets, access, webhook integrity, data retention, dependency and threat assessment. Stop for isolation failure or unacceptable risk. |
| **G6 • Operations** | Finance reconciliation, alert tests, support, backup/restore, incident and scoped rollback rehearsal. Stop for unresolved monetary or fiscal discrepancies. |
| **G7 • Procurement** | Signed provider rights, coverage, environment/credentials, privacy, SLA and support; Legal/Security review. N/A only for no applicable vendor dependency. |
| **G8 • CTO + Release Manager** | Confirm all gate receipts, exact scope and artifact hashes; approve change ticket, pilot limits and release/rollback plan. Two-person execution and verification. |

## External dependency close-out

Map the nine parent questions to G1–G8: Stripe configuration/events (G2/G4/G5); CFO Tax Lead nomination (G3); provider contract (G7); seller registrations (G2); legal model (G1); India GSP/IRP (G3/G7); authority API accounts (G4/G5/G7 as applicable); FX policy (G2/G3); all sign-offs (G8). Record owner, due date, status, evidence and next action; escalate missing inputs, never invent credentials.

Release decision rule: any mandatory FAIL, BLOCKED, NOT RUN, expired approval or unresolved required dependency = NO-GO for that scope. Other scopes may proceed independently.

DOCUMENT 03  /  04

# Evidence protocol & fixture authoring

QA must prove the expected result was established independently of the code being tested.

## Step-by-step execution

1. Tax and Finance prepare signed golden cases from applicable law and independently calculated expected values. 2. QA pins the fixture set, build, config, pack, provider API version and clock. 3. Execute in isolated sandbox using synthetic entities and controlled provider test accounts. 4. Compare exact expected amounts, state transitions, authority evidence and negative outcomes. 5. Save redacted logs, screenshots, journal and external references; retest fixes and affected scopes. 6. Independent reviewer signs the result; link it to the gate.

| **Fixture fields** | **Example (synthetic; not a certified legal rate)** |
| --- | --- |
| **ID / scope / timestamp** | FX-GB-001 • demo seller • legal tax point T; pack demo-v1; GBP |
| **Inputs and source** | Net 100.00; approved fixture rate 20%; exclusive; no discount; registration/location evidence present |
| **Expected calculation** | Net 100.00 + tax 20.00 = gross 120.00; tax component 20.00; journal Dr AR 120.00 / Cr revenue 100.00 / Cr tax liability 20.00 |
| **Alternate inclusive** | Gross 120.00 inclusive; same fixture: net 100.00, tax 20.00; never add another 20.00 |
| **Negative variant** | Remove required evidence: REVIEW_REQUIRED; no final invoice, PSP charge, reportable write or journal. |
| **Receipt** | Build SHA, pack hash, fixture approval ID, run ID, UTC and legal time, expected/actual, outcome, redacted evidence links, QA/reviewer name and date. |

## Coverage and acceptance

Execute all applicable 42 parent scenarios on pages 5–8 and eight developer checks D01–D08. Expand each row into positive, boundary and negative cases for every applicable scope. Cover currencies/exponents, line vs document rounding, discount allocation, partial payments, recurring rate boundaries, historical corrections and provider outages. Test expected cents/minor units exactly; a provider difference is a reconciliation exception, not a rounding tolerance.

Result states: PASS, FAIL, BLOCKED, NOT RUN, N/A (signed rationale). Attach a defect ID for any failure. Re-run after changes to relevant code, configuration, rate packs, PSP model or authority API; preserve previous receipts. Mocks prove behavior only; real sandbox provider evidence is mandatory for applicable integrations.

Never include raw credentials, full payment card data, taxpayer identifiers, or unrelated tenant data in test artifacts. Apply approved retention and access policies.

DOCUMENT 03  /  05

# Acceptance matrix A — payments

Parent P01–P14 preserved. For each case, save the invoice, processor account/object, event and journal references as applicable.

| **ID** | **Execute this test** | **Pass condition** |
| --- | --- | --- |
| **P01** | OAuth if retained: invalid state and replay. | Both rejected; no account linked. If no OAuth, document N/A. |
| **P02** | Return from hosted onboarding with incomplete requirements. | Not ready; no charge until approved capabilities/account state. |
| **P03** | Attempt to link account already assigned to another seller. | Unauthorized mapping rejected; no data disclosed. |
| **P04** | Use test credentials or event in live route. | Rejected; no live mutations. |
| **P05** | Disconnect/deauthorize or lose charge capability. | New charges stop; history and corrections remain available. |
| **P06** | Send altered body or wrong webhook signature. | Non-success rejection; no event processing or journal. |
| **P07** | Replay same event and distinct events for same payment. | One allocation and journal effect; duplicate receipt recorded. |
| **P08** | Deliver old event after newer success. | Retrieve authoritative state as needed; no regression or duplicate effect. |
| **P09** | Delayed method: completed checkout then async failure. | Not marked paid; AR outstanding; failure visible. |
| **P10** | Trigger real connected-account sandbox event. | Correct account/environment and mapped seller; raw signature verified. |
| **P11** | Partial payment, then overpayment. | Exact allocation; excess recorded in approved unapplied balance flow, no negative AR error. |
| **P12** | Partial refund and dispute open/close. | Independent refund/credit-note/dispute states; matched journal/processor records. |
| **P13** | Processor fee and payout including settlement timing. | Balance transaction and payout reconcile; no fee double count. |
| **P14** | Enable Zoiko invoice tax and attempt PSP automatic tax. | One authoritative tax result and invoice; amount matches frozen quote; no duplicate tax. |

D04 covers P01–P14; D01/D03 also cover mapping and effectively-once posting. Use the actual Stripe Accounts v1/v2 model and event subscriptions. A browser redirect is never payment proof. [1]

DOCUMENT 03  /  06

# Acceptance matrix B — tax facts & rules

Parent T01–T10 preserved. These are scenario families: Tax Lead approves each local expected result.

| **ID** | **Execute this test** | **Pass condition** |
| --- | --- | --- |
| **T01** | UK approved standard/reduced/exempt and inclusive/exclusive cases; cross-border contrast. | Exact signed amounts, reason and invoice disclosures; no unsupported default. |
| **T02** | Australia GST registration and GST-free/input-taxed scenarios; lookup unavailable. | Approved treatment at tax point; unknown status held when material. |
| **T03** | VIES valid, invalid and unavailable responses. | Distinct states; B2B relief only with required supporting facts; no forced zero. |
| **T04** | US seller with/without obligation; local address ambiguity; taxable/exempt product. | Exact approved provider results; ambiguity held; no unauthorized collection. |
| **T05** | Canada federal/provincial regimes and registrations; compound tax where applicable. | Correct tax components and bases by approved jurisdiction; no uniform rate. |
| **T06** | Freeze time immediately before, at and after effective-rate boundary. | Correct immutable pack version by legal tax point; no early rule application. |
| **T07** | Propose overlapping equal-precedence rules; author self-approves. | Conflict and self-approval rejected; active rules unchanged. |
| **T08** | Remove applicable pack, expire rule or required FX. | REVIEW_REQUIRED/blocked; no zero, stale or hidden fallback. |
| **T09** | Renew subscription across effective change or changed customer facts. | Re-resolves legal facts; old invoice unchanged; new quote reflects current rule. |
| **T10** | Change material inputs or approved pack after quote; attempt finalize stale revision. | Reject stale quote; recalculate and request confirmation if amount changes. |

## Provider-specific proof (D05)

For each approved AvaTax seller/company mapping, test estimate, record/commit at approved legal event, retrieval after lost response, correction/refund and report export. Confirm no estimate accidentally becomes a reportable transaction; no duplicate reportable records. Contract and API scope must match the scenario. [2]

Additional local tests: reverse charge, exemption certificates, zero-rated vs exempt vs no obligation, registration start/end, tax-on-tax, discount/rounding, subscription and credit notes. Link to D02, D03, D05 and D07 as applicable.

DOCUMENT 03  /  07

# Acceptance matrix C — India, FX & corrections

Parent T11–T20 preserved. Do not treat example GST rates or turnover values as certification.

| **ID** | **Execute this test** | **Pass condition** |
| --- | --- | --- |
| **T11** | Approved domestic intra-state, inter-state and UTGST fixtures. | Exact components and total under approved place-of-supply rules. |
| **T12** | Export/SEZ fixture with and without required evidence. | Relief only where qualified; otherwise hold or use approved alternative. |
| **T13** | PAN turnover threshold boundaries, exemptions, B2B/B2C and doc types. | Mandate decision matches signed current law; covered documents require IRP. |
| **T14** | IRP accepts document, network response lost; worker restarts. | Retrieve by approved reference; validate signed response and recover one IRN. |
| **T15** | IRP rejects mandatory document; deadline exceeded; QR verification fails. | No final legal issue/payment request as applicable; visible escalation and lawful correction route. |
| **T16** | India goods vs services and permitted currency conversion methods. | Correct approved statutory source/date/method for each supply class; traceable quote. |
| **T17** | Required FX missing, stale or unavailable on holiday. | Only approved fallback method; otherwise hold; display FX not substituted. |
| **T18** | Reverse conversion, nonstandard exponent and rounding residual. | Correct direction, exact amounts, deterministic allocation, no float drift. |
| **T19** | Credit note after rate change; partial correction and PSP refund. | Lawful original/correction basis per signed rule; balanced linked journal; refund separate. |
| **T20** | Re-render and replay historical invoice after rule/FX/provider update. | Original fiscal snapshot and amounts identical; no historical repricing. |

## India evidence package

Tax Lead signs mandate/exemptions, document classes, GSTIN and PAN applicability, reporting/cancellation windows, QR verification and statutory FX. GSP/IRP test must include successful registration, retrieval, rejection and approved cancellation/correction paths. Preserve masked acknowledgement, IRN, signed QR verification and event history. Confirm actual law and provider entitlement at release. [3]

For other statutory document markets, replicate the same legal-issue versus provider-acknowledgement distinction. G3 and G7 cannot pass from a generic country-level feature flag.

DOCUMENT 03  /  08

# Acceptance matrix D — security & release

Parent S01–S05 and R01–R03 preserved. Developer checks D01–D08 must also be traced.

| **ID** | **Execute this test** | **Pass condition** |
| --- | --- | --- |
| **S01** | Cross-tenant seller/ID substitution through API, exports, cache, object storage and worker jobs. | Denied everywhere; no leakage, mutation or cross-seller journal. |
| **S02** | Generic Super Admin reads tenant invoice/customer info; approved temporary access then expiry. | Default deny; authorized, least privilege, audited time-bound access only; expiry enforced. |
| **S03** | Search logs, traces, exports, CI artifacts and error messages for secrets/PII. | No unauthorized disclosure; vault permissions, rotation and redaction verified. |
| **S04** | Simulate provider timeout, invalid payload, unavailable tax authority. | Hold affected scope; circuit breaker; no assumed zero, manual or provider fallback. |
| **S05** | Restore backup with invoice/ledger/outbox/dedupe data; replay events. | Integrity and balances match; no duplicate fiscal/financial record; approved recovery objectives met. |
| **R01** | Activate one approved scope; attempt adjacent seller/market/scenario. | Only approved scope enabled; unauthorized flags denied. |
| **R02** | Suspend live affected scope while existing invoice correction/reporting remains needed. | New unsafe activity stops; historical evidence and lawful corrections remain accessible. |
| **R03** | Provider write accepted, local worker crashes, pending job recovered. | Retrieve before retry; one fiscal record and financial effect; clear exception resolution. |

## Developer check linkage

| **Doc 02 check** | **Parent coverage / additional evidence** |
| --- | --- |
| **D01 / D02** | S01, T01–T10; migration and fixture results |
| **D03 / D04** | P01–P14, T09–T10, T20, R03; concurrent finalize proof |
| **D05 / D06** | T04–T05, T11–T19, R03; provider lifecycle/IRP evidence |
| **D07 / D08** | T06–T08, S01–S05, R01–R03; accessible web/mobile flows and traces |

Additional mandatory checks where applicable: load/queue saturation, dependency vulnerability assessment, recovery rehearsal, keyboard/screen-reader and mobile workflows; attach exact scope and build evidence. No self-certified security exceptions.

DOCUMENT 03  /  09

# Financial assurance & reconciliation

Finance validates every pilot transaction, not just a successful API response.

| **Control layer** | **Matching rule / evidence** |
| --- | --- |
| **Invoice and tax** | Sum lines and component totals = final invoice; statutory reporting currency and FX snapshot; no duplicate fiscal number; legal correction links. |
| **AR and journal** | Per book/currency: debit = credit; opening AR + invoices − applied credits − payments ± approved adjustments = closing AR. Separate unapplied funds and disputes. |
| **Processor** | Account/environment + payment object + event + amount/currency; match actual charges/refunds/disputes to ledger allocations. Match fees to balance transactions. |
| **Settlement** | Opening processor clearing + actual receipts − refunds − fees − payouts ± other documented adjustments = closing clearing; separate settlement FX and timing. |
| **Tax provider / authority** | Match reportable records, committed/corrected amounts and status to local fiscal docs. Reconcile IRN/acknowledgement counts and required reporting deadlines. |
| **Reporting / Group boundary** | Reconcile seller liabilities to tax exports and GL by legal period/jurisdiction. Tenant invoice sales never posted as Zoiko revenue; platform fees separately mapped. |

## Worked reconciliation (illustrative GBP, no actual fee schedule)

Invoice £120.00: net £100.00, VAT £20.00. Issue Dr AR 120 / Cr revenue 100 / Cr VAT payable 20. Receipt Dr processor clearing 120 / Cr AR 120. Fee £3.00: Dr fee expense 3 / Cr clearing 3. Payout £117.00: Dr bank 117 / Cr clearing 117. AR and clearing = 0; VAT payable remains £20.00. A later credit/refund uses separate linked postings and authority corrections under signed policy.

## Daily reconciliation work queue

Use existing finance/operator surfaces. Classify mismatches: timing, duplicate, unmatched, amount/currency, missing authority receipt, incorrect seller or FX. Record exact expected/actual difference, source IDs, age, owner, disposition and approval. Never auto-write off a discrepancy or edit a posted document. Resolve unknown writes by retrieval; manual corrections require maker/checker and audit trail.

Pilot gate: zero unexplained monetary differences, zero duplicate effects, zero overdue required statutory acknowledgements, and no unbalanced journals. Legitimate timing differences must be itemized, owned and within approved settlement deadlines; they are not unexplained variances.

DOCUMENT 03  /  10

# Pilot execution & production cutover

Release Manager owns the change ticket. Finance, Tax, Security, QA and Operations must be available.

## Before the change window

1. Pin build digest, migration version, pack hash, provider model and flags. Run G1–G8 checks against the exact scope. 2. Verify approved pilot sellers and consent, lawful transactions, supported products, expected volumes and currency. 3. Agree pilot exposure cap, monitoring thresholds, incident contacts, statutory deadlines, RTO/RPO and stop conditions. 4. Rehearse restore and feature suspension in staging; protect pending provider requests. 5. Confirm production credentials through the vault; test live access only with approved non-mutating calls or lawful pilot transactions. No synthetic live fiscal documents.

## During deployment

| **Step** | **Action / exit condition** |
| --- | --- |
| **1 • Stage** | Deploy backward-compatible code/migrations with new scope flags OFF. Health and schema checks pass; posted invoice snapshots unchanged. |
| **2 • Verify** | Run scoped read-only probes; confirm webhook account/environment and provider mappings, rule/version checks, alert delivery, backup and worker readiness. |
| **3 • Activate** | Two-person approved config change for one scope; enable only needed capabilities in dependency order. Confirm neighboring scopes remain OFF. |
| **4 • First transaction** | Use authorized lawful pilot invoice/payment when applicable; verify quote → fiscal issue → PSP → journal → statutory record → reporting. Reconcile all IDs and amounts. |
| **5 • Observe** | Review queue, error rate, settlement and authority receipts. Stop immediately on hard trigger. Finance and Tax sign first-cycle evidence. |
| **6 • Expand** | Require approved observation window, pilot volume and full applicable reconciliation cycle; repeat gates for additional scopes or material changes. |

## Proposed initial pilot guardrails (approval required)

Start with 1–3 approved sellers per scope, a configured exposure cap signed by Finance, and at least seven calendar days of observation plus one completed settlement/reporting reconciliation cycle (whichever is later). Cover all required business scenarios in preproduction, not by manufacturing live invoices. The owner may tighten the limits; any expansion requires G8 decision. No fixed date is promised.

A pilot is production: all statutory obligations apply. UK and Australia can run independently; provider procurement and India preparation continue in parallel.

DOCUMENT 03  /  11

# Operational monitoring, suspension & rollback

Use existing observability and incident systems; no new dashboard is mandatory.

| **Signal / initial proposed trigger** | **Response / owner** |
| --- | --- |
| **Any cross-tenant disclosure, duplicate financial/fiscal effect, invalid legal issue, incorrect tax or unbalanced journal** | Immediate scoped suspension (or platform-wide if shared control affected); Security/Finance/Tax/CTO incident. Preserve evidence. |
| **Unknown provider write or required acknowledgement pending** | Hold affected document and retry only after retrieval; escalate after 5 minutes or earlier if statutory deadline/approved timeout requires. Ops + integration owner. |
| **Provider failure ****>**** 5% over 5 min with ≥20 calls, or 3 consecutive failures at low volume** | Open incident, circuit-break affected route; hold unsafe new transactions. SRE; approve threshold before pilot. |
| **Any unexplained reconciliation difference at daily close; backlog threatens statutory deadline** | Block expansion; Finance/Tax investigate; suspend affected scope when fiscal or payment integrity at risk. |
| **Pack expires, authoritative change overdue, required FX unavailable** | Block affected automation; Tax reviews impact, signs new pack and regression evidence. |
| **Recovery objective breach or event queue lag exceeds approved SLO** | SRE escalates; stop writes if integrity uncertain. Use approved recovery plan. |

## Rollback sequence

Declare incident and record affected scopes/time. Disable unsafe new actions without obstructing lawful refunds, credits, records or reporting. Pause affected mutating workers; continue safe ingestion into durable inbox where possible. Capture in-flight operation IDs, journal watermark, provider references and config. Retrieve uncertain remote outcomes before any replay. Roll back compatible code only when safe; never revert a lawful tax rule to an expired version. Restore only under approved disaster-recovery plan with reconciliation against external truth; never discard issued invoices.

Reopen only after root cause is fixed, affected invoices assessed by Tax/Finance, remedial documents issued lawfully, regressions rerun, all discrepancies cleared or explicitly accounted for, Security review where relevant, and CTO/Release Manager reauthorizes the scope. Preserve incident timeline and customer/regulator notification decisions.

All numeric triggers above are proposed operational defaults, not statutory limits or measured platform capability. Before release, owners approve exact SLOs, severity policy, RTO/RPO and notification deadlines; statutory deadlines always take precedence.

DOCUMENT 03  /  12

# Sign-off & final close-out

Complete in the existing release register; this blank form is not approval.

| **Approval / record** | **Evidence reference / named approver / date** |
| --- | --- |
| **Scope ID / release ID / build / pack** | OPEN — ____________________________ |
| **G1 Legal** | OPEN — ____________________________ |
| **G2 Finance** | OPEN — ____________________________ |
| **G3 Tax Lead** | OPEN — ____________________________ |
| **G4 Engineering + QA** | OPEN — ____________________________ |
| **G5 Security** | OPEN — ____________________________ |
| **G6 Operations** | OPEN — ____________________________ |
| **G7 Procurement (or signed N/A)** | OPEN — ____________________________ |
| **G8 CTO + Release Manager** | OPEN — ____________________________ |
| **Pilot limits / observation / reconciliation** | OPEN — ____________________________ |
| **Final decision (GO / NO-GO / SUSPEND)** | OPEN — ____________________________ |

## Critical review and final recommendations

The strongest release controls are evidence-linked scope approvals, independent expected results, exact financial reconciliation, provider recovery and restricted access. The playbook retains all 42 parent IDs and D01–D08, strengthens pilot and rollback controls, and avoids parallel services or dashboards. Do not commission further architecture documents unless a verified gap requires a targeted change. Deliver evidence, not another specification.

## Source and verification register

Internal baselines reviewed directly: ZB-TAX-CL-001 V2.0 and ZB-TAX-IMP-002 V1.0 (December 1, 2026). Parent benchmark and source registers remain applicable. Public interface references rechecked December 1, 2026:

[1] Stripe Connect webhooks — https://docs.stripe.com/connect/webhooks

[2] Avalara reportable transactions — https://developer.avalara.com/avatax/reportable-transactions/

[3] GSTN IRP mandate guidance — https://einvoice6.gst.gov.in/content/einvoice-mandate/

[4] HMRC VAT check v2 — https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-registered-companies-api/2.0

[5] ABN Lookup registration — https://abr.business.gov.au/Documentation/WebServiceRegistration

Limitations: no repository, actual account configuration, credentials, signed contracts, seller registrations, test results or named approvers inspected. No market is certified by this document. Current legal scope must be signed by qualified Tax/Legal owners. Proposed pilot and alert limits are unratified. Neutral navy/blue styling retained; official logo artwork not available.

CONFIDENTIAL  •  ZB-TAX-CERT-003  •  V1.0   |
