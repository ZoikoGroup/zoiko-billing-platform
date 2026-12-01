# Reports and Settings verification, 2026-12-01

Method: every Reports / Dashboard / Settings page was read end to end (frontend page -> endpoint -> backend function) and checked against the rules in the brief: canonical metrics, org currency, one period filter, inactive customers' history, "—" for no data, no duplicated sections, exports match the screen. For settings: each field saves, survives reload, and either changes behaviour or says "Planned — not applied yet". Four read-only audits were run; the items marked **fixed** were then changed and tested.

Status: **OK** (checked, correct) · **fixed** (changed in this phase, test named) · **planned** (now labelled "Planned — not applied yet") · **removed** · **open** (a real defect found and NOT fixed in this phase; listed so nothing is hidden).

## Fixed in this phase

| module | page | item | source | check performed | status | test |
|---|---|---|---|---|---|---|
| Products | Reports | subscription status / churn / growth | `GET /subscriptions/summary` (`get_subscription_summary`) | was built from the first 100 subscriptions and showed 0.0% with no data | fixed | `test_subscription_summary_churn.py`, `reports.subscriptions.test.jsx` |
| Products | Settings (Meters tab) | default unit | `usage_billing_unit` in `product_service` | page says it applies only to new usage products; tab renamed Meters | fixed | `test_product_settings_flows.py` |
| Products | Settings (SKU Rules) | Require SKU | `require_sku` | save -> reload -> create without a code is blocked -> auto-code when off | OK | `test_product_settings_flows.py` |
| Products | Products | next-code preview | `GET /products/next-code` | hint "Leave empty to auto-generate (next: PROD-00007)"; `*` when SKU is required | fixed | `product-list.dialogs.test.jsx` |
| Products / Overview | Settings | default currency | `settings_service` seeding | derived from org currency, else country (India -> INR); never a silent USD; backfill script is dry-run first | fixed | `test_currency_defaults.py`, `test_billing_configuration_seed.py` |
| Pricing | Pricing Plans | currency on edit | `PricingPlanUpdate`, `PricingService.update_plan`, `normalizePricingPlanPayload` | the payload normaliser deleted `currency`, and the plan had no currency column of its own; now saved, validated, and blocked when active subscriptions or issued invoices use the plan | fixed | `test_pricing_plan_currency_and_models.py`, `pricing-plans.edit-form.test.jsx` |
| Pricing | Pricing Plans | edit form prefill | `toEditForm` | price (was blank and saved back as 0), trial days, currency and dates prefilled; Trial Days and Setup Fee always shown | fixed | `pricing-plans.edit-form.test.jsx` |
| Pricing | Pricing Plans | "Category: 30" | `categoryNameById` | shows the category name | fixed | `pricing-plans.edit-form.test.jsx` |
| Pricing | Pricing Plans | Tiered = Volume | `price_resolver`, schemas, migration `e9f0a1b2c3d4` | Tiered removed from choices, API coerces it, existing rows relabelled (no price change); help text with worked examples | fixed | `test_pricing_plan_currency_and_models.py`, `pricing-plans.edit-form.test.jsx` |
| Pricing | Dashboard / Plans list / Reports / Tier Mgmt | plan counts | `GET /pricing-plans` with `status=all` | API default hid inactive plans; dashboard also dropped plans older than 30 days; every chart and KPI now counts the same plans as the list | fixed | `dashboard.all-plans.test.jsx`, `pricing-plans.filters.test.jsx` |
| Pricing | Pricing Plans | create with tiers | `handleCreate` | tiers were attached to "the newest plan"; now to the created plan | fixed | form tests |
| Pricing | Price Lists | Activate | `POST /price-lists/{id}/activate` | a Draft list could never be activated (the engine needs status=active) | fixed | `test_activating_a_draft_price_list_makes_the_engine_apply_it` |
| Pricing | How pricing works | guide | `/billing/pricing/how-it-works` | precedence, each model with an example, lists vs rules vs discounts, currency pricing vs FX, plan vs one-off | fixed | `how-pricing-works.test.jsx` |
| Pricing | end to end | plan "abc" | subscription + invoice + one-off line | flat 1,500 INR/month, 10-day trial; first invoice 1,500 + 18% = 1,770; renews a month later; a one-off line takes the plan price once the plan is chosen on the line | OK | `test_pricing_plan_abc_end_to_end.py` |
| Contracts | Dashboard | Active / MRR / ARR / expiring | `get_contract_summary` | were filtered by created_at (the default 30 days hid older active contracts); now stock figures plus `new_in_period` | fixed | `test_report_stock_vs_period.py` |
| Subscriptions | List KPIs | MRR / ARR | `get_subscription_summary` | was unconverted and counted one-time plans; now base currency, one-time excluded; the end day of a range is included | fixed | `test_report_stock_vs_period.py` |
| Overview | Dashboard | System Health badge | `BillingAdminService._run_billing_health_check_uncached` | see the System Health section below; the badge now lists the unhealthy component and its message | fixed | `dashboard` suite |
| Org Admin | Dashboard | Active Customer Rate | `DashboardPage.jsx` | showed 100% with zero customers; now "—" | fixed | `dashboard` suite |
| Overview | Settings | Default Currency, Home Currency, Short Name | `dashboard/settings.jsx` | saved but never applied (billing uses Base Currency) | planned | settings suites |
| Quotations | Settings | Default Currency | `quotations/settings.jsx` | stored, never applied (quotes use the customer's, else the org's currency) | planned | `settings.planned-currency.test.jsx` |
| Invoicing | Settings | Dunning Level Count | `dunning_service.py:406` | was labelled Planned but is enforced; label removed | fixed | `invoicing` suite |

