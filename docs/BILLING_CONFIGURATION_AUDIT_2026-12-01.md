# Billing Configuration audit, 2026-12-01

This covers every `BillingConfiguration` field on the 9-tab **Billing Configuration** page (`frontend/src/modules/billing/dashboard/settings.jsx`) and on the module Settings pages, as of branch `nikhil` after the settings work.

Every field is in one of three states:

- **wired**: it is read by the logic it describes.
- **planned**: it is shown disabled with the shared **"Planned — not applied yet"** tag.
- **removed**: it is no longer in the UI.

No field saves silently without having an effect.

## What doesn't count as reading a field

These places only store or display settings, so they don't count:

- `models.py` and `schemas.py`
- `settings_service.py` defaults
- `repositories/settings.py`
- `admin_service.py` and `validation_service.py` dumps and checks
- Super Admin dumps

## Paths used in the table

| Short form | Full path |
|---|---|
| `IS` | `services/invoice_service.py` |
| `PS` | `services/pdf_service.py` |
| `ES` | `app/services/email_service.py` |
| `PayS` | `services/payment_service.py` |
| `SubS` | `services/subscription_service.py` |
| `CS` | `services/customer_service.py` |
| `DS` | `services/dunning_service.py` |
| `XS` | `services/exchange_rate_service.py` |

Test files are under `backend/tests/` or next to the frontend component.

## General

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Company name, billing email, phone, website, logo URL | `PS.generate_*_pdf`; `ES._get_org_branding` (all emails and the public invoice) | wired | existing PDF and email tests |
| Business registration, GST, VAT, PAN, TIN numbers | `PS._org_legal_entity`; `ES` branding | wired | existing |
| Address lines, city, state, postal code, country | `PS._org_billing_address`; `ES` branding | wired | existing |
| Default currency | `settings_service.get_default_currency` (fallback) | wired | existing |
| Home currency | `CurrencyContext.jsx` fallback (frontend) | wired (frontend) | existing |
| Base currency | `get_default_currency`; `PS._document_currency`; `XS`; `metrics.build_currency_rates` | wired | existing |
| Currency precision | `utils/money_display.py` → `PS._fmt_money` / `_fmt_inr`, `document_lines._money`, `IS.get_public_invoice` | **wired (new)**. Shows at least the currency's own number of decimals. | `test_invoicing_display_settings.py` |
| Currency symbol position | `money_display.with_currency` (PDF); public page `display.currency_position` | **wired (new)** | `test_invoicing_display_settings.py` |
| Date format, Timezone, Language | nothing | planned (history: Date format and Timezone work as of 2026-12-02, Language is roadmap) | `settings.config-audit.test.jsx` |
| Fiscal year start / end | nothing (also on the Invoicing and Tax module pages) | planned | `settings.planned.test.jsx` |

## Invoicing

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Invoice / quote / credit-note / refund prefix, format, sequence reset | `IS._generate_invoice_number`; `QS`; `credit_note_service`; `refund_service` | wired | existing |
| Auto-generate invoice numbers | `IS.create_invoice` (off and no number given → 400); invoice wizard | **wired (new)** | `test_invoicing_display_settings.py` |
| Default due days | `IS.create_invoice`: with no due date given, uses the payment terms' days, else this value; also the wizard | **wired (new)** | `test_invoicing_display_settings.py` |
| Invoice notes | `IS.create_invoice`: default notes when blank | **wired (new)** | `test_invoicing_display_settings.py` |
| Show tax breakdown / Show discount / Show shipping | `PS._build_invoice_document`; `document_lines.format_document_totals` + `ES._render_invoice_totals_html`; `PublicInvoicePage` (`display`) | **wired (new)**. Show shipping is now ON by default (migration `c7d8e9f0a1b2`). | `test_invoicing_display_settings.py` |
| Reminder days before | `tasks/invoice_reminder._due_for_reminder` | wired | `test_settings_flows.py` |
| Late fee (%) / (flat) | `IS.apply_late_fee`, when no dunning level has a fee | wired | `test_settings_flows.py` |
| Invoice logo URL, terms, T&C | `PS` | wired | existing |
| Invoice footer | `ES` branding footer; credit-note, refund and write-off PDFs | wired | existing |
| Invoice template, PDF template, draft behaviour, watermark | nothing | planned | `settings.config-audit.test.jsx` |
| Auto-send invoices (Invoicing module page) | `IS._after_issue` | wired | `test_settings_flows.py` |
| Auto-apply credits | `IS._after_issue`. Default OFF (migration `d2e3f4a5b6c7`). | wired | `test_settings_flows.py` |
| Default tax rate | `services/line_tax._default_tax_rate` | wired | existing |
| Enable revenue recognition, Dunning level count (Invoicing module page) | see Revenue / Dunning below | planned / wired | `settings.planned.test.jsx` |

