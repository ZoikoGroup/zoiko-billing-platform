# India: answers to open questions D1 and D3 (DRAFT)

Prepared 29 December 2026 by engineering. **This is not tax advice. Status: DRAFT, pending Tax Lead approval.** Every statement rests only on the exact quotes shown, with the file and PDF page. The files are listed in `MANIFEST_IN.csv`; the PDFs are kept out of git. Where the sources do not answer a point, the answer says **NOT FOUND IN SOURCES**. Points that need the Tax Lead's judgement are marked **Tax Lead to decide**. IN-15, IN-11 and IN-04 were downloaded again on 29 Dec 2026 and are byte-identical to the files in the inventory. The IN-05a and IN-05c (e-invoice scope) quotes are the existing register rows; those PDFs were not re-read today.

## Update, later on 29 December 2026: sources found after this file was written

Decisions on these questions are in `DECISIONS.md`, `DEC-2026-12-29-IN-PARTB`. The rows below replace the matching "NOT FOUND IN SOURCES" and "not collected" lines further down. All are DRAFT. Full quotes and links are in `SOURCE_REGISTER.md`.

| Was missing | Found in | What it says |
|---|---|---|
| Place-of-supply code for exports | IN-W04, IN-W06 | Buyer GSTIN `URP`, state code 96, PIN 999999, place of supply 96 |
| Tax amounts for EXPWOP | IN-W04 | A rate is passed; an IGST value of zero is accepted. Whether to send the full rate or 0 is not stated |
| Country code for exports | IN-W05 (20/05/2023) | Mandatory in the e-invoice system, although optional in INV-01 |
| Whether the e-invoice system takes 4 digits | IN-W04, IN-W05 (24/08/2023) | At least 6 digits above Rs 5 crore turnover; at least 4 for others |
| Annexure to 11/2017-CTR | IN-29 | All 31 Headings are `99` plus two digits |
| Start of the 2023 IGST changes | IN-24, IN-25 | 1 October 2023 |
| Start of Finance Act 2026 s 157 | IN-01f p.1, IN-W08 | Not among the sections that wait for a notification (only 153 to 155 do). CBIC's page says 30.03.2026 |
| Rule 46 after 26 December 2022 | IN-25, IN-26, IN-27, IN-W07 | Online services to an unregistered buyer: the invoice shows the buyer's State name. The export endorsement is unchanged |

**New: the e-invoice form changes on 1 January 2027** (IN-28 p.98). INV-01 becomes version 1.2 and gains the supply types `SEZWPA`, `SEZWPNA`, `RCMDOM` and `RCMIMP`. `IN15_INV01_FIELD_LIST.csv` is version 1.1.

IN-W rows are web pages of the e-invoice system and CBIC, not notifications. They show what the system accepts, not what the law requires.

## D1. Exports and e-invoicing: which fields does an export e-invoice use?

**Answer.**
- **Scope:** exports are in e-invoice scope (IN-05a, and IN-05c from 1 Jan 2027; see the register rows). The notified schema (FORM GST INV-01, Version 1.1, IN-15) has these fields for an export:
  - **Supply type** (`Supply_Type_Code`, mandatory): `EXPWP` (Export with Payment) or `EXPWOP` (Export without Payment).
  - **Recipient GSTIN** (`Recipient_GSTIN`, mandatory): `URP` for exports.
  - **PIN code:** need not be mentioned for exports.
  - **Country:** `Country_Code_of_Export` (optional), ISO 3166-1 alpha-2.
  - **Currency:** optional `Additional_Currency_Code` (ISO 4217) and `Total_Invoice_Value_FCNR`. The mandatory `Total_Invoice_Value_INR` stays.
  - **Goods only, optional, 'if applicable':** `Port_Code`, `Shipping_Bill_Number`/`Date`, `Export_Duty_Amount`.
  - **Tax amount:** with payment, IGST per item (`IGST_Amt`).
- **The tax invoice itself (CGST rule 46, IN-21)** must carry the endorsement 'SUPPLY MEANT FOR EXPORT … ON PAYMENT OF INTEGRATED TAX' or '… UNDER BOND OR LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX'. Instead of clause (e), it shows the recipient's name and address, the address of delivery and the country of destination.
- **When a service counts as an export (IGST s 2(6), IN-01g):**
  - the supplier is in India and the recipient is outside India;
  - the place of supply is outside India;
  - payment is received in convertible foreign exchange (or INR where the RBI permits);
  - the two are not merely establishments of one person.
  For OIDAR and most other services, the place of supply is the location of the recipient (s 13(2), s 13(12)). Exports are zero-rated (s 16).

