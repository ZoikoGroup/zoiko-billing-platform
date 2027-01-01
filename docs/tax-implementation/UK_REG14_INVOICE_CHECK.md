# UK VAT invoice particulars — VAT Regulations 1995, reg 14 check (DRAFT)

**Status: DRAFT, prepared by engineering — not tax advice — for tax adviser review.** One gap is fixed in code
(14(1)(e), 26 Dec 2026, see below); every other gap is listed under "For tax adviser" and left as it is.

- **Source:** The Value Added Tax Regulations 1995 (S.I. 1995/2518), regulation 14. Original file:
  `specs/originals/UK-12c_VATR1995_reg14_2026-12-26.pdf` (legislation.gov.uk PDF, "Document Generated: 2026-12-09",
  "There are currently no known outstanding effects"; git-ignored, not committed). Crown copyright, Open Government
  Licence v3.0.
- **Our side:** read on 26 Dec 2026 from branch `tax/p0-gaps`. The UK layout ("UK Part A") applies when the seller's
  country is GB **and** a seller VAT number exists (`backend/app/modules/billing/services/uk_vat_document.py`, module
  docstring). A GB seller without a VAT number gets the normal layout, which is not checked here.
- The wording in the "Required particular" column is quoted from the original. The "Where we show it" column names the
  code, not legal conclusions.

## Reg 14(1): what a VAT invoice must state

Lead-in, quoted: *"(1) Subject to paragraph (2) below and regulation 16 … and save as the Commissioners may otherwise
allow, a registered person providing a VAT invoice in accordance with regulation 13 shall state thereon the following
particulars—"*

