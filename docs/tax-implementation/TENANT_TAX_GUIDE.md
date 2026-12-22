# Tax guide for organizations (Org Admin and Billing Admin)

Dec 4, 2026

This guide explains how to set up and run automatic tax for your organization, in the order you will meet the screens. It is written for Org Admins and Billing Admins. Menu names are the ones in the left-hand menu.

The one rule to remember: if anything the tax needs is missing, the invoice shows "tax not determined" and cannot be issued. The system never guesses and never charges 0% on its own.

## Who does what

| Role | What you do |
| --- | --- |
| Org Admin | Registers your seller legal entities, proposes switching an entity to governed tax, sets up Stripe and the accounting export (the Finance Approver can also use the accounting export and payout reconciliation). |
| Billing Admin | Records your tax registrations, customer tax addresses and tax IDs, proposes activations, classifies products, issues invoices and credit notes, and clears blocked invoices. |

Zoiko's tax approver decides your proposals. You cannot approve your own proposals, and nobody at your organization approves them on Zoiko's behalf.


## Roles: today, and after the role rules are switched on (15 Dec 2026)

Your organization's roles keep working as they do today until Zoiko switches each rule on. Super Admin decides when; you will be told.

| | Today | After the rules are enforced |
| --- | --- | --- |
| Org Admin | Everything in this guide. | Only the Org Admin connects Stripe, sets provider credentials, records registrations and proposes activations and legal bases, and permanently deletes records. |
| Billing Admin | Also records registrations and proposes activations; can connect Stripe. | Day-to-day invoicing: customers (archive, not delete), products, quotations, invoices, credit notes, customer tax evidence, exceptions. No Stripe connect, no registrations, no activations. |
| Finance Approver | Accounting export and payout reconciliation (new); approves credit notes and refunds; reads tax reports. | Also checks what the others propose: see below. |
| Auditor | Read only. | Read only (customer tax IDs and addresses stay readable). |

**If your organization has a Finance Approver (after the checker rules are enforced):** a new or changed tax registration, an activation request, a debit note, a debit adjustment, and a change to the accounting export setup do not take effect until a Finance Approver other than the person who asked approves them. Nothing is issued and no tax changes while they wait: no document number is used. Open **Tax governance → Approvals → Finance Approver queue** to see what waits; the Finance Approver approves or rejects there (a rejection needs a reason). Activation requests then also go to Zoiko's tax approver, as before. Registrations recorded before the switch stay in effect. **If you have no Finance Approver**, nothing changes: the flows in this guide apply as written. Ask your Org Admin to invite a Finance Approver if you want the second check.

**Screens:** Tax governance is arranged as Setup, Work queues, Reports and Approvals (every page keeps its address). A registration is recorded by **country** and, where the country has them, **state** (ISO codes); registrations recorded earlier were filled in automatically from their jurisdiction, and any that could not be (for example an EU-wide one) show a note asking you to check them with Zoiko; tax is calculated exactly as before. The old tax-rate pages are called **Legacy tax (manual)** and appear only while a seller entity is on the manual regime; they link to Tax governance.

## The set-up path in short

1. Add your seller legal entity (Org Admin).
2. Propose governed tax for that entity (Org Admin). Zoiko approves.
3. Record the entity's tax registration (Billing Admin).
4. Propose an activation for a market (Billing Admin). Zoiko approves.
5. Classify your products (Billing Admin).
6. Record customer addresses and tax IDs (Billing Admin).
7. Create and issue invoices (Billing Admin).

A market can only be activated if Zoiko has made it available. If the market you need is not offered, ask Zoiko.

## Screens

The left-hand **Tax** menu reads: Tax overview (status and the five setup steps), Manual tax rates and Manual tax settings (only while an entity still uses manual tax), Governed tax, Exceptions, Reports and Settings. Every old address still works. Tax > Reports is the one place for tax reports; Governed tax > Reports links to it.

Most tax set-up lives under **Tax > Governed tax** in the left-hand menu (path `/billing/tax/governance/overview`). The sections are tabs along the top of that page.

### Legal entities

- Screen: Tax > Governed tax > **Legal entities** (`/billing/tax/governance/entities`).
- A legal entity is the company that issues your invoices and answers to the tax authority. If you have more than one, add each one.
- Enter its legal name, country and primary tax number. The tax number is stored securely and shown masked (only the last characters are visible).
- Invoices are issued by one seller entity; pick the right one when you create an invoice.

### Registrations

- Screen: Tax > Governed tax > **Registrations** (`/billing/tax/governance/registrations`).
- A registration is a tax number your entity holds in a country or region (for example a UK VAT number), with a start date and, where it applies, an end date.
- Enter the number exactly as issued. For India GST the GSTIN is checked as you type; a number that fails the check cannot be used for India GST invoices, so correct it and record it again.
- Where you charge tax without a registration, you can record a legal basis instead, with the reason and validity dates. A legal basis is approved by Zoiko in the same way as an activation.

