# UX gap report (14 Dec 2026)

Basis: `SCREEN_INVENTORY.md` (155 routes), `WALKTHROUGH_RESULTS.md` (322 role × screen visits, 13 form probes), code reading, and the three tax guides.
Local, synthetic organisation only. Screenshots are synthetic. DRAFT: pending Tax Lead review where a tax statement is involved.

Severity: **P0** misleading or unsafe for a user making a money or legal decision; **P1** a user gets stuck, misreads, or an accessibility/consistency failure on a core path; **P2** polish and noise.
"Behaviour change" = the fix would alter a tax result, a permission, or an API contract. Those rows are **not** fixed in Part 5; they are decision questions.

## Summary

| Severity | Found | Fixable without behaviour change | Needs a decision |
|---|---|---|---|
| P0 | 2 | 2 (both FIXED) | 0 |
| P1 | 10 | 9 | 1 |
| P2 | 7 (UX-020 is not an issue) | 2 | 5 |

## Issues

| ID | Sev | Screen / role | Problem | Proposed fix | Behaviour change? | Evidence | Status |
|---|---|---|---|---|---|---|---|
| UX-001 | P0 | Invoice detail (held, quoted-stale, refused) — Billing Admin, Org Admin, Finance | When governed tax is not determined the top summary card and the "Tax Summary" box both show **Tax £0.00**, next to a "Finalize" button. A reader takes 0.00 as "no tax". The panel further down says "Tax not determined" and why. | Show "Not determined" in the card and the Tax Summary box when the governed tax status is not FRESH/COMMITTED. Display only; stored amounts and the engine are untouched. | No | [held invoice](screenshots/invoice-held/billing-1440.png) | **FIXED** `1f3b7a2` |
| UX-002 | P0 | Finalize invoice, Issue / Approve / Void credit note, Approve proposal (tenant two-person), Withdraw, Revoke certificate, Retire tax ID | Legally significant or irreversible actions run on one click. The only confirmation is `window.confirm` for deleting a draft; the MFA step-up prompt appears only if the server asks and does not say what will happen. | Use the existing `ConfirmDialog` with the consequence in plain words ("Issuing fixes the tax and the invoice number; it cannot be edited afterwards."). | No | [credit note](screenshots/credit-note-detail/) | **FIXED** `1f3b7a2`, `3082bdf` |
| UX-003 | P1 | Billing Admin and tenant auditor on Liabilities, Rule history, India evidence, Failed calculations; Billing, Finance, Auditor on any Organization Admin page | The user is sent to another page with no message. They cannot tell whether the link is broken or they lack access. (10 tenant combinations in the walkthrough.) | Keep the redirect target; show a one-line notice on the landing page: "You don't have access to X. Ask an organization admin." | No (message only) | [results](WALKTHROUGH_RESULTS.md#wrong-side-direct-urls) | **FIXED** `09cc682` |
| UX-004 | P1 | Sidebar, Billing Admin: Payments > Stripe | Menu item for a page the route guard refuses (redirects to the dashboard). TENANT_TAX_GUIDE says Stripe is Org Admin only. | Either hide the item (menu change) or allow the role (permission change). | **Yes — decision** | [org-stripe](screenshots/org-stripe/billing-1440.png) | decision Q1 — **FIXED 15 Dec**: Stripe menu hidden from Billing Admin unless the server capability list allows it |
| UX-005 | P1 | Tax exceptions (all tenant roles), Tax Control Center sources and rates, Super Admin webhook inbox, at 390 px | Page scrolls sideways; tables are cut off. | Wrap the tables in a scroll container with a visible edge; stack filter controls. | No | [exceptions 390](screenshots/tax-exceptions/org-admin-390.png), [sources 390](screenshots/tcc-sources/tax-reviewer-390.png), [webhook 390](screenshots/sa-webhook-inbox/tax-publisher-390.png) | **FIXED** `9b877be` (exceptions and webhook inbox re-measured at 390 px: no sideways scroll; sources and rates no longer overflow either) |
| UX-006 | P1 | Customers, Products, Invoice detail, Credit-note detail, Org dashboard, Org users, Accounting export, Support access, Ops health, Pilot readiness, Webhook inbox, Market capabilities | axe `color-contrast` (serious), 46 nodes: light-grey helper text and muted badges fail 4.5:1. | Darken the muted text token used there (slate-400 → slate-600 on white). | No | [customers](screenshots/customers-list/org-admin-1440.png) | **FIXED** `0d725ed` + 203ed70 on customers, Org users, Org dashboard, invoice detail (axe clean on re-run). Not re-run: credit note, accounting export, support access, ops health, pilot readiness, webhook inbox, market capabilities |
| UX-007 | P1 | Organization users | A `<select>` has no accessible name (axe `select-name`, critical). | Add `aria-label`. | No | [org-users](screenshots/org-users/org-admin-1440.png) | **FIXED** `a3b8d5f` |
| UX-008 | P1 | Products > Add Product | 8 of 12 fields have no label (placeholder only); an empty submit shows no message at all. | Add labels and the required-field message used on other forms. | No | [forms](WALKTHROUGH_RESULTS.md#forms) | **FIXED** `17e98b4` |
| UX-009 | P1 | Tax governance > Add seller entity (and other forms using the API message) | Over-long text produces the raw server text "String should have at most 255 characters". | Map to "must be 255 characters or fewer". | No | [entity form](screenshots/forms/gov-entities-Add_entity.png) | **FIXED** `a3b8d5f` |
| UX-010 | P1 | Customers > New Customer | Esc does not close the dialog; one field unlabelled. | Close on Esc, add the label. | No | [forms](WALKTHROUGH_RESULTS.md#forms) | **Partly**: Esc is by design (the dialog asks about unsaved edits when the probe had typed text). A new test (`customer-form-dialog.a11y.test.jsx`) shows every control inside the dialog is labelled, so the unlabelled field the first walk saw is not in the dialog itself; not reproduced on the second walk, still open for the reviewer to point to |
| UX-011 | P1 | Exceptions and held-invoice reasons | Fallback shows the raw machine code (`m.code`) when no message exists; owner shown as a code if unmapped. | Pass through `humanize()` and add "what to do" text. | No | `tax/exceptions.jsx:95` | **FIXED** `980b0e5` |
| UX-012 | P1 | Whole product | Same concept, three names: "seller entity" (forms), "Legal entities" (menu), "entity" (messages). "Tax > Exceptions" and "Failed calculations" overlap (D1). | Use "Seller entity" in forms and menus; keep both pages but cross-link. | No (labels) | [overview](screenshots/gov-overview/org-admin-1440.png) | **FIXED** `037c52d` (wording; menu and button names unchanged) |
| UX-013 | P2 | Invoice detail | Every invoice page makes two calls that return 404 for non-IRN invoices (`/api/v1/tax/einvoices`, `/api/v1/tax/operations`). The code tolerates it, but the console shows errors. | Return an empty result instead of 404, or skip the call for non-India invoices. | **Yes — API contract** | [results](WALKTHROUGH_RESULTS.md) | decision Q3 — **FIXED 15 Dec**: own non-India document returns 200 `{applicable:false}`, another tenant's still 404; UI treats it as none; tests for both |
| UX-014 | P2 | Super Admin shell as tax roles; tenant roles on several pages | Background calls return 403 on every page (triage, privileged access, attention counts, notifications, configuration, tax-rates summary, template-rows, settings health, audit-logs, debit-notes). Users see nothing wrong, but the console is full of errors and the panels they feed are silently missing. | Skip calls the role can't make, or hide the panel. | **Yes** (needs a permission map) | [results](WALKTHROUGH_RESULTS.md) | decision Q4 — **FIXED 15 Dec**: `GET /api/v1/me/capabilities`; invoice, subscription, contract, payment, dashboard, customers and approvals screens skip calls the role cannot make; server still enforces; second walk shows no 403 on those screens |
| UX-015 | P2 | Tax governance | 20 tabs in one horizontally scrolling row. | Group into Setup / Evidence / Reports. | No, but a redesign — not done | [overview](screenshots/gov-overview/org-admin-1440.png) | decision Q5 — **FIXED 15 Dec**: tabs regrouped Setup / Work queues / Reports / Approvals (navigation only) |
| UX-016 | P2 | Tax menu | Legacy pages (Tax Rates, Configuration, Reports, Settings, Dashboard) sit next to Tax Governance without saying which is current. | Label legacy pages or merge. | Maybe | inventory D2–D9 | decision Q2 — **FIXED 15 Dec**: titled "Legacy tax (manual)", shown only for organisations on the legacy regime, banner links to Tax governance |
| UX-017 | P2 | Registrations form | Jurisdiction is a single dropdown, not country + state/province like the entity and customer forms. | Reuse the geo fields. | Maybe (stored value shape) | — | decision Q6 — **FIXED 15 Dec**: country (ISO 3166-1) and state (ISO 3166-2) dropdowns, additive migration, backfill, review list; tax results byte-identical (test) |
| UX-018 | P2 | 28 orphan routes | Routes with no sidebar entry (reachable only by link). | Review which are intended. | No | inventory | open (listed in inventory) |
| UX-019 | P2 | TAX_ROLES_GUIDE | Guide still says "every proposal needs a different finance approver"; the screen says Zoiko's tax approver decides. | Edit the guide. | No | guide | **FIXED** `3fa3a99` |
| UX-020 | P2 | Tenant sidebar | "Your organization doesn't have a Zoiko plan yet" banner shows on every page for the seed org. Seed artefact, not a defect. | None | — | — | not an issue |

## Top 10 (by user harm)
UX-001, UX-002, UX-003, UX-004, UX-005, UX-006, UX-008, UX-009, UX-011, UX-012.

## Duplicates and orphans
Nine duplicate or overlapping screens (D1–D9) and 28 routes without a sidebar entry are listed in `SCREEN_INVENTORY.md`.

## Journey review

| Journey | Result |
|---|---|
| **J1** New Org Admin: find tax setup → seller entity → registration → activation → regime | Tax setup is reachable (Tax > Tax governance) but sits among 20 tabs, with no first-run checklist. The seller-entity form is now clear (country, state, timezone pickers, plain errors) apart from UX-009. After "Propose activation" the page says "Waiting for Zoiko tax approval", which answers "who approves". The registration form still uses a single jurisdiction list (UX-017). "Propose switch to governed" did not open a dialog for the Org Admin in the seed (button did not respond within 4 s); needs a check before sign-off. |
| **J2** Billing Admin: customer → product → quote → invoice → HELD → credit note | Customer and product forms work but have the label gaps in UX-008/010. The held invoice explains why and who resolves it in the panel, but the headline numbers say £0.00 (UX-001). Finalize has no confirmation (UX-002). Credit-note approve/issue/void are one click (UX-002). |
| **J3** Finance Approver: approvals, liability report, CSV, failed calculations | Finance can open exceptions and the liability report. The narrow layout of exceptions breaks (UX-005). Failed calculations is redirected silently for Billing Admin and tenant auditor (UX-003). |
| **J4** Platform tax roles: review → approve → publish; tenant approver; release signatory | Roles land on screens they can use. Screens they can't use show a no-access page (good) but the shell fires 403s in the background (UX-014). Approve/publish have no consequence text (UX-002). |
| **J5** Org Admin: accounting export | Page renders; the seed run is in BLOCKED state and the page states why. Contrast failures (UX-006). Not tested: a real file download. |

## Decision questions
1. **Stripe for Billing Admin:** hide the menu item (matches the guide), or give Billing Admin access to `/organization-admin/stripe-onboarding`?
2. **Legacy Tax pages:** keep, label as legacy, or retire in favour of Tax governance?
3. **404 from `einvoices` / `operations`:** change the API to return an empty result for non-IRN documents?
4. **Background 403s:** do you want a per-role capability list from the server so the UI stops asking?
5. **Tax governance tabs:** approve a regrouping (a redesign)?
6. **Registrations:** switch the jurisdiction list to country + state? It changes what is stored.

## After the fixes (14 Dec 2026)

Fixed: UX-001, 002, 003, 005, 006 (4 screens verified), 007, 008, 009, 011, 012, 019. Partly: UX-010. Open and needing a decision: UX-004 (P1), 013–017. Open, no behaviour change: UX-018.
After screenshots: [held invoice](screenshots/after/invoice-held-billing-1440.png), [Finalize confirmation](screenshots/after/invoice-finalize-confirm-billing-1440.png), [no-access notice](screenshots/after/no-access-notice-billing-1440.png), [exceptions at 390 px](screenshots/after/tax-exceptions-org-admin-390.png).
Not done and why: no live re-run of all 322 visits after the fixes; only the screens named above were re-measured. The register row for UX-004 is `UX-004` in `docs/tax-implementation/CLOSEOUT_REGISTER.md`.

## Second walkthrough (15 Dec 2026)

Scope: 4 tenant roles x 20 screens, then the platform roles on the five Super Admin screens (see `walkthrough-pass2.json`). Local, synthetic data only, extended seed (payment, refund, subscription, credit note).
- Final clean run: 100 visits (4 tenant roles x 20 screens, 4 platform roles x 5 Super Admin screens), no page errors, layout overflow, error boundaries or serious axe findings. Tenant roles: no 403 on any screen. Remaining: the Super Admin shell still makes background calls (attention counts, triage, notifications, configuration, privileged-access) that return 403 for auditor, reliability-operator, tax-publisher and release-signatory (20 visits). Users see nothing wrong; this is the platform half of UX-014 and is still open.
- New contrast findings fixed: queue screen "Nothing is waiting"/"Loading" (muted text token slate-500 to slate-600; also lifts every screen that uses it), credit-note "Remaining Balance" (amber-600 to amber-700), accounting-export labels, support-access empty text. Also the no-access page (shared component: helper text and reference line) and the ops-health note. Final run: no colour-contrast violation on any of the 100 visits.
- Decision 7 checked: customer billing/shipping country are dropdowns; the billing address is one free-text box (no state field, not changed: storage shape); tax-evidence address forms and the seller entity form use country/state dropdowns.
- Not done: UX-018 (open, no behaviour change); UX-010 as above.

## Third walkthrough: payments, refunds and subscriptions (17 Dec 2026)

Scope: 4 tenant roles x 23 screens (92 visits) at 1440 and 390px on the money seed (`backend/scripts/seed_ux_money.py`: payments in every state, refunds in every state, synthetic disputes, subscriptions in every state with one renewing tomorrow), local and synthetic only; Stripe internals untouched. Result before fixes: no page errors, no horizontal overflow at 390px, no error screens, no failed requests (403/500); serious accessibility findings on the screens below. After the fixes the only open item is the role-access decision. Results: `walkthrough-pass3.json`. Disputes have no tenant screen of their own (the model is fed by Stripe webhooks), so only the seed and the payment detail were covered.

| ID | Sev | Screen / role | Problem | Proposed fix | Behaviour change? | Evidence | Status |
|---|---|---|---|---|---|---|---|
| UX-021 | P1 | Payment, refund, write-off, collections, dunning, subscription detail (all roles) | Solid green action buttons: white on emerald-600 = 3.65:1 (needs 4.5). | emerald-700 (hover 800). | No | `walkthrough-pass3.json` | **FIXED 17 Dec** |
| UX-022 | P1 | Payment detail "Unallocated", refund "Failure Reason" | amber-600 and red-600 text: 3.19:1 and 4.36:1. | amber-700, red-700. | No | pass 3 | **FIXED 17 Dec** |
| UX-023 | P2 | Payments, refunds, subscriptions dashboards; subscription settings | Small grey badges and code chips (slate-500 on slate-100, 4.34:1), a number preview (slate-400, 2.63:1), the dashboard footnote (slate-400, 2.45:1). | slate-600/700 (the shared priority badge too). | No | pass 3 | **FIXED 17 Dec** |
| UX-024 | P1 | Subscription create wizard (Org Admin, Billing Admin, Auditor) | Five date inputs had a visible label but no accessible name; card hints 4.44:1. | aria-labels; slate-600 hints. | No | pass 3 | **FIXED 17 Dec** |
| UX-025 | P2 | Subscriptions, payment settings (Finance Approver) | A Finance Approver who opens Subscriptions or Payment settings is sent to Approvals with a no-access notice. Correct for the role as built; no layout or error problem. | Decided 16 Dec: Finance Approver reads Subscriptions (list and detail) only; payment settings stay Org Admin only. | Yes (role access) | pass 3 | **FIXED 16 Dec** (menu, route guard, hidden actions, tests) |

## Sidebar highlight and Approvals intro (21 Dec 2026, next batch)

Found in use: the sidebar lit "Legacy tax (manual)" on every `/billing/tax/governance/*` page, and several pages lit nothing (collections case, Stripe callback, Org Admin notifications, most Super Admin commercial pages, governance, tenant health, notifications, launch and production readiness). No permission or API change.

| ID | Sev | Screen / role | Problem | Fix | Behaviour change? | Status |
|---|---|---|---|---|---|---|
| UX-026 | P1 | Sidebar, all roles | The highlighted item was decided per section by "the link whose address is a prefix of the page", so a page could light the wrong item (Legacy tax on Tax Governance pages) or none. | One item is current for the whole sidebar: the most specific match across everything the role sees. Items may list extra route prefixes in `match` and may be `exact`. Tax Governance owns `/billing/tax/governance/*`; Legacy tax (manual) is only `/billing/tax`; Tax Control Center owns `/super-admin/tax/*`; Receivables & Collections owns `/billing/collections/:id`; Stripe owns the Connect callback; Command Center Hub owns governance, tenant-health, notifications and launch-readiness; Organizations owns platform/lifecycle; Products & Pricing owns `commercial/*` except invoices (Financial Operations Hub); System Health owns production-readiness; Org Admin Dashboard owns notifications. | No | **FIXED 21 Dec** |
| UX-027 | P2 | Sidebar, Products and Pricing sections | Two links both named "Pricing Plans". They are two different pages (product pricing plans, and the commercial pricing engine). | The Products link is now "Product Pricing Plans". Org Admin sees "Zoiko Subscription" once (checked by a test). | No | **FIXED 21 Dec** |
| UX-028 | P1 | Approvals (Org Admin) | The intro always said a Finance Approver decides, even when the organization has none; the add-a-Finance-Approver banner showed only while something waited. | The server says who decides (`approver_situation`: finance_approver, org_admins, sole_admin). Intro: "A Finance Approver decides these." / "Your organization has no Finance Approver, so another Org Admin decides (never the person who asked)." / "You're the only admin: you can approve your own requests after confirming. Add a Finance Approver for a second check." The banner with the link to Users shows whenever there is no Finance Approver. | No (text only; additive API field) | **FIXED 21 Dec** |

Guard: `components/BillingShell.activeItem.test.jsx` opens every `/billing`, workspace, Org Admin and Super Admin route for every role that has a sidebar and requires exactly one current item, the expected one (Finance Approver and Auditor: at most one, as some pages are outside their allow-list). A new route without a row, or without a `match`, fails it. Not done: a browser check of the highlight (covered by the test only).


## Production findings, org AMAZONS (22 Dec 2026)

Found on production with a sole Org Admin and no Finance Approver. No permission or tax-result change; one additive API field (`approval_situation`) and two read-only endpoints/fields (`/accounting-export/downloads`, `context.sellers`).

| ID | Sev | Screen / role | Problem | Fix | Status |
|---|---|---|---|---|---|
| UX-029 | P1 | User Management banner (Org Admin) | Said "Approvals will go to Zoiko", which is only true for tax activations. | One text per situation from `GET /users/approver-status` (`approval_situation`: finance_approver, org_admins, sole_admin; `message`). Sole admin: "You're the only admin: you approve your own ... after confirming. Tax activations are approved by Zoiko. Period close needs a Finance Approver." 2+ admins: another Org Admin (never the requester) approves. Finance Approver present: no banner. | **FIXED 22 Dec** |
| UX-030 | P1 | Approvals page | Two banners with different words (intro text plus banner). | Same server text (`approval_fallback.MESSAGES`, also used by the endpoint above); one banner, short neutral intro. | **FIXED 22 Dec** |
| UX-031 | P2 | Tax governance header | Said every other proposal is approved by a different finance approver. | Activations by Zoiko; other proposals by your Finance Approver, or another Org Admin (you after confirming if you are the only admin). | **FIXED 22 Dec** |
| UX-032 | P1 | Tax governance Overview | Seller shown as "CODE - legal name"; an entity saved with "NA" showed as "NA". | Shows legal name and country; an incomplete entity (placeholder name such as NA, N/A, or no country) shows "Complete this entity" linking to Legal entities. "NA" is the placeholder text saved in the entity's name or country when the form was filled in only to get past it; the code does not invent it. | **FIXED 22 Dec** |
| UX-033 | P1 | Tax governance tabs | 22 tabs, many technical. | MFA, Shadow compare, Retroactive analysis, Remediation, Provider transactions and Reference rates sit under a collapsed Advanced group (opens when one of them is the current page). Provider connections, Provider transactions and Failed calculations are listed only once an entity is governed. The "Finance Approver queue" tab is gone; its route redirects to /billing/approvals. Every route still works. | **FIXED 22 Dec** |
| UX-034 | P1 | Accounting export | Seller "Not recorded", Environment "Not recorded", Destination "ZoikoSuite" though not connected, dates in the browser's style, legacy file as the main button, run-only columns for downloads. | Seller dropdown (primary default; the export is filtered to that seller entity; documents with no seller belong to the default one; a payment follows the invoices it is allocated to; a foreign seller id is a 404). Environment is the configured name (Production when unset). Destination "File download" until connected. CSV + JSON package is primary; the old JSON file is under Legacy format with a note. Dates typed and shown in the organization's style (dd/mm/yyyy for India). A Downloads table (by, when, format, file, seller, period) from the audit log; Sent/Failed/Delivery/Reconciliation only in the ZoikoSuite runs table. Send to ZoikoSuite and Check connection disabled with "Available once ZoikoSuite is connected". Not done: a ZoikoSuite run is still for all sellers (the connection does not exist yet). | **FIXED 22 Dec** |