| Required particular (quoted) | Reg 14 ref | Where we show it, or MISSING |
|---|---|---|
| "a sequential number based on one or more series which uniquely identifies the document" | 14(1)(a) | **Shown.** Invoice number in the PDF header (`pdf_service.py` `_build_invoice_document`, `invoice_number`). Gap-free, per seller entity, type, series and period (`billing/services/document_numbering.py`); unique per organization (`models.py` `uq_invoices_org_number`). Fallback `#<id>` when there is no number (`pdf_service.py` ~1780): should not happen for an issued invoice; adviser to confirm drafts are never sent as VAT invoices. |
| "the time of the supply" | 14(1)(b) | **Partly.** "Tax point (time of supply)" is printed only when `invoice.tax_date` differs from the issue date (`uk_vat_document.tax_point`, `pdf_service.py` ~1030). When they are equal, only "Issue Date" is printed. **Adviser to confirm** that one date is enough when they coincide. |
| "the date of the issue of the document" | 14(1)(c) | **Shown.** "Issue Date" (`pdf_service.py` meta grid). |
| "the name, address and registration number of the supplier" | 14(1)(d) | **Shown.** Seller block: legal name (seller entity `legal_name`, else company name), entity address (else billing configuration address), "VAT No." printed once (`uk_vat_document.seller`, `seller_block_lines`). |
| "the name and address of the person to whom the goods or services are supplied" | 14(1)(e) | **Shown; enforced for VAT-registered buyers (fixed 26 Dec 2026).** "Bill To": customer name and `customer.billing_address` (`pdf_service.py` `generate_invoice_pdf`, `customer_lines`). A UK VAT invoice (GB seller with a VAT number) to a VAT-registered business buyer (a VAT number, a tax ID typed VAT, or a current VAT entry in the tax-ID registry) is not issued without the buyer's name and billing address: "Add the customer's address — required on a UK VAT invoice" (`uk_vat_document.missing_buyer_particular`, called by `InvoiceService.finalize_invoice` and by emailing a draft; `tests/test_uk_reg14_buyer_address.py`). Not enforced for buyers with no VAT number on record; see "For tax adviser". |
| (f) | 14(1)(f) | Omitted from the regulation (F4, 1.1.2004). Nothing required. |
| "a description sufficient to identify the goods or services supplied" | 14(1)(g) | **Shown.** Line "Description" (`_uk_items_table`). Whether a description is "sufficient" is the tenant's input; not checked. |
| "for each description, the quantity of the goods or the extent of the services, and the rate of VAT and the amount payable, excluding VAT, expressed in any currency" | 14(1)(h) | **Shown.** UK line table: Qty, VAT rate, Net amount (`_uk_items_table`; rate from `uk_vat_document.invoice_lines` / `governed_rate_label`). A governed draft whose VAT is held prints "Not worked out". |
| "the gross total amount payable, excluding VAT, expressed in any currency" | 14(1)(i) | **Shown.** "Total excluding VAT" (`_uk_invoice_totals`). |
| "the rate of any cash discount offered" | 14(1)(j) | **MISSING (no feature).** There is no cash / early-settlement discount field on an invoice. The "Discount (x%)" line is the invoice-level trade discount (`discount_percentage`), not a cash discount offered for prompt payment. Required only if a cash discount is offered; today a tenant cannot offer one in the product, but could write one into notes or terms without it being printed as a rate. |
| (k) | 14(1)(k) | Omitted from the regulation (F7, 1.1.2004). Nothing required. |
| "the total amount of VAT chargeable, expressed in sterling" | 14(1)(l) | **Shown for GBP invoices; MISSING for other currencies.** "VAT" in the totals is in the invoice currency (`_uk_invoice_totals`). For an invoice in USD or EUR, no sterling VAT figure or conversion rate is printed. Governed UK quotes in a foreign currency are held (v1 pack: GBP only), but a **manual** non-GBP invoice from a GB VAT-registered seller can be issued without a sterling VAT total. |
| "the unit price" | 14(1)(m) | **Shown.** "Unit price" column (`_uk_items_table`; marked "incl. VAT" for a tax-inclusive line). |
| where a margin scheme is applied: "the reference 'margin scheme: works of art', 'margin scheme: antiques or collectors' items', 'margin scheme: second-hand goods', or 'margin scheme: tour operators' as appropriate" | 14(1)(n) | **MISSING (not supported).** No margin-scheme flag or wording. Not relevant to SaaS or services; matters only if margin-scheme supplies are ever invoiced. |
| where "the person supplied is liable to pay the tax": "the reference 'reverse charge'" | 14(1)(o) | **Partly.** A governed line with outcome `REVERSE_CHARGE` prints "Reverse charge" as its rate label (`uk_vat_document._OUTCOME_WORDS`). There is no invoice-level reverse-charge statement, and a **manual** invoice has no way to mark a line as reverse charge. No UK pack in use today produces REVERSE_CHARGE (v1 holds cross-border B2B). |
| where the supply falls "within Item 1 of Group 22 of Schedule 8 to the Act (free zones), the reference 'free zone'" | 14(1)(p) | **MISSING (not supported).** No free-zone flag or wording. Goods only; not relevant to SaaS. |

## Reg 14(2) to (8)