### Activations

- Screen: Tax > Governed tax > **Activations** (`/billing/tax/governance/activations`).
- An activation says: this entity charges tax in this market for this kind of sale (for example business services). Propose it, then it waits for Zoiko's approval.
- Status "Waiting for Zoiko tax approval" means the proposal is with Zoiko. A rejected proposal comes back with the reason; fix it and propose again.

### Approval by Zoiko

- You do not need to do anything in a separate screen. Proposals (governed tax for an entity, activations, legal bases, e-invoice obligations) are decided by Zoiko's tax approver.
- Zoiko sees only what is needed to decide: your organization name, the entity's legal name and country, the proposal itself and the status of the registration. Zoiko does not see your invoices, customers or amounts. Where you attach supporting evidence, the approver can view it while the proposal is pending, and every view is recorded.
- The decision and the reason are visible to you on the same screen where you made the proposal.

### Regime switch

- Screen: Tax > Governed tax > **Regime** (`/billing/tax/governance/regime`).
- Each seller entity is either on the older manual tax setup or on governed tax. Switching an entity to governed tax is a proposal (Org Admin). When Zoiko approves, new invoices from that entity are taxed automatically from the approved markets.
- The screen shows whether the entity qualifies yet. If it does not, it tells you what is missing.
- Invoices already issued are never changed by a switch.

### Product classification

- Screen: Tax > Governed tax > **Product classification** (`/billing/tax/governance/classification`).
- Give each product or service a tax class so the right treatment applies. For India, add the HSN or SAC code (services: 6-digit SAC starting 99; goods: 4, 6 or 8-digit HSN).
- Changing a classification makes any open quote stale: the invoice is recalculated before it can be issued.

### Customer tax evidence

- Screen: Tax > Governed tax > **Customer tax evidence** (`/billing/tax/governance/customers`).
- For each customer record the tax address, the buyer's tax ID (for example a VAT number or GSTIN) and any exemption certificate with its expiry date.
- Tax IDs are stored securely and shown masked.
- A certificate that has expired blocks issuing until you replace it. A buyer tax ID that is missing or could not be verified is never treated as a reason to charge 0%.

### Exceptions

- Screen: Tax > **Exceptions** (`/billing/tax/exceptions`).
- This lists draft invoices that cannot be issued yet, why, and who can resolve it (for example "customer address missing" or "no active market for this entity").
- Fix the cause, return to the invoice and issue it. If nothing is blocked the page says so.
- Other helpful screens in the same menu group: Tax > **Review items** (inside Governed tax) for items waiting for a person, and Tax > **Reports** for your own tax totals.
- Three more reports sit in Governed tax for organization admins and finance approvers: **Tax liabilities** (tax collected by seller, tax authority, currency and period, less credit notes; it is a liability owed to the authority, not revenue; pick a range of up to ten years and use Export CSV, which is recorded in the audit log, and note the evidence seal printed under the table), **Rule history** (the rate versions your issued documents actually used, with their valid dates) and **Failed calculations** (calculations that could not complete, grouped by reason, with the owner, severity and next action). Every figure comes from the system; nothing is recalculated on screen.
- **India evidence** (organization admins and finance approvers): record the LUT/bond for a seller entity, the foreign-currency receipt for an invoice, and the SEZ authorisation or OIDAR buyer status for a customer. On **Customer tax evidence**, an Indian customer also shows **Buyer is an SEZ unit: Yes / No**. Answering **Yes** holds invoices to that buyer with the reason INDIA_SEZ_RULES_NOT_APPROVED until the Zoiko Tax Lead approves the SEZ rules; answering **No** later releases them. Export supplies (a buyer or place of supply outside India) and online services from a foreign seller to an Indian consumer are held the same way. Recording evidence does not calculate or change any tax; every entry is kept in the audit log. If you do not tell the system a buyer is a SEZ unit it cannot know, so answer the question for every Indian business customer.

### Issuing invoices and credit notes

- Create the invoice as usual (Invoicing > Invoices). Choose the seller company, and the tax is worked out when you save. The tax shown is frozen at that point; issuing uses exactly that amount.
- A credit note uses the tax of the original invoice, even if rates changed since. Credit notes, debit notes, refunds and cancellations are always available, whatever the state of your tax set-up.
- Amounts follow the currency: for example three decimal places for KWD, none for JPY.

### Accounting export

- Screen: **Payments & Integrations > Accounting Export** (`/organization-admin/accounting-export`). Org Admin only.
- Choose a period and a target:
  - **JSON file download**: builds the whole period for your organization and downloads it to your computer. Nothing is sent anywhere. Each download holds the whole period.
  - **ZoikoSuite**: shows "Not connected" until your ZoikoSuite connection is set up. Until then the option is disabled and cannot be selected.
