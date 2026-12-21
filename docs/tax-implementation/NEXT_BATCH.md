# Next batch (local branch `next-batch`, never pushed)

Written for: the owner of tax/p0-gaps, who decides when this branch is pushed and reviewed.

Local-only mode (from 21 December 2026): nothing here is pushed, no pull request is open, and CI has not run on any of it. The branch is created from tax/p0-gaps (head `627bf94`). One commit per item. None of it is in PR #194.

## Status

| # | Item | Commit | Migration | Flag | Status |
|---|---|---|---|---|---|
| B1 | APP-PLATFORM-INVOICE-BALANCES: platform (commercial) invoice and payment balances change with one atomic UPDATE | see git log | none | none (additive, always on) | Done locally; SQLite tests pass; PostgreSQL races wait for CI |
| B2 | Unique idempotency-key store for finalize | see git log | `e8a1c3d5f7b9` (additive, chained on `b3d5f7a9c1e2`) | none (always on once deployed) | Done locally; SQLite tests pass; PostgreSQL migration run waits for CI |
| B3 | Remaining money inputs (R3-3): credit-note apply, collections/dunning amounts, plan prices, wizard round-off | see git log | none | none | Done locally; SQLite and vitest tests pass |
| B4 | Overpayment kept as unallocated credit; write-offs never resurrected (platform only; the tenant refund fix moved to tax/p0-gaps as `f48d0e1`) | see git log | none | none (always on) | Done locally; SQLite tests pass; 2 PostgreSQL races wait for CI |
| B5 | `platform_invoices.written_off_amount`; reconciliation = total - paid - written_off; unused `InvoiceRepository.mark_paid` removed | see git log | `f7c2a9e4b6d1` (additive, chained on `e8a1c3d5f7b9`, drop-only downgrade) | none (always on once deployed) | Done locally; SQLite tests pass; PostgreSQL up/down waits for CI |

## B1 details
- `apply_balance_change()` in `backend/app/modules/commercial/platform_invoice_service.py`: `paid_amount` and `balance_due` are computed in SQL from the values in the database now (same clamps as before: paid never below 0; balance is total minus paid, never below 0; a write-off only lowers the balance). Conditions (status not voided/credited, balance still at least the allocation) are in the statement; 0 rows raises `PlatformInvoiceStateChanged` (a `ValueError`, so existing handlers keep working) and writes nothing.
- Used by `PlatformInvoiceService.record_payment`, `record_refund`, `record_write_off` and `PlatformPaymentService.allocate`, `deallocate`. `allocate` now changes the balance BEFORE it writes the allocation row, so a race loser leaves no allocation.
- The quirks listed here earlier (overpay clamp, write-off lost after a later payment) are fixed in B4 below. Still left alone: deallocating to zero leaves status PARTIALLY_PAID.
- Tests: `tests/test_platform_invoice_balances_p6.py` (8, SQLite, pass). `tests/test_platform_balances_race_pg.py` (3 PostgreSQL races, added to the ci.yml race list) skip locally.

## B2 details (planned migration, listed here as the plan)
- **Migration `e8a1c3d5f7b9`** (`backend/alembic/versions/e8a1c3d5f7b9_invoice_finalize_keys.py`): creates table `invoice_finalize_keys` (id, organization_id FK RESTRICT, invoice_id FK CASCADE, idempotency_key varchar(255), request_hash varchar(64), created_by FK SET NULL, created_at) with `UNIQUE (organization_id, invoice_id, idempotency_key)` and two indexes. No existing table is touched and no data is written or moved. `upgrade` and `downgrade` are both safe to repeat (they check for the table). Downgrade drops only this table: keys recorded in it are lost, and a key replayed afterwards counts as new, but the DRAFT-to-SENT claim still stops a second issue. Chained on `b3d5f7a9c1e2`; the migration-graph test (one head) passes.
- **Code:** finalize records the key in the table (one row per key; the database refuses a second). The earlier audit-log records are still READ, so a deploy in between forgets no key. A key whose first request failed leaves no row (the transaction rolls back), so it can be used again. Same key and same request: first answer replayed. Same key, different request: 409 IDEMPOTENCY_KEY_REUSED. A unique-violation race answers the same way.
- **Deploy order:** the migration must run before the code (code reads the table). Older code ignores the table, so migration first is always safe.
- **Tests:** `tests/privacy/test_finalize_key_store.py` (4: one row per key, DB refuses a duplicate, legacy audit-log key honoured, migration up/down/repeat on SQLite) plus the existing 12 finalize tests (their key-row checks now read the table) and the PostgreSQL finalize races (updated to count the table).

