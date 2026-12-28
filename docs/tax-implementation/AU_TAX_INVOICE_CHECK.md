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
- **Credit notes** show the ABN, the original invoice and the GST credited. See item 1 below.
- **Rounding**: once per document, half up — s 9-90(2)(a), AU-10 Vol 1 p.59, and the ATO's "Total invoice rule", AU-03 p.3.

## For tax adviser

1. **Adjustment notes.** s 29-75(1)(b)-(d), AU-10 p.118: an adjustment note "must set out the *ABN of the entity that issues
   it", "must contain such other information as the Commissioner determines in writing" and "must be in the *approved
   form". The Commissioner's determination is **NOT FOUND IN SOURCES**, so our credit note keeps the title "Credit Note"
   and we do not claim it is an adjustment note.
2. **Approved form.** s 29-70(1)(b) says a tax invoice "is in the *approved form". What that form is: **NOT FOUND IN SOURCES**.
3. **$1,000 threshold.** We compare it with the invoice total including GST. Confirm.
4. **Invoices without GST** (all lines GST-free or input-taxed) are headed "Invoice". Confirm.
5. **Foreign currency.** AU-07 para 41 asks for the GST in Australian currency, or the means to convert it. A governed
   invoice not in AUD is held. A company still entering tax by hand can issue one, and our invoice does not print the
   AUD amount: **MISSING**, outside the pilot.
6. **28 days / $82.50.** AU-03 p.2: "you must provide one within 28 days, unless it is for a sale of $82.50 (including GST) or
   less" (AU-17 p.11 sets $75 before GST). We do not track customer requests: **MISSING**, a process point.
7. **ABN status.** We check the ABN's digits only. Whether it is active or registered for GST is not looked up (ABN Lookup
   stays switched off).
8. **External territories.** AU-05 names Norfolk Island, Christmas Island and the Cocos (Keeling) Islands. A complete list is
   **NOT FOUND IN SOURCES**. Those three are held, by town name or by postcode 2899, 6798 or 6799. The postcodes are used
   only to recognise an address; they are not from the tax sources and need the Tax Lead's confirmation.

## Tests

`backend/tests/test_au_tax_invoice.py` (each item printed, each block), `backend/tests/privacy/test_au_full_journey.py` (the
whole journey through the endpoints), `backend/tests/test_au_b5_digital_pack.py` (the rules).
