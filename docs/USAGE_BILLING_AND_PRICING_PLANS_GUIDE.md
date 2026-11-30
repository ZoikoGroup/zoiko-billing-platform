# Usage billing and pricing plans: how they actually work

This guide is based on the code as of the `nikhil` branch (2026-11-30), not on
the UI labels. Paths are relative to `backend/app/` unless noted. Where the
UI suggests something the code does not do, this guide says so.

## 1. Usage billing end to end

**Short answer:** the platform has no customer usage-billing pipeline today.
A "meter" is a product; usage quantities reach an invoice only when someone
types them onto an invoice line.

| Step | What the code does |
|---|---|
| Meter | A `Product` with `is_usage_billable = true` (`modules/billing/models.py`, Product). "Create Meter" on Products → Usage Billing creates such a product with `product_type = "usage"`. The meter type shown in the UI (Sum / Max / Unique / Last) is stored in the product's `billing_frequency` field by the frontend only (`frontend/src/modules/billing/products/usage-billing.jsx`, `meterTypeFor`); the backend never reads it. |
| Usage events | **Not implemented.** There is no usage-record table and no API to post usage. The "Test API Event" button builds a sample event in the browser and does not call the server. |
| Aggregation | **Not implemented.** Nothing sums usage per customer, meter or period. |
| Rating | `services/price_resolver.py` turns a quantity into a price, given a product and optionally a pricing plan (see below). It is used when a line is added to a quote, invoice or contract. |
| Invoice line | Only manual: add the usage product to an invoice with the quantity used. `InvoiceService.add_item` rates it with `PriceResolver` and stores the price type, so lump-sum and graduated prices are not multiplied by the quantity again. |

The "Bill via subscription" checkbox on a meter sets `is_subscribable`; that
only makes the product appear in subscribable-product pickers. Subscription
invoices are always a single flat line (section 3), so a meter never adds
usage charges to a subscription invoice.

The Product Settings "Usage Billing Rounding" option was removed in this
change set because nothing read it. Money is rounded half-up to the
currency's decimals (`modules/billing/utils/currency_utils.py`, `round_money`).
"Usage Billing Default Unit" now applies: a new usage-billable product
without a unit gets it.

### How rating works (`PriceResolver.resolve`)

