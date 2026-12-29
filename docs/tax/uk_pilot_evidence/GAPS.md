# Gaps

| Level | Meaning |
|---|---|
| P0 | Blocks the pilot |
| P1 | Fix before a wider release |
| P2 | Later |

## P0: blocks the pilot

P0-1 and P0-5 are closed. P0-2 to P0-4 are evidence that only people can give.

| # | Gap | What closes it | Who |
|---|---|---|---|
| P0-1 | **Closed 29 Dec 2026.** The Tax Lead approved the 8 UK cases for rule pack version 3, as written (decision `DEC-2026-12-29-UK-GOLDEN`). They are in `tests/fixtures/golden_signed/` and run in CI | In the live app, the "golden tests signed off" gate still needs this decision as its evidence (part of P0-2) | Done |
| P0-2 | Production settings are not proven. The tests show the code works when set up as described, not that production is set up that way | The exports listed in [CONFIG.md](CONFIG.md) | Nikhil |
| P0-3 | The real list of pilot products and their tax codes is not here | Export 10 in CONFIG.md, checked line by line. Training and bundles need an explicit answer | Nikhil, Tax Lead |
| P0-4 | No go / no-go signatures | Sign the memo's gates after reading this folder | The people named in the memo |

## Closed on 29 December 2026 (items 103 to 114)

EV is `test_uk_pilot_evidence.py`, GAPS is `test_uk_pilot_gaps_103_114.py`, both in `backend/tests/privacy/`.

| # | Was | Now | Test |
|---|---|---|---|
| P0-5 | An invoice could be credited twice: £240 credited on a £120 invoice | The invoice is locked while a credit note is made. Net, VAT and gross are checked again at approval, at issue and when it is applied; per line on governed invoices. The refusal names the credit note that is already there. The same governed debit note sent twice is charged once | EV `test_t20_…credit…`, `…debit_note…`, `…manual_tax…` |
| P1-1 | A UK company on manual tax could type 20% without being registered | It needs a VAT number before it can add VAT or issue an invoice with VAT. Other countries are unchanged | GAPS `test_109_…` |
| P1-2 | Nothing warned that training, education or a bundle may not be standard rated | The approver sees "This may not be standard-rated. Check with the Tax Lead before approving." when the code is `SVC-STD` and the product's name or description suggests it. It looks for words, so an unusual name gives no warning | GAPS `test_112_…` |
| P1-3 | "Send" pressed again after a timeout sent a second email | The retry answers the first result. "Send again" sends a second email on purpose | GAPS `test_110_…send…` |
| P1-4 | A payment entered twice without a bank reference made two payments | A retry after a timeout is one payment. Typing the same payment in again later is still a new payment | GAPS `test_110_…payment…` |
| P1-5 | No single UK switch | "Pause UK VAT" and "Resume UK VAT" in Tax Control Centre, Market availability. A Tax Reviewer asks with a reason, a different Tax Publisher approves with MFA. All four sale types change together. Resume opens what was open before, with the same evidence. A UK version scheduled for a later date still takes effect on that date; the screen says so | GAPS `test_111_…` |
| P1-7 | "Qty" was empty on a governed credit note | It prints the quantity credited, or "50% of 1" | GAPS `test_105_106_…` |
| P1-8 | A partial credit request sent twice made two requests | A retry is one request. Two different requests may exist, but approving or issuing both can never pass 100% | GAPS `test_110_a_partial_credit_…`, EV `test_t20_two_partial_…` |
| P1-9 | A credit for the whole invoice printed "Partial Credit" | "Full credit" or "Partial credit" comes from the amounts, also on credit notes made earlier | GAPS `test_105_…` |
| P2-2 | Empty "Payment Method" in the receipt email | The row is left out | GAPS `test_113_…` |
| P2-3 | "£One Hundred Twenty Only" | "One hundred and twenty pounds only" | GAPS `test_114_…` |

## P1: before a wider release

| # | Gap | What could happen | Suggested fix |
|---|---|---|---|
| P1-6 | PDFs and emails have no accessibility test; the PDFs are not tagged for screen readers | Harder to read for some customers | Tagged PDFs and an email check |
| P1-10 | VAT Notice 700 and the memo's April 2027 reform are not in any test as a future rule | A late change could be missed | Add the reform as a new pack version once the law is final. The date mechanism is tested |

## P2: later

| # | Gap | Fix |
|---|---|---|
| P2-1 | No receipt PDF. The customer gets a receipt email and an invoice marked PAID | Add one if customers ask |
| P2-4 | A rate change needs two publications: the old rate again with an end date, then the new rate | Do both in one step |

## Not in the pilot

These are not covered and must not be promised:

- Sales across a border, in either direction. The app refuses them.
- Reverse charge. No document is made.
- Exempt, zero-rated and reduced-rate sales. The app refuses them unless somebody publishes a code and rate for them.
- Invoices in any currency but sterling. The app refuses them.
- Goods, including Northern Ireland goods. The app refuses them.
- Ledger postings to a tenant's accounts.
- VAT returns. The filing preview is a simulation and submits nothing.
