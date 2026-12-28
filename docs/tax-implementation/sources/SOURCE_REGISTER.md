# Official source register (DRAFT)

**Draft prepared by engineering - not tax advice - pending Tax Lead review.** First retrieved 14 December 2026; official originals ingested 22-23 December 2026. Every row is status DRAFT with no reviewer; only the Tax Reviewer and Tax Publisher change a status, in the app. Values are quoted only from pages or files that were read; where a source refused or could not be read the value is EMPTY and the source is listed to fetch. Nothing here was filled from memory. The same rows are in `SOURCE_REGISTER.csv`.

Existing record: sources S9, S10, S11, S12 and S16 already exist in the source-governance model (`registry_seed.py`, `TaxLegalSourceRevision`). Rows that match one name it in the `existing_ref` column; nothing new was written to the database.

Retrieval: ORIGINAL_PDF = official original saved under `docs/tax-implementation/specs/originals/` (never committed; hashes in `ORIGINALS_INVENTORY.md`) and facts quoted with page and section; VERIFIED = page loaded on 14 Dec and facts quoted; NOT_ACCESSIBLE = fetch refused or empty (fetch manually); NOT_RETRIEVED = lead only, page not read.

India rows IN-02, IN-03 and IN-04 (general web pages) were renamed IN-W01, IN-W02 and IN-W03 on 23 Dec 2026, as the India checklist asked, so that IN-02 onwards follow the checklist numbering.

| Market | ORIGINAL_PDF | VERIFIED | NOT_ACCESSIBLE | NOT_RETRIEVED |
|---|---|---|---|---|
| GB | 25 | 0 | 0 | 4 |
| AU | 4 | 0 | 7 | 0 |
| EU | 0 | 4 | 1 | 0 |
| IN | 16 | 2 | 2 | 0 |
| CA | 0 | 3 | 1 | 0 |
| US | 0 | 2 | 0 | 0 |

## United Kingdom

### UK-01 VAT rates
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/vat-rates
- Section: VAT rates for goods and services
- Governs: rate: standard, reduced, zero
- Effective date: p.1: "The standard rate of VAT increased to 20% on 4 January 2011 (from 17.5%)."
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Standard rate 20% Most goods and services" || p.1: "Reduced rate 5% Some goods and services, for example, children's car seats and home energy" || p.1: "Zero rate 0% Zero-rated goods and services, for example, most food and children's clothes" || p.1: "Some things are exempt from VAT, such as postage stamps, financial and property transactions."
- Status: DRAFT; reviewer: (empty)

### UK-02 VAT rates on different goods and services
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-rates-on-different-goods-and-services
- Section: whole page
- Governs: rate category lookup; reduced, zero, exempt lists
- Effective date: p.1: "Published: 4 February 2014 Last updated: 10 July 2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Published: 4 February 2014 Last updated: 10 July 2026" || Lists reduced-rate, zero-rate and exempt categories by topic; read the PDF for a given product.
- Existing record: S11
- Status: DRAFT; reviewer: (empty)

### UK-03 Register for VAT (full guide, print view)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/vat-registration/print
- Section: When to register for VAT; How to register
- Governs: registration threshold; overseas suppliers
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "You must register if either: your total taxable turnover for the last 12 months goes over £90,000 (the VAT threshold) you expect your taxable turnover to go over £90,000 in the next 30 days" || p.3: "You have to register within 30 days of the end of the month when you went over the threshold." || p.2: "You can choose to register for VAT if your turnover is less than £90,000 ('voluntary registration')."
- Status: DRAFT; reviewer: (empty)

### UK-04 VAT guide (VAT Notice 700)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-guide-notice-700
- Section: 7.6 foreign currency; 16.3 invoice contents; 17.5 rounding
- Governs: general rules: tax point, VAT invoices, rounding
- Effective date: p.1: "Published: 17 December 2014 Last updated: 25 November 2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: 17.5 (p.70): "You may round down the total VAT payable on all goods and services shown on a VAT invoice to a whole penny. You can ignore any fraction of a penny." || 17.5.1 (p.70): "you should calculate the separate amounts of VAT by rounding in one of the following ways: down to the nearest 0.1 pence ... to the nearest 1 pence or 0.5 pence ... Whatever you decide, you must be consistent." || 16.3.1 (p.64): "You must show the following details on any VAT invoice you issue: a sequential number based on one or more series which uniquely identifies the document the time of the supply (tax point) the date of issue of the document (where different to the time of supply) your name, address and VAT registration number" || 7.6 (p.29): "This section has force of law under the VAT Act 1994, Schedule 6, Paragraph 11" || 7.6 (p.29): "(a) unless you have adopted one of the alternatives set out in (b) or (c), you must use the UK market selling rate at the time of the supply ... (b) as an alternative, you may use the period rate of exchange published by HMRC for customs purposes"
- Status: DRAFT; reviewer: (empty)

### UK-05 Record keeping (VAT Notice 700/21)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/record-keeping-for-vat-notice-70021
- Section: VAT invoices and records
- Governs: invoice fields; record keeping
- Effective date: p.1: "Published: 26 September 2013 Last updated: 18 March 2024"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: 4.1 (p.6): "Details to include on a VAT invoice You must show the following details on any VAT invoices you issue: a sequential number based on one or more series which uniquely identifies the document" || p.1 contents: "3. VAT invoices — the basics— 4. VAT invoices — detailed rules— 5. VAT account— 6. Keeping digital and original records"
- Status: DRAFT; reviewer: (empty)

