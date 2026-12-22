# Overage Rate and Included Hours: trace (22 December 2026)

Register row: APP-OVERAGE-RATE-DROPPED. Task T2, step 1 (analysis only; no code changed). Branch `tax/p0-gaps`.
Method: search of `backend/app`, `backend/alembic/versions` and `frontend/src` for `overage`, `included_hours`, `overage_rate` and usage billing, plus reading the billing paths named below. Estimates are engineering estimates, not commitments.

## 1. The short answer

- **Nothing in the backend has ever stored or billed an overage rate or included hours.** There is no column, schema field, migration, service or test for them (exact-word search of the whole backend and all migrations: zero hits).
- The three screens (contract create, quotation create, invoice wizard) had the two inputs and prefilled them from `product.included_hours` / `product.overage_rate`. The product API never returned those fields, so the prefill was always empty, and the item payloads never carried the values. A user could type a number and it vanished on save. That is the "saved or billed, or not offered" problem. Commit `43ae631` (18 Dec) removed the inputs; payloads are unchanged. `overage-fields-hidden.test.jsx` guards the three screens at source level.
- So the product question is not "fix a bug". It is "do we want usage-and-overage billing at all". Today there is no usage data for tenant customers either, so overage billing is a new feature, not a repair.

## 2. Where each thing lives today

| Place | Overage rate / included hours | What exists that is related |
| --- | --- | --- |
| Product (`products`) | No field | `product_type` includes `USAGE` and `RETAINER`; `is_usage_billable` flag; `unit_label`; tenant setting `usage_billing_unit` (default "unit"). `retainer` products need the tenant setting `enable_retainers`. Nothing reads these to compute a charge. |
| Pricing plans and tiers (`pricing_plans`, `plan_tiers`) | No field | Pricing models `FLAT, PER_UNIT, TIERED, VOLUME, GRADUATED`. `PriceResolver` evaluates tiers by quantity. A graduated plan can already say "first N units at 0 (or a flat fee), then X per unit". See section 4, option 0. |
| Contract items (`contract_items`) | No column | Columns: quantity, unit_price, tax, total, pricing_plan_id, resolved price. Contract to invoice (`generate_invoice_from_contract`) copies each item once: quantity times unit price, optional server-side tax. |
| Quotation items (`quotation_items`) | No column | Same shape as contract items. |
| Invoice items (`invoice_items`) | No column | quantity `Numeric(12,2)`, unit_price `Numeric(16,4)`, `CHECK quantity > 0`, `item_type` (product, discount, tax, shipping, adjustment), `pricing_details` JSON for provenance. |
| Retainers | None | Only the product type and the tenant switch. There is no retainer entity, no hours balance, no retainer invoice schedule. |
| Usage records for tenants' customers | None | `UsageIncrementEvent` / `UsageCounter` exist but belong to Zoiko's own plan entitlements (for example API requests per day, an entitlement limit). They count what a tenant uses of Zoiko, not what a tenant's customer used. They cannot feed a customer's invoice. The email registry lists "no metered usage ingestion engine exists" for the usage notification templates, which confirms it. |
| Recurring billing (subscriptions) | None | The scheduled job (`recurring_billing.py`) calls `SubscriptionService.generate_invoice`. It creates exactly one line per period: plan unit price times `subscription.quantity`, with a deterministic invoice number `SUB-{number}-{date}` that makes retries safe. No usage input. |
| Renewals | None | `ContractService.renew_contract` only moves `end_date` (and emails). A subscription simply bills the same line again next period. Nothing carries a usage balance or resets an included allowance. |
| Governance on usage contracts | Partial | Setting contract items for a `USAGE` product needs the entitlement `billing.usage_metering` (plan entitlement). Plan-change compatibility blocks a downgrade for tenants with active usage contracts. These are gates, not billing. |
| Tax on lines | n/a | Legacy path: per-line `tax_percentage`, or `resolve_tax` on contract invoices. Governed path: a tax quote is computed from the draft's lines and finalize is refused if price, date, currency or address changed after the quote (ARCH-08-QUOTE). An overage line added before the quote is taxed like any other line; one added after it blocks finalize. |
| PDF | n/a | The PDF prints each invoice line (description, quantity, unit price, tax, total). A separate overage line would print with no PDF change; a "x included, y used" note would be a small change in the description or `pricing_details`. |
| Credit notes | n/a | Credit notes are amount-based, not per-line. Governed invoices (`tax_quote_id` set) must credit through the tax route, which reverses tax from the original snapshot. An overage line inside an issued invoice is covered by that route without special code. |

