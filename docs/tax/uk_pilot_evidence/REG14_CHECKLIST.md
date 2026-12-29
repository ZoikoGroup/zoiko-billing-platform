# UK VAT invoice checklist

Prepared by engineering. It is not tax advice and nobody has signed it.

- **Law:** VAT Regulations 1995, regulation 14 (source UK-12c). The longer clause-by-clause check is
  `docs/tax-implementation/UK_REG14_INVOICE_CHECK.md`.
- **HMRC guidance:** VAT Notice 700, section 16 (paragraph 16.3.1) and section 18 for credit notes (source UK-04). The original
  PDF was not on the machine used for this check, so guidance is taken from the project's source register and earlier review.
- **Checked against:** the documents in [SAMPLES.md](SAMPLES.md), with the test named in the last column.

**Pass** means that it is right for a pilot invoice: UK seller, UK customer, sterling, standard rate.

## Invoice

| Requirement | Reg 14(1) | Where on the PDF | Result | Test |
|---|---|---|---|---|
| Unique sequential number | (a) | Under "Invoice", for example INV/2026/00001 | Pass | EV T20 |
| Time of supply (tax point) | (b) | "Tax point (time of supply)" when it differs from the issue date. When they are the same, only "Issue Date" | Pass. Adviser to confirm that one date is enough | `test_uk_vat_documents` 05 |
| Date of issue | (c) | "Issue Date" | Pass | FC 04 |
| Seller's name, address and VAT number | (d) | Top block and "VAT No." An invoice cannot be issued without them (new) | Pass | EV T08 |
| Customer's name and address | (e) | "Bill To". A business customer without them is blocked (new) | Pass. A private person without an address is still allowed; adviser to confirm | EV T09 |
| Description | (g) | "Description". Nobody checks that the words are clear enough | Pass | FC 04 |
| Quantity, VAT rate and net amount per line | (h) | "Qty", "VAT rate", "Net amount" | Pass | FC 04 |
| Total without VAT | (i) | "Total excluding VAT" | Pass | FC 04 |
| Rate of any cash discount | (j) | No field: the app has no early-payment discount | Pass while none is offered | none |
| Total VAT in sterling | (l) | "VAT" in £. Other currencies are held | Pass | FC 08 |
| Unit price | (m) | "Unit price", marked "incl. VAT" when it includes VAT | Pass | EV T18 |
| Margin scheme wording | (n) | Not supported | Not in the pilot | none |
| "Reverse charge" wording | (o) | The sale is refused | Not in the pilot | EV T10, T12 |
| Free zone wording | (p) | Not supported | Not in the pilot | none |
| Exempt and zero-rated shown apart | 14(4) | Supported on governed invoices; such lines are held in the pilot | Not in the pilot | `test_uk_vat_documents` 02 |

## Credit note

| Requirement | Where on the PDF | Result |
|---|---|---|
| Identifying number and date | "Credit Note CN/…", "Issue Date" | Pass |
| Seller's name, address and VAT number | Top block | Pass |
| Customer's name and address | "Bill To" | Pass |
| Original invoice number and date | "Against invoice INV/… dated …" | Pass |
| Reason | "Notes" | Pass |
| Description, rate, net and VAT per line | Line table | Pass |
| Quantity per line | "1", "2", or "50% of 1" when part of a line is credited | OK (item 106) |
| Totals: net credited, VAT credited, total | Totals | Pass |
