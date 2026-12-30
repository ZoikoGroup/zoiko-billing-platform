# Tax Roles Guide — Organization Admin and Super Admin

Dec 1, 2026

Tax rules are maintained once by Super Admins for every customer; each organization decides how they apply to its own invoices, and a separate Super Admin approves that decision.

## Roles at a glance

Five roles handle tax: three Super Admin roles and two Organization roles. No person holds two of them for the same change.

| Role | Side | Where they work | What they do |
| --- | --- | --- | --- |
| Tax Reviewer (`tax_reviewer`) | Super Admin | Tax Control Center | Enters official rates with their government source; drafts rule packs and market settings. The "maker". |
| Tax Publisher (`tax_publisher`) | Super Admin | Tax Control Center | Approves and publishes what the Tax Reviewer prepared, with MFA. Never their own work. Usually the Tax Lead. |
| Tenant Tax Approver (new) | Super Admin | Tax Control Center → Tenant approvals | Approves or rejects an organization's tax activation, regime change, legal basis or e-invoice obligation, with MFA. Replaces the Finance Approver for these. |
| Org Admin | Organization | Tax Governance | Registers the company's seller legal entities; proposes switching an entity to GOVERNED tax. |
| Billing Admin | Organization | Tax Governance, invoice editor | Records customer tax addresses, buyer tax IDs and exemption certificates; classifies products; issues invoices and credit notes. Today (role alignment off) also records registrations and proposes activations and legal bases; after those switches are enforced these are Org Admin only (see "Role alignment" below). |

A normal Super Admin (`platform_administrator`) gets none of the three tax roles automatically; each must be assigned on purpose.

## How a tax market goes live for an organization

An organization gets automatic tax on an invoice only after nine steps, passing between the two sides three times.

1. **Tax Reviewer** (Super Admin) enters the official rate and its government source, for example UK VAT 20% from HMRC.
2. **Tax Publisher** (Super Admin) checks it and publishes it with MFA. The market, such as "UK VAT, domestic services", now shows as available.
3. **Org Admin** (Organization) registers the seller legal entity that issues the invoices, and proposes the GOVERNED regime for it.
4. **Tenant Tax Approver** (Super Admin) approves the regime change with MFA.
5. **Billing Admin** (Organization) records the entity's tax registration, such as its UK VAT number and start date.
6. **Billing Admin** proposes an activation: this entity, this market, this transaction class (for example B2B services).
7. **Tenant Tax Approver** (Super Admin) checks the proposal against the registration and approves it with MFA. The approver must be a different person from whoever made the proposal.
8. **Billing Admin** classifies products and records customer addresses and tax IDs.
9. **Billing Admin** creates an invoice. The system calculates the tax, and the invoice can be issued.

If any step is missing, the invoice shows "tax not determined" and cannot be issued. It never charges 0% as a guess.

