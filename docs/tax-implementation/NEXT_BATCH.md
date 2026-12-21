# Next batch (local branch `next-batch`, never pushed)

Written for: the owner of tax/p0-gaps, who decides when this branch is pushed and reviewed.

Local-only mode (from 21 December 2026): nothing here is pushed, no pull request is open, and CI has not run on any of it. The branch is created from tax/p0-gaps (head `627bf94`). One commit per item. None of it is in PR #194.

## Status

| # | Item | Commit | Migration | Flag | Status |
|---|---|---|---|---|---|
| B1 | APP-PLATFORM-INVOICE-BALANCES: platform (commercial) invoice and payment balances change with one atomic UPDATE | see git log | none | none (additive, always on) | Done locally; SQLite tests pass; PostgreSQL races wait for CI |
| B2 | Unique idempotency-key store for finalize | | planned additive migration | none | not started |
| B3 | Remaining money inputs (R3-3): credit-note apply, collections/dunning amounts, plan prices, wizard round-off | | none | none | not started |

## B1 details
- `apply_balance_change()` in `backend/app/modules/commercial/platform_invoice_service.py`: `paid_amount` and `balance_due` are computed in SQL from the values in the database now (same clamps as before: paid never below 0; balance is total minus paid, never below 0; a write-off only lowers the balance). Conditions (status not voided/credited, balance still at least the allocation) are in the statement; 0 rows raises `PlatformInvoiceStateChanged` (a `ValueError`, so existing handlers keep working) and writes nothing.
- Used by `PlatformInvoiceService.record_payment`, `record_refund`, `record_write_off` and `PlatformPaymentService.allocate`, `deallocate`. `allocate` now changes the balance BEFORE it writes the allocation row, so a race loser leaves no allocation.
- Behaviour with no collision is unchanged. Pre-existing quirks left alone: a payment can overpay (balance clamps to 0); deallocating to zero leaves status PARTIALLY_PAID; a payment after a write-off recomputes balance as total minus paid (the write-off is lost). These are noted for a decision, not changed.
- Tests: `tests/test_platform_invoice_balances_p6.py` (8, SQLite, pass). `tests/test_platform_balances_race_pg.py` (3 PostgreSQL races, added to the ci.yml race list) skip locally.

## Tests waiting for CI (cannot run locally)
- tests/test_platform_balances_race_pg.py (3 races: two payments, two allocations, two write-offs)