## Payments

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Default payment terms | `CS` defaults; `IS.create_invoice` due date; `IS.get_public_invoice` | wired | existing |
| Auto-send receipts | `PayS.record_payment`; also needs the Notifications switch "Payment Success" | wired | `test_payment_settings_flows.py`, `test_notification_switches.py` |
| Exchange rate provider | `XS` | wired | existing |
| Auto-update exchange rates | `tasks/exchange_rates._collect_stale_configs` (or `exchange_rate_auto_refresh`) | **wired (new)** | covered by the exchange-rate task tests |
| Grace period (days) | `tasks/overdue_invoices._find_all_invoices_due_for_overdue`; `IS.process_overdue_invoices` | **wired (new)** | `test_payments_dunning_settings.py` |
| Credit limit (default for new customers) | `CS._apply_customer_defaults`; `CS.credit_check` | wired | `test_credit_limit.py` |
| Payment methods shown to customers (`supported_payment_methods`) | `IS.get_public_invoice` → `PublicInvoicePage` offline methods | **wired (new)**. Migration `b6c7d8e9f0a1` folded in the old per-method toggles. | `test_invoicing_display_settings.py`, `settings.config-audit.test.jsx` |
| Cash / Bank transfer / UPI / Offline toggles | replaced by the list above | removed | `settings.config-audit.test.jsx` |
| Stripe / Razorpay / PayPal toggles | card payment comes from Stripe Connect; there is no Razorpay or PayPal integration | removed | `settings.config-audit.test.jsx` |
| Rounding method / Rounding precision | nothing | planned | `settings.config-audit.test.jsx` |
| Auto-capture payments | nothing; there is no capture step | planned | `settings.config-audit.test.jsx` |
| Retry rules, refund settings, webhook secret | not in the UI; nothing reads them | — (no UI) | — |
| Payments module page | numbering, receipts, partial payments, refund policy | wired | `test_payment_settings_flows.py` |

## Tax

Tax preferences stay unwired: the global tax engine is on hold, and no external tax APIs are used.

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Tax calculation method, Tax label, Tax registration number, Tax rounding method | nothing (rounding is read only by the on-hold global tax engine) | planned | `settings.config-audit.test.jsx` |
| Tax inclusive by default, Show tax on invoice, Auto-calculate tax | nothing | planned | `settings.config-audit.test.jsx` |
| Tax types: GST, Sales tax / VAT, Service tax, Withholding, Reverse charge, Compound | nothing | planned. GST is ON for GST orgs (migration `f4a5b6c7d8e9`). | `settings.config-audit.test.jsx` |
| Tax module page: jurisdiction, auto calculation, rounding, inclusive, shipping, filing, penalty, tax ID, exemption, tax number, fiscal year | nothing | planned | `settings.planned.test.jsx` |
| Tax module page: Default Tax Rate | `line_tax._default_tax_rate` | wired | existing |