A legal basis (the recorded reason for charging tax without a registration, used by step 6 instead of a registration) is decided the same way as an activation: the tenant proposes it, the Tenant Tax Approver approves or rejects it with MFA, the organization is taken from the legal-basis record, and the approver cannot be the proposer. A legal basis that was already waiting under the old flow (decided by the organization's Finance Approver) is decided by the Tenant Tax Approver now; nothing needs to be re-entered.

A rejected proposal returns to the Billing Admin or Org Admin with the approver's reason; they fix it and propose again.

## What the Tenant Tax Approver can and cannot see

The approver sees only what is needed to decide one proposal, and nothing about the organization's customers or sales.

| Can see | Cannot see |
| --- | --- |
| Organization name and the seller entity's legal name and country | Invoices, invoice lines, amounts |
| The proposed market, tax type, transaction class and start date | Customers, customer addresses, buyer tax IDs |
| For a legal basis: the market, validity dates, the basis text, whether a document is attached | Anything about the organization's evidence once the proposal is decided |
| While a legal basis, activation or e-invoice obligation is PENDING: the evidence reference and the supporting document, through a view-only "View evidence" action (every view is audited, nothing is shown after the decision) | |
| For an e-invoice obligation: the entity, effective dates, covered document types | |
| Registration status, validity dates and verification result | The full registration number (shown masked, e.g. `GB•••••789`) |
| Who proposed it and when | Exemption certificates and their files |
| Whether the market is published and its gates passed | Payments, Stripe data, reports |

Safeguards on every decision:

- MFA step-up before approve or reject.
- The approver cannot be the person who proposed the change.
- A Super Admin who also holds Tax Reviewer or Tax Publisher cannot approve tenant proposals for a market they authored or published.
- Every decision is written to the audit log with the reason, and the organization's Org Admins can see it.
- A pending proposal is listed in the approvals inbox until decided; it never auto-approves.

## Where each tax screen lives

Registrations, activations, product classification and customer evidence stay in Org Admin, because the tenant is the seller; Super Admin compliance holds the global rules and the approval and monitoring of tenant proposals, never the tenant's data entry.

The specs are explicit on this:

- **Tax Close-out §5.1:** for tenant invoices, the tenant's authorised finance administrators supply registration evidence for their own seller entities, subject to validation and approval. Zoiko's own IDs must never be substituted.
- **Handoff §11:** "Entity Registrations" is a tenant screen, private and entity-scoped.
- **Handoff §12.1 and §02:** global tax-law reference data may be shared, but tenant registrations, tax IDs and obligations are protected, and Super Admins have no standing read access to them.
- **Handoff §02 (multi-entity):** registrations and tax liability belong to the issuing legal entity, not to Zoiko or the whole tenant.

| Screen or data | Owner | Where it lives |
| --- | --- | --- |
| Official rates, sources, rule packs | Tax Reviewer / Tax Publisher | Super Admin → Tax Control Center |
| Market availability (which countries Zoiko supports) | Tax Publisher | Super Admin → Tax Control Center |
| Certification register, G1–G8 gates, capability flags | Release signatories | Super Admin → Tax Control Center |
| Provider catalogue and health | Tax Publisher / Ops | Super Admin → Tax Control Center |
| Approval of tenant activations, regime changes and legal bases | Tenant Tax Approver | Super Admin → Tenant approvals (redacted view) |
| Compliance monitoring across tenants | Tenant Tax Approver / Ops | Super Admin → compliance dashboard with counts only: pending approvals, registrations expiring, blocked invoices per tenant, no raw IDs |
| Seller legal entities | Org Admin | Org Admin → Tax governance → Legal entities |
| Tax registrations and legal bases | Org Admin / Billing Admin | Org Admin → Tax governance → Registrations |
| Activation proposals and regime proposals | Org Admin / Billing Admin | Org Admin → Tax governance → Activations, Regime |
| Product classification | Billing Admin | Org Admin → Tax governance → Product classification |
| Customer tax evidence and exemption certificates | Billing Admin | Org Admin → Tax governance → Customer tax evidence |
| Tax liabilities, effective rule history, failed calculations | Org Admin / Finance Approver | Org Admin → Tax governance → Tax liabilities, Rule history, Failed calculations (menu items hidden from other tenant roles; the API refuses them too) |
| India supply evidence (LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status) and the customer answer "Buyer is an SEZ unit" | Org Admin / Finance Approver | Org Admin → Tax governance → India evidence; Customer tax evidence (the SEZ question shows only for customers with an Indian address). Audited, tenant-scoped; menu item hidden from other tenant roles |

Why registrations should not move to Super Admin:

- **Liability.** The tenant is the seller and answers to the tax authority for its own registrations; Zoiko staff cannot attest to them.
- **Privacy.** Moving them would give Super Admins standing access to tenant tax IDs, which the specs forbid.
- **Scale.** Zoiko staff would become data-entry clerks for every tenant's legal entities.

If the Zoiko Payroll compliance centre is the model, the parts that carry over are the Super Admin approval queue, cross-tenant monitoring by counts, and the global reference data. Tenant data entry stays with the tenant.

UI text (updated 14 Dec 2026, UX-019): the Tax governance header now reads "Activations and regime changes are approved by Zoiko's tax approver; other proposals by a different finance approver in your organization." Both statements are true today: activations and regime changes go to Zoiko, classifications and provider connections stay with the tenant's finance approver.


## Role alignment: how it works today, and after it is switched on (15 Dec 2026)

The specs give some actions to fewer roles than the system allowed (Billing Admin passes most Org Admin checks). Each action has its own switch with three modes, set by the Super Admin in the server environment (`ROLE_ALIGNMENT_MODES`, for example `{"stripe_connect.manage": "audit"}`; `ROLE_ALIGNMENT_MODE` sets the default for every action). The default is **off**.

| Mode | What happens |
| --- | --- |
| off | Exactly today's behaviour. Nothing is counted. |
| audit | Today's behaviour, and every request the new rule would refuse (or hold) is counted per organization, action and role. See Super Admin → Role alignment. |
| enforce | The new rule decides. A role outside it gets "This action requires … privileges"; a held action waits for the Finance Approver. |

**Who can do what: today (off) and after enforce**

| Action (switch name) | Today | After enforce |
| --- | --- | --- |
| Connect, sync or disconnect Stripe (`stripe_connect.manage`) | Org Admin, Billing Admin | Org Admin only |
| Replay a Stripe webhook (`stripe_webhook.replay`) | Org Admin, Billing Admin | Org Admin only |
| Tax provider credentials (`provider_credentials.manage`) | Org Admin, Billing Admin | Org Admin only |
| Record or change a tax registration (`tax_registration.write`) | Org Admin, Billing Admin | Org Admin only |
| Propose or withdraw an activation (`tax_activation.propose`) | Org Admin, Billing Admin | Org Admin only |
| Propose or withdraw a legal basis (`legal_basis.propose`) | Org Admin, Billing Admin | Org Admin only |
| Accounting export (`accounting_export.use`) | Org Admin, Billing Admin, Finance Approver | Org Admin, Finance Approver |
| Payout reconciliation (`payout_reconciliation.manage`) | Org Admin, Billing Admin, Finance Approver | Org Admin, Finance Approver |
| Permanently delete customers (`customer.hard_delete`) | Org Admin, Billing Admin | Org Admin only (Billing Admin archives) |
| Bulk-delete draft invoices (`invoice.bulk_delete_drafts`), bulk-delete products (`product.bulk_delete`) | Org Admin, Billing Admin | Org Admin only |

Already in force for everyone, with no switch: a new or changed registration waits for the Finance Approver whenever the organization has one, on every screen (since 30 Dec 2026, item 212; the `tax_registration.checker` switch was removed). It is stored as PENDING and not used for tax until a Finance Approver other than its maker approves; with a change, the registration stays as it was. Without a Finance Approver it takes effect at once and is marked "No tenant check". Registrations recorded earlier keep their record. Also: the Finance Approver has accounting export and payout reconciliation (it only adds access), and a customer that has invoices or other billing documents cannot be permanently deleted (archive it instead).

**Held actions: the Finance Approver as checker.** These switches never refuse a role; they make the action wait for a second person when the organization has an active Finance Approver. An organization **without** a Finance Approver keeps today's flow in every mode.

| Action (switch name) | Today | After enforce, when the organization has a Finance Approver |
| --- | --- | --- |
| Activation request (`tax_activation.checker`) | Zoiko's tenant tax approver decides | The Finance Approver approves first (step 1 of 2), then Zoiko's tax approver. If the organization loses its last Finance Approver, today's flow applies. Requests created before the switch are not re-routed. |
| Debit note (`debit_note.approval`) | Issued by the Billing Admin or Org Admin | Held with no number and no tax effect; issued when a Finance Approver other than the creator approves. Credit notes keep their existing maker-checker. |
| Tax adjustment, debit kind (`tax_adjustment.approval`) | Issued at once | Same as a debit note |
| Accounting export setup and manual correction or redrive (`export_setup.approval`) | Immediate | Held for the Finance Approver. Not per batch: running or downloading an export is never held, and automated exports run on their own once their setup is approved. |

Not built: Finance Approver approval of period close (decision C5, a separate task).

**Switching on, one action at a time.** (1) Set the action to `audit` and read Super Admin → Role alignment after a normal period: it lists, per organization, what would be refused or held and which organizations have no Finance Approver. (2) Tell the affected organizations (or ask them to invite a Finance Approver). (3) Set the action to `enforce`. To go back, set it to `off`; nothing is lost.

## Finance Approver: a tenant role, end to end (16 Dec 2026)

The Finance Approver (FA) is a role inside the tenant. Organization Admin makes and the FA checks; nobody checks their own entry (enforced on the server).

| Change | Maker | Checker |
| --- | --- | --- |
| Tax registrations, legal bases | Org Admin | FA (no FA: today's flow, Zoiko tenant_tax_approver) |
| Activations | Org Admin proposes | FA first, then Zoiko tenant_tax_approver |
| Credit notes, refunds, write-offs | Billing / Org Admin | FA |
| Debit notes, tax adjustments | Billing / Org Admin | FA when the tenant has one |
| Export setup, manual correction, redrive | Org Admin | FA |
| Export runs and downloads | Org Admin or FA | none |
| Period close (new, flag TENANT_PERIOD_CLOSE) | Org Admin | FA |
| Reports (tax liability, rule history, failed calculations, payout reconciliation, India evidence) | view / export: Org Admin and FA | none |

The FA cannot change organization settings, users or roles; cannot create or edit customers, products, quotes or invoices; cannot issue invoices; cannot connect payments; cannot change tax setup. They can view invoices and customers read-only. The Approvals screen (`/billing/approvals`) lists everything waiting; a tenant with no FA sees the warning on the Users page. Flags (all default off): the per-action role-alignment modes, `TENANT_PERIOD_CLOSE`, `APPROVAL_THRESHOLD_MODE`; would-refuse / would-hold / would-redirect counts are in Super Admin > Role alignment. See docs/help/FINANCE_APPROVER.md.

## What changes after the planned implementation

Super Admins get more control screens; organizations mostly see fewer but safer options and clearer invoice states.

| Change | Super Admin side | Organization side |
| --- | --- | --- |
| Tenant Tax Approver role | New "Tenant approvals" inbox in the Tax Control Center. | Proposals go to Zoiko's approver instead of an in-house Finance Approver. |
| Certification register and G1–G8 gates | New register screen; each market scope needs Legal, Finance, Tax Lead, QA, Security, Ops, Procurement and CTO sign-off. | Only fully signed markets appear as options. |
| Six capability flags | Turn Payments, Native tax, Provider tax, Tenant-managed, E-invoice and Reporting on per scope; all start OFF. | A feature appears only when its flag is on. |
| Statutory FX | Tax Lead publishes the approved rate source and method per country. | Foreign-currency invoices show the official tax rate used, or are held if it is missing. |
| AvaTax for US and Canada | Enables the provider per market once the contract is signed. | Billing Admin connects the organization's own AvaTax account. |
| India GST and IRP | Publishes the India pack and gateway. | Adds GSTIN and HSN/SAC codes; invoices wait in Statutory Pending until the IRN and signed QR arrive. |
| Encrypted tax IDs | Still no access to tenant tax IDs. | Tax IDs are encrypted and shown masked. |
| Stripe hardening | Stricter webhook and Connect settings. | Stripe-hosted onboarding; disconnecting stops new online payments at once; payouts and fees reconcile to invoices. |

## Design change from the spec

Tax approvals move from the organization's Finance Approver to a Super Admin Tenant Tax Approver; this amends ZB-TAX-ARCH-001 §12.1 and §18, which say Super Admins have no default access to tenant tax data.

The narrow view in the section above keeps the change close to the spec's intent. Management should still record it as an approved amendment in the close-out register (Engineering Close-out §14), owner Mr Lennox.

Scope of the change: tax activations, tax regime changes and (R2-3) legal bases. Refunds, discounts, write-offs and billing credit notes keep their current approval flow. Still with the organization's Finance Approver: product classifications, provider connection mode changes, voids, manual resolutions, shadowing and pseudonym acknowledgements. (R2-14) E-invoice obligations (P1-5) moved to the Tenant Tax Approver too; a platform administrator alone changes the certification flag modes (Super Admin, Platform, Certification modes), shown read-only to release signatories, the Tax Publisher and the Auditor.

Code changes needed:

- [x] Add `tenant_tax_approver` to `PlatformRole` in `backend/app/modules/auth/models.py`, as an explicit-only capability not implied by `platform_administrator`.
- [x] New dependency `get_current_tenant_tax_approver` (in `core/capabilities.py`, capability `tenant_tax.decide`); use it on `/tax/activations/{id}/approve`, `/reject` and the regime-change decision endpoints in `backend/app/modules/tax/router.py`.
- [x] Approval endpoints take the organization from the proposal record, not from the approver's login (a Super Admin has no organization).
- [x] Remove `ROLE_SUPER_ADMIN` from `get_current_finance_approver` in `backend/app/core/dependencies.py`, so general Super Admins cannot approve tenant finance actions.
- [x] A redacted proposal view that returns only the "can see" fields; masked registration number.
- [x] Block approval by anyone who authored or published the market involved; keep the existing "not the proposer" check.
- [x] "Tenant Approvals" screen in `frontend/src/modules/tax-control-center/TenantApprovalsScreen.jsx` (own route /super-admin/tax-approvals per D6; reuses the shared inbox components, not `ApprovalsInboxScreen.jsx` itself, because the data and actions differ).
- [x] Org-side screens show "Waiting for Zoiko tax approval" and the decision with its reason.
- [x] Tests: approver cannot read invoices, customers or tax IDs; cannot approve own proposal; general Super Admin is refused; audit entry written.
- [x] R2-3: `POST /api/v1/tax/legal-bases/{id}/approve` and `/reject` use `get_current_tenant_tax_approver` (MFA step-up, organization from the record, approver is not the proposer); the legal basis appears in the Tenant Approvals inbox (`kind: legal_basis`) and in the Compliance Dashboard pending count; Tax governance shows "Waiting for Zoiko tax approval" for a proposed legal basis. Tests: `tests/privacy/test_legal_basis_approver.py`.

- [x] R2-14: `POST /api/v1/tax/einvoice-obligations/{id}/approve` and `/reject` use `get_current_tenant_tax_approver` (eight approver routes in total); evidence view endpoints under `/api/v1/super-admin/tenant-tax-approvals/{kind}/{id}/evidence`; Certification modes screen `/super-admin/certification-modes`; `organizations.tax_no` encrypted and masked. Tests: `tests/privacy/test_einvoice_obligation_approver.py`, `test_approver_evidence_view.py`, `test_cert_modes_panel_r214.py`, `tests/test_org_tax_no_encrypted.py`.

## Finance Approver (16 Dec 2026)

The Finance Approver is the tenant's own checker for tax registrations, activations (step 1 of 2), credit notes, refunds, write-offs, debit notes, tax adjustments, export setup, period close and approval limits. Maker and checker must differ; the server enforces it. See docs/help/FINANCE_APPROVER.md and docs/ux/FINANCE_APPROVER_RULES.md.

Without a Finance Approver (16 Dec 2026, afternoon): another Org Admin who is not the maker decides credit notes, refunds, write-offs, debit notes, tax adjustments, export setup changes and held registrations; a sole Org Admin may approve their own entry after confirming (audited as SINGLE_USER_SELF_APPROVED). Activations go to the platform tenant_tax_approver. See docs/ux/FINANCE_APPROVER_RULES.md.
