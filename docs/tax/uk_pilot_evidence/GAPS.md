# Gaps

| Level | Meaning |
|---|---|
| P0 | Blocks the pilot |
| P1 | Fix before a wider release |
| P2 | Later |

## P0: blocks the pilot

P0-1 (closed) to P0-4 are evidence that only people can give. P0-5 is a fault in the code.

| # | Gap | What closes it | Who |
|---|---|---|---|
| P0-1 | **Closed 29 Dec 2026.** The Tax Lead approved the 8 UK cases for rule pack version 3, as written (decision `DEC-2026-12-29-UK-GOLDEN`). They are in `tests/fixtures/golden_signed/` and run in CI | In the live app, the "golden tests signed off" gate still needs this decision as its evidence (part of P0-2) | Done |
| P0-2 | Production settings are not proven. The tests show the code works when set up as described, not that production is set up that way | The exports listed in [CONFIG.md](CONFIG.md) | Nikhil |
| P0-3 | The real list of pilot products and their tax codes is not here | Export 10 in CONFIG.md, checked line by line. Training and bundles need an explicit answer | Nikhil, Tax Lead |
| P0-4 | No go / no-go signatures | Sign the memo's gates after reading this folder | The people named in the memo |
| P0-5 | **An invoice can be credited twice.** Two identical full-credit requests that arrive together both succeed, and both can then be approved and issued: £240 credited, with £40 VAT, on a £120 invoice. One after the other, the second is refused correctly | Lock the invoice while a credit note is created, and check the 100% limit again on approval and on issue. Not fixed here because this flow belongs to items 91 to 101; that work is now in `main` and does not cover it. The test is in place and marked as an expected failure. Until fixed, the Finance Approver must check the invoice for an existing credit note before approving | Engineering |

## P1: before a wider release

| # | Gap | What could happen | Suggested fix |
|---|---|---|---|
| P1-1 | A UK company on **manual** tax is not checked for a VAT registration | It can type 20% and issue an invoice although it is not registered | Refuse VAT on a UK company's manual invoice without a VAT number. Until then, put every pilot company on governed VAT |
| P1-2 | Nothing warns the approver that training, education or a bundle may not be standard rated | A person approves `SVC-STD` for exempt training, and the customer is overcharged | Show the Tax Lead's list of doubtful product types at approval |
| P1-3 | "Send" pressed again **after the first send has finished** (for example after a timeout) sends the email again. The app cannot tell a retry from a deliberate re-send. Two sends that overlap, such as a double click, now send one email (fixed here) | Two identical emails. Still one invoice, one number, one VAT calculation | Send a request key from the screen, as Finalize already accepts |
| P1-4 | A payment entered twice **without** a bank reference makes two payments. With a reference it is recorded once (fixed here) | A customer credit that does not exist. The invoice itself cannot be paid twice | Require a reference, or send a request key |
| P1-5 | Two ways to switch the pilot off, neither a single UK button. Suspending the four UK sale types is exact but needs two people, four times. Pausing invoice issue is one switch but stops **every** tenant and country | Slower stop, or a wider one than wanted | One "pause UK" action that suspends all four. Until then rehearse both. Do **not** move a company back to manual tax: that does not stop invoices |
| P1-6 | PDFs and emails have no accessibility test; the PDFs are not tagged for screen readers | Harder to read for some customers | Tagged PDFs and an email check |
| P1-7 | The "Qty" column is empty on a governed credit note | Notice 700 asks for the quantity credited | Print the quantity credited, or "50% of 1" |
| P1-8 | A credit request for **part** of an invoice, sent twice, makes two requests | Two partial credits, if the Finance Approver approves both. The total can never pass 100% | Send a request key from the screen |
| P1-9 | A credit note for the whole invoice prints "Type: Partial Credit" (sample 05). The amounts are right | The customer reads the wrong word | Print the type from the amount credited |
| P1-10 | VAT Notice 700 and the memo's April 2027 reform are not in any test as a future rule | A late change could be missed | Add the reform as a new pack version once the law is final. The date mechanism is tested |

## P2: later

| # | Gap | Fix |
|---|---|---|
| P2-1 | No receipt PDF. The customer gets a receipt email and an invoice marked PAID | Add one if customers ask |
| P2-2 | The receipt email shows an empty "Payment Method" when none was entered | Hide the row |
| P2-3 | "Amount in words" prints "£One Hundred Twenty Only" | "One hundred and twenty pounds only" |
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
