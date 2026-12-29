# Australian tax invoice check: GST Act s 29-70 and the ATO tax invoice page (DRAFT)

**Status: DRAFT, prepared by engineering — not tax advice — for Tax Lead and tax adviser review.** Scope: the Australian
pilot (Australian seller, customers in Australia, AUD, services and SaaS). What the pilot needs is in code (28 Dec 2026);
every other gap is listed under "For tax adviser" and left as it is.

- **Sources** (originals in the git-ignored `specs/originals/`, hashes in `sources/MANIFEST_AU.csv` and the register):
  - **AU-10**: A New Tax System (Goods and Services Tax) Act 1999, Compilation No. 96, Vol 1, pp.116-118.
  - **AU-03**: ATO "Tax invoices" topic, "Last updated 15 December 2026", pp.2-4.
  - **AU-17**: GST Regulations 2019, p.11. **AU-09**: "Format of the ABN", p.1.
- **When it applies.** The seller's country is AU, it has a valid ABN, and it is a GST seller: on governed tax, with an
  active Australian GST registration, with a GST number in the billing settings, or charging tax on the document
  (`backend/app/modules/billing/services/au_gst_document.py`). An Australian business that does none of these keeps the
  normal layout and is never blocked.
- **Blocked or warned** (Tax Lead, 28 Dec 2026). A missing item **blocks issue only on automatic Australian tax**: the company
  is governed, or has an approved Australian GST activation. A company that types its own tax sees the same message as a
  warning on the invoice page and can still issue. Below, "Blocked at issue" means this.
- The "Required" column is quoted. "Where we show it" names our document, not a legal conclusion.

## What a tax invoice must show

Lead-in, AU-10 s 29-70(1)(c), p.116: *"it contains enough information to enable the following to be clearly ascertained"*.
AU-03 p.3: *"Tax invoices for taxable sales of less than $1,000 must include enough information to clearly determine the
following 7 details"*.

| Required (quoted) | Source | Where we show it, or MISSING |
|---|---|---|
| "Document is intended to be a tax invoice." / "the document was intended to be a tax invoice" | AU-03 p.3 item 1; s 29-70(1)(d) p.117 | Heading **Tax Invoice** when GST is charged. With no GST, or while GST is not worked out, the heading is "Invoice". |
| "Seller's identity." / "the supplier's identity" | AU-03 p.3 item 2; s 29-70(1)(c)(i) p.116 | Seller block: the issuing company's legal name and address. **Blocked at issue** if there is no name. |
| "Seller's Australian business number (ABN)." / "the supplier's *ABN" | AU-03 p.3 item 3; s 29-70(1)(c)(i) p.116 | Seller block, "ABN 51 824 753 556" style. **Blocked at issue** if missing or if its check digits fail (AU-09 p.1). Never taken from another company of the same organization. |
| "Date the invoice was issued." / "the date the document is issued" | AU-03 p.3 item 4; s 29-70(1)(c)(v) p.117 | Issue date. |
| "Brief description of the items sold, including the quantity (if applicable) and the price." | AU-03 p.4 item 5; s 29-70(1)(c)(iii) p.116 | Line table: description, quantity, unit price, net, total. **Blocked at issue** if a line has no description. |
| "GST amount (if any) payable – this can be shown separately or …" | AU-03 p.4 item 6; s 29-70(1)(c)(vi) p.117 | "GST" column per line and a "GST" total. Always shown separately, whatever the display settings say. |
| "Extent to which each sale on the invoice is a taxable sale." | AU-03 p.4 item 7; s 29-70(1)(c)(iv) p.116 | "GST rate" on each line: 10%, GST-free or Input taxed, plus separate totals for the last two. |
| "Tax invoices for sales of $1,000 or more also need to show the buyer's identity or ABN." | AU-03 p.4; s 29-70(1)(c)(ii) p.116 ("at least $1,000") | Customer block: name, and "ABN …" when the number is a valid ABN. **Blocked at issue** from $1,000 (invoice total including GST) if both are missing. |

Not applicable to the pilot: recipient created tax invoices (s 29-70(1)(c)(vii), (3)).

## Other documents

- **Quotations** use the same company block, ABN and the word GST, and are never headed "Tax Invoice". A quotation whose
  GST is not worked out says so, shows "Total before GST" and cannot be sent.