- A period with nothing to export says "Nothing to export for this period" and saves no file.
- Re-running a period for ZoikoSuite does not create duplicates.
- Past exports are listed in the history table with their readable target names.

### Stripe

- Screen: **Payments & Integrations > Stripe** (`/organization-admin/stripe-onboarding`). Org Admin only. This is the only Stripe screen; the old Billing > Payments > Stripe Connect address sends you here.
- Connect your own Stripe account so customers pay you directly; Zoiko never holds your money.
- Pick the seller legal entity, start the Stripe onboarding, and return. The status shown always comes from Stripe, not from the page you came back from. If Stripe still needs information, the lists "Missing items", "Overdue items", "Needed later" and "Being verified by Stripe" tell you what.
- Use **Refresh status from Stripe** after you finish steps on Stripe's side.
- Until onboarding is complete, customers cannot pay online. If you **Disconnect Stripe account** (you are asked to confirm first), new online payments stop at once. Your payment history, credit notes and refunds you record stay available.
- The same menu group holds **Payout Reconciliation** (`/organization-admin/payout-reconciliation`), which compares Stripe payouts and fees with your invoices and flags differences without changing anything.
- Stripe's own automatic tax is switched off for your payments: the tax on an invoice is the amount Zoiko calculated. If a customer is ever charged more than the invoice balance, the extra is kept as an unapplied payment for you to allocate or refund; it is never lost or refunded automatically.

### India e-invoicing

- If you issue invoices from an Indian entity, record the GSTIN under Registrations and the HSN or SAC codes under Product classification (see above). The invoice shows the tax split as CGST and SGST (same state), IGST (other state) or UTGST (union territory without legislature).
- E-invoicing for India starts only after Zoiko approves an e-invoice obligation for your entity (a proposal like any other, with its effective dates and the document types it covers).
- After it is approved, an invoice for a buyer with a GSTIN waits in "Statutory Pending" until the government portal returns the registration number (IRN) and signed QR code. Only then is it issued. Once issued, the IRN, acknowledgement and QR appear on the invoice and on its PDF.
- If the portal rejects an invoice, it is held with the reason. Correct the cause and it is sent again. A registered invoice can be cancelled only inside the permitted time window; after that, use a credit note.
- If the portal does not answer, the system checks whether the invoice was already registered before it tries again, so you never end up with two registrations.
- A buyer without a GSTIN is not an e-invoice customer, and the normal invoice is used.

## Your Finance Approver (16 Dec 2026)

You can add a Finance Approver from Users > Invite User. They check, in your own organization, the tax registrations you propose, credit notes, refunds, write-offs, debit notes, tax adjustments and accounting-export changes, in **Approvals**. Zoiko's tax approver still gives the final approval to activating a jurisdiction. If you have no Finance Approver, nothing changes: Zoiko's tax approver decides registrations and activations as before. Full explanation: docs/help/FINANCE_APPROVER.md.

## Who can see your tax data

- Your tax data is visible only to your own organization. Zoiko's tax approver sees the limited view described above. Zoiko support staff can see more only through a time-limited access that you can review under **Platform Support Access** (`/organization-admin/privileged-access-log`).
- Tax numbers (entity, registrations, customers, the numbers typed into billing settings) are stored securely and shown masked.

## If something goes wrong

- An invoice that cannot be issued: open Tax > Exceptions.
- An error message may show a short "Reference" code. Quote it when you contact support.
- Waiting for approval: check the proposal's status on its screen; approval is by Zoiko, so there is nothing to do at your end except answer a rejection.

## What the screens now do (UX review, 14 Dec 2026)

- **Issuing, approving and revoking ask first.** Finalizing an invoice, approving or issuing a credit note, approving or withdrawing a proposal, retiring a tax ID and revoking an exemption certificate open a short confirmation that says what will happen. Nothing is sent until you confirm.
- **"Not determined" is not zero.** While tax has not been determined for a governed invoice (no quote, or the quote is out of date), the Tax boxes say "Not determined". The Governed tax panel below them says why and who resolves it.
- **Pages your role cannot open.** You are taken to your start page with a message naming the page you asked for. Ask an organization admin if you need it. (The menu follows your role: a link you cannot use is not shown. Today Billing Admin still has Stripe, as the server allows it; once Stripe connect is Org Admin only, the link disappears for Billing Admin.)

## With a Finance Approver (16 Dec 2026)

Once your organization has an active Finance Approver, a tax registration or activation you propose is first checked by them in Approvals, with a reason if rejected. An activation then goes to Zoiko's tax approver (step 2). Without one, Zoiko's tax approver decides as before. See docs/help/FINANCE_APPROVER.md.

If your last Finance Approver is removed, activations waiting for your check go on to Zoiko's tax approver and your Org Admins are told; other waiting items are decided by another Org Admin (or a sole admin after confirming).