**NOT FOUND IN SOURCES:**
- **Place-of-supply code:** which `Place_Of_Supply_State_Code` an export uses. The schema shows sample values "29, 96" but does not define 96; the GSTN master-code list was not collected.
- **EXPWOP tax amounts:** what to report in the tax-amount fields for EXPWOP.

**Tax Lead to decide:** EXPWP (pay IGST, claim refund) or EXPWOP (under LUT, see IN-17a) for our exports.

| Source | Page | Where | Exact quote |
|---|---|---|---|
| IN-15 | p.2 | field 1.2 Supply_Type_Code (1..1, Mandatory) | "This will be the code to identify type of supply. B2B: Business to Business B2C: Business to Consumer SEZWP: To SEZ with Payment SEZWOP: To SEZ without Payment EXPWP: Export with Payment EXPWOP: Export without Payment DEXP: Deemed Export" |
| IN-15 | p.6 | field 5.3 Recipient_GSTIN (1..1, Mandatory) | "GSTIN of the Recipient, if available. URP: In case of exports or if supplies are made to unregistered persons" |
| IN-15 | p.7 | field 5.9 Recipient_Pincode (0..1, Optional) | "PIN code of the Recipient locality. In case of export, Pincode need not be mentioned." |
| IN-15 | p.7 | field 5.10 Country_Code_of_Export (0..1, Optional) | "Code of country of export as per ISO 3166-1 alpha-2 / Indian Customs EDI system." |
| IN-15 | p.6 | field 5.4 Place_Of_Supply_State_Code (1..1, Mandatory; sample values 29, 96) | "Code/State Code of Place of Supply as per GST System." |
| IN-15 | p.3 | field 1.6 Additional_Currency_Code (0..1, Optional) | "The field is for reporting additional currency, if any, in which all invoice amounts can be given, along with INR. One such additional currency may be used in the invoice, as per list published under ISO 4217 standard." |
| IN-15 | p.17 | field A.1.3.10 Total_Invoice_Value_INR (1..1, Mandatory) | "The total value of invoice including taxes/GST and rounded to two decimals maximum." |
| IN-15 | p.17 | field A.1.3.11 Total_Invoice_Value_FCNR (0..1, Optional) | "The total value of invoice in Additional Currency" |
| IN-15 | p.8 | field 10.3 Port_Code (0..1, Optional) | "In case of export/supply to SEZ, port code can be mentioned as per Indian Customs EDI System (ICES), if applicable and available at the time of reporting e-invoice." |
| IN-15 | p.9 | field 10.4 Shipping_Bill_Number (0..1, Optional) | "In case of export/supply to SEZ, shipping bill number as per Indian Customs EDI System (ICES), can be mentioned, if applicable and available at the time of reporting e-invoice." |
| IN-15 | p.9 | field 10.6 Export_Duty_Amount (0..1, Optional) | "Amount of Export Duty in INR, if any, applicable (in case of invoices for export)" |
| IN-15 | p.14 | field A.1.2.16 IGST_Amt | "Amount of IGST payable per item (rounded off to 2 decimals). If IGST is reported, then CGST & SGST/UTGST will be blank." |
| IN-21 | p.44 | rule 46, export proviso | "Provided also that in the case of the export of goods or services, the invoice shall carry an endorsement" |
| IN-21 | p.44 | rule 46, export proviso | "SUPPLY MEANT FOR EXPORT/SUPPLY TO SEZ UNIT OR SEZ DEVELOPER FOR AUTHORISED OPERATIONS ON PAYMENT OF INTEGRATED TAX" |
| IN-21 | p.44 | rule 46, export proviso | "SUPPLY MEANT FOR EXPORT/SUPPLY TO SEZ UNIT OR SEZ DEVELOPER FOR AUTHORISED OPERATIONS UNDER BOND OR LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX" |
| IN-21 | p.44 | rule 46, export proviso | "in lieu of the details specified in clause (e), contain the following details, namely,- ( i ) name and address of the recipient; (ii) address of delivery; and (iii) name of the country of destination:" |
| IN-01g | p.3 | s 2(6) | "means the supply of any service when,- ( i ) the supplier of service is located in India; (ii) the recipient of service is located outside India; (iii) the place of supply of service is outside India;" |
| IN-01g | p.3 | s 2(6)(iv) | "the payment for such service has been received by the supplier of service in convertible foreign exchange" |
| IN-01g | p.3 | s 2(6)(iv), inserted by Act 32 of 2018 | "or in Indian rupees wherever permitted by the Reserve Bank of India" |
| IN-01g | p.3 | s 2(6)(v) | "the supplier of service and the recipient of service are not merely establishments of a distinct person in accordance with Explanation 1 in section 8" |
| IN-01g | p.12 | s 13(2) | "The place of supply of services except the services specified in sub-sections (3) to (13) shall be the location of the recipient of services:" |
| IN-01g | p.13 | s 13(12) (continues 'services' on p.14) | "The place of supply of online information and database access or retrieval services shall be the location of the recipient of" |
| IN-01g | p.16 | s 16(1) | "means any of the following supplies of goods or services or both, namely: - ( a ) export of goods or services or both; or" |