- **Credit notes** show the ABN, the original invoice and the GST credited. See "Adjustment notes" below.
- **Rounding**: once per document, half up — s 9-90(2)(a), AU-10 Vol 1 p.59, and the ATO's "Total invoice rule", AU-03 p.3.
  Credit and debit notes on automatic tax follow the same rule: for credits, the GST of partly credited lines is added up unrounded and rounded once.
  A line credited in full takes back exactly the GST shown on that line, so an invoice and its credits always reconcile.

## Adjustment notes: our credit and debit notes against AU-19 (F2022L01272, s 4(1), p.2)

| Required (quoted) | Our credit note |
|---|---|
| (a) "an indication that the document is intended to be an adjustment note and the effect, whether positive or negative, of the adjustment" | Title **Adjustment Note** when GST is adjusted, with "Credit note CN-…" under it. The effect is shown by "GST credited" and "Total credited". |
| (b) "the identity, including the ABN, of the supplier" | Company block with the ABN. |
| (c) "the identity or ABN of the recipient", when the tax invoice is "at least $1,000" | Customer block, always printed. |
| (d) "the issue date of the adjustment note" | Issue Date. |
| (e) "a brief explanation of the reason for the adjustment" | Notes, from the credit note's reason. **Blocked** on automatic GST, warned on manual tax, when it is missing. |
| (f) "the amount of the adjustment to the GST payable" | GST credited. |
| (g) the difference "between the price of the supply before the adjustment event and the price of the supply after" | Total credited. |

A debit note that adds GST shows the same items as "GST added" and "Total added".

## For tax adviser

1. **Adjustment notes.** s 29-75(1)(b)-(d), AU-10 p.118: an adjustment note "must set out the *ABN of the entity that issues
   it", "must contain such other information as the Commissioner determines in writing" and "must be in the *approved
   form". The determination is captured (AU-19, table above). **Decided by the Tax Lead**, 28 Dec 2026 (C5): a credit note that
   adjusts GST is titled "Adjustment Note", with our credit note number under it. With no GST adjusted, or no valid ABN, it
   stays "Credit Note". The approved form is item 2.
   **Decided by the Tax Lead**, 28 Dec 2026: a brief reason (we ask for at least two words) is required when GST is adjusted.
   On automatic GST a credit note cannot be approved or issued without it, nor a debit note issued; on manual tax with a
   valid ABN it is a warning (C6). A debit note that adds GST is titled "Adjustment Note" with "Debit note DN-…" under it
   (C7).
2. **Approved form.** s 29-70(1)(b) says a tax invoice "is in the *approved form". What that form is: **NOT FOUND IN SOURCES**
   (GSTR 2013/1 and GSTR 2013/2 could not be downloaded; AU-22, AU-23).
3. **$1,000 threshold.** Compared with the invoice total including GST. **Confirmed by the Tax Lead**, 28 Dec 2026.
4. **Invoices without GST** (all lines GST-free or input-taxed) are headed "Invoice". **Confirmed by the Tax Lead**, 28 Dec 2026.
5. **Foreign currency.** AU-07 para 41 asks for the GST in Australian currency, or the means to convert it. A governed
   invoice not in AUD is held. A company still entering tax by hand can issue one, and our invoice does not print the
   AUD amount: **MISSING**, outside the pilot.
6. **28 days / $82.50.** AU-03 p.2: "you must provide one within 28 days, unless it is for a sale of $82.50 (including GST) or
   less" (AU-17 p.11 sets $75 before GST). We do not track customer requests: **MISSING**, a process point.
7. **ABN status.** We check the ABN's digits only. Whether it is active or registered for GST is not looked up (ABN Lookup
   stays switched off).
8. **External territories.** AU-05 names Norfolk Island, Christmas Island and the Cocos (Keeling) Islands. The full list is
   AU-20: those three, plus Ashmore and Cartier Islands, the Australian Antarctic Territory, the Coral Sea Islands, and Heard
   Island and McDonald Islands. **Decided by the Tax Lead**, 28 Dec 2026: hold all of them and detect the first three, by town
   name, by postcode 2899, 6798 or 6799 (confirmed on Australia Post, AU-18), or by country code NF, CX or CC. Jervis Bay
   (2540), the ACT and the NT are inside Australia and are taxed.

## Tests

`backend/tests/test_au_adjustment_notes.py` (the reason rule and debit notes),
`backend/tests/test_au_tax_invoice.py` (each item printed, each block), `backend/tests/privacy/test_au_full_journey.py` (the
whole journey through the endpoints), `backend/tests/test_au_b5_digital_pack.py` (the rules).