## 3. What is missing to bill overage correctly

1. **A usage source.** Nothing records "customer C used H hours of product P in period T". Needed: a table of usage records (organization, customer, product or subscription item, period, quantity, unit, source, idempotency key), plus a way in: a manual entry screen, a CSV import (the import-session machinery exists), and/or an API for the tenant's own systems. Time tracking is not in the product (no timesheets), so "hours" must be entered or imported.
2. **Where the allowance and rate are stored.** New additive columns, for example `included_quantity` and `overage_unit_price` on the plan (or on the contract/subscription line, which is what the old inputs implied), with a unit (hours, units) and a rule for unused allowance (lost each period, or rolled over: a decision).
3. **A billing period for usage.** Which usage belongs to which invoice: the period being billed, the period just ended (arrears), or the next one. Overage is normally billed in arrears while the base fee is billed in advance; today subscriptions bill in advance only. Usage that arrives after the invoice is issued needs a rule (carry to the next invoice, or a supplementary invoice).
4. **Quantity and rounding rules.**
   - Invoice quantity holds two decimals, so 7.25 hours fits; but the tier resolver truncates quantity with `int(quantity)`, so fractional hours would be silently dropped if tiers were used as they are.
   - Rounding of fractions (per minute, to the quarter hour, up) is a business rule to be set.
   - Unit rates have four decimals; money follows the currency's decimals (the B3 rules and `unitRateDecimalsError` already exist).
   - `CHECK quantity > 0`: a period with no overage must produce no line, never a zero line.
5. **Tax on overage lines.** Same path as other lines (legacy percentage or the governed quote). Needs tests that the overage line is inside the quote, that a changed usage figure after the quote blocks finalize, and that mixed-rate invoices (base fee and overage taxed alike or not) stay right. No change to tax results for existing tenants, because the feature is off by default.
6. **Idempotency.** Generating overage must be safe to repeat: key the overage line to (subscription or contract line, period) so a retry or a double run cannot bill twice, in the same way the invoice number is deterministic today.
7. **Credit notes and corrections.** A corrected usage figure after issue must go through a credit note (governed: snapshot route) and a new line, never an edit. Needs tests for partial credit of an overage line and for the credit note after a rate change (D03-T19 behaviour must hold).
8. **Visibility.** A usage-vs-included figure on the invoice and PDF, on the contract/subscription detail, and in reports (profitability and revenue reports would otherwise show overage as ordinary revenue without a label). Revenue recognition schedules (for advance billing) must not defer arrears overage.
9. **Governance.** A tenant feature flag (off) in Rollout controls; role alignment (who may enter or edit usage: billing admin enters, finance approver checks above a threshold, to match the other maker-checker items); audit entries for usage entries and edits; the entitlement `billing.usage_metering` stays the plan-level gate.

## 4. Ways to build it (for the decision)

- **Option 0, no new feature, no schema change:** sell "included then overage" using the existing graduated pricing plan (tier 1: up to N units at a flat fee or 0; tier 2: per-unit rate), and let the biller type the real quantity on the invoice line. Fixes: keep the inputs hidden, close the row with a note. Weakness: no usage source, no automation, and the `int()` truncation above still applies to fractional hours (a small fix if used).
- **Option (a), build it properly** (T2 step 2a): usage records, allowance and overage rate on the line, overage line generated at period end, taxed through the normal path, on the PDF, behind a tenant flag.
- **Option (b), remove it** (T2 step 2b): the inputs are already gone from the UI; there is no API field or column to remove, so (b) is mostly documentation, a regression test that no API field with these names exists, and closing the row. No data is at risk because nothing was ever stored.

