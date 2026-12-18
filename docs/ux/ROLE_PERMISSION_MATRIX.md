# Role permission matrix: guide vs backend vs UI (15 Dec 2026)

DRAFT for decision. **No permission has been changed.** Local, synthetic data only.

## How this was built (and its limits)

- **Guide:** `TAX_ROLES_GUIDE.md` and `TENANT_TAX_GUIDE.md` as they stand on `tax/p0-gaps`.
- **Backend:** every route in `backend/app` was parsed (968 routes, AST scan of `Depends(...)` on the route, the router and the function arguments), then the tax router, billing routers, Stripe, accounting export, user management and the services' own checks were read by hand. The gates that matter:
  - `get_current_org_admin` accepts **org_admin** (and super_admin).
  - `get_current_billing_admin` accepts **org_admin, billing_admin** (and super_admin). It is **not** "Billing Admin only": Org Admin always passes it. It guards about **290** routes.
  - `get_current_finance_approver` accepts **finance_approver only** (a Super Admin is refused).
  - `get_current_tenant_tax_approver` is a platform role (Super Admin), not a tenant role.
  - `require_tax_report_role`: org_admin, finance_approver. `get_tax_evidence_reader`: org_admin, billing_admin, finance_approver.
  - "Any tenant user" = routes behind only `get_current_user`/`get_organization_id`/`require_active_subscription`, so any of the four tenant roles passes.
  - Service-level separation of duties: a credit note, refund or write-off cannot be approved by the user who created it; tenant tax proposals cannot be decided by their proposer (`tenant_tax_service._assert_checker`).
- **UI:** sidebar flags in `BillingShell.jsx`, route guard `ProtectedRoute.jsx`, the helpers `canPropose` / `canDecide` / `isOrgAdmin` / `canReadTaxReports`, and what the 14 Dec walkthrough observed for the four tenant roles (`docs/ux/walkthrough.json`).
- **"Plain user":** the system has no separate plain tenant role. The read-only floor is **`auditor`**, so that is what this matrix calls a plain user. If you mean something else, say so.
- **Not covered:** the UI column for action buttons is complete for the tax governance screens, credit notes, refunds and write-offs (role constants read in code). For invoice, customer, product and payment screens it is based on the route guard and the code search; I did not click every button as every role. Where that matters it says "not role-gated in code".
- **Super Admin platform roles** (`tenant_tax_approver`, `tax_reviewer`, `tax_publisher`, `release_signatory`) are shown only where they touch a tenant action.

Legend: ✔ allowed / shown · ✘ refused / hidden · ⚠ mismatch (see column "Flags") · OA = Org Admin, BA = Billing Admin, FA = Finance Approver, PU = plain user (auditor).

## Part A. Billing Admin = Org Admin (backend), but the guide says they differ

