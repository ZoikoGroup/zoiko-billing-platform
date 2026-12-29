# Australian tax invoice checklist

Prepared by engineering. It is not tax advice and nobody has signed it.

- **Law:** GST Act s 29-70(1) (AU-10) and the Adjustment Note determination, F2022L01272 s 4(1) (AU-19).
- **ATO guidance:** "What your tax invoice needs to include" (AU-03, pp.3-4), GSTR 2013/1 (AU-22) and GSTR 2013/2 (AU-23).
- The quotes, page numbers and longer check are in `docs/tax-implementation/AU_TAX_INVOICE_CHECK.md`.
- **Checked against:** the documents in [SAMPLES.md](SAMPLES.md). Test names are explained in [TEST_MATRIX.md](TEST_MATRIX.md).

**Pass** means that it is right for a pilot invoice: Australian seller and customer, AUD, standard rate, automatic GST.

## Tax invoice

| Requirement | Source | Where on the PDF | Result | Test |
|---|---|---|---|---|
| In the approved form | s 29-70(1)(b); AU-22 p.4 para 7 | The whole document: there is no set layout | Pass, if the items below pass. Agreed for the pilot; DRAFT until the Tax Lead has read the paragraph (GAPS P0-6) | the tests below |
| Intended to be a tax invoice | s 29-70(1)(d) | Title "Tax Invoice" when GST is charged, "Invoice" when not | Pass | EV T02-T05 |
| Seller's identity | s 29-70(1)(c)(i) | Top block: legal name | Pass. A company can't lose its legal name | EV T08 |
| Seller's ABN | s 29-70(1)(c)(i) | Top block, "ABN 80 000 000 001" | Pass. Blocked when it is missing, invalid, or not the one in the company's GST registration on the tax date | EV T08 |
| Date of issue | s 29-70(1)(c)(v) | "Issue Date" | Pass | INV |
| What is supplied, quantity and price | s 29-70(1)(c)(iii) | "Description", "Qty", "Unit price", "Net amount" | Pass. A line without a description is blocked; nobody checks that the words are clear | INV |
| Extent to which each supply is taxable | s 29-70(1)(c)(iv) | "GST rate" on each line | Pass | EV T02-T05 |
| GST amount | s 29-70(1)(c)(vi) | "GST" per line and in total, always shown separately | Pass | EV T21 |
| Buyer's identity or ABN, from A$1,000 | s 29-70(1)(c)(ii) | "Bill To", with "ABN …" when there is one | Pass. Blocked when both are missing, measured on the total including GST | EV T09 |
| Rounding | s 9-90(2)(a) | "GST": once per document, half up | Pass | EV `test_gst_is_rounded_once_…` |
| Recipient created tax invoice items | s 29-70(1)(c)(vii) | Not supported | Not in the pilot | none |

## Adjustment note (credit and debit)

| Requirement | AU-19 | Where on the PDF | Result |
|---|---|---|---|
| In the approved form | s 29-75(1) of the Act; AU-23 p.8 para 20 | The whole document: there is no set layout | Pass, if items (a) to (g) pass. Agreed for the pilot; DRAFT until the Tax Lead has read the paragraph (GAPS P0-6) |
| Intended to be an adjustment note, and its effect | (a) | Title "Adjustment Note"; "GST credited" or "GST added" | Pass |
| Supplier's identity and ABN | (b) | Top block | Pass |
| Recipient's identity or ABN | (c) | "Bill To" | Pass |
| Issue date | (d) | "Issue Date" | Pass |
| Brief reason | (e) | "Notes". At least two words, or it can't be approved or issued | Pass |
| Amount of the GST adjustment | (f) | "GST credited" or "GST added" | Pass |
| Difference in price | (g) | "Total credited" or "Total added" | Pass |
| *Ours:* original invoice number and date | – | "Against invoice …" or "Original invoice" | Pass |
| *Ours:* quantity per line | – | "Qty": the quantity, or "50% of 1" on a part credit | Pass |
| *Ours:* type of credit | – | "Full credit" or "Partial credit", from the amounts | Pass |
