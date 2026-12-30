# Australian tenant flow: end-to-end test, 30 December 2026

The whole flow, on a local copy with the real rule pack (`AU-GST-DOMESTIC-SERVICES` version 3), for every customer type used in
production on 30 December 2026. Made-up data only; ABN 80 000 000 001. Nothing in the rule pack, `retention.json`, approvals, roles,
MFA or reason rules was changed.

- Backend: `backend/tests/privacy/test_au_tenant_end_to_end.py` (PostgreSQL, every call through the API): 40 tests, **36 pass, 4 are
  expected failures, none fail**. Rerun after items 236 to 279 (pull request 253) were merged.
- Screen: `frontend/src/modules/billing/invoicing/au-preview-heading.test.jsx`: 2 pass.
- Browser: `frontend/e2e/au_tenant_flow.spec.js`, run by hand at 1440 before pull request 253 was merged: 10 of 10 passed. The pictures show the
  screens as they were then, so the held messages and the heading of the preview read differently now.
  [Screenshots](../ux/screenshots/au-tenant-flow/).
  The held message does not name the customer, so there is one picture for each message, and the screen is the same for the others:
  `10-held-norfolk.png` is also Christmas Island; `10-held-unconfirmed.png` is also No country and the imported Auckland customer.
  After Finalize the screen shows the same message again; the test checks that the invoice is still a draft.

An expected failure is **strict**: when the finding is fixed the test turns red with "XPASS(strict)", which means "fixed, remove the mark".

## Results

| # | Test | Customer | Expected | Actual | Result |
|---|---|---|---|---|---|
| 1 | Setup from company to automatic tax, on a third company | Third Buyer Ltd | Each step waits for the right person; nobody approves their own; a person who published the market is refused; the dry run saves nothing | As expected | Pass |
| 2 | Digital, business | Melbourne Ltd | A$200 + 10% = A$220, `DIG-STD`, `AU1/2026/…`, "Tax Invoice", ABN, rule pack v3 | As expected | Pass |
| 2 | Digital, consumer | consumer Melbourne | Same | As expected | Pass |
| 2 | Services, business | Melbourne Ltd | Same with `SVC-STD` | As expected | Pass |
| 2 | Services, consumer | consumer Melbourne | Same with `SVC-STD` | As expected | Pass |
| 2 | Two lines; change the tax after issue | Melbourne Ltd | Net, GST and total on each line; the tax cannot change | As expected | Pass |
| 3 | Full and half credit, both products (8 cases) | Both Melbourne | "Adjustment Note", invoice number, GST reversed exactly, reason printed | As expected | Pass |
| 3 | One-word reason | Melbourne Ltd | Refused | Saved as a draft, refused when the Finance Approver approves it, never issued | Pass, see note A |
| 3 | Note to the customer | Melbourne Ltd | Printed instead of the reason | As expected | Pass |
| 4 | Outside Australia | Auckland 2 | Held, nothing sent, still held after Recalculate | As expected | Pass |
| 4 | The reason names New Zealand in plain words | Auckland 2 | "New Zealand", "Nothing was sent" | "can't charge GST to customers in New Zealand yet. Nothing was sent to the customer." | Pass since 270 |
| 4 | External territory | Norfolk, Christmas Island | Held, reason "external territory" | As expected | Pass |
| 4 | No country | No country | Held; cannot be confirmed without a country | As expected | Pass |
| 4 | No country has its own reason | No country, Unconfirmed | Two different reasons | "the customer's address has no country"; "nobody has confirmed the customer's tax address yet" | Pass since 270 (finding 3) |
| 4 | Address not confirmed | Unconfirmed | Held; confirming it is enough, and the new total is shown before anything goes out | As expected | Pass |
| 5 | Imported, `NZ` | Auckland (import) | No guessed GST | Held | Pass |
| 5 | Imported, `NZ`: same reason as typed by hand | Auckland (import) | "New Zealand" | As expected | Pass since 274 |
| 5 | Imported, `NF`: same reason as typed by hand | Norfolk (import) | Imported, "external territory" | As expected | Pass since 263 and 274 |
| 6 | AU2 stays on manual tax | Second Company Buyer | The typed rate is used, AU2's name and ABN, AU1 unaffected | As expected | Pass |
| 6 | AU2's numbers | Melbourne Ltd | `AU2/2026/…` | `INV-2026-00001` | Expected failure (finding 1) |
| 7 | Two organizations | All | No read or write in either direction | As expected | Pass |
| 8 | Seller's address, typed field by field | Melbourne Ltd | Town once, no double comma | As expected | Pass |
| 8 | Seller's address as typed in production ("1 George Street, Sydney," and town "sydney"), 3 documents | Melbourne Ltd | Town once, no double comma | As expected, on documents made from 31 December 2026; see note B | Pass since 275 |
| 8 | Heading of the preview (server and screen) | Melbourne Ltd | "Tax Invoice" | As expected | Pass since 256 |
| 8 | Credit note email | Melbourne Ltd | "Adjustment Note" | As expected | Pass since 258 |
| 8 | Billing address on the credit note page | Melbourne Ltd | Shown | "—" | Expected failure (finding 2) |
| 8 | "Joined this month" on the Customers page | All | 7 | 0 | Expected failure (finding 4) |
| 8 | Status names in the invoice timeline | Melbourne Ltd | "Status changed to sent" | "Status changed to InvoiceStatus.SENT" | Expected failure (finding 5) |