## Dunning

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Enable auto-dunning | `tasks/dunning_process` | wired | existing |
| Dunning level count | `DS.process_dunning`: only the first N levels, and the Nth is the final notice | **wired (new)** | `test_payments_dunning_settings.py` |
| Wait days between levels | `DS.process_dunning` | wired | existing |
| Escalate to collections / Collections wait days | `tasks/escalation_to_collections`; `collection_router` | wired | existing |
| Grace days | `promise_to_pay` | wired | existing |
| Penalty and interest settings | `DS.calculate_late_fee` | wired | existing |
| Auto-suspend on overdue | `DS._auto_suspend` at the final level → `SubS.mark_past_due` | **wired (new)** | `test_payments_dunning_settings.py` |
| SMS reminders / WhatsApp reminders | flags only; only email is sent | planned | `settings.config-audit.test.jsx` |
| Dunning action types | not in the UI; the action type is set on each dunning level | — (no UI) | — |
| Dunning level fee (Dunning Levels page) | `IS.apply_late_fee` via `dunning_service.level_fee` | wired | `test_settings_flows.py` |

## Revenue

The Revenue module has a revenue schedules API, but nothing creates schedules from invoices and it reads none of these settings. The section is marked planned.

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Recognition method, Deferral days, Revenue method, Recognition frequency | nothing | planned | `settings.config-audit.test.jsx` |
| Enable revenue recognition, Enable multi-currency | nothing | planned | `settings.config-audit.test.jsx` |

## Notifications

