# Gaps

| Level | Meaning |
|---|---|
| P0 | Blocks the pilot |
| P1 | Fix before a wider release |
| P2 | Later |

The levels are engineering's proposal. The Tax Lead decides.

## P0: blocks the pilot

| # | Gap | What closes it | Who |
|---|---|---|---|
| P0-1 | The nine expected GST results ("golden cases") are draft and unsigned | Review them. Record the decision and add signed copies to `tests/fixtures/golden_signed/`, as for the UK (`DEC-2026-12-29-UK-GOLDEN`), then sign them in the app (step 3 of the setup page) | Tax Lead |
| P0-2 | Australia is not set up in production. The tests show the steps work, not that anybody has done them | [AU_PRODUCTION_SETUP.md](../AU_PRODUCTION_SETUP.md), then the exports in [CONFIG.md](CONFIG.md) | Nikhil and the approvers |
| P0-3 | The list of pilot products and their tax codes is not here | Export 10 in CONFIG.md, checked line by line. Courses, finance fees and bundles need an explicit answer | Nikhil, Tax Lead |
| P0-4 | No go / no-go signatures | Sign after reading this folder | The people who approve the pilot |
| P0-5 | **An invoice can be credited twice.** Two identical full-credit requests that arrive together can both succeed. One after the other, the second is refused | **Being fixed on tax/p0-gaps** (item 103). The Australian test is in place, marked as an expected failure. Until then the Finance Approver must check the invoice for an existing credit note before approving | Engineering (tax/p0-gaps) |
| P0-6 | **"Approved form" is not answered.** The Act says a tax invoice and an adjustment note must be in the approved form (s 29-70(1)(b), s 29-75(1)). What it is has not been read | Download LCR 2016/1, GSTR 2013/1 and GSTR 2013/2 by hand (the ATO site refuses automated downloads); register them as AU-21 to AU-23 and answer the question | Rugvedh, then the Tax Lead |

## P1: before a wider release

| # | Gap | What could happen | Suggested fix |
|---|---|---|---|
| P1-1 | An Australian company on **manual** tax is only warned (decision C1) | It can type 10% and issue an invoice without an ABN or a GST registration | Keep every pilot company on automatic GST |
| P1-2 | The ABN on the company page is not compared with the approved registration. The UK compares them | An admin changes the ABN to another valid one, and invoices show the wrong ABN | Compare them at issue, as the UK does. The test is in place, marked as an expected failure. Not fixed here because the issue code is being changed on tax/p0-gaps |
| P1-3 | An automatic-GST company without an address can issue. The UK blocks this. The company page also accepts an ABN with wrong check digits (the invoice is then blocked) | An invoice without the seller's address. The items quoted in the Act and by the ATO ask for the identity and ABN, not the address | Fill the address in first (setup page, step 6a). Decide whether to block |
| P1-4 | Nothing warns the approver that a course, a finance fee or a bundle may not be standard rated | A person approves `SVC-STD` for a GST-free course, and the customer is overcharged | Show the Tax Lead's list of doubtful product types at approval |
| P1-5 | The ABN is checked by its digits only. ABN Lookup stays off | An ABN that is cancelled, not registered for GST, or somebody else's | A person checks it on the public ABN Lookup site (setup page, step 7) |
| P1-6 | A payment entered twice **without** a bank reference makes two payments. "Send" pressed again after the first send finished sends the email again | A customer credit that does not exist; two identical emails | Request keys, as in the UK gaps P1-3 and P1-4 |
| P1-7 | PDFs and emails have no accessibility test | Harder to read for some customers | Tagged PDFs and an email check |
| P1-8 | The "Qty" column is empty on a credit adjustment note (samples 05 and 06) | The reader can't see how much was credited | Print the quantity. Credit-note code: tax/p0-gaps |
| P1-9 | An adjustment note for the whole invoice prints "Type: Partial Credit" (sample 05). The amounts are right | The customer reads the wrong word | Print the type from the amount. Credit-note code: tax/p0-gaps |
| P1-10 | Only Norfolk, Christmas and the Cocos (Keeling) Islands are recognised in an address | An address in another external territory entered as Australia would be taxed. They are uninhabited (Tax Lead, 28 Dec 2026) | None needed for the pilot |
| P1-11 | Sources have no second-person approval in the app | One person's upload counts as reviewed | Logged in `docs/tax-implementation/GAP_MAP.md`. For the pilot, the checker signs the SHA-256 table |
| P1-12 | Switching off needs two people, four times (one per sale type) | A slower stop | One "pause Australia" action |

## P2: later

| # | Gap | Fix |
|---|---|---|
| P2-1 | Invoices write dates as 29-12-2026 and adjustment notes as December 29, 2026 | One format per country |
| P2-2 | "Amount in words" prints "AUD One Hundred Ten Only" | "One hundred and ten dollars only" |
| P2-3 | A customer's request for a tax invoice (28 days) is not tracked | A process point: `AU_TAX_INVOICE_CHECK.md`, item 6 |

## Not in the pilot

These are not covered and must not be promised:

- Exports: customers outside Australia. The app refuses them.
- External territories: Norfolk, Christmas and the Cocos (Keeling) Islands. The app refuses them.
- GST-free and input-taxed sales. The app refuses them unless somebody publishes a code and rate for them.
- Invoices in any currency but AUD. The app refuses them.
- Goods, and overseas companies selling into Australia. The app refuses them.
- BAS (Business Activity Statement) lodgement. Nothing is submitted to the ATO.
- Ledger postings to a tenant's accounts.
- Recipient created tax invoices.
