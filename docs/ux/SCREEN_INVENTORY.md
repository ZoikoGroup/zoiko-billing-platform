# Screen inventory — tax programme and related billing flows

Generated 14 Dec 2026 from `frontend/src/App.jsx` (routes), `components/BillingShell.jsx` (navigation) and the screen code. Every route in the app is listed (155); the 69 touched by the tax programme and the related billing, payment and export flows are described in full, the other 86 by route, file and menu entry only. 'Who' is what the code and the backend capabilities allow; the walkthrough (WALKTHROUGH_RESULTS.md) verifies it by actually opening each screen as each role.

Roles — tenant: **OA** Org Admin, **BA** Billing Admin, **FA** Finance Approver, **TA** tenant Auditor. Platform (Super Admin): **TR** tax_reviewer, **TP** tax_publisher, **TTA** tenant_tax_approver, **RS** release_signatory, **AUD** auditor, **RO** reliability_operator, **PA** platform_administrator.

## 1. Tax governance hub (tenant) — `/billing/tax/governance/:section`

Component `frontend/src/modules/tax-governance/TaxGovernancePage.jsx`; menu: Tax > Tax Governance (the sections are tabs). API prefix `/api/v1/tax` (`governanceService.js`).

| Section (tab) | Route suffix | Component | Who | What it is for | Main API |
|---|---|---|---|---|---|
| Overview | overview | EntityScreens.jsx (OverviewScreen) | OA BA FA TA | Where am I: regime per entity, pending proposals, legacy notice | legal-entities, regime-changes, activations |
| Legal entities | entities | EntityScreens.jsx | OA BA FA TA (edit: OA) | Seller entities: add / edit, default, country, state, timezone, tax ID | legal-entities |
| Registrations | registrations | ObligationScreens.jsx | OA BA FA TA (write: BA, OA) | Tax numbers per entity and market; legal bases | registrations, legal-bases, jurisdictions, tax-types |
| Activations | activations | ObligationScreens.jsx | OA BA FA TA | Propose tax in a market for an entity; shows 'Waiting for Zoiko tax approval' | activations, coverage |
| Regime | regime | EntityScreens.jsx | OA BA FA TA (propose: OA) | Legacy vs governed per entity; eligibility | regime-changes, legal-entities/{id}/regime-eligibility |
| Product classification | classification | EvidenceScreens.jsx | OA BA FA TA | Tax class / HSN-SAC per product; impact preview | product-classifications, tax-codes |
| Customer tax evidence | customers | EvidenceScreens.jsx | OA BA FA TA | Addresses, tax IDs, exemption certificates, SEZ answer, manual resolution | customers/{id}/tax-evidence, tax-addresses, tax-ids |
| Review items | review | EvidenceScreens.jsx | OA BA FA TA | Items waiting for a person (expiring registration, certificate…) | review-items |
| Provider connections | providers | ProviderScreens.jsx | OA BA FA TA | Own AvaTax account connection (US/CA) | provider-connections, providers |
| Provider transactions | transactions | ProviderScreens.jsx | OA BA FA TA | Provider calls and their state | provider-transactions |
| Reference rates | rates | ReferenceRatesScreen.jsx | OA BA FA TA | Read-only published rates | rates |
| Reports | reports | ReportsScreen.jsx | OA BA FA TA | Own tax totals (reports permission applies) | reports/* |
| Tax liabilities | liabilities | LiabilityScreens.jsx | OA FA (hidden for BA, TA) | Tax collected less credit notes by authority and period; CSV export (audited) | reports/liabilities |
| Rule history | rule-history | LiabilityScreens.jsx | OA FA | Rate versions used by issued documents | reports/rule-history |
| India evidence | india-evidence | IndiaEvidenceScreen.jsx | OA FA | LUT/bond, receipts, SEZ authorisation, OIDAR status | india-evidence |
| Failed calculations | failed-calculations | LiabilityScreens.jsx | OA FA | Failed calculations grouped by reason, owner, next action | reports/failed-calculations |
| Shadow compare | shadow | ShadowScreen.jsx | OA BA FA TA | Compare legacy tax against governed tax before switching | shadow/* |
| Remediation | remediation | RemediationScreen.jsx | OA BA FA TA | Duplicate-tax and over-collection repair batches | remediation/* |
| Retroactive analysis | retro | RetroScreen.jsx | OA BA FA TA | What a rate change would have done to past documents | retro-analyses |
| MFA | mfa | MfaScreen.jsx | OA BA FA TA | Set up / reset the tenant approver factor | mfa/* |

## 2. Tax Control Center (Super Admin) — `/super-admin/tax/:section`

Component `frontend/src/modules/tax-control-center/TaxControlCenterPage.jsx`; menu: Tax & Compliance > Tax Control Center; visible to **TR, TP** only. API `/api/v1/tax/registry/*`, `/api/v1/tax/policy/*`.

| Section | Route suffix | Component | What it is for |
|---|---|---|---|
| Overview | overview | OverviewScreen | Counts and what needs attention |
| Approvals inbox | inbox | ApprovalsInboxScreen.jsx | Registry changes waiting for the checker (approve / reject / publish with MFA) |
| Source register | sources | SourceRegisterScreen | Official sources behind rates |
| Source monitoring | source-monitoring | SourceMonitoringScreen | Changes detected at sources |
| Rates & change review | rates | RatesScreen.jsx | Enter, stage and review rates (maker) |
| Market availability | availability | MarketAvailabilityScreen.jsx | Which markets Zoiko offers |
| Rule packs | rule-packs | RulePacksScreen | Register / amend / validate / submit / approve / publish packs |
| Jurisdictions & rates | explorer | ExplorerScreen | Look up published rates |
| Tax codes | tax-codes | TaxCodeCatalogueScreen | Tax code catalogue |
| Provider operations | providers | ProviderOperationsScreen.jsx | Provider health and drift |
| Statutory FX policy | fx-policy | FxPolicyScreen | Official FX rate sources |
| Verification services | verification | VerificationServicesScreen | HMRC / ABN / VIES checks status |
| Source licences | licences | SourceLicencesScreen | Licence terms of data sources |
| Findings | findings | FindingsScreen | Open findings |
| Shadow compare | shadow | ShadowSelectionScreen | Compare provider vs native |
| Retroactive analyses | retro | RetroAnalysesScreen | Impact of retroactive changes |

## 3. Modals, drawers and prompts in the tax flows

| Dialog | Opened from | Component | Who | Purpose |
|---|---|---|---|---|
| Add / Edit a seller entity | Legal entities | EntityScreens.jsx EntityFormModal + GeoFields.jsx | OA | Name, country, state, timezone, address, tax ID |
| Add registration / legal basis | Registrations | ObligationScreens.jsx AddForm | BA OA | Number, jurisdiction, tax type, dates |
| Propose activation / withdraw | Activations | ObligationScreens.jsx | BA OA | Entity + market + class |
| Propose regime change | Regime | EntityScreens.jsx | OA | Move an entity to governed tax |
| Classify a product + impact preview | Product classification | EvidenceScreens.jsx | BA OA | Tax code, HSN/SAC; lists drafts and quotes that go stale |
| Record address / Add tax ID / Add certificate | Customer tax evidence | EvidenceScreens.jsx AddForm | BA OA | Buyer facts (country and state lists since 14 Dec) |
| Request manual resolution | Customer tax evidence | EvidenceScreens.jsx | BA OA | Ask for a jurisdiction decision on an ambiguous address |
| SEZ answer (Yes / No) | Customer tax evidence (India) | EvidenceScreens.jsx SezField | OA FA | Holds invoices until the SEZ rules are approved |
| India evidence forms | India evidence | IndiaEvidenceScreen.jsx | OA FA | LUT, receipt, SEZ authorisation, OIDAR |
| MFA step-up prompt | Any approve / publish / sign / mode change | tax-control-center/shared.jsx useStepUp | TP TTA RS PA | Asks for a fresh authenticator code |
| Reason modal (reject, revoke, mode change) | TCC, certification | shared.jsx ReasonModal | TR TP RS PA | Reason is required and audited |
| View evidence (approver) | Tenant Approvals | TenantApprovalsScreen.jsx | TTA | View-only, audited |
| Register scope / sign gate / grandfather | Certification & Release | CertificationScreen.jsx | RS TP | Release register actions |
| Backfill unmatched scopes | Certification modes | CertificationModesScreen.jsx | PA | Organization id, seller id, reason, MFA |
| Stripe onboarding / Disconnect confirm | Stripe screen | organization-admin/StripeOnboardingPage.jsx | OA BA | Connect account; disconnect with confirmation |
| Accounting export run / v2 download | Accounting Export | organization-admin/AccountingExportPage.jsx | OA | Period + target; 'not connected' and 'nothing to export' states |
| Issue invoice / delete draft | Invoice detail | billing/invoicing/invoice-detail.jsx | BA OA | Issue freezes the tax; delete draft uses window.confirm |
| Create credit note (governed) | Invoice / Credit notes | billing/tax/governed-credit-note.jsx | BA OA | Credit uses the original tax |
| Debit note (governed) | Debit notes | billing/tax/governed-debit-note.jsx | BA OA | Debit with tax lines |

## 4. Route table — screens touched by the tax programme and related flows (69)

| Route | Component file | Menu entry | Who | What it is for | API | Note |
|---|---|---|---|---|---|---|
| `/billing/customers` | `frontend/src/modules/billing/customers/customer-list.jsx` | Customer List | all billing roles | Customer list / create (tax ID + address fields on the customer form) | /api/billing/customers |  |
| `/billing/customers/dashboard` | `frontend/src/modules/billing/customers/customer-dashboard.jsx` | Dashboard | billing roles | CustomerDashboardPage | — |  |
| `/billing/customers/:id` | `frontend/src/modules/billing/customers/customer-profile.jsx` | NONE | all billing roles | Customer profile (legacy tax ID field; governed evidence lives in Tax governance) | /api/billing/customers/{id} | DUPLICATE entry point for tax ID vs Customer tax evidence |
| `/billing/customers/billing-history` | `frontend/src/modules/billing/customers/billing-history.jsx` | Billing History | billing roles | CustomerBillingHistoryPage | — |  |
| `/billing/customers/reports` | `frontend/src/modules/billing/customers/reports.jsx` | Reports | billing roles | CustomerReportsPage | — |  |
| `/billing/customers/profitability` | `frontend/src/modules/billing/customers/profitability-report.jsx` | Profitability | billing roles | CustomerProfitabilityReport | — |  |
| `/billing/customers/settings` | `frontend/src/modules/billing/customers/settings.jsx` | Settings | billing roles | CustomerSettingsPage | — |  |
| `/billing/products` | `frontend/src/modules/billing/products/product-list.jsx` | Product List | all billing roles | Products (legacy tax % per product; governed class is set in Tax governance > Product classification) | /api/billing/products | two places set 'tax' on a product |
| `/billing/products/:id` | `frontend/src/modules/billing/products/product-profile.jsx` | NONE | billing roles | ProductProfilePage | — |  |
| `/billing/products/dashboard` | `frontend/src/modules/billing/products/dashboard.jsx` | Dashboard | billing roles | ProductDashboardPage | — |  |
| `/billing/products/categories` | `frontend/src/modules/billing/products/categories.jsx` | Categories | billing roles | ProductCategoriesPage | — |  |
| `/billing/products/pricing-plans` | `frontend/src/modules/billing/products/pricing-plans.jsx` | Pricing Plans | billing roles | ProductPricingPlansPage | — |  |
| `/billing/products/reports` | `frontend/src/modules/billing/products/reports.jsx` | Reports | billing roles | ProductReportsPage | — |  |
| `/billing/products/settings` | `frontend/src/modules/billing/products/settings.jsx` | Settings | billing roles | ProductSettingsPage | — |  |
| `/billing/quotations` | `frontend/src/modules/billing/quotations/quotation-list.jsx` | Quotation List | billing roles | QuotationListPage | — |  |
| `/billing/quotations/dashboard` | `frontend/src/modules/billing/quotations/dashboard.jsx` | Dashboard | billing roles | QuotationDashboardPage | — |  |
| `/billing/quotations/create` | `frontend/src/modules/billing/quotations/quotation-create.jsx` | NONE | Billing Admin, Org Admin | Quote wizard (seller entity picker, governed tax panel) | /api/billing/quotations; /api/v1/tax/quotes |  |
| `/billing/quotations/:id` | `frontend/src/modules/billing/quotations/quotation-detail.jsx` | NONE | billing roles | QuotationDetailPage | — |  |
| `/billing/quotations/reports` | `frontend/src/modules/billing/quotations/reports.jsx` | Reports | billing roles | QuotationReportsPage | — |  |
| `/billing/quotations/settings` | `frontend/src/modules/billing/quotations/settings.jsx` | Settings | billing roles | QuotationSettingsPage | — |  |
| `/billing/invoices` | `frontend/src/modules/billing/invoicing/invoice-list.jsx` | Invoice List | all billing roles | Invoice list with tax-state badges | /api/billing/invoices |  |
| `/billing/invoices/dashboard` | `frontend/src/modules/billing/invoicing/invoice-dashboard.jsx` | Invoice Dashboard | billing roles | InvoiceDashboardPage | — |  |
| `/billing/invoices/create` | `frontend/src/modules/billing/invoicing/create-invoice-wizard.jsx` | Create Invoice | Billing Admin, Org Admin | Invoice wizard: seller entity, lines, governed tax quote | /api/billing/invoices; /api/v1/tax/quotes |  |
| `/billing/invoices/:id` | `frontend/src/modules/billing/invoicing/invoice-detail.jsx` | NONE | all billing roles | Invoice detail: tax panel, held reason, issue, PDF preview, credit/debit notes, India IRN/QR | /api/billing/invoices/{id}; /api/v1/tax/invoices/{id}/tax-quote |  |
| `/billing/invoices/settings` | `frontend/src/modules/billing/invoicing/settings.jsx` | Settings | Org Admin | Invoice settings (numbering, defaults) | /api/billing/invoice-settings |  |
| `/billing/tax` | `frontend/src/modules/billing/tax/tax-rates.jsx` | Tax Rates | Org Admin, Billing Admin (all billing roles can open it) | Legacy manual tax rates (the older setup that governed tax replaces) | /api/billing/tax-rates | DUPLICATE of tax governance for 'tax setup' (legacy path) |
| `/billing/tax/dashboard` | `frontend/src/modules/billing/tax/dashboard.jsx` | Dashboard | billing roles | Tax summary dashboard (legacy manual tax) | /api/billing/tax/* |  |
| `/billing/tax/configuration` | `frontend/src/modules/billing/tax/tax-configuration.jsx` | Tax Configuration | Org Admin, Billing Admin | Tax configuration (country profiles, legacy) | /api/billing/tax/* | overlaps Tax Governance; two 'configuration' homes |
| `/billing/tax/reports` | `frontend/src/modules/billing/tax/reports.jsx` | Reports | billing roles | Tax reports (own tax totals, legacy rates) | /api/billing/tax/reports | overlaps Tax liabilities (governance) |
| `/billing/tax/settings` | `frontend/src/modules/billing/tax/settings.jsx` | Settings | Org Admin, Billing Admin | Tax settings (legacy) | /api/billing/tax/* |  |
| `/billing/tax/exceptions` | `frontend/src/modules/billing/tax/exceptions.jsx` | Exceptions | Org Admin, Billing Admin, Finance Approver | Governed draft invoices that cannot be issued, with reason, owner and a re-quote button | /api/v1/tax/exceptions (governedTaxApi.exceptions) | DUPLICATE: same data as Tax governance > Failed calculations |
| `/billing/tax/governance` | `Navigate` | NONE | billing roles | Navigate | — |  |
| `/billing/tax/governance/:section` | `frontend/src/modules/tax-governance/TaxGovernancePage.jsx` | NONE | Org Admin, Billing Admin, Finance Approver, tenant Auditor (see sections) | Tax governance hub: 20 tab sections (overview, entities, registrations, activations, regime, classification, customer evidence, review items, providers, provider transactions, rates, reports, liabilities, rule history, India evidence, failed calculations, shadow, remediation, retro, MFA) | /api/v1/tax/* (governanceService.js) |  |
| `/billing/credit-notes` | `frontend/src/modules/billing/invoicing/credit-notes.jsx` | Credit Notes | all billing roles | Credit notes list | /api/billing/credit-notes |  |
| `/billing/credit-notes/dashboard` | `frontend/src/modules/billing/invoicing/credit-note-dashboard.jsx` | Credit Note Dashboard | billing roles | CreditNoteDashboardPage | — |  |
| `/billing/credit-notes/:id` | `frontend/src/modules/billing/invoicing/credit-note-detail.jsx` | NONE | all billing roles | Credit note detail; governed credit uses the original invoice's tax | /api/billing/credit-notes/{id}; /api/v1/tax/credit-notes |  |
| `/billing/debit-notes` | `frontend/src/modules/billing/invoicing/debit-notes.jsx` | Debit Notes | all billing roles | Debit notes list | /api/billing/debit-notes |  |
| `/billing/debit-notes/:id` | `frontend/src/modules/billing/invoicing/debit-note-detail.jsx` | NONE | all billing roles | Debit note detail with tax lines | /api/billing/debit-notes/{id} |  |
| `/billing/payments` | `frontend/src/modules/billing/payments/payment-list.jsx` | Payment List | all billing roles | Payments list | /api/billing/payments |  |
| `/billing/payments/dashboard` | `frontend/src/modules/billing/payments/payment-dashboard.jsx` | Payment Dashboard | billing roles | PaymentDashboardPage | — |  |
| `/billing/payments/:id` | `frontend/src/modules/billing/payments/payment-detail.jsx` | NONE | billing roles | PaymentDetailPage | — |  |
| `/billing/payments/reports` | `frontend/src/modules/billing/payments/reports.jsx` | Reports | billing roles | PaymentReportsPage | — |  |
| `/billing/payments/settings` | `frontend/src/modules/billing/payments/settings.jsx` | Settings | Org Admin, Billing Admin | Payment settings (online payment toggles) | /api/billing/payment-settings | Stripe settings appear in 2 places |
| `/billing/payments/stripe-connect/callback` | `frontend/src/modules/billing/payments/stripe-connect-callback.jsx` | (tab/in-page) | Org Admin, Billing Admin | Return page from Stripe onboarding (redirects to the Stripe screen) | /api/billing/stripe/connect/* |  |
| `/billing/credits` | `frontend/src/modules/billing/payments/credits.jsx` | Credits | billing roles | CreditsPage | — |  |
| `/super-admin/reliability` | `frontend/src/modules/super-admin/ReliabilityPage.jsx` | System Health | Super Admin roles | System Health | /api/super-admin/reliability |  |
| `/super-admin/webhook-inbox` | `frontend/src/modules/super-admin/WebhookInboxPage.jsx` | Webhook Inbox | Reliability Operator | Webhook inbox counts and replay | /api/v1/super-admin/webhook-inbox |  |
| `/super-admin/ops-health` | `frontend/src/modules/super-admin/OpsHealthPage.jsx` | Operations health | Reliability Operator, Auditor | Operations health | /api/v1/super-admin/ops-health |  |
| `/super-admin/platform-roles` | `frontend/src/modules/super-admin/PlatformRolesPage.jsx` | Platform Roles | Platform Administrator | Assign platform roles and gates (MFA for tax roles) | /api/v1/super-admin/platform-roles |  |
| `/super-admin/tax-approvals` | `TenantApprovalsPage` | Tenant Approvals | Tenant Tax Approver | Redacted inbox of tenant proposals (activation, regime, legal basis, e-invoice obligation); approve/reject with MFA; view evidence | /api/v1/super-admin/tenant-tax-approvals/* |  |
| `/super-admin/tax-compliance` | `ComplianceDashboardPage` | Compliance Dashboard | Tenant Tax Approver, Tax Publisher, Auditor | Compliance dashboard: counts per tenant (pending approvals, registrations expiring, invoices blocked) and grandfather counts | /api/v1/super-admin/tax-compliance |  |
| `/super-admin/tax-certification` | `CertificationPage` | Certification & Release | Release Signatory, Tax Publisher, Auditor | Certification & Release register: scopes, gates G1-G8, flags, grandfather exceptions | /api/v1/tax/certification/* |  |
| `/super-admin/market-capabilities` | `frontend/src/modules/tax-control-center/MarketCapabilitiesPage.jsx` | Market capabilities | Release Signatory, Tax Publisher, Auditor | Which markets are supported / limited / not supported | /api/v1/tax/certification/markets |  |
| `/super-admin/would-have-blocked` | `frontend/src/modules/tax-control-center/WouldHaveBlockedPage.jsx` | Would have blocked | Release Signatory, Tax Publisher, Auditor | Audit-mode 'would have blocked' log | /api/v1/tax/certification/would-have-blocked |  |
| `/super-admin/release-evidence` | `frontend/src/modules/tax-control-center/ReleaseEvidencePage.jsx` | Release evidence | Release Signatory, Auditor | Release evidence bundle and gate evidence view (audited) | /api/v1/tax/certification/evidence* |  |
| `/super-admin/pilot-readiness` | `frontend/src/modules/tax-control-center/PilotReadinessPage.jsx` | Pilot readiness | Release Signatory, Tax Publisher, Auditor | Pilot tenants, daily pilot reconciliation, simulated filing preview | /api/v1/tax/pilot/* |  |
| `/super-admin/certification-modes` | `frontend/src/modules/tax-control-center/CertificationModesScreen.jsx` | Certification modes | Platform Administrator (read-only copy on Certification & Release) | Flag modes off/audit/enforce and the unmatched-scope backfill panel (MFA) | /api/v1/tax/certification/modes |  |
| `/super-admin/reliability/incidents` | `frontend/src/modules/super-admin/TriagePage.jsx` | NONE | billing roles | TriagePage | — |  |
| `/super-admin/reliability/reprocessing` | `frontend/src/modules/super-admin/TriagePage.jsx` | NONE | billing roles | TriagePage | — |  |
| `/super-admin/tax` | `Navigate` | (tab/in-page) | - | Redirect to /super-admin/tax/inbox | — |  |
| `/super-admin/tax/:section` | `frontend/src/modules/tax-control-center/TaxControlCenterPage.jsx` | NONE | Tax Reviewer, Tax Publisher | Tax Control Center hub: 16 sections (overview, approvals inbox, source register, source monitoring, rates & change review, market availability, rule packs, jurisdictions & rates, tax codes, provider operations, statutory FX policy, verification services, source licences, findings, shadow compare, retroactive analyses) | /api/v1/tax/registry/* and /api/v1/tax/policy/* |  |
| `/organization-admin/privileged-access-log` | `frontend/src/modules/organization-admin/PrivilegedAccessLogPage.jsx` | Platform Support Access | Org Admin | Platform support access the tenant can review | /api/org/privileged-access |  |
| `/organization-admin/accounting-export` | `frontend/src/modules/organization-admin/AccountingExportPage.jsx` | Accounting Export | Org Admin | Accounting export: period + target (JSON file / ZoikoSuite card), v2 package download, history, 'nothing to export', 'not connected' | /api/billing/accounting-export/* (batches, targets, context, download, v2/download) |  |
| `/organization-admin/stripe-onboarding` | `frontend/src/modules/organization-admin/StripeOnboardingPage.jsx` | Stripe | Org Admin, Billing Admin | Stripe Connect onboarding and status per seller entity; disconnect | /api/billing/stripe/connect/* | menu entry exists twice (Payments > Stripe for Billing Admin; Payments & Integrations > Stripe for Org Admin) |
| `/organization-admin/payout-reconciliation` | `frontend/src/modules/organization-admin/PayoutReconciliationPage.jsx` | Payout Reconciliation | Org Admin | Stripe payouts and fees vs invoices (read only) | /api/billing/stripe/payouts/* |  |
| `/organization-admin/notifications` | `frontend/src/modules/organization-admin/NotificationsPage.jsx` | NONE | billing roles | OrgAdminNotificationsPage | — |  |
| `/organization-admin/dashboard` | `frontend/src/modules/organization-admin/DashboardPage.jsx` | Dashboard | Org Admin | Org admin dashboard | /api/org/dashboard |  |
| `/organization-admin/organization` | `frontend/src/modules/organization-admin/OrganizationPage.jsx` | My Organization | billing roles | OrgAdminOrganizationPage | — |  |
| `/organization-admin/users` | `frontend/src/modules/organization-admin/UserManagementPage.jsx` | User Management | Org Admin | Tenant user management | /api/org/users |  |

## 5. Every other route (86): route, component file, menu entry

<details><summary>Show the 86 routes</summary>

| Route | Component file | Menu entry |
|---|---|---|
| `/billing` | `frontend/src/modules/billing/dashboard/dashboard.jsx` | Dashboard |
| `/billing/reports` | `frontend/src/modules/billing/dashboard/reports.jsx` | Reports |
| `/billing/reports/forecast` | `frontend/src/modules/billing/dashboard/forecast-report.jsx` | Forecast |
| `/billing/settings` | `frontend/src/modules/billing/dashboard/settings.jsx` | Settings |
| `/billing/usage-billing` | `frontend/src/modules/billing/products/usage-billing.jsx` | Usage Billing |
| `/billing/pricing` | `frontend/src/modules/billing/pricing/pricing-plans.jsx` | Pricing Plans |
| `/billing/pricing/dashboard` | `frontend/src/modules/billing/pricing/dashboard.jsx` | Dashboard |
| `/billing/pricing/how-it-works` | `frontend/src/modules/billing/pricing/how-pricing-works.jsx` | NONE |
| `/billing/pricing/tier-management` | `frontend/src/modules/billing/pricing/tier-management.jsx` | Tier Management |
| `/billing/pricing/reports` | `frontend/src/modules/billing/pricing/reports.jsx` | Reports |
| `/billing/pricing/settings` | `frontend/src/modules/billing/pricing/settings.jsx` | Settings |
| `/billing/pricing/price-lists` | `frontend/src/modules/billing/pricing/price-lists.jsx` | Price Lists |
| `/billing/pricing/pricing-rules` | `frontend/src/modules/billing/pricing/pricing-rules.jsx` | Pricing Rules |
| `/billing/pricing/discounts` | `frontend/src/modules/billing/pricing/discount-engine.jsx` | Discount Engine |
| `/billing/pricing/currency-pricing` | `frontend/src/modules/billing/pricing/currency-pricing.jsx` | Currency Pricing |
| `/billing/pricing/tax-pricing` | `frontend/src/modules/billing/pricing/tax-pricing.jsx` | Tax Pricing |
| `/billing/contracts` | `frontend/src/modules/billing/contracts/contract-list.jsx` | Contract List |
| `/billing/contracts/dashboard` | `frontend/src/modules/billing/contracts/dashboard.jsx` | Dashboard |
| `/billing/contracts/create` | `frontend/src/modules/billing/contracts/contract-create.jsx` | NONE |
| `/billing/contracts/:id` | `frontend/src/modules/billing/contracts/contract-detail.jsx` | NONE |
| `/billing/contracts/:id/edit` | `frontend/src/modules/billing/contracts/contract-edit.jsx` | NONE |
| `/billing/contracts/reports` | `frontend/src/modules/billing/contracts/reports.jsx` | Reports |
| `/billing/contracts/settings` | `frontend/src/modules/billing/contracts/settings.jsx` | Settings |
| `/billing/retainers` | `frontend/src/modules/billing/contracts/retainers.jsx` | Retainers |
| `/billing/subscriptions` | `frontend/src/modules/billing/subscriptions/subscription-list.jsx` | Subscription List |
| `/billing/subscriptions/dashboard` | `frontend/src/modules/billing/subscriptions/dashboard.jsx` | Dashboard |
| `/billing/subscriptions/plans` | `frontend/src/modules/billing/subscriptions/subscription-plans.jsx` | Plans |
| `/billing/subscriptions/create` | `frontend/src/modules/billing/subscriptions/subscription-create.jsx` | Create Subscription |
| `/billing/subscriptions/:id` | `frontend/src/modules/billing/subscriptions/subscription-detail.jsx` | NONE |
| `/billing/subscriptions/reports` | `frontend/src/modules/billing/subscriptions/reports.jsx` | Reports |
| `/billing/subscriptions/settings` | `frontend/src/modules/billing/subscriptions/settings.jsx` | Settings |
| `/billing/invoice-schedules` | `frontend/src/modules/billing/subscriptions/invoice-schedules.jsx` | Invoice Schedule |
| `/billing/invoicing/reports` | `frontend/src/modules/billing/invoicing/reports.jsx` | Reports |
| `/billing/collections-receivables` | `frontend/src/modules/billing/payments/collections-receivables.jsx` | Receivables & Collections |
| `/billing/collections/dashboard` | `frontend/src/modules/billing/payments/collections-dashboard.jsx` | Collections Dashboard |
| `/billing/collections/:id` | `frontend/src/modules/billing/payments/collections-case-detail.jsx` | NONE |
| `/billing/promise-to-pay` | `frontend/src/modules/billing/payments/promise-to-pay.jsx` | Promise to Pay |
| `/billing/dunning` | `frontend/src/modules/billing/payments/dunning.jsx` | Dunning |
| `/billing/dunning/levels` | `frontend/src/modules/billing/payments/dunning-levels.jsx` | Dunning Levels |
| `/billing/dunning/:id` | `frontend/src/modules/billing/payments/dunning-case-detail.jsx` | NONE |
| `/billing/refunds` | `frontend/src/modules/billing/payments/refunds.jsx` | Refunds |
| `/billing/refunds/dashboard` | `frontend/src/modules/billing/payments/refund-dashboard.jsx` | Refund Dashboard |
| `/billing/refunds/:id` | `frontend/src/modules/billing/payments/refund-detail.jsx` | NONE |
| `/billing/write-offs` | `frontend/src/modules/billing/payments/write-offs.jsx` | Write-offs |
| `/billing/write-offs/dashboard` | `frontend/src/modules/billing/payments/write-off-dashboard.jsx` | Write-off Dashboard |
| `/billing/write-offs/:id` | `frontend/src/modules/billing/payments/write-off-detail.jsx` | NONE |
| `/super-admin/command-center` | `frontend/src/modules/super-admin/CommandCenterHubPage.jsx` | Command Center Hub |
| `/super-admin/dashboard` | `frontend/src/modules/super-admin/PlatformDashboardPage.jsx` | NONE |
| `/super-admin/organizations` | `frontend/src/modules/super-admin/OrganizationsPage.jsx` | Organizations |
| `/super-admin/plan-management` | `frontend/src/modules/super-admin/PlanManagementPage.jsx` | Plan Management |
| `/super-admin/organizations/:organizationId` | `frontend/src/modules/super-admin/OrganizationDetailPage.jsx` | NONE |
| `/super-admin/users` | `frontend/src/pages/UsersPage.jsx` | Users |
| `/super-admin/platform/lifecycle` | `frontend/src/modules/super-admin/LifecycleOnboardingPage.jsx` | NONE |
| `/super-admin/support-access` | `frontend/src/modules/super-admin/SupportAccessPage.jsx` | Support Access (JIT) |
| `/super-admin/tenant-health` | `frontend/src/modules/super-admin/TenantHealthPage.jsx` | NONE |
| `/super-admin/notifications` | `frontend/src/modules/super-admin/NotificationsPage.jsx` | NONE |
| `/super-admin/tenant-health/jobs` | `Navigate` | NONE |
| `/super-admin/commercial/plans` | `frontend/src/modules/super-admin/PlansPage.jsx` | Products & Pricing |
| `/super-admin/commercial/plans/:planId/versions` | `frontend/src/modules/super-admin/CommercialPlanVersionsPage.jsx` | NONE |
| `/super-admin/commercial/subscriptions` | `frontend/src/modules/super-admin/SubscriptionsPage.jsx` | NONE |
| `/super-admin/commercial/entitlements` | `frontend/src/modules/super-admin/EntitlementsPage.jsx` | NONE |
| `/super-admin/commercial/plan-entitlements` | `frontend/src/modules/super-admin/PlanEntitlementsPage.jsx` | NONE |
| `/super-admin/commercial/overrides` | `frontend/src/modules/super-admin/OverridesPage.jsx` | NONE |
| `/super-admin/commercial/usage-diagnostics` | `frontend/src/modules/super-admin/UsageDiagnosticsPage.jsx` | NONE |
| `/super-admin/commercial/plan-changes` | `frontend/src/modules/super-admin/PlanChangesPage.jsx` | NONE |
| `/super-admin/commercial/evaluation-programs` | `frontend/src/modules/super-admin/EvaluationProgramsPage.jsx` | NONE |
| `/super-admin/commercial/invoices` | `frontend/src/modules/super-admin/Plane1BillingPage.jsx` | NONE |
| `/super-admin/financial-operations` | `frontend/src/modules/super-admin/FinancialOperationsPage.jsx` | Financial Operations Hub |
| `/super-admin/audit-logs` | `frontend/src/modules/super-admin/AuditLogsPage.jsx` | Audit & Evidence |
| `/super-admin/governance` | `frontend/src/modules/super-admin/GovernancePage.jsx` | NONE |
| `/super-admin/governance/privileged-sessions` | `frontend/src/modules/super-admin/SupportAccessPage.jsx` | NONE |
| `/super-admin/governance/data` | `frontend/src/modules/super-admin/GovernancePage.jsx` | NONE |
| `/super-admin/governance/configuration` | `frontend/src/modules/super-admin/ConfigurationGovernancePage.jsx` | NONE |
| `/super-admin/email-delivery` | `frontend/src/modules/super-admin/EmailDeliveryPage.jsx` | Email Delivery |
| `/super-admin/kill-switch` | `frontend/src/modules/super-admin/KillSwitchPage.jsx` | NONE |
| `/super-admin/production-readiness` | `frontend/src/modules/super-admin/ProductionAcceptancePage.jsx` | NONE |
| `/super-admin/triage` | `frontend/src/modules/super-admin/TriagePage.jsx` | NONE |
| `/super-admin/launch-readiness` | `frontend/src/modules/super-admin/LaunchReadinessPage.jsx` | NONE |
| `/billing/workspace/dashboard` | `frontend/src/modules/billing-admin/WorkspaceDashboardPage.jsx` | Overview |
| `/billing/workspace/organization` | `frontend/src/modules/billing-admin/WorkspaceOrganizationPage.jsx` | Organization Profile |
| `/billing/workspace/subscription` | `frontend/src/modules/billing-admin/WorkspaceSubscriptionPage.jsx` | Billing Subscription |
| `/billing/workspace/zoiko-subscription` | `frontend/src/modules/billing-admin/WorkspaceZoikoSubscriptionPage.jsx` | Zoiko Subscription |
| `/billing/workspace/usage` | `frontend/src/modules/billing-admin/WorkspaceUsagePage.jsx` | Usage |
| `/billing/workspace/activity` | `frontend/src/modules/billing-admin/WorkspaceActivityPage.jsx` | Activity Timeline |
| `/billing/workspace/notifications` | `frontend/src/modules/billing-admin/WorkspaceNotificationsPage.jsx` | Notifications |
| `/billing/workspace/help` | `frontend/src/modules/billing-admin/WorkspaceHelpPage.jsx` | Help & Documentation |

</details>

## 6. Duplicates (two screens doing the same job)

| ID | Screens | Why it is a duplicate |
|---|---|---|
| D1 | Tax > **Exceptions** (`/billing/tax/exceptions`) and Tax governance > **Failed calculations** | Both list calculations that could not complete / invoices blocked by a missing fact, from the same exception service. Exceptions lets you re-quote; Failed calculations groups by reason. A user does not know which to open. |
| D2 | Tax > **Tax Rates / Configuration / Reports / Settings / Dashboard** (legacy) and **Tax Governance** (+ Reports, Liabilities, Reference rates) | Two parallel 'tax setup' worlds in one menu group. The legacy pages stay for entities on the legacy regime; nothing tells the user which world their entity is in. |
| D3 | Tax governance > **Reports** and **Tax liabilities**; Tax > **Reports** | Three places for 'my tax totals'. |
| D4 | Customer profile (legacy tax ID field) and Tax governance > **Customer tax evidence** | Tax ID can be typed in two places; only the evidence screen feeds governed tax. |
| D5 | Products (tax %) and Tax governance > **Product classification** | Two places set 'the tax of a product'. |
| D6 | **Stripe** appears under Payments (Billing Admin) and Payments & Integrations (Org Admin); also Payments > Settings has Stripe toggles | Same screen, two menu entries by role (intentional), plus a settings page that overlaps. |
| D7 | Tax governance > **Review items** and Tax > **Exceptions** | Both are 'things waiting for a person'; one is about records, the other about invoices. |
| D8 | Super Admin: **Certification modes** (PA) and the read-only mode panel on **Certification & Release** | Intentional (different roles) but the read-only copy has no pointer to who can change it. |
| D9 | **Market capabilities**, **Would have blocked**, **Release evidence**, **Pilot readiness** (four separate menu entries, same role group) | Four small certification screens; a release signatory needs all four for one decision. |

## 7. Orphans (route exists, no menu entry)

Detail routes with an id (`/…/:id`) are reached from their list and are not counted. Routes below have no sidebar entry of their own:

| Route | Component file | Reached from |
|---|---|---|
| `/billing/quotations/create` | `frontend/src/modules/billing/quotations/quotation-create.jsx` | Quotations list button |
| `/billing/tax/governance` | `Navigate` | redirect to overview |
| `/super-admin/reliability/incidents` | `frontend/src/modules/super-admin/TriagePage.jsx` | in-page tab or hub tile |
| `/super-admin/reliability/reprocessing` | `frontend/src/modules/super-admin/TriagePage.jsx` | in-page tab or hub tile |
| `/organization-admin/notifications` | `frontend/src/modules/organization-admin/NotificationsPage.jsx` | bell menu |
| `/billing/pricing/how-it-works` | `frontend/src/modules/billing/pricing/how-pricing-works.jsx` | link inside Pricing |
| `/billing/contracts/create` | `frontend/src/modules/billing/contracts/contract-create.jsx` | Contracts list button |
| `/super-admin/dashboard` | `frontend/src/modules/super-admin/PlatformDashboardPage.jsx` | Command Center / login landing |
| `/super-admin/platform/lifecycle` | `frontend/src/modules/super-admin/LifecycleOnboardingPage.jsx` | in-page tab or hub tile |
| `/super-admin/tenant-health` | `frontend/src/modules/super-admin/TenantHealthPage.jsx` | in-page tab or hub tile |
| `/super-admin/notifications` | `frontend/src/modules/super-admin/NotificationsPage.jsx` | in-page tab or hub tile |
| `/super-admin/tenant-health/jobs` | `Navigate` | in-page tab or hub tile |
| `/super-admin/commercial/subscriptions` | `frontend/src/modules/super-admin/SubscriptionsPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/entitlements` | `frontend/src/modules/super-admin/EntitlementsPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/plan-entitlements` | `frontend/src/modules/super-admin/PlanEntitlementsPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/overrides` | `frontend/src/modules/super-admin/OverridesPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/usage-diagnostics` | `frontend/src/modules/super-admin/UsageDiagnosticsPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/plan-changes` | `frontend/src/modules/super-admin/PlanChangesPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/evaluation-programs` | `frontend/src/modules/super-admin/EvaluationProgramsPage.jsx` | in-page tab or hub tile |
| `/super-admin/commercial/invoices` | `frontend/src/modules/super-admin/Plane1BillingPage.jsx` | in-page tab or hub tile |
| `/super-admin/governance` | `frontend/src/modules/super-admin/GovernancePage.jsx` | in-page tab or hub tile |
| `/super-admin/governance/privileged-sessions` | `frontend/src/modules/super-admin/SupportAccessPage.jsx` | in-page tab or hub tile |
| `/super-admin/governance/data` | `frontend/src/modules/super-admin/GovernancePage.jsx` | in-page tab or hub tile |
| `/super-admin/governance/configuration` | `frontend/src/modules/super-admin/ConfigurationGovernancePage.jsx` | in-page tab or hub tile |
| `/super-admin/kill-switch` | `frontend/src/modules/super-admin/KillSwitchPage.jsx` | Command Center hub tile (needs check) |
| `/super-admin/production-readiness` | `frontend/src/modules/super-admin/ProductionAcceptancePage.jsx` | Command Center hub tile (needs check) |
| `/super-admin/triage` | `frontend/src/modules/super-admin/TriagePage.jsx` | triage strip |
| `/super-admin/launch-readiness` | `frontend/src/modules/super-admin/LaunchReadinessPage.jsx` | Command Center hub tile (needs check) |