Each switch controls its bell notification through `in_app.notify_org` and `KIND_FLAGS`. Where a matching email exists, the switch controls that too.

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Invoice created | `IS.finalize_invoice` → `invoice_issued` bell | **wired (new)** | `test_notification_switches.py` |
| Invoice sent | `IS.send_invoice_via_email` → `invoice_sent` bell (the email itself is the user's action) | **wired (new)** | `test_notification_switches.py` |
| Invoice paid | `PayS.allocate_payment` → `invoice_paid` bell | **wired (new)** | `test_notification_switches.py` |
| Invoice overdue | `IS.mark_overdue` → `invoice_overdue` bell | **wired (new)** | `test_notification_switches.py` |
| Payment success | `in_app.notify_payment_received` + `PayS.record_payment` receipt email | **wired (new)** | `test_notification_switches.py` |
| Payment failed | `PayS.update_payment_status` → `payment_failed` bell | **wired (new)** | `test_notification_switches.py` |
| Subscription renewed | `SubS.renew_subscription` bell + renewal email | **wired (new)** | `test_notification_switches.py` |
| Subscription cancelled | `SubS.cancel_subscription` bell + cancellation email | **wired (new)** | `test_notification_switches.py` |
| Customer created | `CS.create_customer` → `customer_created` bell (off by default) | **wired (new)** | `test_notification_switches.py` |

## Advanced

When a feature switch is off, the feature's API returns 403 and its menu is hidden (`feature_flags.py`, `BillingShell FEATURE_NAV`). Defaults keep every feature that exists today on (migration `a5b6c7d8e9f0`).

| Setting | What reads it | Status | Test |
|---|---|---|---|
| Quotes / Contracts / Refunds / Discounts / Credit notes | `require_feature` on their routers + menu | **wired (new)** | `test_feature_switches.py`, `BillingShell.features.test.jsx` |
| Usage-based billing | `/products/usage-billable` + menu | **wired (new)** | `test_feature_switches.py` |
| Retainers | `ProductService.create_product` + menu | wired | `test_contract_product_settings.py`, `test_feature_switches.py` |
| Schedule invoicing | Invoice Schedule menu (no API of its own) | **wired (new)** | `BillingShell.features.test.jsx` |
| Partial payments | `PayS._check_partial_payment_rules` (once Payments settings are reviewed) | wired | `test_payment_settings_flows.py` |
| Auto-apply credits | `IS._after_issue` | wired | `test_settings_flows.py` |
| Approval workflow | nothing; approvals are per document | planned | `settings.config-audit.test.jsx` |
| Auto-tax calculation | nothing (tax engine on hold) | planned | `settings.config-audit.test.jsx` |
| Audit logs | nothing; audit logs are always recorded | planned | `settings.config-audit.test.jsx` |

## Administration

The Administration tab is diagnostics only: health, numbering, tax and exchange-rate checks, and SMTP test. It has no saved settings.

## Module pages

Their status is recorded in `docs/KPI_AUDIT_2026-11-30.md`:

| Page | Wired | Planned |
|---|---|---|
| Customers | all fields, plus the new "Block invoices over credit limit" | — |
| Products | all fields | — |
| Quotations | all fields | — |
| Contracts | all fields | — |
| Subscriptions | numbering, trials, terms, payment-method requirement, cancellation policy, auto-renewal | 7 fields |
| Pricing | default currency, Discount stacking | 6 fields |

## Mismatches fixed

- **Auto-update exchange rates:** the toggle wrote `exchange_rate_auto_update`, but the scheduled job read only `exchange_rate_auto_refresh`. The job now reads either.
- **Payment methods:** the offline methods on the public page came from per-method toggles while `supported_payment_methods` was read by nothing. The list is now the single source.

## Re-verification 2026-12-01 (reports/settings phase)

- Overview Settings: Default Currency, Home Currency and Short Name are saved but never read (billing and the frontend use Base Currency); now labelled "Planned — not applied yet".
- Quotation Settings: Default Currency is stored but never applied; now Planned (and disabled).
- Invoicing Settings: Dunning Level Count was marked Planned but is enforced (dunning_service.py:406); the Planned label is removed.
- Products: the default product currency is now seeded from the organization's currency (was a fixed USD); require_sku verified end to end.
- Pricing: plans now carry their own currency; Tiered is stored as Volume.
- Full results, including the defects found but not fixed: docs/REPORTS_SETTINGS_VERIFICATION_2026-12-01.md.

## Planned settings resolved (zero "Planned" labels remain)

Every setting that used to say "Planned — not applied yet" is now either **wired** (it changes the result, with a test) or **hidden** (removed from the UI, reason given). The shared Planned badge component and every `planned` prop are deleted.

Gate: new organizations apply the document/calculation settings from day one. **An existing organization keeps today's invoices** until an admin actually changes one of these settings (`BillingConfiguration.document_prefs_applied`, migration `f0a1b2c3d4e5`; `settings_service.update_configuration` flips it only on a real change). Code: `services/document_prefs.py`.

### Wired

| setting (tab) | where it takes effect | test |
|---|---|---|
| Tax Label (Tax) | PDF totals and column header (`pdf_service._tax_label`), email totals and column (`email_service._email_tax_label`), public invoice page and its payload (`display.tax_label`) | `test_document_prefs_render.py`, `test_document_prefs_end_to_end.py` |
| Tax Registration Number (Tax) | seller block of the invoice and quote PDFs ("GSTIN: ...", `pdf_service`), public page (`seller_registration`) | same |
| Show tax on invoice (Tax) | hides tax column and tax lines on PDF, email and public page; totals unchanged (`money_display` `hide_tax_column`) | `test_show_tax_off_*` |
| Tax Calculation Method / Tax inclusive by default (Tax) | the method for a new line without one (`line_tax.apply_default_line_tax`): invoices and quotes; inclusive = net is gross / (1 + rate) (`CalculationService`) | `test_document_calc_prefs.py`, `test_quote_converted_*` |
| Tax Rounding Method (Tax) | `CalculationService.compute_document`: per line, or per invoice total with the 1-minor-unit rule (the difference goes on the line with the largest tax so lines always add up) | `test_per_line_vs_per_invoice_*` |
| Rounding Method / Rounding Precision (Payments) | `CalculationService.round_amount` for line amounts, tax and totals; currency-aware (JPY stays 0 decimals); "none" behaves as half-up | `test_rounding_method_and_precision_are_currency_aware` |
| Auto-calculate tax (Tax) | `line_tax.apply_default_line_tax`: on = a line with no rate gets the product's rate, a Tax Pricing mapping, else the Default Tax Rate; off = manual (0) | `test_invoice_uses_the_orgs_inclusive_default_and_auto_tax` |
| Tax Types: GST, Sales Tax / VAT, Service Tax (Tax) | `GET /tax-rates?selectable=true` offers only the enabled types' rates (`document_prefs.selectable_tax_types`); used by the invoice form | `test_tax_type_toggles_*` |
| Pricing -> Tax Pricing | product / category -> tax rate mapping (`tax_rate_mappings`, migration `a1b2c3d4e5f7`, `tax_mapping_service`); shows which rate each product gets and why | `test_tax_mapping.py`, `tax-pricing.mapping.test.jsx` |
| Draft Behaviour (Invoicing) | `POST /invoices/{id}/complete-save` after the form's Save: "Save as draft" or "Issue immediately" (numbered, emailed if Auto-send is on) | `test_draft_behaviour.py` |
| Invoice Watermark (Invoicing) | PDF (`pdf_service._draw_watermark`) and public page; empty = automatic DRAFT / PAID / VOID by status | `test_watermark_text_or_status_watermark` |
| Invoice Template (Invoicing) | Standard and **Compact** (new): Compact drops the Code/HSN columns in the PDF, the SKU/description lines in the email and the Type column on the public page | `test_compact_template_changes_the_pdf` |
| Default Payment Terms, Credit Limit (Payments) | duplicates removed: payment terms and the default credit limit are owned by Customer Settings; the due date uses Invoicing "Default Due Days" | settings suites |

### Wired in the settings phase (2026-12-02)

Each of these was saved-but-ignored; each is now saved, read by the logic, and visible in the result, with a test. Every default reproduces the behaviour an organization had before, so an organization that never touches them is unaffected. Typed reads: `services/org_settings.py`.

| setting (page) | stored in | what it does | test |
|---|---|---|---|
| Enable Dunning, Max Dunning Attempts, Dunning Interval, Escalation Days, Escalate to Collections (Payments) | `auto_dunning`, `dunning_level_count`, `dunning_wait_days`, `collections_wait_days`, `enable_escalation_to_collections` (the same columns the Dunning tab edits: one value) | the daily dunning job runs per organization; only the first N levels are used; an invoice must be overdue for the interval before a case opens; an unpaid case moves to collections after the escalation days | `test_dunning_settings_gate_the_cases_and_the_levels` |
| Enable Collections, Auto-Assign Cases, Default Collection Priority (Payments) | `payment_extra_settings` | off = no case can be opened (by hand or by escalation); a new case goes to the billing admin with the fewest open cases; a case with no priority gets the default (escalated cases stay High unless a default is set) | `test_collections_*`, `test_default_priority_and_auto_assign` |
| Prorate on Plan Change (Subscriptions) | `subscription_extra_settings` | a mid-term plan change credits the unused old plan and charges the new plan for the rest of the term; the difference becomes a draft adjustment invoice or a draft credit note (`subscription_proration.py`) | `test_prorate_on_plan_change_*` |
| Prorate on Cancel (Subscriptions), Auto-Refund on Cancel (Payments) | `subscription_extra_settings`, `payment_extra_settings` | immediate cancellation prepares a draft credit note, or (auto-refund) a draft refund, for the unused days of the term already billed; never both; nothing moves money until approved | `test_prorate_on_cancel_*`, `test_auto_refund_on_cancel_*` |
| Grace Period (Subscriptions) | `grace_period_days` (one column, also under Billing Configuration -> Payments) | overdue invoices are tolerated for the days, and the dunning auto-suspend marks a customer's subscriptions past due only once the invoice has been overdue that long | `test_grace_period_delays_marking_a_subscription_past_due` |
| Billing Cycle Alignment (Subscriptions) | `subscription_extra_settings` | calendar month: terms end on the 1st; the first, shorter term is billed pro rata for its days | `test_calendar_month_alignment_*` |
| Default Billing Period (Subscriptions); Default Billing Frequency, Default Trial Days (Pricing) | `subscription_extra_settings`; `default_billing_frequency`, `default_trial_days` columns | a new subscription plan / pricing plan created without a period or trial length takes the default | `test_default_billing_period_*`, `test_pricing_defaults_*` |
| Price Precision (Pricing) | `pricing_extra_settings` | decimal places kept on a unit price by the pricing engine (blank = the standard 4) | `test_price_precision_rounds_unit_prices` |
| Default Currency, Version History (Quotations) | `quotation_extra_settings`, table `quotation_versions` | a new quotation takes the customer's currency, else this one, else the organization's; with history on, every edit of a draft saves the state before it as a numbered version, listed on the quotation page | `test_quotation_default_currency`, `test_quotation_version_history` |
| Timezone (General) | `timezone`, mirrored to the organization record | "today" for new documents, the overdue sweep, dashboard and report periods, the "Today / Financial Year" filters, scheduled jobs, and the System Health check time | `test_organization_clock_*`, `DateRangeContext.orgclock.test.js` |
| Default Currency (General, Products, Pricing, Invoicing) | `default_currency` | the one currency setting; new products take it. Home Currency is always the Base Currency (kept in step, not edited) | `test_default_currency_is_the_one_currency_*` |
| Fiscal Year Start / End (General) | `fiscal_year_start`, `fiscal_year_end` | the "Financial Year" period filter on every dashboard and report (fiscal year to date) | `test_fiscal_year_*` |
| Require Tax ID (Tax) | `customer_extra_settings.require_tax_id_on_invoices` | an invoice cannot be issued to a customer with no tax ID, GST, VAT or PAN | `test_require_tax_id_blocks_issuing_*` |
| Payment Notes (Payments) | `payment_extra_settings` | printed on the payment receipt email and under the invoice on its public page | `test_payment_notes_appear_*` |

### Duplicates deleted (data and UI), one source of truth each

Migration `c4d5e6f7a8b9` moves any saved value into the kept field first, then removes the copy.

| deleted | kept | what the migration does |
|---|---|---|
| Payment Terms (Days) (Payments page, `payment_extra_settings.payment_terms_days`) | Default Due Days (`default_due_days`) | a value above zero moves into Default Due Days when that is still at its default of 30 (a value the user chose there is never overwritten) |
| Tax Inclusive Pricing on the Pricing page and on the Tax Settings page (`pricing_extra_settings.tax_inclusive`, tax-preferences `tax_inclusive_pricing`) | Tax tab "Tax inclusive by default" (`is_tax_inclusive_default`) | "inclusive" moves into the kept flag when it is off |
| Rounding Rule on the Pricing page (`pricing_extra_settings.rounding_rule`), Tax Rounding on the Tax Settings page | Rounding Method (Payments tab) and Tax Rounding Method (Tax tab) | up / down / half-down / half-even move into Rounding Method while it is half-up ("none" was only the page default and is not migrated) |
| Tax Number / VAT ID on the Tax Settings page | Tax Registration Number (`tax_number`) | same column, so no data to move; the page no longer shows or writes it |
| Advanced "auto taxes" (`enable_auto_taxes` column) and tax-preferences "auto_calculation" | Auto-calculate tax (`enable_auto_tax_calculation`) | "auto taxes" on moves into the kept flag; the column is dropped |
| Product Settings' own "Default product currency" (`default_product_currency` column) | Default Currency (`default_currency`) | the product currency becomes the Default Currency, so new products keep the currency they had; the column is dropped |
| Tax page "Require Tax ID on Invoices" (tax preferences) | Require Tax ID | "yes" turns the kept setting on |
| Configuration timezone vs organization timezone | Timezone | the configuration takes the organization's value (what the scheduler already used) |

### Removed, not on the roadmap

Hidden fields that are not on the roadmap below are not planned: Payment Currency, Auto-Reconcile Payments, Reconciliation Threshold, Require Credit Card, Default Jurisdiction, Tax on Shipping, Exemption Certificate Required, Subscription Logo URL, Quotation auto-approval workflow, Default Pricing Strategy, Short Name, the Audit logs switch and the Enable multi-currency switch (documents in other currencies always work). They were saved and read by nothing.

## Settings rule and roadmap (current)

**Rule (set by the product owner; do not change without explicit approval):** a setting is shown only if it actually works. A setting that does nothing yet is hidden and listed below as roadmap. There are no "Planned" labels, no "Coming soon" tags, no disabled placeholders and no "not implemented" options anywhere in the UI. A guard test (`frontend/src/components/noPlannedLabels.guard.test.js`) fails if the label, the badge or a `planned` prop returns.

History: the shared Planned state came in with 69904d5 / 812583d; bfe235e removed it; 856444a / 379054a reintroduced it; 3e299ed restored the fix; the rule above then removed every "saved but does nothing" field; the 2026-12-02 phase then made the ones whose feature exists work (above).

### Roadmap (hidden until built), with what each depends on

- **SMS / WhatsApp reminders:** an external messaging provider (a sending account, templates, delivery status).
- **Gateway (default payment gateway):** payment-gateway selection logic and a second gateway; today only Stripe Connect is wired.
- **Auto-capture payments:** a gateway capture flow (authorize, then capture), so it depends on Gateway.
- **Withholding tax, Reverse charge, Compound tax:** the global tax engine (the work on hold since 2026-11-30).
- **Filing frequency / late filing penalty:** the global tax engine plus tax returns / filing.
- **Revenue recognition (enable, method, deferral, frequency):** a revenue-schedule engine that builds schedules from invoices (the Revenue module creates none today).
- **Approval workflow (and the "Send for approval" draft option):** an approval module (approvers, steps, states) across invoices and quotes.
- **Language:** translated documents and UI strings, plus locale-aware formatting; today documents are English only.

Found but not a setting (left unchanged): the super-admin Financial Summary card notes that detection of rated-but-uninvoiced usage is not implemented yet. Super-admin evaluation programs: Auto-charge on expiry and Downgrade on expiry are not offered (the API refuses them); older programs saved with them still display their stored value.

## Readiness score (System Health), audited 2026-12-01, scope fixed 2026-12-02

**The score counts only settings a user can see and edit.** `validation_service.SCORED_FIELDS` is the list (company profile, registration numbers, Default and Base Currency, Timezone, fiscal year, prefixes, due days, grace days, tax label / method / rounding, rounding, late fee, exchange-rate provider). Hidden or read-only fields (Language, Home Currency, write-off prefix, credit limit, default payment terms, payment gateways, cached exchange rates and their age) no longer raise findings or cost points. `test_health_scores_only_visible_editable_settings` checks it, and `test_every_scored_field_is_on_a_settings_page_the_user_can_edit` fails if a scored field is not on a settings page.

The score is real: `BillingValidationService.validate` scores seven sections 0-100, weights them (company profile 20, currency 15, invoicing 15, tax 15, payments 15, exchange rates 10, tax registration 10), then subtracts 5 points per error (max 40) and 1 point per warning (max 15). The Billing Configuration → Administration card itemises it (`score_breakdown`), and every finding says where and how to fix it. The check time is shown on the organization's clock (Timezone setting).

For organization 27 (the audited account) the 87% on 2026-12-01 was: sections 90 (tax registration scored 0 of 10, because a GSTIN and a PAN are missing) minus 3 warnings (GSTIN missing, PAN missing, phone format) = 87. Those two registration warnings are asked only because the stored country is **India** (the database holds India / INR in both the organization record and the billing configuration, not the UK / GBP that was chosen in the UI, so that change was never saved, or belongs to another environment).

Defects found and fixed in the audit: the Timezone dropdown offered values the validator rejected (each cost a point); the dashboard's score bar turned amber at 50 while the health check treats 40 as the Warning threshold. Statuses are now labelled Healthy / Warning / Failed.

## Audit coverage of settings writes (2026-12-02)

Every configuration or settings write now leaves an audit row: configuration save and reset, the organization profile save (country, currency, timezone), the country and currency mirrors into the billing configuration, every exchange-rate refresh (manual, scheduled, and the automatic live-rate cache; the 2026-12-01 07:35 UTC write on organization 27 was that last, unaudited, path), and the timezone mirror. Tests: `test_settings_writes_are_audited.py`, `test_saving_the_new_settings_writes_an_audit_entry_each_time`.