## 5. Estimates

| Option | Work | Estimate |
| --- | --- | --- |
| (b) remove / close | Close the row with this trace as evidence; keep the guard test; one line in the user guide that overage billing is not offered. | 0.5 day |
| 0 | (b) plus the `int(quantity)` truncation fix and a short guide on modelling included-then-overage with graduated tiers. | 1 day |
| (a) minimal | Usage records table and entry/CSV screen; allowance and overage rate on the subscription or contract line; one overage line per period in arrears for subscriptions; tax through the normal path; PDF description; flag off; tests (generation, rounding, idempotency, governed and legacy tax, finalize block, credit note). Contracts invoiced by hand only (no automation) and no rollover. | 6 to 8 days (backend 4 to 5, frontend 2, tests and docs 1) |
| (a) full | Minimal plus: contract renewals and retainers with hours balances and rollover, API ingest for the tenant's systems, approvals above a threshold, reports, usage alerts, supplementary invoices for late usage. | 15 to 20 days |

(a) is larger than the "half to two days" in the task text. Two days only covers (b) or option 0.

## 6. Decisions needed from the product owner

1. Is overage billing wanted in the next release? Choose (b), option 0, (a) minimal or (a) full.
2. If (a): what is the usage? Hours entered by a person, a CSV import, or the tenant's API (each is separate work).
3. Billed in arrears on the next invoice, or on a supplementary invoice at period end?
4. Rounding of fractions (exact two decimals, nearest quarter hour, round up).
5. Allowance on the plan (same for every customer) or per contract or subscription line (negotiated per customer)? Does unused allowance expire or roll over?
6. Who enters and who checks usage (maker and checker).
7. Is a "usage versus included" line on the PDF required, and on which document types (invoice only, or quotation and contract too)?

## 7. If (a) is chosen: plan, in order

1. Additive migration (new table `usage_records`; new nullable columns for allowance, overage rate and unit on the chosen line table; downgrade drops only what it added; idempotent). Parent: the head at that time. Never edits an existing migration.
2. Flag `billing.overage` in Rollout controls, default off, per tenant; nothing changes for existing tenants or tax results while it is off.
3. Usage entry and import (maker-checker where decided), with audit.
4. Overage line generation at period end, idempotent per (line, period), through the existing invoice service so tax follows the normal path.
5. PDF, detail screens and reports.
6. Tests: generation, no zero lines, rounding, idempotent re-run, usage corrected after issue (credit note plus new line), legacy and governed tax (quote includes the line; change after quote blocks finalize), renewals, credit notes (D03-T19 intact), flag off changes nothing.

## 8. If (b) is chosen: plan

1. Close the register row with this document as evidence.
2. Keep `overage-fields-hidden.test.jsx`; add a backend test that no item schema accepts `overage_rate` or `included_hours` (so a future client cannot send them and lose them silently).
3. Note in the user guide that usage-based overage is not offered (the shared `unitRateDecimalsError` helper stays; it is generic).

## 9. Evidence

- Register row: `docs/tax-implementation/CLOSEOUT_REGISTER.csv`, id APP-OVERAGE-RATE-DROPPED (status OPEN).
- Interim fix: commit `43ae631`; guard test `frontend/src/modules/billing/overage-fields-hidden.test.jsx`.
- Searches (exact word `overage`, `included_hours`, `overage_rate`): no hit in `backend/app` or `backend/alembic/versions`; no hit in non-test frontend source.
- Code read: `billing/models.py` (Product, PricingPlan, PlanTier, ContractItem, QuotationItem, InvoiceItem, CreditNote), `services/price_resolver.py` (tiers), `services/subscription_service.py` (`generate_invoice`), `tasks/recurring_billing.py`, `services/contract_service.py` (`generate_invoice_from_contract`, `renew_contract`), `routers/contract_router.py` (`billing.usage_metering` gate), `commercial/usage_metering_service.py` and `commercial/models.py` (Plane 1 counters), `commercial/plan_change_compatibility.py`, `services/credit_note_service.py`, `services/pdf_service.py`.