**What this means for the code (from ORIGINALS_COMPARISON.md D1):**
- Export e-invoices are currently refused with `EXPORT_FIELD_NEEDS_SOURCE`. The fields above are now sourced.
- The place-of-supply code for exports and the EXPWOP tax fields still have no source.

## D3. Is a 4-digit SAC valid for sellers up to Rs 5 crore?

**Answer: yes, on tax invoices.**
- Notification 78/2020-CT (IN-11), from 1 April 2021, sets the digits by aggregate turnover in the preceding financial year: **up to Rs 5 crore, 4 digits; more than Rs 5 crore, 6 digits**.
- A seller up to Rs 5 crore may leave the HSN/SAC off invoices to unregistered persons.
- The power for this is the first proviso to CGST rule 46 (IN-21). Rule 46(g) requires the HSN code for goods or services.

**E-invoice:** the notified schema defines `HSN_Code` as mandatory, "String (Max length: 8)", with the sample value "1122" (4 digits). The schema sets **no minimum length**.

**What '4-digit SAC' means:** 11/2017-CTR (IN-04) uses 4-digit "Heading" numbers such as "Heading 9983". It says "Heading" means the Heading "in the annexed scheme of classification of services (Annexure)". **That Annexure is NOT_ACCESSIBLE:** the CBIC and India Code copies omit it, and the eGazette search could not be completed.

**NOT FOUND IN SOURCES:**
- Whether the IRP accepts a 4-digit SAC on an e-invoice. No GSTN validation rule was collected. The closeout register's line 'E-invoices keep 6 digits' is **not** supported by these PDFs.
- The text of parent notification 12/2017-CT, and any change after 78/2020-CT.

**Tax Lead to decide:** whether to allow 4-digit SACs on e-invoices for sellers up to Rs 5 crore.

| Source | Page | Where | Exact quote |
|---|---|---|---|
| IN-11 | p.1 | opening | "In exercise of the powers conferred by the first proviso to rule 46 of the Central Goods and Services Tax Rules, 2017" |
| IN-11 | p.1 | parent notification amended | "No.12/2017 – Central Tax, dated the 28th June, 2017" |
| IN-11 | p.1 | opening | "with effect from the 01st day of April, 2021, for the Table, the following shall be substituted" |
| IN-11 | p.1 | Table | "1. Up to rupees five crores 4 2. more than rupees five crores 6" |
| IN-11 | p.1 | proviso | "may not mention the number of digits of HSN Code, as specified in the corresponding entry in column (3) of the said Table in a tax invoice issued by him under the said rules in respect of supplies made to unregistered persons." |
| IN-21 | p.43 | rule 46(g) | "(g) Harmonised System of Nomenclature code for goods or services;" |
| IN-21 | p.43 | rule 46 first proviso (i) | "the number of digits of Harmonised System of Nomenclature code for goods or services that a class of registered persons shall be required to mention; or" |
| IN-21 | p.44 | rule 46 first proviso (iii) | "(iii) the class of registered persons that would not be required to mention the Harmonised System of Nomenclature code for goods or services:" |
| IN-15 | p.13 | field A.1.2.4 HSN_Code (1..1, Mandatory; specification 'String (Max length: 8)', sample value 1122) | "To enter applicable HSN / SAC Code of Goods / Service" |
| IN-15 | p.13 | field A.1.2.4 HSN_Code, technical field specification | "String (Max length: 8)" |
| IN-04 | p.9 | Table serial 21 (as already quoted in the IN-04 register row) | "21 Heading 9983" |
| IN-04 | p.13 | para 4, Explanation (ii) | "Reference to “Chapter”, “Section” or “Heading”, wherever they occur, unless the context otherwise requires, shall mean respectively as “Chapter, “Section” and “Heading” in the annexed scheme of classification of services (Annexure)." |

