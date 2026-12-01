# Pricing engine

Every product line on an invoice, quote or subscription gets its unit price from one place: `backend/app/modules/billing/services/pricing_engine.py` (`PricingEngine.price_line`).

The live preview in the invoice and quote forms calls the same code, through `POST /billing/pricing-plans/resolve`. So the preview always matches the price the saved line gets.

## Order

### 1. Unit price: the first match wins

| # | Source | `price_source` |
|---|---|---|
| 1 | Pricing plan or tier chosen on the line (flat, tiered, volume or graduated) | `pricing_plan` |
| 2 | The customer's price list (`BillingCustomer.price_list_id`) | `customer_price_list` |
| 3 | The organization's default price list (`is_default`) | `default_price_list` |
| 4 | `Product.default_price` | `catalog` |

A price list counts only when all of these hold:

- it is `active` and inside its effective dates;
- it has an active item for the product;
- the item's `min_quantity`/`max_quantity` range covers the line quantity. When several items match, the highest quantity break the line reaches wins.

### 2. Currency

The document's currency can differ from the currency of the price found in step 1:

- **Catalog price:** if a `CurrencyPricing` row exists for this product and the document currency, its price replaces the catalog price. No FX conversion is applied.
- **Any other price** (plan, price list, or catalog with no `CurrencyPricing` row): converted with the org's cached exchange rates. The engine never calls a live rate API.

### 3. Pricing rules

A rule applies only when all of these are true:

- its status is `active`;
- today is inside its effective dates;
- it is approved, if it requires approval;
- it is under its usage limit;
- the line quantity is inside its `min_quantity`/`max_quantity`;
- it matches the line's product, product category, customer, currency and country.

Rules apply in priority order, highest first. A non-stackable rule ends the chain.

| Rule type | Effect |
|---|---|
| `percentage_discount` | −value % (or −value per unit when `value_type` is fixed) |
| `fixed_discount` | −value per unit |
| `customer_pricing` | the price becomes `value` (fixed), or −value % |
| `tier_pricing` / `volume_pricing` / `quantity_break` | the `PricingRuleTier` for the quantity sets a unit price, a discount % or a discount amount |

These rule types are not applied yet: `buy_get`, `bundle_pricing`, `regional_pricing`, `loyalty_pricing`. When one matches, the line records it under `skipped_rules`.

Rules scoped to a customer group or a region are also skipped, because customers have no group or region field yet.

### 4. Discounts

A discount is eligible only when all of these are true:

- its status is `active` (and `approved_at` is set, if it requires approval);
- today is inside its validity dates;
- it is under both `usage_limit` and `per_customer_limit`;
- it matches the line's product or category, customer and currency;
- for first-order-only discounts, the customer has no prior invoice;
- for subscription lines, it allows subscriptions.

Automatic discounts (`auto_apply`) apply without a code. A coupon applies only when its code is passed for the line.

How several discounts combine is a Pricing setting:

- **Best discount wins** (`discount_stacking = "best"`, the default): only the single largest discount applies.
- **Stack discounts** (`"stack"`): every stackable discount applies in turn. A non-stackable discount applies only on its own, and only when it beats the whole stack.

Each discount is capped at its `max_discount_amount`, counted per line.

Usage is logged when the invoice is **issued** (finalized or emailed), never for drafts:

- one `DiscountUsage` row per discount per invoice;
- `usage_count` goes up by one;
- the discount becomes `exhausted` when it reaches its limit.

### 5. Manual line discount, then tax

The line's own discount % still applies after all of the above. Tax is unchanged: the product's tax rate, otherwise the Default Tax Rate.

## Provenance

Every invoice and quote line stores:

- `price_source`;
- `base_price` (the catalog price);
- `resolved_price`;
- `pricing_plan_id`;
- `pricing_details` (JSON): the list or plan used, any currency pricing or FX rate, and every rule (id, code, before and after price) and discount (id, code, amount per unit) that was applied.

The Pricing dashboard and Pricing Reports read this through `GET /billing/pricing-plans/applied-summary`. For issued invoices, in base currency, they show:

- revenue by price source;
- discounts given (discount engine plus manual line discounts);
- pricing-rule usage.

## When prices are set

- **Draft invoices and draft quotes** are priced and re-priced on every save.
- **Hand-typed prices** (`price_source = "negotiated"`) are kept as entered.
- **Issued invoices** are never re-priced, and their lines can't be edited.
- **Converting an accepted quote** to an invoice copies the quote's prices, `price_source` and `pricing_details`. It does not re-price.
- **The invoice wizard** offers every applicable plan, of any pricing model, priced for the quantity. The cheapest is preselected (`GET /billing/pricing-plans/applicable`), and the line has a picker for the others.

## Tax Pricing

Tax Pricing is labelled **Planned — not applied yet**:

- Its rows are jurisdiction tax rates with no link to a product, so they can't act as a per-product default.
- They duplicate Tax Rates.
- Applying them by jurisdiction needs the global tax engine, which is on hold.

## Worked example

The same numbers are tested in `backend/tests/test_pricing_engine.py`.

**Setup:**

- Product *Widget*: catalog price 100 USD.
- Default price list *STD*: Widget at 90.
- Customer *Acme* has price list *ACME*: Widget at 80.
- Flat pricing plan: 70.
- Rule *BULK*: −10 % for quantity ≥ 10.
- Automatic discounts *FIVE* (5 %) and *EIGHT* (8 %), both stackable.
- Coupon *HALF* (50 %).

| Line | Price found | After rule | After discounts | Unit price |
|---|---|---|---|---|
| Acme, plan chosen, qty 1 | plan 70 | — | — | **70.00** (`pricing_plan`) |
| Acme, qty 1, no discounts set up | Acme list 80 | — | — | **80.00** (`customer_price_list`) |
| Customer *Beta* (no list), qty 9 | default list 90 | qty < 10, no rule | best of 5 % / 8 % → −7.20 | **82.80** (`default_price_list`) |
| Beta, qty 10, best wins | 90 | BULK → 81 | 8 % → −6.48 | **74.52** |
| Beta, qty 10, setting = stack | 90 | 81 | 81 × 0.95 × 0.92 | **70.794** |
| Beta, qty 10, coupon HALF entered (best wins) | 90 | 81 | 50 % → −40.50 | **40.50** |
| Beta, EUR document, no default list, `CurrencyPricing` EUR 85 | catalog 100 USD | — | — | **85.00 EUR** |

**Issuing an invoice:** two Widgets at 81.00 each (default list 90, then a 10 % automatic discount *ONCE* limited to one use). Issuing logs a `DiscountUsage` of 18.00 (9 × 2) and marks *ONCE* `exhausted`. The next draft no longer gets the discount.

**A later price change:** if the default list price changes to 10 after issue, the issued invoice still shows 81.00.
