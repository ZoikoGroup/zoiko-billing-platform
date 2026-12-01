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
| Date format, Timezone, Language | nothing | planned | `settings.config-audit.test.jsx` |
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