## Checked OK (no change needed)

| module | page | items |
|---|---|---|
| Overview | Dashboard / Reports | headline KPIs, revenue trend, payment trend, aging, invoice status counts, Tax tab (canonical `BillingMetrics`, org currency) |
| Overview | Settings | company, contact, numbering prefixes and formats, due days, reminders, late fees, grace, logos, footers, exchange-rate provider, dunning, notify_* toggles, enable_* feature flags (saved, reloaded, enforced); date/fiscal/timezone/language/template/rounding/tax-method/revenue-recognition fields carry Planned |
| Customers | Dashboard / Reports / Settings | KPI cards, status distribution, revenue by customer, aging (inactive customers' history included); all 9 settings enforced |
| Quotations | Settings | prefix/format/reset, T&C, acceptance, approval threshold, expiry reminder, validity |
| Contracts | Settings | numbering, notice, term, auto-renew, T&C, signatures |
| Subscriptions | Dashboard / Settings | counts, churn, plan mix from server reporting; 16 settings: 8 enforced, 7 labelled Planned |
| Invoicing | Dashboard / Reports / Settings | KPI row (`BillingMetrics`), trends, aging, overdue list; settings enforced as listed in the audit |
| Payments | Dashboard / Reports / Settings | cleared amount, trend, unallocated, total collected; refund and write-off stats and trends converted; settings Enforced vs Planned correct |
| Pricing | Settings | `discount_stacking` and `default_trial_days` enforced; others Planned; reload and save do not drop fields |
| Pricing | Tax Pricing | "Planned — not applied yet" banner present |
| Tax | Settings | every unapplied field labelled Planned; `default_tax_rate_id` enforced (global tax stays on hold) |
| Notifications | Settings | all 9 `notify_*` toggles enforced (`in_app.KIND_FLAGS`) |

## Open: real defects found, not fixed in this phase

These mostly need a server aggregate or an export endpoint, which is a larger change than this phase.

1. **Reports computed from capped lists (100/200 rows) instead of server summaries**: Customers Dashboard and Reports (growth, type, country, table); Quotations Dashboard and Reports (also raw amounts summed across currencies, and a different conversion-rate formula); Contracts Reports (tiles, table); Subscriptions Reports; Invoicing Reports (status pie, monthly charts); Payment Reports (refunds, credits, write-offs, dunning, collections); Credits page tiles; Collections Receivables (50 cases); Invoice Schedules KPIs (the server `/invoice-schedules/summary` exists but is not called); Pricing Dashboard (Revenue KPI from 100 subscriptions, tier count from 20 plans, products/currencies/discounts capped at 200); Pricing Reports (tiers from 30 plans).
2. **Exports do not match the screen** on most Reports pages (capped rows, fewer columns, JSON only, a wrong `p.method` column on payments).
3. **Mixed-currency sums** in repository distributions: Credit Note, Refund, Write-off, Collections case totals, Promise-to-pay totals, invoice status-distribution amounts (they need `rate_case`).
4. **Pricing engine**: the FX fallback converts at 1:1 when no rate exists for a new currency; pricing-rule `usage_limit`, `auto_apply`, `max_stack_count`, `scope` and discount `applies_to_sale_items` are stored but not enforced (and not labelled Planned); price-list items have no UI (API only); currency-pricing `cost_price`, `conversion_type` and `exchange_rate` are ignored; pricing-plan `setup_fee` and min/max quantity are not billed or enforced.
5. **Forecast**: historical MRR is estimated by scaling revenue (not real MRR); it shows "+0.0%" / "0%" with no history.
6. **Smaller**: the Overview Dashboard's overdue count in the Action Center comes from 5 recent rows; the Org Admin currency symbol uses `Organization.currency` while amounts use the configuration base currency; the Zoiko Subscription compare-plans table uses a literal "$"; Tax Fiscal Year Start saves a month name but the backend stores "MM-DD"; "0.0%" zero-states remain on several Reports and Dashboards; Dunning and Currency-precision fields cannot save 0.

## System Health "Degraded, 9/10 components healthy"

Source: `backend/app/modules/billing/services/admin_service.py` (`_run_billing_health_check_uncached`). There are ten components; the overall status is "degraded" when none is down but one is not healthy. The component most likely degraded is **smtp_configuration**: it is degraded whenever the SMTP host, port or from-address is unset, or the host is unreachable. That is expected in development; in production it is a real problem because invoice emails cannot be sent. Other components that can degrade: exchange_rates (stale or missing rates), document_numbering (duplicate or missing prefixes), company_profile, configuration_readiness. The message next to the badge (now shown) names which one it is. This is from reading the code; I did not observe it live.