**What this means for the code:** `india_gst._SAC_RE` (exactly 6 digits starting 99) is stricter than 78/2020-CT for sellers up to Rs 5 crore (ORIGINALS_COMPARISON.md D3: DIFFERENT).

## Related: changes to place of supply since CBIC's consolidated IGST text (27 Mar 2020)

CBIC's consolidated IGST Act on its tax portal is dated 27-March-2020, and its CGST Act 28-September-2022. No later official consolidated PDF was found. The amending Acts were saved instead:
- **Finance Act 2023, s 161:** omits the proviso to s 12(8).
- **Finance Act 2023, s 162:** omits s 13(9).
- **Finance Act 2023, s 160(b):** changes the OIDAR definition in s 2(17).
- **IGST (Amendment) Act 2023:** inserts s 10(1)(ca).
- **Finance Act 2026, s 157:** omits s 13(8)(b).

Commencement dates are **NOT FOUND IN SOURCES**. India Code's web footnotes say w.e.f. 1-10-2023 and 30-03-2026, but the commencement notifications were not collected.

| Source | Page | Where | Exact quote |
|---|---|---|---|
| IN-01g | p.1 | cover | "Enactment Date: 12-April-2017 \| Last Updated: 27-March-2020" |
| IN-01g | p.10 | s 12(1) | "The provisions of this section shall apply to determine the place of supply of services where the location of supplier of services and the location of the recipient of services is in India." |
| IN-01g | p.10 | s 12(2) | "(a) made to a registered person shall be the location of such person; (b) made to any person other than a registered person shall be,- ( i ) the location of the recipient where the address on record exists; and (ii) the location of the supplier of services in other cases." |
| IN-01d | p.64 | Finance Act 2023 s 161 | "161. In section 12 of the Integrated Goods and Services Tax Act, in sub-section (8)," |
| IN-01d | p.64 | Finance Act 2023 s 161 | "the proviso shall be omitted." |
| IN-01d | p.64 | Finance Act 2023 s 162 | "162. In section 13 of the Integrated Goods and Services Tax Act, sub-section (9) shall" |
| IN-01d | p.64 | Finance Act 2023 s 160(b), IGST s 2(17) | "essentially automated and involving minimal human intervention and" |
| IN-01e | p.2 | IGST (Amendment) Act 2023 s 4 | "In section 10 of the principal Act, in sub-section (1), after clause (c), the following clause shall be inserted, namely:—" |
| IN-01f | p.78 | Finance Act 2026 s 157 | "157. In section 13 of the Integrated Goods and Services Tax Act, 2017, in" |
| IN-01f | p.78 | Finance Act 2026 s 157 | "sub-section (8), clause (b) shall be omitted." |
| IN-01a | p.1 | cover | "Enactment Date: 12-April-2017 \| Last Updated: 28-September-2022" |
| IN-01a | p.38 | s 31(2) | "A registered person supplying taxable services shall, before or after the provision of service but within a prescribed period, issue a tax invoice, showing the description, value, tax charged thereon and such other particulars as may be prescribed:" |
| IN-21 | p.1 | cover | "Issue Date: 19-June-2017 \| Last Updated: 26-December-2022" |
| IN-21 | p.44 | rule 46 footnote 8 | "Inserted vide Notification No. 26/2022-CT dated 26.12.2022." |

## What was not collected (NOT_ACCESSIBLE / not found)

| Item | Reason |
|---|---|
| Current consolidated CGST and IGST Acts (after 2022 / 2020) | Not published as a PDF on CBIC, India Code or cbic-gst.gov.in. India Code shows the current text only as web pages; these can be saved by hand with Print → Save as PDF if needed. |
| Annexure to 11/2017-CTR (scheme of classification of services) | Omitted from the CBIC and India Code copies; the eGazette text search could not be completed in the browser. |
| GSTN/NIC e-invoice master codes and validation rules (einv-apisandbox.nic.in) | Not on the preferred-site list; not collected. |
| Commencement notifications for the 2023 and 2026 IGST amendments | Not collected. |
| Amendments to CGST rule 46 after 26 Dec 2022 | Not checked: no later consolidated PDF. |
