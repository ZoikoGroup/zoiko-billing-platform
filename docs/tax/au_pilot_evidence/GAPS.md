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
| P0-1 | **Closed 29 Dec 2026.** The Tax Lead approved the 9 Australian cases for rule pack version 3, as written (decision `DEC-2026-12-29-AU-GOLDEN`). They are in `tests/fixtures/golden_signed/` and run in CI | In the live app, the fixtures still have to be signed (step 3 of the setup page) and the "golden tests signed off" gate needs its evidence (part of P0-2) | Done |
| P0-2 | Australia is not set up in production. The tests show the steps work, not that anybody has done them | [AU_PRODUCTION_SETUP.md](../AU_PRODUCTION_SETUP.md), then the exports in [CONFIG.md](CONFIG.md) | Nikhil and the approvers |
| P0-3 | The list of pilot products and their tax codes is not here | Export 10 in CONFIG.md, checked line by line. Courses, finance fees and bundles need an explicit answer | Nikhil, Tax Lead |
| P0-4 | No go / no-go signatures | Sign after reading this folder | The people who approve the pilot |
| P0-5 | **Closed 29 Dec 2026** (#236, item 103). An invoice could be credited twice by two identical requests at once | Done: the invoice is locked while a credit note is made. EV `test_t20_two_identical_full_credit_requests_…` is now an ordinary test and passes | – |
| P0-6 | **Agreed for the pilot, 29 Dec 2026.** The "approved form" is any document with the required information (AU-22 para 7, AU-23 para 20). Our tax invoice and adjustment note have it | Read the two paragraphs; the answer stays DRAFT until then | Tax Lead |

## P1: before a wider release

| # | Gap | What could happen | Suggested fix |
|---|---|---|---|
| P1-1 | An Australian company on **manual** tax is only warned (decision C1) | It can type 10% and issue an invoice without an ABN or a GST registration | Keep every pilot company on automatic GST |
| P1-2 | **Closed 29 Dec 2026.** The ABN on the invoice must be the one in the company's active GST registration on the tax date, or issuing is blocked (Tax Lead) | – | Done. EV `test_t08_an_abn_that_is_not_the_registered_one_…` |
| P1-3 | An automatic-GST company without an address is warned and can still issue. **Decided 29 Dec 2026** (Tax Lead): the rules ask for the identity and ABN, not the address. The company page also accepts an ABN with wrong check digits; the invoice is then blocked | An invoice without the seller's address | Fill the address in first (setup page, step 6a) |
| P1-4 | **Partly closed** (#236, item 112). The approver is warned when a product coded `SVC-STD` reads like training, education, a course or a bundle. A finance fee, or a product coded `DIG-STD`, gives no warning | A person approves the wrong code, and the customer is overcharged | Check finance fees and digital products by eye (P0-3) |
| P1-5 | The ABN is checked by its digits only. ABN Lookup stays off | An ABN that is cancelled, not registered for GST, or somebody else's | A person checks it on the public ABN Lookup site (setup page, step 7) |
| P1-6 | **Closed** (#236, item 110). A retry of "Send", "Record payment" or "Create credit note" gives the first answer again. Typing the same payment in again later is still a new payment | – | Done. The code is shared by all countries; it is tested on the UK (`test_uk_pilot_gaps_103_114.py` `test_110_…`) |
| P1-7 | PDFs and emails have no accessibility test | Harder to read for some customers | Tagged PDFs and an email check |
| P1-8 | **Closed** (#236, item 106). An adjustment note for a credit prints the quantity credited, or "50% of 1" | – | Done: samples 05 and 06 |
| P1-9 | **Closed** (#236, item 105). "Full credit" or "Partial credit" comes from the amounts | – | Done: samples 05 and 06 |
| P1-10 | Only Norfolk, Christmas and the Cocos (Keeling) Islands are recognised in an address | An address in another external territory entered as Australia would be taxed. They are uninhabited (Tax Lead, 28 Dec 2026) | None needed for the pilot |
| P1-11 | Sources have no second-person approval in the app | One person's upload counts as reviewed | Logged in `docs/tax-implementation/GAP_MAP.md`. For the pilot, the checker signs the SHA-256 table |
| P1-12 | **Closed.** One "Pause" and one "Resume" for each country, Australia included. One person asks, a different person approves with MFA, and all sale types change together | – | Done. `backend/tests/privacy/test_market_pause_any_country.py` |

## P2: later

| # | Gap | Fix |
|---|---|---|
| P2-1 | Invoices write dates as 29-12-2026 and adjustment notes as December 29, 2026 | One format per country |
| P2-2 | **Closed** (#236, item 114). "Amount in words" now prints "One hundred and ten Australian dollars only" | Done: samples |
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
- A company that is a GST branch or in a GST group: an invoice from a branch must show the branch number, and there is no field for it (Tax Lead, 29 Dec 2026). A pre-check on the setup page.