### UK-06 Place of supply of services (VAT Notice 741A)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 6.2 B2C supplies; 6.3 B2B supplies
- Governs: place of supply of services, B2B vs B2C
- Effective date: p.1: "Published: 24 February 2010 Last updated: 29 September 2022"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.6: "B2B general rule services: supplied where the customer belongs (read paragraph 6.3) B2C general rule services: supplied where the supplier belongs (read paragraph 6.2)"
- Status: DRAFT; reviewer: (empty)

### UK-07 Place of supply of services (VAT Notice 741A), section 14 B2C digital services
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 14 B2C supplies of digital services
- Governs: digital services to consumers; evidence of customer location
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-06 (VAT Notice 741A). || For the consumer-location evidence rule see UK-13: p.8: "A business which makes cross-border digital service supplies must get and keep 2 pieces of information as evidence of where a consumer normally lives."
- Status: DRAFT; reviewer: (empty)

### UK-08 Place of supply of services (VAT Notice 741A), section 5 reverse charge
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 5.1 Introduction
- Governs: reverse charge for B2B services
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-06 (VAT Notice 741A). || p.11: "The reverse charge applies to almost all B2B supplies of services except exempt supplies."
- Status: DRAFT; reviewer: (empty)

### UK-09 HMRC exchange rates (Trade Tariff API CSV files)
- Authority: HM Revenue & Customs
- URL: https://www.trade-tariff.service.gov.uk/api/v2/exchange_rates/files/monthly_csv_2026-12.csv
- Section: monthly, average and spot rates
- Governs: FX for VAT
- Effective date: monthly_csv_2026-12, columns Start date/End date: "01/12/2026,31/12/2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: monthly_csv_2026-12 header: "Country/Territories,Currency,Currency Code,Currency Units per £1,Start date,End date" || monthly_csv_2026-12: "Eurozone,Euro,EUR,1.2003,01/12/2026,31/12/2026" || monthly_csv_2026-12: "Australia,Dollar,AUD,1.9556,01/12/2026,31/12/2026" || monthly_csv_2026-12: "India,Rupee,INR,122.8959,01/12/2026,31/12/2026" || Also captured: average_csv_2026-03, average_csv_2025-12, spot_csv_2026-03, spot_csv_2025-12. Which rate may be used: UK-04 7.6.
- Status: DRAFT; reviewer: (empty)

### UK-10 VAT (MTD) API, HMRC Developer Hub
- Authority: HM Revenue & Customs
- URL: https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-api/1.0
- Section: API overview
- Governs: vendor kit: HMRC VAT sandbox
- Effective date: p.1: "Version 1.0" "Last updated 09 December 2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "VAT (MTD) ... Version 1.0 ... Last updated 09 December 2026"
- Status: DRAFT; reviewer: (empty)

### UK-11 Value Added Tax Act 1994 ss 2, 7A, 8, 19; Finance (No. 2) Act 2010 s 3
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/section/2
- Section: VATA 1994 s 2 (latest: UK-11a; as at 04/01/2011: UK-11b), s 7A (UK-11d), s 8 (UK-11e), s 19 (UK-11f); F(No.2)A 2010 s 3 (UK-11c)
- Governs: standard rate; place of supply of services; reverse charge on services from abroad; value of supply
- Effective date: UK-11c p.1, s 3(3): "on or after 4 January 2011"
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: UK-11a p.1, s 2(1): "VAT shall be charged at the rate of [F320 per cent]" (F3 is the annotation marker) || UK-11a p.2, note F3: "Words in s. 2(1) substituted (27.7.2010) by Finance (No. 2) Act 2010 (c. 31), s. 3(1)" || UK-11a p.1: "up to date with all changes known to be in force on or before 24 December 2026" || UK-11b p.1: "Point in time view as at 04/01/2011. This version of this provision has been superseded." || UK-11c p.1, s 3(1): "In section 2(1) of VATA 1994 (rate of VAT), for “17.5 per cent” substitute “ 20 per cent ”." || UK-11c p.1, s 3(3): "The amendment made by subsection (1) has effect in relation to any supply made on or after 4 January 2011 and any acquisition or importation taking place on or after that date." || UK-11d p.1, s 7A(2): "A supply of services is to be treated as made— (a) in a case in which the person to whom the services are supplied is a relevant business person, in the country in which the recipient belongs, and (b) otherwise, in the country in which the supplier belongs." || UK-11d p.1, s 7A(4): "a person is a relevant business person in relation to a supply of services if— (a) the person carries on a business, and (b) the services are not received by the person wholly for private purposes" || UK-11e p.1, s 8(2): "(a) the recipient is a relevant business person who belongs in the United Kingdom, and (b) the place of supply of the services is inside the United Kingdom" || UK-11f p.1, s 19(2): "If the supply is for a consideration in money its value shall be taken to be such amount as, with the addition of the VAT chargeable, is equal to the consideration." || Still to fetch: VATA 1994 Sch 1 para 1 and Sch 6 para 11 (legislation.gov.uk had not generated the PDFs on 26 Dec 2026; retry). To collect as rows UK-11g and UK-11h; per-file rows UK-11d to UK-11f carry each file's hash.
- Status: DRAFT; reviewer: (empty)