| # | Action | Guide says | Backend: OA / BA / FA / PU | UI shows | Flag |
|---|---|---|---|---|---|
| A1 | Connect, sync, disconnect Stripe; create onboarding link; push refunds to Stripe; replay webhooks; run reconciliation (`/stripe/connect/*`, `/stripe/refunds/*/push`, `/stripe/webhooks/*/replay`; about 11 routes) | **Org Admin only** (TENANT guide, "Stripe") | ✔ / **✔** / ✘ / ✘ (`get_current_billing_admin`) | Menu item "Stripe" shown to **BA only** in Payments, to OA in the footer group; route guard then **refuses BA** (redirect) | ⚠ BA = OA in backend; UI menu and route guard disagree; guide disagrees with backend |
| A2 | Accounting export: download v1/v2, create batches, list batches, ZoikoSuite exceptions/reconciliation (9 routes) | **Org Admin only** (TENANT guide) | ✔ / **✔** / ✘ / ✘ | Footer entry for OA only; route guard refuses BA, FA, PU | ⚠ BA = OA in backend; guide and UI say OA only. **No approval step exists** (see Part C) |
| A3 | Payout reconciliation (`/stripe/connect/reconciliation*`) | Org Admin (menu under Payments & Integrations) | ✔ / **✔** / ✘ / ✘ | OA only (route guard) | ⚠ same as A1 |
| A4 | Propose product classification | **Billing Admin** (TAX_ROLES table, row "Product classification") | ✔ / ✔ / ✘ / ✘ | `canPropose` = OA and BA | ⚠ BA = OA; guide names BA only |
| A5 | Record customer tax addresses, tax IDs, exemption certificates; resolve manual address reviews | **Billing Admin** | ✔ / ✔ / ✘ / ✘ | OA and BA | ⚠ BA = OA; guide names BA only |
| A6 | Propose tax activation, legal basis; withdraw them | BA (TAX_ROLES: "Billing Admin proposes"; one table row says "Org Admin / Billing Admin") | ✔ / ✔ / ✘ / ✘ | OA and BA | ⚠ guide is internally inconsistent; backend lets both |
| A7 | Record tax registrations | "Billing Admin records" (TENANT step 3); table row says "Org Admin / Billing Admin" | ✔ / ✔ / ✘ / ✘ | OA and BA | ⚠ guide inconsistent; backend lets both |
| A8 | Connect a tax provider (propose connection, set or revoke credentials, propose mode change) | "Billing Admin connects the organization's own AvaTax account" | ✔ / ✔ / ✘ / ✘ (mode change is decided by FA) | OA and BA | ⚠ BA = OA; guide names BA |
| A9 | Issue (finalize), send, cancel, void invoices; bulk-delete drafts | BA "issues invoices" | ✔ / ✔ / ✘ / ✘ | Page opens for all four; Finalize/Cancel/Void are **not role-gated in code**, so FA and PU see them | ⚠ UI shows actions the backend refuses to FA and PU |
| A10 | Create, issue, void, apply, email credit notes; create governed credit notes | BA "issues credit notes" | ✔ / ✔ / ✘ / ✘ (approve is FA, see B) | Approve button FA only; issue/void shown to whoever opens the page | ⚠ as A9 |
| A11 | Create debit notes | not stated | ✔ / ✔ / ✘ / ✘ | OA, BA | ⚠ void of a debit note is FA, void of a credit note is BA (asymmetric) |
| A12 | Create, submit, process, complete, execute refunds and write-offs; create discounts | "keep their current approval flow" | ✔ / ✔ / ✘ / ✘ | OA, BA | guide silent |
| A13 | Customers, products, quotations, contracts, subscriptions, price lists: create, edit, bulk-delete, hard-delete a customer | not stated | ✔ / ✔ / ✘ / ✘ (about 290 `get_current_billing_admin` routes in total) | Pages open for all four roles | ⚠ guide silent; "Billing Admin = day-to-day invoicing only" is **not** how the backend treats it: BA can hard-delete customers and bulk-delete products |
| A14 | Read audit logs (`/billing/audit-logs`) | Org Admin "can see" decisions (TAX_ROLES line 61) | ✔ / ✔ / **✘ / ✘** | Invoice detail asks for them as every role, so FA and PU get a 403 | ⚠ FA and PU cannot read the audit trail of the documents they approve or audit |
| A15 | Read e-invoice record of a document (`/tax/einvoices`) | not stated | ✔ / ✔ / ✘ / ✘ | Invoice detail asks as every role | ⚠ 403 for FA, PU |

## Part B. Where the guide, backend and UI agree or differ on the other rows

| # | Action | Guide says | Backend: OA / BA / FA / PU | UI shows | Flag |
|---|---|---|---|---|---|
| B1 | Add, edit, delete seller legal entity; invoice numbering; set default | Org Admin | ✔ / ✘ / ✘ / ✘ | Page opens for all; write controls OA only (`isOrgAdmin`) | ✔ agree |
| B2 | Propose regime change; withdraw it | Org Admin | ✔ / ✘ / ✘ / ✘ | Regime page opens for all; OA writes | ✔ agree |
| B3 | Approve or reject activation, regime change, legal basis | Zoiko Tenant Tax Approver (platform) | ✘ for every tenant role; `tenant_tax_approver` only | Tenant roles see "Waiting for Zoiko tax approval"; Withdraw for OA, BA | ✔ agree. **Differs from the target model**: no Finance Approver step precedes it (Part C) |
| B4 | Approve or reject product classification | Finance Approver | ✘ / ✘ / ✔ / ✘ (+ proposer ≠ decider) | `canDecide` = FA | ✔ agree |
| B5 | Approve or reject provider mode change | Finance Approver | ✘ / ✘ / ✔ / ✘ | FA | ✔ agree |
| B6 | Approve credit note | Finance Approver | ✘ / ✘ / ✔ / ✘ (+ creator ≠ approver) | Approve button FA only; others see "requires a Finance Approver" | ✔ agree |
| B7 | Approve or reject refund, write-off, discount | Finance Approver | ✘ / ✘ / ✔ / ✘ (+ creator ≠ approver) | FA only | ✔ agree |
| B8 | Cancel an e-invoice (IRP) | not stated | ✘ / ✘ / ✔ / ✘ | not role-gated in code | ⚠ guide silent |
| B9 | Void a debit note | not stated | ✘ / ✘ / ✔ / ✘ | not role-gated in code | ⚠ guide silent |
| B10 | Tax liabilities, rule history, failed calculations, India evidence (read and write), remediation previews, retro analyses | Org Admin / Finance Approver | ✔ / ✘ / ✔ / ✘ | Tabs hidden for BA, PU, but a BA or PU who types the address is **redirected with no reason** (fixed on 14 Dec with a notice) | ✔ agree |
| B11 | Create remediation batch; enrol shadow compare; MFA reset and enrolment | Org Admin | ✔ / ✘ / ✘ / ✘ | OA | ✔ agree |
| B12 | Download tax evidence documents, evidence bundles, invoice / credit-note PDFs | not stated | ✔ / ✔ / ✔ / ✘ | `canExportEvidence`: OA, BA, FA | ⚠ guide silent |
| B13 | Read legal entities, registrations, activations, classifications, quotes, review items, customer tax evidence (tax IDs, addresses), provider connections | Guide: tax governance is "for admins, billing admins, finance approvers and auditors" | ✔ / ✔ / ✔ / **✔** (any tenant user) | All four open every non-report tab | ⚠ guide says auditors read; but PU can read customer tax IDs and addresses while being refused the evidence **documents** |
| B14 | Create users and assign roles | Organization admin | OA can create BA, FA, PU; nobody else can (`ROLE_CREATION_RULES`) | Users page OA only | ✔ agree |
| B15 | Approve a Platform Support Access (break-glass) request | Org Admin | ✔ / ✘ / ✘ / ✘ | OA only | ✔ agree |
| B16 | Legacy tax: rates, configuration, settings | not stated | writes `get_current_billing_admin` (OA, BA); reads any tenant user | Pages open for all four roles | ⚠ guide silent; PU can open the configuration screen |

