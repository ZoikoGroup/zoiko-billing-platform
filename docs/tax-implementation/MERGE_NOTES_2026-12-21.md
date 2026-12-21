# Merge notes: origin/main (`f6597ef`) into tax/p0-gaps, 21 December 2026

Written for: the release owner and reviewers of PR #194. Merge, no rebase. Main brought the QA bug batch (`eda17c6`, bugs 3 to 70), `ae73bf5` (type-safe tenant purge, startup test), `5071608` (deploy survives SSH timeouts) and `cdd8ddf` (deploy script size). Main's deploy files (`deploy.yml`, `deploy-staging.yml`) merged without conflict and were not changed by us. 17 files conflicted; the others merged cleanly.

## Conflicts, file by file

| File | What main changed | What we changed | How combined |
| --- | --- | --- | --- |
| `billing/services/admin_service.py` | SMTP test email prints "Sent: <time in the organization's zone>" (`_sent_at_text`) and records the same instant (bug 26) | the test email used `utc_now_naive()` for its timestamp | main's line kept; main's new `datetime.utcnow()` converted to `utc_now_naive()` (our no-utcnow guard) |
| `billing/services/customer_import_service.py` | preview is stored in the `import_sessions` table (`save_import_session`), survives restarts and works across workers (bug 43) | in-memory `_PREVIEW_CACHE` with a "Z+1800s" expiry string | main's session store kept; our in-memory cache removed. No other change of ours in the file was lost (the diff against main is 1 line) |
| `billing/services/product_import_service.py` | same as customer import | same | same |
| `billing/services/tax_rate_import_service.py` | same | same | same |
| `services/email_foundation/engine.py` | `log_attempt` takes an optional `sent_at` (the real send time) | `utc_now_naive()` | `sent_at or utc_now_naive()` (both intents) |
| `tests/test_startup_warmup.py` | comment: startup runs the production secret guard, so the test sets `ENVIRONMENT=test` | comment: same reason, test independent of shard order | one comment with both explanations; the assertions and the `monkeypatch.setenv` line are the same in both sides |
| `components/BillingShell.jsx` | Payments menu gained "Write-offs" | Payments menu gained "Disputes" (hidden for the auditor role) | both menu items kept. Main's dashboard-first sidebar (bug 60) and our capability/role-based menu merged cleanly outside this hunk |
| `index.css` | BUG-69 (hide the browser's password eye) and BUG-10 (no vertical scroll arrows on tab bars) | UX-005: `th, td { position: relative }` | all three rules kept. Our contrast fix kept on main's new KPI tile classes: `.kpi-label, .kpi-sub` now use `#475569` (slate-600) instead of main's `#64748b` |
| `billing/contracts/contract-create.jsx` | `deductionSign`, `UNIT_RATE_STEP`, `currencyStep` imports (discount signs, unit rate step) | `amountInputProps`, `amountDecimalsError` imports (currency decimals) | union of the imports |
| `billing/contracts/contract-edit.jsx` | `deductionSign`, `currencyStep` | `amountInputProps`, `amountDecimalsError` | union of the imports |
| `billing/quotations/quotation-create.jsx` | `deductionSign`, `UNIT_RATE_STEP` | `amountInputProps`, `amountDecimalsError` | union of the imports |
| `billing/invoicing/create-invoice-wizard.jsx` | `deductionSign`, `UNIT_RATE_STEP` | (import line only differed) | union of the imports; our currency-decimals checks and hidden overage fields in the body merged cleanly |
| `billing/dashboard/settings.jsx` | `handleSave` refuses an invalid billing phone (bug 23) and returns `false` | `handleSave` refuses late-fee and penalty amounts with too many decimals for the currency | both checks, phone first, then money; both return `false` |
| `billing/payments/payment-list.jsx` | bug 63 amount label shows the currency and a symbol prefix; bug 64 money fields keep the typed text (`amountText`); `parseFloat(amount) > 0` check | currency-decimal props (`amountInputProps`) and `paymentAmountsError()` on create | main's layout and text-state kept; the inputs spread `amountInputProps(currency)` (step, min, placeholder, input mode); `handleCreatePayment` runs main's positive check and then our decimals check. `payment-list.amounts.p2.test.jsx` updated: the label is now "Amount (USD) *", so the test matches the label with or without the currency |
| `billing/products/product-list.jsx` (6 places) | max lengths (255 brand, 50 unit, 100 country, 50 GST group, 2048 image URL), tax-rate range check, default-price rule (may be empty for subscription and usage products) with inline error | `htmlFor`/`id` pairs on labels and inputs for accessibility | each field has our `htmlFor`/`id` and main's `maxLength`/validation. The default price and tax rate blocks are main's (they already carry ids and error text) |
| `billing/utils/KpiGrid.jsx` (3 places) | tiles use CSS classes (`kpi-label`, `kpi-sub`); the old glow span is gone | darker text colors for contrast | main's structure kept; heading `text-slate-900`, description `text-slate-600`; tile label and hint colors come from the class, which we darkened in `index.css` (see above) |
| `organization-admin/AccountingExportPage.jsx` | redesigned page (panels, styled alert and status messages, always-present live region) | ZoikoSuite states stated truthfully, labelled controls | main's version of the whole region. It already contains all our wording: "Not connected" with the reason, disabled Send/Check buttons, "Downloading a file is not the same as posting to ZoikoSuite", the target selector with "(not connected)", both download buttons |

## Changes outside the conflicts

- `billing/services/import_session_store.py` (new in main) used `datetime.utcnow()`; converted to `utc_now_naive()` so `tests/test_no_utcnow.py` passes.
- Migration `a1c3e5b7d9f1` re-parented (below).

## Migration chain

Main: `a7d3e9b1c5f2` to `b4e8d1c6a9f3` (import_sessions) to `c9f2a5e7d1b4` (product image_url length) to `d1a7e3f5b9c2` (FK lookup indexes). Those three files were not touched.

Ours: `a1c3e5b7d9f1` (role_alignment_events) now has `down_revision = "d1a7e3f5b9c2"` (was `a7d3e9b1c5f2`). Then, unchanged: `b2d4f6a8c0e2` to `c4e6a8b0d2f4` to `d6f8a0c2e4b6` to `a2c4e6f8b0d3` to `b3d5f7a9c1e2`.

Overlap check: our migrations touch only `role_alignment_events`, `finance_approval_requests`, tenant regime/period-close/approval-limit columns, rollout controls and registration country/state. Main's touch `import_sessions`, `products.image_url` and nine foreign-key indexes (`credit_notes`, `invoices`, `invoice_items`, `quotation_items`, `contract_items`, `subscriptions`, `payments`). No shared table or index. `alembic heads` shows one head: `b3d5f7a9c1e2`. No test pins a head by id.

## Main's new code against our guards

- `datetime.utcnow()`: one new use (import_session_store, three calls) and two in conflicted files, all converted. `tests/test_no_utcnow.py` passes.
- New routes in main: `POST /billing/invoices/{id}/duplicate` (billing admin, revenue gate, entitlement limit, organization-scoped lookup first) and `GET /billing/subscriptions/{id}/invoice-preview` (organization-scoped). Both have an id in the path, so the generic cross-tenant matrix in `tests/privacy/test_idor_billing_r314b.py` drives them automatically (it fails if a route is neither driven nor exempt). It passes.
- New money inputs in main: none that carry a currency amount. The new number inputs are tax rates (percent) and tier-row pricing fields. The payment amount, allocation and gateway fee inputs now use `amountInputProps`.

## Not sure about

- `index.css`: raising `.kpi-label`/`.kpi-sub` to `#475569` changes main's tile look slightly (darker grey). It keeps our contrast fix; a designer may want to confirm.
- Import services: our in-memory cache is gone; I did not find any other behaviour of ours in those three files to carry over.