## B3 details (currency-aware decimals plus server 422)
| Form | Screen | Server (422 VALIDATION_ERROR, same wording) |
|---|---|---|
| Credit-note apply amount | credit-note-detail: input step/min from the currency, message before the API call | `CreditNoteService.apply_to_invoice`: `check_amount_decimals` in the credit note's currency |
| Promise to pay amount | dunning-case-detail: step from the currency | `PromiseToPayService.create_promise` / `update_promise`: invoice (else customer) currency; refuses instead of rounding |
| Collections amount collected | collections-case-detail: step from the currency | `CollectionService.resolve_case` / `update_case`: invoice currency, checked before any change |
| Super-admin plan price | PlansPage and CommercialPlanVersionsPage: step and message from the plan's currency (`planPriceDecimals`, `planPriceStep`) | schemas (`CommercialPlanCreate`, `CommercialPlanUpdate`, `CommercialPlanVersionCreate`, `CommercialPlanVersionUpdate`) and the services (`update_plan`, `update_draft`) which also check the STORED currency when only the price or only the currency changes |
| Create-invoice wizard shipping and round-off | inline message under both inputs; Next on later steps and the save are blocked | `InvoiceService.create_invoice` / `update_invoice`: invoice currency |

- **Rule for plan prices:** the currency's own decimals (JPY 0, KWD 3) but never more than the 2 the price column stores, so a KWD plan price allows 2 decimals. This is a limit of the existing column, not new; changing it would need a migration (not done).
- **Known limit:** the dunning and collections screens only know the organization's base currency, while the server checks the invoice's currency. So those two screens keep the base-currency step but leave the refusal to the server, whose message names the right currency. Adding the case's currency to the API would remove the gap.
- **Behaviour change:** an amount with too many decimals is now refused where it used to be rounded silently (credit-note apply, promise to pay, collections, shipping and round-off). Amounts with valid decimals behave as before.
- **Tests:** `tests/test_money_decimals_b3.py` (27, SQLite), `planLimits.currency.test.js`, `create-invoice-wizard.roundoff.b3.test.jsx` (the wizard wiring is pinned statically; a click-through of the seven steps is a staging check), 2 new cases in `credit-note-detail.test.jsx`.