**Note A.** The reason is checked at approval, so the person who asks for the credit note is not stopped at once.

**Note B.** Item 275 keeps the old address on documents issued before 31 December 2026 (`TIDY_FROM` in `printed_address.py`), so they do
not change after they were sent. The test moves that day to yesterday.

## Findings outside items 252 to 276

1. **AU2's own number series is not used while it is on manual tax.** The setup page lets an admin save a series for the company, but only
   automatic-tax companies use it; AU2's invoices are numbered in the organization's series, `INV-2026-00001`. The code does this on
   purpose (`view_numbering` says `applies: false`), so it needs a decision. Either use the series for manual companies too, or say on
   the page that it starts with automatic tax. Test: `test_6_au2_invoices_are_numbered_in_the_au2_series`.
2. **The credit note page never shows the customer's billing address.** The page reads `customer_billing_address` and the model has it, but
   `CreditNoteResponse` does not send it. Suggested fix: one line in `schemas.py`, as `InvoiceResponse` has. Not fixed here: this
   pull request has tests only. Test: `test_8_the_credit_note_page_shows_the_customers_address`.
3. **Fixed by item 270: a missing country and an unconfirmed address gave the same reason.** Each now has its own. Left over: both messages
   still end with "The customer's tax address is not confirmed. Confirm it in Tax governance > Set up a country > Customers.", which does not
   help when there is no country; and the New Zealand message ends with "NZ is not in the tax reference registry."
   Test: `test_4_a_missing_country_has_its_own_reason`.
4. **The Customers page always says "0 joined this month".** `new_this_month` is in the answer but nothing fills it. Suggested fix: count it
   where `new_customers_30d` is counted, or remove the line. Test: `test_8_customers_added_today_joined_this_month`.
5. **The invoice timeline shows code** ("Status changed to InvoiceStatus.DRAFT"). Suggested fix: one line in `get_timeline` in
   `invoice_service.py`, using the status value in plain words. Not fixed here: this pull request has tests only.
   Test: `test_8_the_timeline_names_each_status_in_plain_words`.

Also seen, with no test: a held draft already takes the next `AU1` number, so a deleted draft leaves a gap; and a draft's page says
"issued 30 Dec 2026" under its title.

## Not covered

- The PDFs were checked by their text, not by how they look.
- The Zoiko approver's steps and the CSV wizard were run through the API, not clicked in the browser.
- MFA was off in this test database (it has its own tests), and no email left the machine.

## Recheck in production, after pull request 253 is deployed

Sign in as the AMAZONS Org Admin. For each customer: **Invoicing > Create Invoice**, choose the customer, issuing company AU1, add
SAAS (A$200), save, then **Finalize**.

| Customer | Click | You should see |
|---|---|---|
| Test customer Melbourne Ltd | Step 6, PDF Preview; then Finalize; then Download | The preview says TAX INVOICE. A$200 + GST A$20 = A$220, number `AU1/2026/…`. The PDF shows ABN 80 000 000 001 and Sydney once, with no ",,", for an invoice made from 31 December 2026 (256, 275) |
| The same invoice | Create credit note, reason of two or more words; approve as the Finance Approver; Issue; Send | PDF and email both say "Adjustment Note", with the reason and GST A$20 taken back (258) |
| Test consumer Melbourne | Finalize | The same amounts, issued |
| Test customer Auckland 2 Ltd | Finalize, then Recalculate | A held message that names New Zealand and says nothing was sent. It is still there after Recalculate (270, 273) |
| Test customer Auckland Ltd (imported) | Customers: use the one-click "Use the country from the old address" and confirm. Then Finalize | The same message as Auckland 2, not "address is not confirmed" (274) |
| Test customer Norfolk Ltd | Open the customer's address, then Finalize | No offer of New South Wales for 2899. Held: external territory (263, 264) |
| Test customer Norfolk (import) | Customers > Import, a row with country `NF` | The row is accepted, with a warning that GST doesn't apply there. Its invoice is held: external territory (263, 274) |
| Test customer Christmas Island | Finalize | Held: external territory. No offer of Western Australia for 6798 (264) |
| Test customer No country | Finalize | Held. Add the country on the customer, then try again |
| Test customer Unconfirmed | Finalize; use the button in the message to confirm the address; Finalize again | Held first. Then the new total A$220 to check, and it is issued (270) |
| Any customer, issuing company AU2 | Finalize with 10% typed | Issued at the typed rate, with AU2's name and ABN. The number is `INV-…` until finding 1 is decided |