## Part C. Gaps against the role model you described (not mismatches of today's guide)

| # | Target (your 15 Dec description) | What exists today |
|---|---|---|
| C1 | Org Admin = maker for seller entities, registrations, activation requests | Entities: OA only ✔. **Registrations and activation requests: BA can also make them** (A6, A7). |
| C2 | Finance Approver approves registrations and activation requests (checker) | **No tenant checker exists** for registrations (recorded directly) or activations (go straight to the platform's Tenant Tax Approver). Only classifications, provider mode changes, credit notes, refunds, write-offs and discounts have a tenant checker. |
| C3 | Platform `tenant_tax_approver` activates only after the tenant's FA has approved | Not enforced: it can approve as soon as the proposal exists. |
| C4 | FA approves credit and debit notes and adjustments | Credit note approval ✔. **Debit notes and tax adjustments (`/invoices/{id}/adjust`) have no FA approval**: BA or OA create them directly; only *voiding* a debit note needs FA. |
| C5 | FA approves period close | Period close exists only as a **Super Admin** capability (`reconciliation_period.close`), per organisation. No tenant role can do it. |
| C6 | FA approves accounting export | **No approval step**; any OA or BA can download or create a batch (A2). |
| C7 | Billing Admin: day-to-day invoicing only: no tax setup, no payments connect, no approvals | BA today: can make tax setup records (A4–A8), connect Stripe (A1), delete customers and products (A13). It cannot approve anything (✔). |
| C8 | No Super Admin approves a tenant's own financial documents | ✔ `get_current_finance_approver` refuses Super Admin (P0-9). The tenant tax approver decides tax proposals only, never invoices or credit notes. |
| C9 | A user never approves their own entry | ✔ for credit notes, refunds, write-offs and tenant tax proposals. **Not enforced** where there is no checker at all (C2, C4, C6). |

## Part D. Mismatches that exist whatever you decide

1. **Stripe/payments connect is open to Billing Admin in the backend** while the guide, the route guard and the user-facing text say Org Admin. The menu then shows BA a link the route guard refuses (UX-004). Your decision 1 hides the link, but the API would still accept a Billing Admin who calls it directly.
2. **Accounting export has the same split**: the API accepts BA; the guide and UI say Org Admin only.
3. **The invoice, credit-note and debit-note pages show action buttons to Finance Approver and the plain user** that the API will refuse.
4. **Finance Approver and the plain user cannot read audit logs or the e-invoice record**, but the invoice page asks for them (403s).
5. **The guides disagree with themselves** about who records registrations and proposes activations (Billing Admin vs "Org Admin / Billing Admin").
6. **The plain user can read customer tax IDs and addresses** but not the evidence documents.
7. **The tenant guides don't mention** debit notes, tax adjustments, refunds, write-offs, discounts, e-invoice cancel, or what a Finance Approver cannot do.

## What I need from you

Nothing has been changed. For each of A1–A3 and A9–A13, tell me which you want:
- **(i)** Billing Admin refused at the API (matches the guide and your target model), or
- **(ii)** Billing Admin kept as is and the guide corrected.

Parts C1–C6 are the changes for the role-alignment task; I will list them with the impact on existing tenants (for example tenants with no Finance Approver user) in a separate step and stop for your approval before building anything.