| Required particular (quoted or summarised from the original) | Reg 14 ref | Where we show it, or MISSING |
|---|---|---|
| A registered person "who is identified for the purposes of VAT in Northern Ireland" invoicing "a person in another member State" must show 14(1)(a)–(e), (g), (j), (m), (n), (o); "the letters 'XI' as a prefix to his registration number"; the recipient's registration number with the "alphabetical code of the relevant territory"; the gross amount excluding VAT; new means of transport description; per description the quantity, and where a positive rate applies the rate and net amount "expressed in sterling"; for taxable goods the 14(1)(l) VAT total; for exempt or zero-rated supplies "a relevant reference or any indication that the supply is exempt or zero-rated" | 14(2)(a)–(h) | **MISSING (out of scope today).** No NI/XI seller handling: no "XI" prefix, no EU recipient-number format check, no sterling line amounts. Applies only to an NI-identified seller invoicing someone in an EU member state; no pack covers that (v1 holds non-GB buyers). |
| Delivery or consignment notes issued before the time of supply under s.6(2)(c) or 6(5) are not VAT invoices if endorsed "This is not a VAT invoice" | 14(3) | **Not applicable / MISSING.** No delivery-note document. Note: a **proforma** or draft invoice PDF carries a watermark (`invoice_watermark_text`) but not the words "This is not a VAT invoice"; adviser to say whether drafts or proformas need that endorsement. |
| An invoice that includes exempt or zero-rated supplies must "distinguish on the invoice between the goods or services which are the subject of an exempt, zero-rated or other supply and state separately the gross total amount payable in respect of each supply and rate" | 14(4) | **Shown for governed invoices; partly for manual ones.** Governed lines are labelled per line ("0% (zero-rated)", "Exempt"), with separate "Zero-rated supplies (excluding VAT)" and "Exempt supplies (excluding VAT)" totals (`_uk_invoice_totals`, `UkInvoiceFacts`). A **manual** invoice stores only a 0 rate, so it prints one "Supplies with no VAT charged" total and cannot tell zero-rated from exempt (`UkInvoiceFacts.no_vat_total`). There is also no separate total **per positive rate** (for example 20% and 5% on one invoice): only the line rates and one VAT total. **Adviser to confirm** whether a per-rate subtotal is needed. |
| (5) | 14(5) | Omitted from the regulation (F25, 1.10.2007). |
| Letting on hire of a motor car other than self-drive: state whether it is "a qualifying vehicle under article 7(2A)" of the Input Tax Order 1992 | 14(6) | **Not applicable** (no such supplies). |
| Batches of electronic invoices to one recipient: common details "need only be stated once for each batch file" | 14(7) | **Not used** (a relaxation, not a requirement). |
| "relevant reference" means a reference to the Directive 2006/112/EC provision or "the corresponding provision of the Act" | 14(8) | Definition used by 14(2)(h). Our "Exempt" / "0% (zero-rated)" labels carry no legal reference; matters only for 14(2). |

## Fixed in code

- **14(1)(e) buyer name and address** (26 Dec 2026): blocked before issue for a UK VAT invoice to a VAT-registered
  business buyer, with the message "Add the customer's address — required on a UK VAT invoice" (or "Add the
  customer's name — …" when the name is blank). Nothing else about the invoice changed.

- **Words on a document that is not a VAT invoice** (1 January 2027, spec v2.0): a UK draft prints "DRAFT — NOT A VALID VAT INVOICE" and
  no invoice number; a document of a test organization prints "TEST — NOT A VALID VAT INVOICE". Reg 14(3) is about delivery notes
  and uses other words ("This is not a VAT invoice"); the adviser says whether ours are right. The app has no pro forma invoice.

## For tax adviser

1. **14(1)(l) sterling VAT total:** a manual non-GBP invoice from a GB VAT-registered seller prints VAT only in the
   invoice currency.
2. **14(1)(e) for buyers with no VAT number on record:** reg 14(1)(e) is not limited to business buyers, but the
   block applies only when the buyer is VAT-registered on our records (as instructed). Confirm whether consumer or
   unregistered business invoices also need the address enforced.
3. **14(1)(b) time of supply:** since 1 January 2027 the "VAT tax point" is printed on every UK VAT invoice, also when it is the
   invoice date. Setting `UK_ALWAYS_SHOW_TAX_POINT` (`on` by default; `off` prints it only when it differs). A draft with no tax point entered
   prints "Not set yet". Confirm the setting.
4. **14(1)(o) reverse charge:** a line label only for governed lines; manual invoices can't mark it; no invoice-level
   wording.
5. **14(4) exempt vs zero-rated on manual invoices:** one "no VAT" total; also no per-rate subtotal when several
   positive rates appear. *1 January 2027:* the VAT summary has one row per rate, with its net amount and its VAT. The
   zero-rated / exempt question on manual invoices stays open.
6. **14(1)(j) cash discount:** no feature. Fine while none is offered; must be added before one can be.
7. **Not relevant to the SaaS pilot, listed for completeness:** 14(1)(n) margin schemes, 14(1)(p) free zones,
   14(2) Northern Ireland (XI) sellers invoicing EU customers, 14(3) delivery notes, 14(6) car hire.
8. **Not checked here:** reg 13 (when a VAT invoice must be issued, UK-12a), reg 13A, reg 15 and reg 16 (less
   detailed invoices), which reg 14(1) is "subject to". Reg 13A and reg 15 are still to collect.
