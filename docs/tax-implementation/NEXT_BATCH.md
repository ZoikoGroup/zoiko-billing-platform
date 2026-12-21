# Next batch (local branch `next-batch`, never pushed)

Written for: the owner of tax/p0-gaps, who decides when this branch is pushed and reviewed.

Local-only mode (from 21 December 2026): nothing here is pushed, no pull request is open, and CI has not run on any of it. The branch is created from tax/p0-gaps (head `627bf94`). One commit per item. None of it is in PR #194.

## Status

| # | Item | Commit | Migration | Flag | Status |
|---|---|---|---|---|---|
| B1 | APP-PLATFORM-INVOICE-BALANCES: platform (commercial) invoice and payment balances change with one atomic UPDATE | see git log | none | none (additive, always on) | Done locally; SQLite tests pass; PostgreSQL races wait for CI |
| B2 | Unique idempotency-key store for finalize | see git log | `e8a1c3d5f7b9` (additive, chained on `b3d5f7a9c1e2`) | none (always on once deployed) | Done locally; SQLite tests pass; PostgreSQL migration run waits for CI |
| B3 | Remaining money inputs (R3-3): credit-note apply, collections/dunning amounts, plan prices, wizard round-off | see git log | none | none | Done locally; SQLite and vitest tests pass |

## B1 details
- `apply_balance_change()` in `backend/app/modules/commercial/platform_invoice_service.py`: `paid_amount` and `balance_due` are computed in SQL from the values in the database now (same clamps as before: paid never below 0; balance is total minus paid, never below 0; a write-off only lowers the balance). Conditions (status not voided/credited, balance still at least the allocation) are in the statement; 0 rows raises `PlatformInvoiceStateChanged` (a `ValueError`, so existing handlers keep working) and writes nothing.
- Used by `PlatformInvoiceService.record_payment`, `record_refund`, `record_write_off` and `PlatformPaymentService.allocate`, `deallocate`. `allocate` now changes the balance BEFORE it writes the allocation row, so a race loser leaves no allocation.
- Behaviour with no collision is unchanged. Pre-existing quirks left alone: a payment can overpay (balance clamps to 0); deallocating to zero leaves status PARTIALLY_PAID; a payment after a write-off recomputes balance as total minus paid (the write-off is lost). These are noted for a decision, not changed.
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

## Tests waiting for CI (cannot run locally)
- tests/test_finalize_race_pg.py (3 races; now count rows in `invoice_finalize_keys`; run against a database where `alembic upgrade head` ran, or create_all)
- a real PostgreSQL `alembic upgrade head` then `downgrade -1` then `upgrade head` for `e8a1c3d5f7b9` (the CI migration step covers the upgrade; the downgrade check is a staging step)
- tests/test_platform_balances_race_pg.py (3 races: two payments, two allocations, two write-offs)