## B4 details
**1. Platform overpayment (never lose money)**
- `PlatformInvoiceService.record_payment` now records a real `PlatformPayment` for the FULL amount, locks the invoice row, allocates only up to the balance, and leaves the excess on the payment as unallocated credit (payment amount minus its allocations). Before, it only added to `paid_amount` and clamped the balance, so the excess vanished and `paid_amount` could exceed the total.
- The admin payments list (`GET /commercial-billing/payments`) now returns `unallocated_amount` per payment and the Super Admin payments table has an "Unallocated credit" column. The excess can be allocated later to another invoice with the existing Allocate action (it checks the payment's remainder).
- Callers that already allocated `min(payment, balance)` (Stripe webhook, auto-charge) are unchanged. Allocating more than the balance by hand is still refused. Allocation to a voided or credited invoice is now refused.
- The credit is per payment. There is no account-level credit balance screen; the sum is `payment.amount - allocations` over the account's cleared payments.

**2. Platform write-offs preserved**
- `apply_balance_change` is now relative: payment/allocation `paid += x, balance -= x`; refund/deallocation `paid -= x, balance += x`; write-off `balance -= x`. It is never recomputed as total minus paid, so a payment after a write-off can no longer bring the written-off amount back. Conditions live in the UPDATE: balance never below 0, a refund cannot exceed what was paid, a write-off cannot exceed the balance (these used to clamp silently; they are now refused with `PlatformInvoiceStateChanged`, a `ValueError`).
- Platform credit notes are not applied to invoices anywhere in the code today, so the "applied credits" term of the formula is 0.
- **Decided and done (B5):** write-offs are stored in `platform_invoices.written_off_amount` (see B5 details). The older text here said a migration was needed first.
- Tests (`tests/test_platform_overpay_writeoff_b4.py`, 12): payment -> write-off -> payment, write-off -> refund, partial write-off, deallocation after a write-off, overpayment kept as credit and allocated later, a payment on a paid invoice kept whole, never below 0, the list shows the unallocated amount.

**3. Tenant (non-platform) billing paths checked**
- Overpayment: no problem. A tenant payment is recorded in full, `allocate_payment` refuses more than the invoice balance or the payment's remainder, and the rest is the payment's unallocated amount (existing `/payments/unallocated` and `/{id}/unallocated-amount`). `InvoiceService.record_payment` refuses above the balance.
- Write-off: tenant payment, allocation, deallocation, write-off, reverse write-off and refund on the invoice already change the balance relatively. **One path was wrong and is fixed:** `PaymentService.reverse_allocations_for_refund` (used by the Stripe refund webhook and the refund approval flow) recomputed `balance_due = total - paid`, bringing back a write-off and any applied credit note. It now adds the refunded amount to the balance. `InvoiceRepository.mark_paid` has the same pattern but nothing calls it (dead code, left alone). Draft recalculation and the issue step set the balance from the total, which is right for an invoice with no payments yet.
- Tests (`tests/test_tenant_overpay_writeoff_b4.py`, 4): overpayment kept and visible, refund after a write-off, partial refund, payment/write-off/payment/refund on the invoice path.
- Behaviour change: a tenant refund on an invoice that had a write-off or applied credit now leaves the balance lower than before (correct). Without write-offs or credits, nothing changes.

## B5 details (written_off_amount)
- Migration `f7c2a9e4b6d1` (down_revision `e8a1c3d5f7b9`): adds `written_off_amount` Numeric(14,2) NOT NULL, server default 0, if missing; backfills `total - paid - balance_due` where that is above 0; repeat-safe. Downgrade drops only the column (balances unchanged).
- `apply_balance_change(..., written_off_delta=x)`: a write-off lowers the balance and raises the column in the SAME UPDATE, so `balance = total - paid - written_off` always holds. The invoice snapshot in audit entries now includes the column. Draft recalculation also subtracts it.
- Reconciliation check 1 is now `balance_due = total - paid - written_off_amount` (applied platform credit notes would be one more term; none are applied today). The exception detail shows `written_off_amount`. A balance lowered without the column is flagged (that is the point).
- `InvoiceRepository.mark_paid` removed (no callers in app, tests or frontend).
- Tests (`tests/test_platform_written_off_b5.py`, 8): new invoice 0; partial write-offs; payment -> write-off -> payment; over-balance write-off refused; reconciliation passes for written-off invoices; real mismatch still flagged; unrecorded write-off flagged; migration backfill/up/down/repeat on SQLite.
- Split: the tenant refund fix is only in `f48d0e1` on tax/p0-gaps; next-batch is rebased on it and keeps the platform fixes.

## UX fixes (21 Dec, after PR #194 merged)
- Sidebar: one current item for the whole sidebar, `match` and `exact` on items, guard test `BillingShell.activeItem.test.jsx` (every route x every role). Report: `docs/ux/UX_GAP_REPORT.md` UX-026 to UX-028.
- Approvals page: intro and add-a-Finance-Approver banner by situation. Additive API field `approver_situation` on `GET /api/v1/approvals`; no permission change.
- `origin/main` merged into `next-batch` (no conflicts); one Alembic head `f7c2a9e4b6d1`.

## Tests waiting for CI (cannot run locally)
- tests/test_platform_balances_race_pg.py: now 5 races (added: two concurrent overpayments, a payment and a write-off at once)
- tests/test_finalize_race_pg.py (3 races; now count rows in `invoice_finalize_keys`; run against a database where `alembic upgrade head` ran, or create_all)
- a real PostgreSQL `alembic upgrade head` then `downgrade -1` then `upgrade head` for `e8a1c3d5f7b9` (the CI migration step covers the upgrade; the downgrade check is a staging step)
- tests/test_platform_balances_race_pg.py (3 races: two payments, two allocations, two write-offs)
- a real PostgreSQL `alembic upgrade head`, `downgrade -1`, `upgrade head` for `f7c2a9e4b6d1` (backfill uses plain SQL; the column is added with a server default)
- platform reconciliation run on a copy of production-like data after deploy: invoices written off before the migration are backfilled, so none should appear as mismatches