### UK-11d Value Added Tax Act 1994, s 7A Place of supply of services
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/section/7A
- Section: s 7A
- Governs: place of supply of services
- Effective date: (empty)
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-11 (its page-referenced quotes for s 7A are in the UK-11 row) || File: UK-11d_VATA1994_s7A_2026-12-26.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.legislation.gov.uk/ukpga/1994/23/section/7A/data.pdf || Retrieved (UTC): 2026-12-26T04:22:33Z || Server Last-Modified: Mon, 21 Dec 2026 08:21:14 GMT || Size: 265371 bytes || SHA-256: 0b7cf97384dc6520f351510fb25d808ca8547b86a46ef7e30cbbc13fdb08361a (matches MANIFEST_UK-11_UK-12_part2.csv and the file on disk, checked 26 Dec 2026) || Retrieval: ORIGINAL_PDF (site's own PDF; unchanged bytes) || Licence: Open Government Licence v3.0
- Status: DRAFT; reviewer: (empty)

### UK-11e Value Added Tax Act 1994, s 8 Reverse charge on supplies received from abroad
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/section/8
- Section: s 8
- Governs: reverse charge on services received from abroad
- Effective date: (empty)
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-11 (its page-referenced quotes for s 8 are in the UK-11 row) || File: UK-11e_VATA1994_s8_2026-12-26.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.legislation.gov.uk/ukpga/1994/23/section/8/data.pdf || Retrieved (UTC): 2026-12-26T04:22:33Z || Server Last-Modified: Mon, 21 Dec 2026 08:21:05 GMT || Size: 286556 bytes || SHA-256: 1fa5768b8db31cf06a5589dcd43d410efe4ee5cce61ebe1dad387f3293bd33d0 (matches MANIFEST_UK-11_UK-12_part2.csv and the file on disk, checked 26 Dec 2026) || Retrieval: ORIGINAL_PDF (site's own PDF; unchanged bytes) || Licence: Open Government Licence v3.0
- Status: DRAFT; reviewer: (empty)

### UK-11f Value Added Tax Act 1994, s 19 Value of supply of goods or services
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/section/19
- Section: s 19
- Governs: value of supply
- Effective date: (empty)
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-11 (its page-referenced quotes for s 19 are in the UK-11 row) || File: UK-11f_VATA1994_s19_2026-12-26.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.legislation.gov.uk/ukpga/1994/23/section/19/data.pdf || Retrieved (UTC): 2026-12-26T04:22:34Z || Server Last-Modified: Wed, 23 Dec 2026 16:24:02 GMT || Size: 230458 bytes || SHA-256: 81c773c32ff37fa1b3c99e5a1887f10c93c02a0e030b545be9d76fdebf5a1e15 (matches MANIFEST_UK-11_UK-12_part2.csv and the file on disk, checked 26 Dec 2026) || Retrieval: ORIGINAL_PDF (site's own PDF; unchanged bytes) || Licence: Open Government Licence v3.0
- Status: DRAFT; reviewer: (empty)

### UK-11g Value Added Tax Act 1994, Sch 1 para 1
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/schedule/1/paragraph/1
- Section: Sch 1 para 1
- Governs: registration threshold / liability to register
- Effective date: (empty)
- Retrieved: (not retrieved) (NOT_RETRIEVED)
- Facts / what to fetch: EMPTY. To collect (not captured): fetch the unchanged legislation.gov.uk PDF (https://www.legislation.gov.uk/ukpga/1994/23/schedule/1/paragraph/1/data.pdf). On 26 Dec 2026 the site had not generated it (HTTP 202); retry. Nothing is quoted or relied on until the original is saved and hashed. The title wording after the section number and the URL follow the site's pattern and must be confirmed against the original.
- Status: DRAFT; reviewer: (empty)

### UK-11h Value Added Tax Act 1994, Sch 6 para 11
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/ukpga/1994/23/schedule/6/paragraph/11
- Section: Sch 6 para 11
- Governs: conversion of foreign currency for VAT
- Effective date: (empty)
- Retrieved: (not retrieved) (NOT_RETRIEVED)
- Facts / what to fetch: EMPTY. To collect (not captured): fetch the unchanged legislation.gov.uk PDF (https://www.legislation.gov.uk/ukpga/1994/23/schedule/6/paragraph/11/data.pdf). On 26 Dec 2026 the site had not generated it (HTTP 202); retry. Nothing is quoted or relied on until the original is saved and hashed. The title wording after the section number and the URL follow the site's pattern and must be confirmed against the original.
- Status: DRAFT; reviewer: (empty)

### UK-12 Value Added Tax Regulations 1995 regs 13, 14
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/uksi/1995/2518/regulation/14
- Section: reg 13 (UK-12a), reg 14 (UK-12c); regs 13A and 15 still to fetch
- Governs: VAT invoice: when one is required; required contents
- Effective date: UK-12a p.4: "Reg. 13 in force at 20.10.1995, see reg. 1"
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: UK-12a p.1, reg 13(1): "P must, unless paragraph (1ZA) applies, provide such persons as are mentioned above with a VAT invoice." || UK-12a p.3, reg 13(5): "shall be provided within 30 days of the time when the supply is treated as taking place under section 6 of the Act" || UK-12c p.1, reg 14(1): "a registered person providing a VAT invoice in accordance with regulation 13 shall state thereon the following particulars" || UK-12c p.1, reg 14(1)(l): "the total amount of VAT chargeable, expressed in sterling." || UK-12c p.1, reg 14(1)(o): "where a VAT invoice relates in whole or part to a supply where the person supplied is liable to pay the tax, the reference “reverse charge”" || Still to fetch: regs 13A and 15 (legislation.gov.uk had not generated the PDFs on 26 Dec 2026; retry). To collect as rows UK-12b and UK-12d; per-file rows UK-12a and UK-12c carry each file's hash.
- Status: DRAFT; reviewer: (empty)

### UK-12a Value Added Tax Regulations 1995, reg 13 Obligation to provide a VAT invoice
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/uksi/1995/2518/regulation/13
- Section: reg 13
- Governs: VAT invoice: when one is required
- Effective date: (empty)
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-12 (its page-referenced quotes for reg 13 are in the UK-12 row) || File: UK-12a_VATR1995_reg13_2026-12-26.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.legislation.gov.uk/uksi/1995/2518/regulation/13/data.pdf || Retrieved (UTC): 2026-12-26T04:22:37Z || Server Last-Modified: Mon, 21 Dec 2026 10:42:24 GMT || Size: 243550 bytes || SHA-256: 8b80b42e18da626b3c5c1497f116e106797310496ce830cffc084b1da7ec134d (matches MANIFEST_UK-11_UK-12_part2.csv and the file on disk, checked 26 Dec 2026) || Retrieval: ORIGINAL_PDF (site's own PDF; unchanged bytes) || Licence: Open Government Licence v3.0
- Status: DRAFT; reviewer: (empty)

### UK-12c Value Added Tax Regulations 1995, reg 14 Contents of VAT invoice
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/uksi/1995/2518/regulation/14
- Section: reg 14
- Governs: VAT invoice: required contents
- Effective date: (empty)
- Retrieved: 2026-12-26 (ORIGINAL_PDF)
- Facts / what to fetch: Same original file as UK-12 (its page-referenced quotes for reg 14 are in the UK-12 row) || File: UK-12c_VATR1995_reg14_2026-12-26.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.legislation.gov.uk/uksi/1995/2518/regulation/14/data.pdf || Retrieved (UTC): 2026-12-26T04:22:38Z || Server Last-Modified: Wed, 09 Dec 2026 03:00:45 GMT || Size: 288703 bytes || SHA-256: bd74ab279ad8184fea1a82e4c5db1d662452397a9d7189f4f29ce41a2d93d3ed (matches MANIFEST_UK-11_UK-12_part2.csv and the file on disk, checked 26 Dec 2026) || Retrieval: ORIGINAL_PDF (site's own PDF; unchanged bytes) || Licence: Open Government Licence v3.0
- Status: DRAFT; reviewer: (empty)

### UK-12b Value Added Tax Regulations 1995, reg 13A
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/uksi/1995/2518/regulation/13A
- Section: reg 13A
- Governs: VAT invoices (to confirm from the original)
- Effective date: (empty)
- Retrieved: (not retrieved) (NOT_RETRIEVED)
- Facts / what to fetch: EMPTY. To collect (not captured): fetch the unchanged legislation.gov.uk PDF (https://www.legislation.gov.uk/uksi/1995/2518/regulation/13A/data.pdf). On 26 Dec 2026 the site had not generated it (HTTP 202); retry. Nothing is quoted or relied on until the original is saved and hashed. The title wording after the section number and the URL follow the site's pattern and must be confirmed against the original.
- Status: DRAFT; reviewer: (empty)

### UK-12d Value Added Tax Regulations 1995, reg 15
- Authority: The National Archives (legislation.gov.uk)
- URL: https://www.legislation.gov.uk/uksi/1995/2518/regulation/15
- Section: reg 15
- Governs: VAT invoices (to confirm from the original)
- Effective date: (empty)
- Retrieved: (not retrieved) (NOT_RETRIEVED)
- Facts / what to fetch: EMPTY. To collect (not captured): fetch the unchanged legislation.gov.uk PDF (https://www.legislation.gov.uk/uksi/1995/2518/regulation/15/data.pdf). On 26 Dec 2026 the site had not generated it (HTTP 202); retry. Nothing is quoted or relied on until the original is saved and hashed. The title wording after the section number and the URL follow the site's pattern and must be confirmed against the original.
- Status: DRAFT; reviewer: (empty)

### UK-13 The VAT rules if you supply digital services to private consumers
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/the-vat-rules-if-you-supply-digital-services-to-private-consumers
- Section: evidence of customer location
- Governs: digital services to consumers; location evidence
- Effective date: p.1: "Published: 19 December 2014 Last updated: 28 March 2022"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.8: "A business which makes cross-border digital service supplies must get and keep 2 pieces of information as evidence of where a consumer normally lives."
- Status: DRAFT; reviewer: (empty)

### UK-14 Who should register for VAT (VAT Notice 700/1)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/government/publications/vat-notice-7001-should-i-be-registered-for-vat/vat-notice-7001-should-i-be-registered-for-vat
- Section: registration and exception from registration
- Governs: registration rules
- Effective date: p.1: "Updated 5 August 2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.14: "you can show HMRC that your taxable supplies will not go over the deregistration threshold in the next 12 months This is called exception from registration."
- Status: DRAFT; reviewer: (empty)

### UK-15 VAT Valuation manual VATVAL09500 (foreign currency)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/hmrc-internal-manuals/vat-valuation/vatval09500
- Section: Paragraph 11, Schedule 6, VATA 1994
- Governs: FX for VAT
- Effective date: p.1: "Published: 26 April 2016" "Updated: 15 June 2021"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Paragraph 11 of Schedule 6 to the VATA 1994 provides the basis for valuing supplies expressed in foreign currencies." || p.2: "The permissible exchange rates are set out as tertiary legislation in Notice 700"
- Status: DRAFT; reviewer: (empty)

### UK-16 Making Tax Digital for VAT (VAT Notice 700/22)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/government/publications/vat-notice-70022-making-tax-digital-for-vat/vat-notice-70022-making-tax-digital-for-vat
- Section: 3 digital record-keeping
- Governs: MTD digital records
- Effective date: p.1: "Updated 1 April 2022"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: 3.1 (p.7): "All VAT registered businesses must keep and preserve certain records and accounts. Under Making Tax Digital, some of these records (see paragraph 3.3) must be kept digitally"
- Status: DRAFT; reviewer: (empty)

### UK-17 How to fill in and submit your VAT Return (VAT Notice 700/12)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/how-to-fill-in-and-submit-your-vat-return-vat-notice-70012
- Section: 3 boxes 1-9
- Governs: VAT return box mapping
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: 3.7 (p.9): "Box 6 total value of sales and all other outputs excluding any VAT Show the total value of all your business sales and other specific outputs but leave out any VAT."
- Status: DRAFT; reviewer: (empty)

### UK-18 Check a UK VAT number API v2.0, HMRC Developer Hub
- Authority: HM Revenue & Customs
- URL: https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-registered-companies-api/2.0
- Section: API overview
- Governs: vendor kit: HMRC VAT number check
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Latest version Version 2.0 - beta Last updated 23 November 2026 Sandbox base URL https://test-api.service.hmrc.gov.uk Production base URL https://api.service.hmrc.gov.uk"
- Status: DRAFT; reviewer: (empty)

### UK-19 Cash Accounting Scheme (VAT Notice 731)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-cash-accounting-scheme-notice-731
- Section: eligibility
- Governs: cash accounting (only if customers need it)
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.3: "you expect the value of your taxable supplies in the next year will be £1.35 million or less"
- Status: DRAFT; reviewer: (empty)

### UK-20 E-invoicing requirements
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/government/publications/vat-electronic-invoicing/e-invoicing-requirements
- Section: policy and timetable
- Governs: planned mandatory e-invoicing
- Effective date: EMPTY
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: p.2: "the introduction of e-invoicing requirements for VAT registered persons (including public bodies) from 1 April 2029. The government will introduce legislation in Finance Bill 2026-27"
- Status: DRAFT; reviewer: (empty)


## Australia

### AU-01 GST (rate and overview)
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst
- Section: GST rate
- Governs: rate
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Existing record: S16
- Status: DRAFT; reviewer: (empty)

### AU-02 GST on imported services and digital products
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/international-tax-agreements/in-detail/international-tax-for-business/gst-on-imported-services-and-digital-products
- Section: non-resident / simplified GST; B2C vs B2B
- Governs: digital services, non-resident regime, reverse charge for GST-registered business customers
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Status: DRAFT; reviewer: (empty)

### AU-03 Tax invoices
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/tax-invoices
- Section: tax invoice requirements
- Governs: invoice fields
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Status: DRAFT; reviewer: (empty)

### AU-04 Registering for GST
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/registering-for-gst
- Section: turnover threshold
- Governs: registration threshold
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Status: DRAFT; reviewer: (empty)

### AU-05 GST-free exports and supplies for use outside Australia
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/gst-and-exports-and-other-supplies-for-use-outside-australia
- Section: GST-free supplies
- Governs: GST-free export of services
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Status: DRAFT; reviewer: (empty)

### AU-06 GST rounding
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/rounding-gst
- Section: rounding
- Governs: rounding
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually. The URL itself is a guess from the section layout and unconfirmed.
- Status: DRAFT; reviewer: (empty)

### AU-07 GST and foreign currency
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/gst-foreign-currency
- Section: foreign currency
- Governs: FX
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually. The URL itself is a guess and unconfirmed.
- Status: DRAFT; reviewer: (empty)

### AU-08 ABN Lookup web services (GUID)
- Authority: Australian Business Register
- URL: https://abr.business.gov.au/Tools/WebServices
- Section: registration for a GUID
- Governs: ABN rules; vendor kit: ABN Lookup sandbox
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: ABN Lookup web services page and its registration page (file AU-08_ABN-Lookup-registration), printed from the live site. || No tax value is taken from this source; it governs the vendor kit (GUID registration and terms).
- Status: DRAFT; reviewer: (empty)

### AU-09 ABN format
- Authority: Australian Business Register
- URL: https://abr.business.gov.au/Help/AbnFormat
- Section: ABN structure
- Governs: ABN validation
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "The leading check digits are derived using a modulus 89 (remainder after dividing by 89) calculation." || p.1: "1. Subtract 1 from the first (left-most) digit of the ABN to give a new 11 digit number 2. Multiply each of the digits in this new number by a 'weighting factor' based on its position" || p.1: "to check if 51 824 753 556 is a valid ABN ... Sum (Digit * weight) to give a total of 534 4. Divide 534 by 89 giving 6 with zero remainder."
- Status: DRAFT; reviewer: (empty)

### AU-10 A New Tax System (Goods and Services Tax) Act 1999, Compilation No. 96 (two volumes)
- Authority: Commonwealth of Australia (Federal Register of Legislation)
- URL: https://www.legislation.gov.au/C2004A00446/2026-01-01/2026-01-01/text/original/pdf/1
- Section: ss 1-2, 9-70, 9-85, 29-70, 38-190, 84-10
- Governs: rate, invoices, exports, FX, reverse charge
- Effective date: Vol 1 p.25: "Compilation No. 96 Compilation date: 01/01/2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: s 9-70 (Vol 1 p.56): "The amount of GST on a *taxable supply is 10% of the *value of the taxable supply." || s 1-2 (Vol 1 p.31): "This Act commences on 1 July 2000." || s 29-70(1)(c) (Vol 1 p.116): "(i) the supplier's identity and the supplier's *ABN; (ii) if the total *price of the supply or supplies is at least $1,000 or such higher amount as the regulations specify ... the recipient's identity or the recipient's A[BN]" || s 9-85(1) (Vol 1 p.59): "For the purposes of this Act, the *value of a *taxable supply is to be expressed in Australian currency." || s 38-190(1) (Vol 1 p.160): "The third column of this table sets out supplies that are GST-free (except to the extent that they are supplies of goods or *real property)" || s 84-10(1) (Vol 1 p.369): "The GST on a supply that is a *taxable supply because of section 84-5: (a) is payable by the *recipient of the supply; and (b) is not payable by the supplier." || Volume 2 (file AU-10b) holds the later Chapters and the Dictionary.
- Status: DRAFT; reviewer: (empty)

### AU-17 A New Tax System (Goods and Services Tax) Regulations 2019, Compilation No. 6
- Authority: Commonwealth of Australia (Federal Register of Legislation)
- URL: https://www.legislation.gov.au/F2019L00417/2026-12-04/2026-12-04/text/original/pdf
- Section: ss 23-15.01, 23-15.02, 29-80.01
- Governs: registration thresholds; tax invoice threshold
- Effective date: p.10: "Compilation No. 6 Compilation date: 04/12/2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: s 23-15.01 (p.10): "For the purposes of paragraph 23-15(1)(b) of the Act, the amount of $75,000 is specified." || s 23-15.02 (p.10): "For the purposes of paragraph 23-15(2)(b) of the Act, the amount of $150,000 is [specified]" || s 29-80.01 (p.11): "For the purposes of subsection 29-80(1) of the Act, the amount of $75 is specified."
- Status: DRAFT; reviewer: (empty)


## European Union

### EU-01 VAT Directive 2006/112/EC
- Authority: European Union
- URL: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32006L0112
- Section: whole act
- Governs: legal basis: place of supply, reverse charge, OSS
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 202 with an empty body for automated fetch. Fetch manually.
- Status: DRAFT; reviewer: (empty)

### EU-02 VAT e-Commerce - One Stop Shop
- Authority: European Commission
- URL: https://vat-one-stop-shop.ec.europa.eu/index_en
- Section: home
- Governs: OSS for B2C cross-border supplies
- Effective date: Page says the rules apply from 1 July 2021
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: VAT rules from 1 July 2021 to Cross-border VAT e-commerce.
- Status: DRAFT; reviewer: (empty)

### EU-03 VIES on-the-Web
- Authority: European Commission
- URL: https://ec.europa.eu/taxation_customs/vies/
- Section: home
- Governs: VAT number validation; vendor kit: VIES
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Page is script-driven; only the title was readable: 'Vies on-the-Web - European Commission'.
- Status: DRAFT; reviewer: (empty)

### EU-04 VAT Rates - Taxation and Customs Union
- Authority: European Commission
- URL: https://taxation-customs.ec.europa.eu/taxation/vat/vat-directive/vat-rates_en
- Section: whole page
- Governs: member-state rates (points to TEDB)
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Information about the application of VAT rates in the EU.
- Existing record: S9
- Status: DRAFT; reviewer: (empty)

### EU-05 Taxes in Europe Database (TEDB)
- Authority: European Commission
- URL: https://ec.europa.eu/taxation_customs/tedb/
- Section: home
- Governs: member-state rates (non-binding reference)
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Script-driven page; only the title was readable.
- Existing record: S10
- Status: DRAFT; reviewer: (empty)


## India

### IN-01 Central Goods and Services Tax Act, 2017 and Integrated Goods and Services Tax Act, 2017
- Authority: Government of India
- URL: https://www.indiacode.nic.in
- Section: CGST / IGST Acts; place of supply (IGST Ch. V); export, SEZ, OIDAR
- Governs: legal basis for India GST
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch. Fetch the Acts manually; section numbers not taken from memory.
- Status: DRAFT; reviewer: (empty)

### IN-W01 CBIC home
- Authority: Central Board of Indirect Taxes and Customs
- URL: https://www.cbic.gov.in/
- Section: notifications and circulars
- Governs: rate and e-invoice notifications
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: TLS certificate could not be verified by the fetch tool; not retried. (Renamed from IN-02 on 2026-12-23: the India checklist uses IN-02 for an official original.)
- Status: DRAFT; reviewer: (empty)

### IN-W02 GST portal
- Authority: GST Network
- URL: https://www.gst.gov.in/
- Section: home
- Governs: registration, returns
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Title: 'Goods & Services Tax (GST) | Home'. Page text was unrendered template placeholders; nothing further extractable. (Renamed from IN-03 on 2026-12-23: the India checklist uses IN-03 for an official original.)
- Status: DRAFT; reviewer: (empty)

### IN-W03 e-Invoice portal
- Authority: GST Network
- URL: https://einvoice1.gst.gov.in/
- Section: home
- Governs: e-invoice applicability
- Effective date: Footer 'Last Updated: 15-12-2022' (stale)
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: The e-Invoice System is for GST registered person for uploading all the B2B invoices to the Invoice Registration Portal (IRP). Applicability thresholds: EMPTY, source to fetch. (Renamed from IN-04 on 2026-12-23: the India checklist uses IN-04 for an official original.)
- Status: DRAFT; reviewer: (empty)

### IN-04 Notification 11/2017-Central Tax (Rate), with amendments 05/2025, 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000997/ENG
- Section: Table serial 21 (heading 9983) and 22 (heading 9984)
- Governs: CGST rate on services
- Effective date: 15/2025-CTR (p.1): "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business services) (i) Selling of space for advertisement in print media. 2.5 - (ii) Other professional, technical and business services other than (i) above. 9 - 22 Heading 9984 Telecommunications, broadcasting and information supply services. 9" || 15/2025-CTR (p.5): "against serial number 21, in column (3),- (A) item (ia), and the corresponding entries relating thereto in columns (4) and (5) shall be omitted; (B) for item (ii), the following item shall be substituted:- '(ii) Other professional, technical and business services other than (i) above and serial number 38 below'" || 15/2025-CTR does not change column (4) (the rate) of serial 21 item (ii) or serial 22. 05/2025-CTR and 06/2026-CTR do not mention serial 21 or 22. || The base PDF is 11/2017 as issued on 28 June 2017. Amendments between 2017 and 2024 (which inserted serial 21 item (ia) and serial 38) are NOT in the originals.
- Status: DRAFT; reviewer: (empty)

### IN-09 Notification 08/2017-Integrated Tax (Rate), with amendments 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001191/ENG
- Section: Table serial 21-22
- Governs: IGST rate on services
- Effective date: p.1 of 15/2025-ITR: in force "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business (i) Selling of space for advertisement in print media. 5 - (ii) Other professional, technical and business services other than (i) above. 18 -" || 15/2025-ITR amends serial 21 in the same way as 15/2025-CTR (description of item (ii) only). Intervening 2017-2024 amendments are NOT in the originals.
- Status: DRAFT; reviewer: (empty)

### IN-10 Notification 11/2017-Union Territory Tax (Rate), with amendments 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001366/ENG
- Section: Table serial 21-22
- Governs: UTGST rate on services
- Effective date: p.1 of 15/2025-UTR: in force "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business services) (i) Selling of space for advertisement in print media. 2.5 - (ii) Other professional, technical and business services other than (i) above. 9 - 22 Heading 9984 Telecommunications, broadcasting and information supply services. 9"
- Status: DRAFT; reviewer: (empty)

### IN-11 Notification 78/2020-Central Tax (HSN digits on invoices)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000553/ENG
- Section: Table
- Governs: HSN/SAC digits on invoices
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Aggregate Turnover in the preceding Financial Year ... Number of Digits of Harmonised System of Nomenclature Code (HSN Code) ... 1. Up to rupees five crores 4 2. more than rupees five crores 6" || p.1: "Provided that a registered person having aggregate turnover up to five crores rupees in the previous financial year may not mention the number of digits of HSN Code, as specified in the corresponding entry in column (3) of the [Table] ... in a tax invoice issued ... to unregistered persons"
- Status: DRAFT; reviewer: (empty)

### IN-05a Notification 13/2020-Central Tax (e-invoice), with amendment 70/2020
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000623/ENG
- Section: first paragraph
- Governs: who must e-invoice
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "hereby notifies registered person, other than those referred to in sub-rules (2), (3), (4) and (4A) of rule 54 of the said rules, whose aggregate turnover in a financial year exceeds one hundred crore rupees" || Scope wording replaced by 04/2026 (IN-05c): "in respect of supply of goods or services or both to a registered person or for exports"
- Status: DRAFT; reviewer: (empty)

### IN-05b Notification 10/2023-Central Tax (e-invoice threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1009732/ENG
- Section: first paragraph of 13/2020
- Governs: e-invoice turnover threshold
- Effective date: p.1: "with effect from the 1st day of August, 2023"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of August, 2023, for the words 'ten crore rupees', the words 'five crore rupees' shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-05c Notification 04/2026-Central Tax (e-invoice scope extended)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1010781/ENG
- Section: first paragraph of 13/2020
- Governs: documents that need an e-invoice
- Effective date: p.1: "This notification shall come into force on the first day of January, 2027."
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "'in respect of, - (i) supply of goods or services or both to a registered person; or (ii) supply of goods or services or both for exports; (iii) supply of goods or services or both received from an unregistered person where the tax is payable on reverse charge basis by the recipient of such goods or services or both; or (iv) import of services'"
- Status: DRAFT; reviewer: (empty)

### IN-14a Notification 14/2020-Central Tax (Dynamic QR on B2C invoices)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000622/ENG
- Section: first paragraph
- Governs: B2C QR code
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "an invoice issued by a registered person, whose aggregate turnover in a financial year exceeds five hundred crore rupees ... to an unregistered person"
- Status: DRAFT; reviewer: (empty)

### IN-14b Circular 156/12/2021-GST (Dynamic QR clarifications)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/156-12-2021-GST-Circular.pdf
- Section: whole circular
- Governs: B2C QR code
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Notification No. 14/2020 -Central Tax, dated 21st March 2020 had been issued which requires Dynamic QR Code on B2C invoice issued by taxpayers having aggregate turnover more than 500 crore rupees, w.e.f. 01.12.2020."
- Status: DRAFT; reviewer: (empty)

### IN-15 Notification 60/2020-Central Tax (FORM GST INV-01 e-invoice schema)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000574/ENG
- Section: FORM GST INV-01
- Governs: e-invoice schema
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "for FORM GST INV-01, the following form shall be substituted, namely:- 'FORM GST INV - 1 (See Rule 48) Format/Schema for e-Invoice"
- Status: DRAFT; reviewer: (empty)

### IN-07 Circular 48/22/2018-GST (services to SEZ)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/Circular_48-22-2018-GST.pdf
- Section: para 2
- Governs: SEZ supplies
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.2: "Whether the benefit of zero rated supply can be allowed to all procurements by a SEZ developer or a SEZ unit such as event management services, hotel and accommodation services, consumables etc? 2.1 As per section 16(1) of the IGST Act, 'ze[ro rated supply]"
- Status: DRAFT; reviewer: (empty)

### IN-17a Notification 37/2017-Central Tax (LUT for exports)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000836/ENG
- Section: conditions
- Governs: exports without IGST under LUT
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "hereby specifies conditions and safeguards for furnishing a Letter of Undertaking in place of a Bond by a registered person who intends to supply goods or services for export without payment of integrated tax"
- Status: DRAFT; reviewer: (empty)

### IN-17b Circular 8/8/2017-GST (Bond/LUT for exports)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/Final_Master_circular_LUT_Bond_04102017.pdf
- Section: whole circular
- Governs: exports without IGST under LUT
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Subject: Clarification on issues related to furnishing of Bond/Letter of Undertaking for exports"
- Status: DRAFT; reviewer: (empty)

### IN-18 Notification 10/2017-Integrated Tax (Rate), with amendment 08/2026-ITR
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001188/ENG
- Section: Table
- Governs: reverse charge on imported services
- Effective date: 08/2026-ITR (p.1): "This notification shall come into force with effect from the 1st day of November, 2026."
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: 08/2026-ITR (p.1): "against serial number 17, in column (3), for the figure '12', the figure '18' shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-19 Notification 12/2017-Central Tax (Rate) (exemptions), with amendments 16/2025, 07/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000996/ENG
- Section: Table
- Governs: exempt services
- Effective date: 16/2025-CTR: "shall come into force with effect from the 22nd day of September, 2025."
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Notification No. 12/2017- Central Tax (Rate) New Delhi, the 28th June, 2017" || 16/2025-CTR (p.1): "36C Heading 9971 Services of life insurance business provided by an insurer to the insured, where the insured is not a group."
- Status: DRAFT; reviewer: (empty)

### IN-20 Notification 13/2017-Central Tax (Rate) (domestic reverse charge), with amendment 08/2026-CTR
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000994/ENG
- Section: Table
- Governs: domestic reverse charge
- Effective date: 08/2026-CTR (p.1): "This notification shall come into force with effect from the 1st day of November, 2026."
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: 08/2026-CTR (p.1): "against serial number 15, in column (3), for the figure '6', the figure '9' shall be substituted."
- Status: DRAFT; reviewer: (empty)


## Canada

### CA-01 GST/HST for businesses
- Authority: Canada Revenue Agency
- URL: https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses.html
- Section: home
- Governs: GST/HST overview
- Effective date: Page details 2026-07-29
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: How to charge, remit, and report the Goods and Services Tax (GST) and the Harmonized Sales Tax (HST) as a business.
- Status: DRAFT; reviewer: (empty)

### CA-02 GST/HST for digital-economy businesses: Overview
- Authority: Canada Revenue Agency
- URL: https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses/digital-economy.html
- Section: overview
- Governs: non-resident vendors, simplified registration
- Effective date: Page details 2025-10-08
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: digital-economy businesses may have new obligations, including registering for a GST/HST account and charging and collecting the GST/HST.
- Status: DRAFT; reviewer: (empty)

### CA-03 Charge and collect the GST/HST
- Authority: Canada Revenue Agency
- URL: https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/gst-hst-businesses/charge-collect-which-rate.html
- Section: which rate
- Governs: province rates
- Effective date: Page date 2026-04-08 (per existing record S12)
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Already recorded as S12; see its internal notes for what the page does and does not state.
- Existing record: S12
- Status: DRAFT; reviewer: (empty)

### CA-04 GST/HST and QST
- Authority: Revenu Québec
- URL: https://www.revenuquebec.ca/en/businesses/consumption-taxes/gsthst-and-qst/
- Section: QST
- Governs: QST
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch. Fetch manually.
- Status: DRAFT; reviewer: (empty)


## United States

### US-01 AvaTax REST v2 API reference
- Authority: Avalara, Inc. (vendor, not a tax authority)
- URL: https://developer.avalara.com/api-reference/avatax/rest/v2/
- Section: endpoints
- Governs: provider-routed US state sales tax (SaaS taxability decided by the provider)
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Vendor documentation. Not an official source for any tax rule; state SaaS taxability comes from the provider's answer.
- Status: DRAFT; reviewer: (empty)

### US-02 Streamlined Sales Tax
- Authority: Streamlined Sales Tax Governing Board
- URL: https://www.streamlinedsalestax.org/
- Section: home
- Governs: member-state sales tax simplification (reference only)
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: States and businesses working together to create simpler, more uniform sales and use tax systems.
- Status: DRAFT; reviewer: (empty)