- Base price is the product's `default_price`. With no pricing plan, that is the price.
- With a pricing plan (must be active, same org, same product):
  - **flat / per_unit:** `unit_price` (or `default_price` if blank) × quantity.
  - **tiered / volume:** the tier the quantity falls in sets the unit price for the whole quantity; above the last tier, the last tier applies. If the tier or plan has a flat fee, the result is one lump sum (`unit_price × qty + fees`).
  - **graduated:** each tier's slice is priced at that tier's rate (plus each tier's flat fee), plus the plan's flat fee.
- Not supported: included / free quantities; `min_quantity` and `max_quantity` are stored but not enforced; the resolver does not check the plan's effective dates (they are validated only when the plan is saved).

## 2. Setting up a usage-based product (what works today)

1. **Products → Usage Billing → Create Meter.** Give it a name, unit (for example `api_call`) and price per unit. This creates a usage-billable product.
2. Optional, for tiered pricing: **Pricing → Pricing Plans → New plan** on that product with pricing model *tiered*, *volume* or *graduated*, then add tiers (`POST /billing/pricing-plans/{id}/tiers`). Check the price with `POST /billing/pricing-plans/resolve`.
3. Each billing period, read the customer's usage from your own system.
4. **Invoices → Create Invoice**, add the meter product as a line with the usage quantity (and the pricing plan if you use one). The line is rated as above.
5. Issue and send the invoice as usual.

To bill usage automatically you would need to build: a usage-record model and
ingestion API (with idempotency keys), a period aggregation step per meter
type, and a job that rates the aggregate and adds an invoice line (or one per
subscription renewal), marking records as billed.

## 3. A pricing plan like "abc" (flat ₹1,500/month, 10-day trial, no setup fee)

### Two different "plans"

| | `PricingPlan` (Pricing → Pricing Plans) | `SubscriptionPlan` (Subscriptions → Plans) |
|---|---|---|
| Belongs to | one product | stands alone |
| Has | billing period, pricing model, unit price, flat fee, setup fee, tiers, trial days, effective dates | billing period, unit price, setup fee, trial days |
| A subscription uses it for | the **price** only, and only when the subscription is created with a `product_id` (the subscription wizard does not send one) | the **billing cadence** (`plan_id` is required) |

So "abc" as a `PricingPlan` sets a price; the subscription's billing period
comes from the `SubscriptionPlan` it is attached to. The pricing plan's trial
days, setup fee and billing period are not used for subscriptions.

A pricing plan's real state is now shown everywhere as **live**, **scheduled**
(starts later), **expired** (end date passed), **inactive** or **archived**
(`modules/billing/utils/plan_lifecycle.py`); the plan list can filter by each.
This is why a catalog can show "1 live" of "4 total".

### Trial

- Trial days are **not applied when a subscription is created.** `trial_end_date` is set only if the request sends it, or when the plan is changed (`change_plan` sets today + the new plan's trial days). The subscription wizard has no trial field.
- There is no "trialing" status: a subscription in trial is `active`.
- Nothing happens at trial end, and the trial does not delay the first invoice. (For Stripe-linked subscriptions the trial is passed to Stripe.)

### When and how invoices are generated

`SubscriptionService.generate_invoice` builds a **DRAFT** invoice with one
line: `quantity × unit_price`, less the subscription's discount, plus its tax.
It is numbered `SUB-{subscription}-{YYYYMMDD}` (an existing number is skipped,
so a period is never billed twice). In the same transaction it advances the
term: `current_term_start = billing date`, `current_term_end = billing date +
one billing period`, `next_billing_at = current_term_end`. Billing is in
advance. **The setup fee is never charged and there is no proration.**

Triggers:

1. **Scheduler** (`core/scheduler.py`, job "Recurring Subscription Billing", every `RECURRING_BILLING_INTERVAL_MINUTES`, default 60): picks active subscriptions with `next_billing_at` on or before the org's local today.
2. **Manual:** subscription detail → **Generate Invoice** (`POST /billing/subscriptions/{id}/generate-invoice`), or `POST /billing/subscriptions/process-billing` (no screen uses it).
3. **Renew** advances the term but does **not** create an invoice.

**Gap:** a subscription created from the UI or API gets no `next_billing_at`,
and the scheduler only bills subscriptions that have one. Such a subscription
is never billed automatically until someone generates its first invoice by
hand (which then sets `next_billing_at`) or sets `next_billing_at` via
`PUT /billing/subscriptions/{id}`. Subscriptions created by activating a
contract do get one.

### `ENABLE_RECURRING_BILLING_SCHEDULER`

Read at startup (`main.py`). Default **false** (`config.py`), and
`backend/.env.example` ships it as `false`. When false, **no** scheduled job
runs at all: no recurring billing, no overdue flagging, no dunning, no
exchange-rate refresh. No checked-in deployment config (GitHub deploy
workflows, Dockerfiles, docker-compose) sets it, so production has it **off**
unless the production server's own `backend/.env` sets it to `true`; that
file is not in the repo and needs to be checked on the server. Run it on
exactly one instance (or keep `SCHEDULER_LEADER_LOCK=true` with Postgres).

## 4. Worked example

Subscription plan "Monthly ₹1,500" (billing period monthly), a customer
subscribed on **1 Dec 2026**, quantity 1, 18% tax on the subscription, the
"abc" settings otherwise (10-day trial, no setup fee).

| Date | What happens | Invoice |
|---|---|---|
| 1 Dec | Subscription created, status active. `trial_end_date` empty unless sent; `next_billing_at` empty. | none |
| 1 Dec (manual) | Billing admin clicks Generate Invoice. | `SUB-…-20261201`, DRAFT: 1 × 1,500 = 1,500.00, tax 18% = 270.00, total **1,770.00**. Term 1 Dec–1 Jan; `next_billing_at = 1 Jan`. |
| 1 Jan | Scheduler (if enabled) generates the next invoice. | `SUB-…-20270101`: 1,770.00; next 1 Feb. |
| 1 Feb | Same. | 1,770.00 |

The 10-day trial does not delay or reduce the first invoice, and a setup fee
would not be added even if set. Each invoice is a draft: it counts toward
billed revenue only once issued (sent), per the dashboard's billed-revenue
definition.

If the same customer also used 12,500 API calls in December on a meter priced
₹0.10 per call, the billing admin adds a line "API calls × 12,500 @ 0.10 =
1,250.00" to an invoice by hand; nothing adds it automatically.

## Recommended fixes (not made in this change set)

1. Set `next_billing_at` when a subscription is created: start date, or trial end when the plan has trial days.
2. Apply `SubscriptionPlan.trial_days` on create, and charge `setup_fee` on the first invoice.
3. Store `resolved_price_type` on subscriptions. A lump-sum or graduated pricing-plan price is currently stored as `unit_price` and then multiplied by quantity again when quantity is above 1.
4. If usage billing is a product requirement, build the usage-record ingestion, aggregation and invoice job described in section 2.
