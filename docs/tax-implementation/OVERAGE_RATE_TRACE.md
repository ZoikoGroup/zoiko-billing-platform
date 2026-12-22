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

## 10. What the "Usage Billing" page (/billing/usage-billing) actually does (added 22 Dec)

Source: `frontend/src/modules/billing/products/usage-billing.jsx`. It is a **product catalogue view with a metering vocabulary**. It records and bills no usage.

| What the page says or offers | What really happens |
| --- | --- |
| Title "Usage Billing", subtitle "Metered billing products and usage-based revenue" | Lists products of type `usage` or flagged `is_usage_billable`. Nothing is metered and no usage-based revenue is computed here. |
| **Create Meter** | Creates an ordinary Product: `product_type = usage`, `is_usage_billable = true`, `unit_label`, `default_price`. Nothing else is created. |
| **Meter Type** (Sum, Max, Unique count, Last value) | Not stored as a meter type. It is encoded into the product's `billing_frequency` (Sum = usage_based, Max = monthly, Unique = quarterly, Last = one_time) and decoded back for display. Choosing "Max" really sets the product's billing frequency to monthly. No aggregation of any kind runs. |
| **Test API Event / Send Event**, "Simulate a usage event", a result with status **accepted** and a downloadable event log | Runs entirely in the browser: it makes up an event id and multiplies quantity by the product's default price. No request is sent, nothing is stored, the figure is not an invoice amount. "accepted" is invented. |
| "Usage events will stop billing" (deactivate), card hints "Meters whose usage events are billed", "Usage is not billed" | There are no usage events and nothing bills them. Deactivating hides the product from the usage list and from new lines; that is all. |
| **Export meter log** (`usage-meters.csv`) | A CSV of the product list (name, code, type, unit, price, status). It is not a log of usage. |
| "Included in recurring subscription invoices" (the subscribable filter) | The product's `is_subscribable` flag. A subscription bills its plan price times its integer quantity; no usage is added. |
| Products and Reports pages: "Billed by metered usage", "can record usage" | Same: no recording exists. |

Real effects of the Usage product type, for completeness: contract items on a `usage` product need the plan entitlement `billing.usage_metering`; plan-change compatibility counts active contracts with usage products; the item is billed like any line (quantity times unit price, typed by the user).

**Does it mislead users? Yes.** A customer reading "Send Event: accepted", "usage events are billed" and "Export meter log" will reasonably believe usage is collected and invoiced. It is not. The page is useful as a way to keep a catalogue of per-unit products (hours, units) that are billed by typing the quantity on an invoice or contract line, which is exactly the Option 0 use.

**Proposed label and help-text changes (not made; the page stays):**

| Where | Today | Proposed |
| --- | --- | --- |
| Page title and sidebar | Usage Billing | Per-unit products |
| Subtitle | Metered billing products and usage-based revenue | Products priced per unit (hours, units). You enter the quantity on the invoice or contract line. Usage is not collected automatically. |
| Create Meter (button, dialog) | Create Meter | New per-unit product |
| Meter Type | Sum / Max / Unique count / Last value | Replace with "Billing frequency" (usage_based, monthly, quarterly, one_time), the field it really sets |
| Test API Event dialog, button, result | Test API Event / Send Event / accepted | Rename "Price preview" with the button "Calculate". Result shows quantity times unit price with the note "Preview only. Nothing is recorded or billed." Remove "accepted", the event id and the downloadable log. |
| Active / Inactive card hints | Meters whose usage events are billed / Usage is not billed | Products available for new lines / Hidden from new lines |
| Deactivate confirmation | Usage events will stop billing | This product will no longer be offered on new lines. Existing documents are unchanged. |
| Export | Meter log | Export products |
| Help text (new, top of page) | none | "Want 'N included, then X per unit'? Use a graduated pricing plan: first tier at 0 (or a flat fee), next tier at the extra rate. Decimal quantities such as 2.5 hours are priced exactly." |

Effort for the proposed text changes: about half a day including updating the tests that read these strings. The page and its route are kept.

## 11. Closed on 22 Dec 2026 (decision: (b) plus Option 0, not (a))

- Register row APP-OVERAGE-RATE-DROPPED is closed (see DECISIONS.md D-2026-12-22-1). Overage billing is a future feature, built only on customer demand.
- Option 0 delivered: graduated and volume pricing now accept decimal quantities (up to 4 decimals; 422 beyond), use Decimal maths with no `int()` truncation, resolve tier boundaries for fractions, and round each line total half up to the currency's minor units. Whole-number results are unchanged. Tests: `tests/test_graduated_decimal_quantity.py` (22).
- A line stores two decimals (`quantity Numeric(12,2)`), so the invoice wizard now accepts quantities with up to 2 decimals and refuses more with a message. Storing 3 to 4 decimals needs a migration to widen the quantity columns; that is not done (see the T2 report).

## 12. Update, 22 Dec 2026 (product owner decisions)

- Quantity limit is now 2 decimal places everywhere (API 422 beyond 2, service refusal, wizard step 0.01); this supersedes the 4-decimal limit in section 11 and removes the need for the storage migration. See DECISIONS.md D-2026-12-22-3.
- The label and help-text table of section 10 is applied (wording only): page and sidebar "Per-unit products", "New per-unit product", "Billing frequency" (replaces Meter Type, same stored field), "Price preview" with "Calculate" and the note "Preview only. Nothing is recorded or billed." (no event id, no "accepted"), card hints "Products available for new lines" / "Hidden from new lines", the new deactivate text, "Export products", and the graduated-pricing help text at the top. The route `/billing/usage-billing` is unchanged.
