# Official source register (DRAFT)

**Draft prepared by engineering - not tax advice - pending Tax Lead review.** First retrieved 14 December 2026; official originals ingested 22-23 December 2026. Every row is status DRAFT with no reviewer; only the Tax Reviewer and Tax Publisher change a status, in the app. Values are quoted only from pages or files that were read; where a source refused or could not be read the value is EMPTY and the source is listed to fetch. Nothing here was filled from memory. The same rows are in `SOURCE_REGISTER.csv`.

Existing record: sources S9, S10, S11, S12 and S16 already exist in the source-governance model (`registry_seed.py`, `TaxLegalSourceRevision`). Rows that match one name it in the `existing_ref` column; nothing new was written to the database.

Retrieval: ORIGINAL_PDF = official original saved under `docs/tax-implementation/specs/originals/` (never committed; hashes in `ORIGINALS_INVENTORY.md`) and facts quoted with page and section; VERIFIED = page loaded on 14 Dec and facts quoted; NOT_ACCESSIBLE = fetch refused or empty (fetch manually); NOT_RETRIEVED = lead only, page not read.

India rows IN-02, IN-03 and IN-04 (general web pages) were renamed IN-W01, IN-W02 and IN-W03 on 23 Dec 2026, as the India checklist asked, so that IN-02 onwards follow the checklist numbering.

India rows IN-21 to IN-40 and IN-W04 to IN-W09 were added on 29 Dec 2026. IN-22 and IN-23 are question rows (D1 and D3) that point at files of other rows. IN-W rows are official web pages, not notifications. Licence: no copyright terms were found for these Indian sources, so only links, hashes and short quotes are kept.

| Market | ORIGINAL_PDF | VERIFIED | NOT_ACCESSIBLE | NOT_RETRIEVED |
|---|---|---|---|---|
| GB | 25 | 0 | 0 | 4 |
| AU | 17 | 0 | 0 | 0 |
| EU | 0 | 4 | 1 | 0 |
| IN | 35 | 7 | 1 | 0 |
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
- Section: How GST works; When to charge GST (and when not to); Taxable sales; GST-free sales; Input-taxed sales
- Governs: rate; taxable / GST-free / input-taxed classification
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: S16 p.3 (How GST works): "Goods and services tax (GST) is a broad-based tax of 10% on most goods, services and other items sold or consumed in Australia." || S16 p.9 (When to charge GST (and when not to)): "If you are registered for GST – or required to be – the goods and services you sell in Australia are taxable sales unless they are GST-free or input taxed." || S16 p.11 (Taxable sales): "To be a taxable sale with GST in the price, a sale must be:" || S16 p.11 (Taxable sales (the three list items, as printed)): "for payment of some kind made in the course of operating your business connected with Australia." || S16 p.11 (Taxable sales): "issue a tax invoice to the buyer" || S16 p.15 (GST-free sales): "Most basic foods, some education courses and some medical, health and care products and services are GST-free." || S16 p.17 (GST-free sales: Other exports): "A supply of a service is usually GST-free if the recipient of the service is outside Australia." || S16 p.23 (Input-taxed sales): "The most common input-taxed sales are financial supplies (such as lending money or the provision of credit for a fee) and selling or renting out residential premises." || S16 p.3 (How GST works): "claim credits from us for the GST included in the price of goods and services they buy for their business." || File: S16_GST-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-1e92db95-a75c-4f4e-a3d4-39f43b1a3b25 || Retrieved (UTC): 2026-12-28T04:11:48Z || Size: 2136285 bytes || SHA-256: 89d7ef477eac953a168d923d830ce3171c942056e2b821ba39493a792f3843e7 (matches MANIFEST_AU.csv) || Same file as the existing source S16 (ATO 'PDF whole topic' for GST): the S16 permanent URL in registry_seed.py serves these exact bytes.
- Existing record: S16
- Status: DRAFT; reviewer: (empty)

### AU-02 GST on imported services and digital products
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/international-tax-for-business/gst-for-non-resident-businesses/gst-on-imported-services-and-digital-products
- Section: How Australian GST works; Sales to a business or consumer in Australia; Our compliance approach (file AU-02); Reverse charge GST on offshore goods and services purchases (file AU-02b)
- Governs: digital services, non-resident regime, reverse charge for GST-registered business customers
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-02 p.3 (How Australian GST works): "The GST rate in Australia is 10%, meaning GST is 1/11th of the amount you charge for sales connected with Australia." || AU-02 p.3 (How Australian GST works): "digital products, such as software or eBooks, to Australian consumers" || AU-02 p.14 (Sales to a business or consumer in Australia): "GST doesn't apply to sales made to Australian GST-registered businesses that are buying for business use." || AU-02 p.5 (Identifying GST-registered business customers): "Ensure your customers are Australian GST-registered businesses by:" || AU-02 p.34 (Our compliance approach): "You don’t have to apply GST to these sales if the customer is a GST-registered Australian business and they have given you their Australian business number (ABN) and a statement that they are registered for Australian GST." || AU-02b p.32 (Reverse charge GST on offshore goods and services purchases): "The amount of the reverse-charged GST is 10% of the price of the purchase." || AU-02b p.33 (Reverse charge rules): "In these circumstances you are liable to pay the GST, even though you are the purchaser and even if the seller would not be required to pay GST on the sale." || AU-02b p.33 (Conditions of the purchase): "your purchase is partly of a private or domestic nature or relates partly or solely to making input taxed supplies" || File: AU-02_GST-for-non-resident-businesses-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-f0676a52-df3e-4d50-a25e-940c2103c562 || Retrieved (UTC): 2026-12-28T04:11:40Z || Size: 1232101 bytes || SHA-256: 978be6353bcec20348a1b9469087a465fbd0d48153eff9eb286ffae01ba9e0de (matches MANIFEST_AU.csv) || File: AU-02b_International-transactions-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-5cfa3e60-d95b-41aa-9be1-cea62009de33 || Retrieved (UTC): 2026-12-28T04:11:48Z || Size: 1534962 bytes || SHA-256: fa85a570214cf78de2a71c58e070f9b11c126e00454876e3bffb997c682a54dd (matches MANIFEST_AU.csv) || URL corrected 28 Dec 2026: the earlier register URL returned HTTP 404. The reverse-charge page for Australian business buyers is in the 'International transactions' topic (file AU-02b): https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/in-detail/rules-for-specific-transactions/international-transactions/australian-business-importing-goods-and-services
- Status: DRAFT; reviewer: (empty)

### AU-03 Tax invoices
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/tax-invoices
- Section: When and how to issue tax invoices; What your tax invoice needs to include
- Governs: invoice fields
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-03 p.2 (When and how to issue tax invoices): "If a customer asks for a tax invoice, you must provide one within 28 days, unless it is for a sale of $82.50 (including GST) or less." || AU-03 p.2 (When and how to issue tax invoices): "A tax invoice doesn't need to be issued in paper form." || AU-03 p.3 (What your tax invoice needs to include): "Tax invoices for taxable sales of less than $1,000 must include enough information to clearly determine the following 7 details:" || AU-03 p.3 (What your tax invoice needs to include): "1. Document is intended to be a tax invoice. 2. Seller's identity. 3. Seller's Australian business number (ABN). 4. Date the invoice was issued." || AU-03 p.4 (What your tax invoice needs to include): "5. Brief description of the items sold, including the quantity (if applicable) and the price. 6. GST amount (if any) payable – this can be shown separately or, if the GST amount is exactly one-eleventh of the total price, as a statement which says 'Total price includes GST'. 7. Extent to which each sale on the invoice is a taxable sale." || AU-03 p.4 (What your tax invoice needs to include): "Tax invoices for sales of $1,000 or more also need to show the buyer's identity or ABN." || File: AU-03_Tax-invoices-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-7cb16aa7-b21a-49f0-9234-b5309e6ea1f4 || Retrieved (UTC): 2026-12-28T04:08:21Z || Size: 312130 bytes || SHA-256: b249bf71e810c2db36b3befe4057c99c73e69b5afd086487804e87337fb4f961 (matches MANIFEST_AU.csv)
- Status: DRAFT; reviewer: (empty)

### AU-04 Registering for GST
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/registering-for-gst
- Section: Registering for GST (in the GST whole-topic file, S16)
- Governs: registration threshold
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: S16 p.5 (Registering for GST): "when your business or enterprise has a GST turnover (gross income from all businesses minus GST) of $75,000 or more (the GST threshold)." || S16 p.5 (Registering for GST): "if your non-profit organisation has a GST turnover of $150,000 per year or more" || S16 p.4 (Registering for GST): "Once you are required to register for GST, you need to do so within 21 days." || S16 p.4 (Registering for GST): "Before you register, you need to have an Australian business number (ABN)." || File: S16_GST-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-1e92db95-a75c-4f4e-a3d4-39f43b1a3b25 || Retrieved (UTC): 2026-12-28T04:11:48Z || Size: 2136285 bytes || SHA-256: 89d7ef477eac953a168d923d830ce3171c942056e2b821ba39493a792f3843e7 (matches MANIFEST_AU.csv) || Quoted from the S16 file (the GST whole-topic PDF contains this page).
- Status: DRAFT; reviewer: (empty)

### AU-05 GST-free exports and supplies for use outside Australia
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/international-tax-for-business/australians-doing-business-overseas/exports-and-gst
- Section: Exports and GST: Exports of services and other exports; When services are used outside / in Australia
- Governs: GST-free export of services
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-05 p.9 (Exports and GST): "Exports of goods and services from Australia are generally GST-free." || AU-05 p.10 (Exports of services and other exports): "A supply of a service is GST-free if the: recipient of the service is outside Australia, and use of the service is outside of Australia." || AU-05 p.11 (When services are used outside Australia): "The supply of service is GST-free if the supply is used or enjoyed outside Australia or the supply is made to a non-resident who is not in Australia when the supply is made." || AU-05 p.11 (When services are used in Australia): "The supply of service is not GST-free if the service is provided in Australia even if the recipient is not in Australia." || AU-05 p.11 (Example: payments from overseas social media platforms): "If she can't obtain the location of each subscriber, all her sales will be taxable." || File: AU-05_Australians-doing-business-overseas-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-3849cd8f-199f-491f-aa80-5550104dd938 || Retrieved (UTC): 2026-12-28T04:11:48Z || Size: 526675 bytes || SHA-256: 45ac7c1e2e940a3485156c64016742c27f33de1b5289394b0ffd00ec39a8b972 (matches MANIFEST_AU.csv) || URL corrected 28 Dec 2026 (earlier URL: HTTP 404). The page's two summaries differ ('and' on p.10, 'or' on p.11); the law is GST Act s 38-190 items 2 and 3 (AU-10a Vol 1 pp.160-162).
- Status: DRAFT; reviewer: (empty)

### AU-06 GST rounding
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/tax-invoices/when-and-how-to-issue-tax-invoices
- Section: When and how to issue tax invoices: Rounding of GST (in the Tax invoices whole-topic file, AU-03)
- Governs: rounding
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-03 p.2 (Rounding of GST): "Where an amount of GST includes a fraction of a cent, special rounding rules apply." || AU-03 p.2 (Rounding of GST): "Where there is only one taxable sale on a tax invoice, the amount of GST should be rounded to the nearest cent (rounding 0.5 cents upwards)." || AU-03 p.3 (Rounding of GST): "Where there is more than one taxable sale on a tax invoice, there are 2 rules known as the total invoice rule and the taxable supply rule." || AU-03 p.3 (Rounding of GST): "Total invoice rule – total and then round GST for each taxable sale to the nearest cent (rounding 0.5 cents upwards)." || AU-03 p.3 (Rounding of GST): "Or if all taxable sales on a tax invoice include an amount of GST exactly 1/11 of the price, add up the GST-exclusive value of each taxable sale, calculate GST on that amount and then round to the nearest cent (rounding 0.5 cents upwards)." || AU-03 p.3 (Rounding of GST): "Taxable sale rule – work out the amount of GST for each individual taxable sale. Where the unrounded amount of GST has more decimal places than your accounting system can record, round up or down as appropriate. Then add the individual amounts and round this total to the nearest cent (rounding 0.5 cents upwards)." || AU-03 p.3 (Rounding of GST): "You and your customers don't need to use the same rounding rules." || File: AU-03_Tax-invoices-topic_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: https://www.ato.gov.au/api/public/content/0-7cb16aa7-b21a-49f0-9234-b5309e6ea1f4 || Retrieved (UTC): 2026-12-28T04:08:21Z || Size: 312130 bytes || SHA-256: b249bf71e810c2db36b3befe4057c99c73e69b5afd086487804e87337fb4f961 (matches MANIFEST_AU.csv) || URL corrected 28 Dec 2026: there is no separate rounding page (earlier guessed URL: HTTP 404); the rules are a section of 'When and how to issue tax invoices'.
- Status: DRAFT; reviewer: (empty)

### AU-07 GSTR 2001/2 Goods and Services Tax: foreign exchange conversions
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/law/view/document?DocID=GST/GSTR20012/NAT/ATO/00001&PiT=99991231235958
- Section: GSTR 2001/2 paras 11, 20-23, 29, 32, 41-43, 60
- Governs: FX
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-07 p.1 (cover sheet): "This is a consolidated version of the ruling which was published on 4 October 2017" || AU-07 p.2 (ruling page 1): "Page status: legally binding" || AU-07 p.4 (para 11): "Subsection 9-85(1) provides that the value of a taxable supply is to be expressed in Australian currency for the purposes of the GST Act." || AU-07 p.5 (para 20): "The particular exchange rate that you choose may be an agreed rate or may come from one of the following sources:" || AU-07 p.5 (para 20): "a foreign exchange organisation (for example, a commercial bank); or" || AU-07 p.5 (para 20): "the Reserve Bank of Australia (RBA)." || AU-07 p.6 (para 22): "You can choose the RBA rate on your conversion day, or the RBA rate on the day prior to your conversion day." || AU-07 p.6 (para 23): "Whichever foreign exchange rate you choose you should use it consistently for GST purposes." || AU-07 p.7 (para 29): "When you account for GST on a basis other than cash, the conversion day is the first of:" || AU-07 p.7 (para 29): "the day on which any of the consideration is received for the supply (the receipt date); or" || AU-07 p.7 (para 29): "the transaction date / the invoice date (whichever you have chosen)." || AU-07 p.8 (para 32): "If you account for GST on a cash basis, you can choose one of the following as your conversion day:" || AU-07 p.10 (para 41): "includes the GST payable in Australian currency; or" || AU-07 p.10 (para 41): "includes the GST payable in foreign currency and provides sufficient information to the recipient to work out the GST payable on the supply in Australian currency." || AU-07 p.11 (para 43): "The GST is calculated in Australian currency at the exchange rate published by the RBA at 4.00pm Australian Eastern Time on the business day prior to the date of this tax invoice." || AU-07 p.14 (para 60): "The exchange rate you should use for this conversion is the rate (where available) you used when you worked out the GST payable for the supply (the original conversion day)." || File: AU-07_GSTR-2001-2-foreign-exchange-conversions_2026-12-28.pdf (kept in git-ignored specs/originals/, never committed) || Download: the ruling page's authorised PDF link (exact URL in MANIFEST_AU.csv) || Retrieved (UTC): 2026-12-28T04:10:06Z || Size: 592547 bytes || SHA-256: 47e364dc7bd6529760b748f20c2c8bf5506a57d7b8e019ccf32d40561ec70813 (matches MANIFEST_AU.csv) || Source changed 28 Dec 2026: the earlier guessed URL (HTTP 404) is replaced by the ATO public ruling on foreign currency, saved as the ATO's authorised consolidated PDF. PDF page numbers are used; ruling page = PDF page minus 1.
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
- Section: ss 1-2, 9-70, 9-85, 9-90, 29-70, 38-190, 84-10, 195-1
- Governs: rate, invoices, exports, FX, reverse charge
- Effective date: Vol 1 p.25: "Compilation No. 96 Compilation date: 01/01/2026"
- Retrieved: 2026-12-23 (ORIGINAL_PDF)
- Facts / what to fetch: s 9-70 (Vol 1 p.56): "The amount of GST on a *taxable supply is 10% of the *value of the taxable supply." || s 1-2 (Vol 1 p.31): "This Act commences on 1 July 2000." || s 29-70(1)(c) (Vol 1 p.116): "(i) the supplier's identity and the supplier's *ABN; (ii) if the total *price of the supply or supplies is at least $1,000 or such higher amount as the regulations specify ... the recipient's identity or the recipient's A[BN]" || s 9-85(1) (Vol 1 p.59): "For the purposes of this Act, the *value of a *taxable supply is to be expressed in Australian currency." || s 38-190(1) (Vol 1 p.160): "The third column of this table sets out supplies that are GST-free (except to the extent that they are supplies of goods or *real property)" || s 84-10(1) (Vol 1 p.369): "The GST on a supply that is a *taxable supply because of section 84-5: (a) is payable by the *recipient of the supply; and (b) is not payable by the supplier." || s 9-90(1) (Vol 1 p.59): "(1) If the amount of GST on a *taxable supply that is the only taxable supply recorded on a particular *invoice would, apart from this section, be an amount that includes a fraction of a cent, the amount of GST is rounded to the nearest cent (rounding 0.5 cents upwards)." || s 9-90(2)(a) (Vol 1 p.59): "(i) working out the GST on each of the supplies (without rounding the amounts to the nearest cent); and (ii) adding the amounts together and, if the total is an amount that includes a fraction of a cent, rounding it to the nearest cent (rounding 0.5 cents upwards)" || s 195-1 (Vol 2 p.210): "indirect tax zone means Australia (within the meaning of the *ITAA 1997), but does not include any of the following:" || s 195-1 (Vol 2 p.210): "(a) the external Territories; (b) an offshore area for the purpose of the Offshore Petroleum and Greenhouse Gas Storage Act 2006; other than an installation (within the meaning of the Customs Act 1901) that is deemed by section 5C of the Customs Act 1901 to be part of Australia and that is located in an offshore area." || Volume 2 (file AU-10b) holds the later Chapters and the Dictionary.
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


### AU-18 Postcode search: 2899, 6798, 6799
- Authority: Australia Post
- URL: https://auspost.com.au/postcode/2899
- Section: postcode pages 2899, 6798 and 6799
- Governs: recognising an external-territory address only; never a tax value
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: AU-18a p.1: "2899 NORFOLK ISLAND, NSW" || AU-18b p.1: "6798 CHRISTMAS ISLAND, WA" || AU-18c p.1: "6799 HOME ISLAND COCOS (KEELING) ISLANDS, WA" || AU-18c p.1: "6799 WEST ISLAND COCOS (KEELING) ISLANDS, WA"
- Status: DRAFT; reviewer: (empty)

### AU-19 A New Tax System (Goods and Services Tax) Adjustment Note Information Requirements Determination 2022 (F2022L01272)
- Authority: Commonwealth of Australia (Federal Register of Legislation)
- URL: https://www.legislation.gov.au/F2022L01272/asmade/2022-09-29/text/original/pdf
- Section: ss 3, 4(1), 4(3), 4(4), 6
- Governs: what an adjustment note must contain (GST Act s 29-75(1)(c))
- Effective date: p.1: "This determination commences on the day after it is registered on the Federal Register of Legislation." and "F2022L01272 registered 29/09/2022"
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: s 4(1)(a) (p.2): "an indication that the document is intended to be an adjustment note and the effect, whether positive or negative, of the adjustment" || s 4(1)(b) (p.2): "the identity, including the ABN, of the supplier or the supplier's agent" || s 4(1)(c)(i) (p.2): "relates to a tax invoice showing the total price for the supply or supplies is at least $1,000" || s 4(1)(d) (p.2): "the issue date of the adjustment note" || s 4(1)(e) (p.2): "a brief explanation of the reason for the adjustment" || s 4(1)(f) (p.2): "the amount of the adjustment to the GST payable" || s 4(1)(g) (p.2): "if there is a difference between the price of the supply before the adjustment event and the price of the supply after the adjustment event" || s 4(4)(b) (p.3): "all the required information can be clearly ascertained from other documents given by the entity to the other entity"
- Status: DRAFT; reviewer: (empty)

### AU-20 Australia's territories
- Authority: Commonwealth of Australia (Federal Register of Legislation)
- URL: https://www.legislation.gov.au/help-and-resources/understanding-legislation/territories
- Section: whole page
- Governs: which territories are external (GST Act s 195-1, indirect tax zone)
- Effective date: EMPTY
- Retrieved: 2026-12-28 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "external territories - that is, all territories except the ACT, the NT and Jervis Bay Territory" || p.1 headings: "Ashmore and Cartier Islands", "Australian Antarctic Territory" || p.2 headings: "Christmas Island", "Cocos (Keeling) Islands", "Coral Sea Islands", "Heard Island and McDonald Islands" || p.3 heading: "Norfolk Island"
- Status: DRAFT; reviewer: (empty)

### AU-21 LCR 2016/1 GST and carrying on an enterprise in the indirect tax zone (Australia)
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/law/view/document?DocID=COG/LCR20161/NAT/ATO/00001&PiT=99991231235958
- Section: LCR 2016/1 paras 11A, 24, 26, 27, 74
- Governs: external territories and the indirect tax zone (AU-05 p.9 points to it)
- Effective date: p.4 (para 11A): "This Ruling is a public ruling with effect from 5 May 2016"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: AU-21 p.1 (cover sheet): "This is a consolidated version of the ruling which was published on 19 November 2025" || AU-21 p.2 (header): "Status: legally binding" || AU-21 p.6 (para 24): "A non-resident entity that locates its employees, officers or agents outside Australia does not have a GST enterprise presence." || AU-21 p.6 (para 26): "The 'indirect tax zone' includes all land territory of Australia (except external Territories), the coastal sea and the installations described in section 5C of the Customs Act 1901." || AU-21 p.6 (para 27): "The external Territories that are not in the 'indirect tax zone' are: Christmas Island Cocos (Keeling) Islands Territory of Ashmore and Cartier Islands Norfolk Island Heard Island, and McDonald Islands." || AU-21 p.12 (para 74): "a supplier is required to register if its annualised GST turnover equals, or exceeds, A$75,000 or A$150,000 for non-profit bodies."
- Status: DRAFT; reviewer: (empty)

### AU-22 GSTR 2013/1 Goods and services tax: tax invoices
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/law/view/document?DocID=GST/GSTR20131/NAT/ATO/00001&PiT=99991231235958
- Section: GSTR 2013/1 paras 7, 8, 12, 13, 18, 20, 21, 28, 34, 36, 43, 45, 55, 59, 72
- Governs: the "approved form" of a tax invoice
- Effective date: p.15 (para 59): "This Ruling applies on and from 1 July 2010."
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: AU-22 p.1 (cover sheet): "This is a consolidated version of the ruling which was published on 3 April 2019" || AU-22 p.2 (header): "Page status: legally binding" || AU-22 p.4 (para 7): "A document is in the approved form for a tax invoice if it includes the information required by subsection 29-70(1) and otherwise meets the requirements of that subsection." || AU-22 p.4 (para 7): "This is subject to subsections 48-57(1) and 54-50(1) in relation to GST groups and GST branches respectively." || AU-22 p.4 (footnote 5): "This Ruling constitutes approval in writing by the Commissioner under subsection 388-50(1) of Schedule 1 to the Taxation Administration Act 1953 (TAA 1953) for such documents to be in an approved form for tax invoices." || AU-22 p.4 (para 8): "provide additional approved form requirements for tax invoices where the consideration for the taxable supply is expressed in a foreign currency, or in barter credits, respectively." || AU-22 p.5 (para 12): "A document in electronic form that meets the requirements of subsection 29-70(1) (and if applicable, subsections 48-57(1) and 54-50(1)), will be in the approved form for a tax invoice." || AU-22 p.5 (para 13): "This means that the information does not have to be specifically stated or in a particular format." || AU-22 p.6 (para 18): "This requirement may be satisfied by including the words 'Tax Invoice'" || AU-22 p.6 (para 20): "A tax invoice cannot include words that indicate that the price of what is supplied is inclusive of GST to the extent the supply is not a taxable supply." || AU-22 p.6 (para 20): "a supplier may issue a document headed 'tax invoice' for a supply that is not a taxable supply if it shows that the price of the supply does not include GST." || AU-22 p.6 (para 21): "Information sufficient to identify the supplier or recipient includes, but is not limited to, the legal name of the entity or the registered business name." || AU-22 p.8 (para 28): "A tax invoice must contain sufficient information to identify the thing or things supplied, including the quantity supplied." || AU-22 p.9 (para 34): "As long as a document meets the requirements of subsections 29-70(1), 48-57(1) and 54-50(1), it will be a tax invoice regardless of how it is structured." || AU-22 p.9 (para 36): "showing the amount of GST payable for each taxable supply" || AU-22 p.12 (para 43): "if it contains a transposition error in the ABN then the ABN is missing information as the document does not contain the correct ABN." || AU-22 p.12 (para 45): "A part number or code may not be sufficient to identify what has been supplied and a document that purports to identify what is supplied in that way is not a tax invoice." || AU-22 p.14 (para 55): "When the supplier becomes aware the document issued does not meet the requirements for a tax invoice they can cancel and reissue the document for the supply." || AU-22 p.19 (para 72, not binding): "the identity or ABN of the recipient if the total price of the supply or supplies is at least $1,000" || AU-22 p.19 (para 72, not binding): "it sets out the GST branch registration number of the GST branch (if applicable) (subsection 54-50(1))."
- Status: DRAFT; reviewer: (empty)

### AU-23 GSTR 2013/2 Goods and services tax: adjustment notes
- Authority: Australian Taxation Office
- URL: https://www.ato.gov.au/law/view/document?DocID=GST/GSTR20132/NAT/ATO/00001&PiT=99991231235958
- Section: GSTR 2013/2 paras 8, 19-21, 23, 25, 31, 33, 41, 60, 68
- Governs: the "approved form" of an adjustment note
- Effective date: p.14 (para 60): "This Ruling applies on and from its date of issue."
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: AU-23 p.1 (cover sheet): "This is a consolidated version of the ruling which was published on 3 April 2019" || AU-23 p.2 (header): "Status: legally binding" || AU-23 p.4 (para 8): "The supplier must issue an adjustment note within 28 days of the earlier of:" || AU-23 p.4 (para 8): "becoming aware of the adjustment (where the supplier issued, or was requested to issue, a tax invoice)." || AU-23 p.7 (para 19): "There is no adjustment where an adjustment event occurs in the same tax period as the GST or input tax credit is attributable." || AU-23 p.8 (para 20): "A document is in the approved form for an adjustment note if it includes the information required by subsection 29-75(1), including the additional information requirements which the Commissioner has determined in the legislative instrument, and if applicable section 54-50 (which is about GST branches)." || AU-23 p.8 (footnote 19): "The Commissioner has determined the other information that an adjustment note must contain in A New Tax System (Goods and Services Tax) Adjustment Note Information Requirements Determination 2012." || AU-23 p.8 (footnote 20): "This Ruling constitutes approval in writing by the Commissioner under subsection 388-50(1) of Schedule 1 to the Taxation Administration Act 1953 (TAA 1953) for such documents to be in an approved form for adjustment notes." || AU-23 p.8 (para 21): "provides additional approved form requirements for adjustment notes where the consideration for the taxable supply is expressed in a foreign currency." || AU-23 p.8 (para 23): "A document in electronic form that meets the requirements of subsections 29-75(1) and 54-50(1) (if applicable) will be in the approved form for an adjustment note." || AU-23 p.9 (para 25): "This means that the information does not have to be specifically stated or in a particular format." || AU-23 p.10 (para 31): "This requirement may be satisfied by including the words 'Adjustment Note'" || AU-23 p.10 (para 33): "making it clear if the adjustment to the price is a debit or credit amount for the supplier or the recipient, or a positive or negative amount for the supplier or the recipient." || AU-23 p.11 (para 41): "the adjustment note may show the difference in the price by the inclusion of any two of the following three amounts as follows." || AU-23 p.16 (para 68, not binding): "There is no particular form that an adjustment note needs to be in" || Note (Tax Lead, 29 Dec 2026): this ruling still refers to the 2012 determination. Follow the 2022 determination, AU-19, which is in force.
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

### IN-01 Central Goods and Services Tax Act, 2017 and Integrated Goods and Services Tax Act, 2017, with amending Acts
- Authority: Government of India (CBIC tax portal; India Code)
- URL: https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/acts/2017_CGST_act/documents/Central_Goods_and_Services_Tax_Act__2017_28-September-2022.pdf
- Section: CGST s 31(2); IGST ss 2(6), 12, 13, 16; Finance Act 2023 ss 160-162; IGST (Amendment) Act 2023; Finance Act 2026 s 157
- Governs: legal basis for India GST; place of supply; export of services
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-01a p.1 (cover): "Enactment Date: 12-April-2017 | Last Updated: 28-September-2022" || IN-01g p.1 (cover): "Enactment Date: 12-April-2017 | Last Updated: 27-March-2020" || IN-01g p.3 (IGST s 2(6)): "means the supply of any service when,- ( i ) the supplier of service is located in India; (ii) the recipient of service is located outside India; (iii) the place of supply of service is outside India;" || IN-01g p.10 (IGST s 12(2)): "(a) made to a registered person shall be the location of such person;" || IN-01g p.12 (IGST s 13(2)): "The place of supply of services except the services specified in sub-sections (3) to (13) shall be the location of the recipient of services:" || IN-01d p.1 (Finance Act 2023 s 1(2)(b)): "sections 128 to 163 shall come into force on such date as the Central Government may, by notification in the Official Gazette, appoint." || IN-01d p.64 (Finance Act 2023 s 161): "the proviso shall be omitted." || IN-01e p.2 (IGST (Amendment) Act 2023 s 4): "In section 10 of the principal Act, in sub-section (1), after clause (c), the following clause shall be inserted, namely:" || IN-01f p.1 (Finance Act 2026 s 1(2)(b)): "sections 153 to 155 shall come into force on such date as the Central Government may, by notification in the Official Gazette, appoint." || IN-01f p.78 (Finance Act 2026 s 157): "sub-section (8), clause (b) shall be omitted." || The consolidated copies are older than the amending Acts, so read them together. Commencement: IN-24, IN-25 and IN-W08. || IN-01a p.13 (CGST s 2(103)): "'State' includes a Union territory with Legislature;" || IN-01a p.14 (CGST s 2(114)): "'Union territory' means the territory of- (a) the Andaman and Nicobar Islands; (b) Lakshadweep; (c) [Dadra and Nagar Haveli and Daman and Diu; (d) Ladakh;] (e) Chandigarh; and (f) Other territory." || IN-01a p.19 (CGST s 9(1)): "there shall be levied a tax called the central goods and services tax on all intra-State supplies of goods or services or both" || IN-01a p.119 (CGST s 170): "shall be rounded off to the nearest rupee" || IN-01g p.7 (IGST s 5(1)): "there shall be levied a tax called the integrated goods and services tax on all inter-State supplies of goods or services or both" || IN-01g p.8 (IGST s 8(2)): "supply of services where the location of the supplier and the place of supply of services are in the same State or same Union territory shall be treated as intra-State supply" || IN-01g p.10 (IGST s 12(2)(b)): "made to any person other than a registered person shall be,- (i) the location of the recipient where the address on record exists; and (ii) the location of the supplier of services in other cases."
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

### IN-W04 Generate IRN API, version 1.03: schema and validations
- Authority: National Informatics Centre (e-invoice system)
- URL: https://einv-apisandbox.nic.in/version1.03/generate-irn.html
- Section: Validations; HsnCd pattern
- Governs: what the e-invoice system accepts (web page, not a notification)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (exports) "In case of transaction of direct export, recipient GSTIN has to be URP and state code has to be 96, PIN code should be 999999, POS should be 96." || (exports) "In case of export transaction, IGST tax rate and value has to be passed." || (EXPWOP) "In case of EXPWOP and SEZWOP, Passed IGST Value of Item will not be validated even if actual tax rate is passed, if the passed value of IGST for that is ZERO." || (digits) "Each item needs to have valid HSN code with at least 4 digits. HSN Code should be valid as per the GST master." || (reverse charge) "RCM domestic and RCM import transactions are registered only by Recipient." || (version) "‘Version’ attribute in the Schema is mandatory and should be latest as per the latest notification. Presently it should be passed as ‘1.1’." || (GST rate) "In case of intra-state transaction, the sum of SGST and CGST tax rates should be entered as GST Rate." || (document number) "Document number should not be starting with 0, / and -. If so, then request is rejected." || (B2C) "the API interface should not request for IRN for these transactions" || (SEZ) "SEZWP is bifurcated into SEZ with payment authorized(SEZWPA) and SEZ with payment not authorized(SEZWPNA)."
- Status: DRAFT; reviewer: (empty)

### IN-W05 e-invoice API release notes
- Authority: National Informatics Centre (e-invoice system)
- URL: https://einv-apisandbox.nic.in/release-notes.html
- Section: entries of 24/08/2023, 20/05/2023, 16/10/2026 and 18/11/2026
- Governs: digits by turnover on e-invoices; 1 January 2027 changes (web page, not a notification)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (24/08/2023) "the tax payers, having Aggregate Annual Turn Over (AATO) above Rs 5 Crore, shall use atleast 6 digit HSN code in the e-Invoices and e-Waybills and other tax payers shall use atleast 4 digit HSN code in E-Invoices and E-Way Bills." || (20/05/2023) "Providing the country code has been made mandatory under category ‘EXPWP and EXPWOP export details" || (16/10/2026) "RCM invoices are registered by recipient only." || (18/11/2026) "is voluntary from 15th December 2026. It is mandatory from 1st January 2027." || (16/10/2026, SEZ) "The existing supply type code SEZWP is bifurcated into the following two supply type:" || (16/10/2026, SEZ advisory) "Advisory by GSTN : Awaited." || The page does not mention version 1.2.
- Status: DRAFT; reviewer: (empty)

### IN-W06 e-invoice master codes: State codes
- Authority: Goods and Services Tax Network / NIC (e-invoice portal)
- URL: https://einvoice1.gst.gov.in/Others/MasterCodes
- Section: State Codes
- Governs: place-of-supply code for exports (web page)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (State Codes) "96 OTHER COUNTRIES" || The same list also has 99 OTHER COUNTRIES; IN-W04 names 96 for exports.
- Status: DRAFT; reviewer: (empty)

### IN-W07 CGST rule 46, current text
- Authority: Central Board of Indirect Taxes and Customs (tax portal)
- URL: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter6/rule46_v1.00.html
- Section: rule 46 and its footnotes
- Governs: current invoice contents (web page; secondary copy)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (rule 46(f) proviso) "name of the state of the recipient and the same shall be deemed to be the address on record of the recipient" || (last footnote) "Substituted (w.e.f. 01.11.2024) vide Notification No. 20/2024-CT dated 08.10.2024." || The footnotes list no change after 20/2024-CT. Primary evidence: IN-25, IN-26, IN-27.
- Status: DRAFT; reviewer: (empty)

### IN-W08 IGST s 13, current text
- Authority: Central Board of Indirect Taxes and Customs (tax portal)
- URL: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_IGST_Act/active/chapterv/section13_v1.00.html
- Section: s 13 and its footnotes
- Governs: place of supply of cross-border services (web page; secondary copy)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (footnote 3) "Omitted by section 157 of The Finance Act, 2026 (No. 4) of 2026 with effect from 30.03.2026." || Supporting evidence only. Main evidence: IN-01f p.1, the Act's own commencement clause.
- Status: DRAFT; reviewer: (empty)

### IN-W09 Sample JSON files for RCMDOM and RCMIMP
- Authority: National Informatics Centre (e-invoice system)
- URL: https://einv-apisandbox.nic.in/downloads/RCMIMP.txt
- Section: Version; TranDtls
- Governs: which version NIC's own samples send (sample files, not a notification)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (VERIFIED)
- Facts / what to fetch: (RCMIMP.txt) ""Version": "1.1"" || (RCMDOM.txt) ""Version": "1.1"" || Both new supply types belong to form version 1.2 (IN-28), yet NIC's samples still send 1.1. RCMDOM.txt is at https://einv-apisandbox.nic.in/downloads/RCMDOM.txt.
- Status: DRAFT; reviewer: (empty)

### IN-04 Notification 11/2017-Central Tax (Rate), with amendments 05/2025, 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000997/ENG
- Section: Table serial 21 (heading 9983) and 22 (heading 9984)
- Governs: CGST rate on services
- Effective date: 15/2025-CTR (p.1): "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business services) (i) Selling of space for advertisement in print media. 2.5 - (ii) Other professional, technical and business services other than (i) above. 9 - 22 Heading 9984 Telecommunications, broadcasting and information supply services. 9" || 15/2025-CTR (p.5): "against serial number 21, in column (3),- (A) item (ia), and the corresponding entries relating thereto in columns (4) and (5) shall be omitted; (B) for item (ii), the following item shall be substituted:- '(ii) Other professional, technical and business services other than (i) above and serial number 38 below'" || 15/2025-CTR does not change column (4) (the rate) of serial 21 item (ii) or serial 22. 05/2025-CTR and 06/2026-CTR do not mention serial 21 or 22. || The base PDF is 11/2017 as issued on 28 June 2017. Amendments between 2017 and 2024 (which inserted serial 21 item (ia) and serial 38) are NOT in the originals. || IN-04 p.13 (Explanation (ii)): "in the annexed scheme of classification of services (Annexure)." || The Annexure is IN-29. || IN-04 p.14: "This notification shall come into force with effect from 1st day of July, 2017."
- Status: DRAFT; reviewer: (empty)

### IN-09 Notification 08/2017-Integrated Tax (Rate), with amendments 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001191/ENG
- Section: Table serial 21-22
- Governs: IGST rate on services
- Effective date: p.1 of 15/2025-ITR: in force "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business (i) Selling of space for advertisement in print media. 5 - (ii) Other professional, technical and business services other than (i) above. 18 -" || 15/2025-ITR amends serial 21 in the same way as 15/2025-CTR (description of item (ii) only). Intervening 2017-2024 amendments are NOT in the originals. || IN-09 p.9: "22 Heading 9984 Telecommunications, broadcasting and information supply services. 18" || IN-09 p.14: "This notification shall come into force with effect from 1st day of July, 2017."
- Status: DRAFT; reviewer: (empty)

### IN-10 Notification 11/2017-Union Territory Tax (Rate), with amendments 15/2025, 06/2026
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001366/ENG
- Section: Table serial 21-22
- Governs: UTGST rate on services
- Effective date: p.1 of 15/2025-UTR: in force "with effect from the 22nd day of September, 2025"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.9: "21 Heading 9983 (Other professional, technical and business services) (i) Selling of space for advertisement in print media. 2.5 - (ii) Other professional, technical and business services other than (i) above. 9 - 22 Heading 9984 Telecommunications, broadcasting and information supply services. 9" || IN-10 p.14: "This notification shall come into force with effect from 1st day of July, 2017."
- Status: DRAFT; reviewer: (empty)

### IN-11 Notification 78/2020-Central Tax (HSN digits on invoices)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000553/ENG
- Section: Table
- Governs: HSN/SAC digits on invoices
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "Aggregate Turnover in the preceding Financial Year ... Number of Digits of Harmonised System of Nomenclature Code (HSN Code) ... 1. Up to rupees five crores 4 2. more than rupees five crores 6" || p.1: "Provided that a registered person having aggregate turnover up to five crores rupees in the previous financial year may not mention the number of digits of HSN Code, as specified in the corresponding entry in column (3) of the [Table] ... in a tax invoice issued ... to unregistered persons" || The turnover test is the preceding financial year, not the e-invoice test (IN-05a).
- Status: DRAFT; reviewer: (empty)

### IN-05a Notification 13/2020-Central Tax (e-invoice), with amendment 70/2020
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000623/ENG
- Section: first paragraph
- Governs: who must e-invoice
- Effective date: EMPTY
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "hereby notifies registered person, other than those referred to in sub-rules (2), (3), (4) and (4A) of rule 54 of the said rules, whose aggregate turnover in a financial year exceeds one hundred crore rupees" || p.1 (13/2020-CT, rest of the condition): "whose aggregate turnover in a financial year exceeds one hundred crore rupees, as a class of registered person who shall prepare invoice and other prescribed documents, in terms of sub-rule (4) of rule 48 of the said rules" || 70/2020-CT p.1 (i): "for the words 'a financial year', the words and figures 'any preceding financial year from 2017-18 onwards' shall be substituted;" || Scope wording replaced by 04/2026 (IN-05c): "in respect of supply of goods or services or both to a registered person or for exports"
- Status: DRAFT; reviewer: (empty)

### IN-05b Notification 10/2023-Central Tax (e-invoice threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1009732/ENG
- Section: first paragraph of 13/2020
- Governs: e-invoice turnover threshold
- Effective date: p.1: "with effect from the 1st day of August, 2023"
- Retrieved: 2026-12-22 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of August, 2023, for the words 'ten crore rupees', the words 'five crore rupees' shall be substituted." || Turnover wording it applies to (IN-05a, 13/2020-CT p.1 as amended by 70/2020-CT p.1): aggregate turnover in "any preceding financial year from 2017-18 onwards". The threshold history between them: IN-31 and IN-33 to IN-36.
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
- Facts / what to fetch: p.1: "for FORM GST INV-01, the following form shall be substituted, namely:- 'FORM GST INV - 1 (See Rule 48) Format/Schema for e-Invoice" || IN-15 p.1 (cardinality): "1..1: It means that reporting of item is mandatory but cannot be repeated." || Full field list: IN15_INV01_FIELD_LIST.csv (version 1.1). Version 1.2 applies from 1 January 2027: IN-28. || IN-15 p.14 (field A.1.2.16): "Amount of IGST payable per item (rounded off to 2 decimals)"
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

### IN-21 Central Goods and Services Tax Rules, 2017 (CBIC consolidated text to 26 December 2022)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-rule-msts/download/1000006
- Section: rules 46, 48, 54
- Governs: what a tax invoice must show; e-invoice power
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-21 p.1 (cover): "Issue Date: 19-June-2017 | Last Updated: 26-December-2022" || IN-21 p.43 (rule 46(g)): "(g) Harmonised System of Nomenclature code for goods or services;" || IN-21 p.43 (rule 46(s)): "a declaration as below, that invoice is not required to be issued in the manner specified under sub-rule (4) of rule 48 , in all cases where an invoice is issued, other than in the manner so specified under the said sub-rule (4) of rule 48 , by the taxpayer having aggregate turnover in any preceding financial year from 2017-18 onwards more than the aggregate turnover as notified under the said sub-rule (4) of rule 48" || IN-21 p.43 (words of the declaration): "I/We hereby declare that though our aggregate turnover in any preceding financial year from 2017-18 onwards is more than the aggregate turnover notified under sub-rule (4) of rule 48 , we are not required to prepare an invoice in terms of the provisions of the said sub-rule." || IN-21 p.49 (rule 54): "(2) Where the supplier of taxable service is an insurer or a banking company or a financial institution, including a non-banking financial company" || IN-21 p.49 (rule 54): "(3) Where the supplier of taxable service is a goods transport agency supplying services in relation to transportation of goods by road in a goods carriage" || IN-21 p.49 (rule 54): "(4) Where the supplier of taxable service is supplying passenger transportation service" || IN-21 p.49 (rule 54): "A registered person supplying services by way of admission to exhibition of cinematograph films in multiplex screens" || IN-21 p.44 (rule 46 export proviso): "Provided also that in the case of the export of goods or services, the invoice shall carry an endorsement" || Amended since: rule 46 by IN-25, IN-26 and IN-27; FORM GST INV-01 by IN-28. Current rule 46 text: IN-W07.
- Status: DRAFT; reviewer: (empty)

### IN-22 Export e-invoice fields (FORM GST INV-01 and CGST rule 46)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000574/ENG
- Section: INV-01 fields 1.2, 5.3, 5.4, 5.9, 5.10, A.1.2.16; rule 46 export proviso
- Governs: fields and endorsement for an export (question D1)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-15 p.2 (field 1.2): "EXPWP: Export with Payment EXPWOP: Export without Payment" || IN-15 p.6 (field 5.3): "URP: In case of exports or if supplies are made to unregistered persons" || IN-15 p.6 (field 5.4): "Code/State Code of Place of Supply as per GST System." || IN-15 p.7 (field 5.9): "In case of export, Pincode need not be mentioned." || IN-15 p.7 (field 5.10): "Code of country of export as per ISO 3166-1 alpha-2 / Indian Customs EDI system." || IN-21 p.44 (rule 46 export proviso): "SUPPLY MEANT FOR EXPORT/SUPPLY TO SEZ UNIT OR SEZ DEVELOPER FOR AUTHORISED OPERATIONS UNDER BOND OR LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX" || INV-01 does not define place-of-supply code 96 or the tax amounts for EXPWOP: see IN-W04 and IN-W06. Form changes from 1 January 2027: IN-28.
- Status: DRAFT; reviewer: (empty)

### IN-23 SAC digits by turnover: how the sources fit together
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000553/ENG
- Section: 78/2020-CT Table and proviso; 11/2017-CTR Explanation (ii); INV-01 field A.1.2.4
- Governs: 4-digit or 6-digit SAC (question D3)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-11 p.1 (Table): "Up to rupees five crores 4" || IN-11 p.1 (Table): "more than rupees five crores 6" || IN-04 p.13 (Explanation (ii)): "in the annexed scheme of classification of services (Annexure)." || IN-29 p.9 (Annexure serial 296): "Heading 9983" || IN-15 p.13 (field A.1.2.4): "String (Max length: 8)" || What the e-invoice system accepts: IN-W04 and IN-W05.
- Status: DRAFT; reviewer: (empty)

### IN-24 Notification 28/2023-Central Tax (commencement of Finance Act 2023 ss 137-162), Gazette copy
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://egazette.gov.in/WriteReadData/2023/247744.pdf
- Section: S.O. 3422(E)
- Governs: start date of Finance Act 2023 ss 160-162 (IGST changes)
- Effective date: p.2: "the 1st day of October, 2023, as the date on which the provisions of sections 137 to 162 (except sections 149 to 154) of the said Act shall come into force"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-24 p.2 (S.O. 3422(E)): "the 1st day of October, 2023, as the date on which the provisions of sections 137 to 162 (except sections 149 to 154) of the said Act shall come into force;"
- Status: DRAFT; reviewer: (empty)

### IN-25 Notifications 02/2023-Integrated Tax and 51/2023-Central Tax, Gazette copy of 29 September 2023
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://egazette.gov.in/WriteReadData/2023/249065.pdf
- Section: G.S.R. 708(E); G.S.R. 707(E) rule 5
- Governs: start date of the IGST (Amendment) Act 2023; rule 46(f) proviso
- Effective date: p.14: "appoints the 1st day of October, 2023, as the date on which the provisions of the said Act, shall come into force."
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-25 p.14 (02/2023-IT): "the Central Government hereby appoints the 1st day of October, 2023, as the date on which the provisions of the said Act, shall come into force." || IN-25 p.10 (51/2023-CT rule 5): "in rule 46, in clause (f), in the proviso, after the words “Provided that” the words “in cases involving supply of online money gaming or in cases” shall be inserted."
- Status: DRAFT; reviewer: (empty)

### IN-26 Notification 38/2023-Central Tax (rule 46(f) proviso: State name)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://gstcouncil.gov.in/sites/default/files/2024-05/gst-ct-38-2023.pdf
- Section: rule 8 of the amending rules
- Governs: what an invoice to an unregistered online-services customer must show
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-26 p.3 (amends rule 46(f)): "“name of the state of the recipient and the same shall be deemed to be the address on record of the recipient” shall be substituted;"
- Status: DRAFT; reviewer: (empty)

### IN-27 Notification 20/2024-Central Tax (rule 46 provisos)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://gstcouncil.gov.in/sites/default/files/2024-10/ct-20-2024.pdf
- Section: rule 3 of the amending rules
- Governs: rule 46 provisos
- Effective date: p.1: "in rule 46, with effect from 1st day of November, 2024"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-27 p.1 (amends rule 46): "in rule 46, with effect from 1st day of November, 2024,– (a) after clause (s), the second proviso shall be omitted;"
- Status: DRAFT; reviewer: (empty)

### IN-28 Notification 05/2026-Central Tax (FORM GST INV-01 version 1.2 from 1 January 2027)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://tutorial.gst.gov.in/einvoice/files/Notification_No._05_2026.pdf
- Section: para 67
- Governs: e-invoice form from 1 January 2027
- Effective date: p.98: "in FORM GST INV-01 with effect from 1st day of January, 2027"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-28 p.98 (para 67(i)): "for the words, brackets and figure “Schema (Version 1.1)”, the words, brackets and figure “Schema (Version 1.2)”;" || IN-28 p.98 (para 67(iii)): "SEZWPA: To SEZ with Payment for Authorised Operations SEZWPNA: To SEZ with Payment for Non-Authorised Operations RCMDOM: Domestic supply from unregistered person under RCM RCMIMP: Import of services" || IN-28 p.98 (para 67(ii)): "for the figure “1.1”, the figure “1.2” shall be substituted;" || IN-28 p.98 (para 67(iii)(A), allowed values): "B2B / B2C / SEZWP / SEZWOP / EXPWP / EXPWOP / DEXP / SEZWPA / SEZWPNA / RCMDOM / RCMIMP" || Para 67 changes the heading and rows 1.0 and 1.2 only. Our copy is marked "TO BE PUBLISHED IN THE GAZETTE OF INDIA" and has no G.S.R. number. NEEDS SOURCE: the Gazette copy.
- Status: DRAFT; reviewer: (empty)

### IN-29 Annexure to Notification 11/2017-Central Tax (Rate): Scheme of Classification of Services
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/hindi/pdf/central-tax-rate/Notification11-CGST-Annexure.pdf
- Section: whole Annexure
- Governs: what a service Heading, Group and 6-digit service code are
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: IN-29 p.1 (title): "Annexure: Scheme of Classification of Services" || IN-29 p.9 (serial 296): "296 Heading 9983 Other professional, technical and business services" || Checked by script: every Heading in the Annexure (31 different ones) is 99 plus two digits. As first issued; later changes to the Annexure were not checked.
- Status: DRAFT; reviewer: (empty)

### IN-30 Notification 14/2022-Central Tax (rule 46(s) declaration)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://gstcouncil.gov.in/sites/default/files/2024-05/14_2022_ct_eng_1.pdf
- Section: rule 4 of the amending rules
- Governs: declaration on invoices that are not e-invoiced
- Effective date: p.1: "Save as otherwise provided in these rules, they shall come into force on the date of their publication in the Official Gazette."
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1 (dated 5 July 2022): "in rule 46, after clause (r), the following clause shall be inserted" || Full text of clause (s): IN-21 p.43. This copy is "to be published", so it does not show the Gazette date.
- Status: DRAFT; reviewer: (empty)

### IN-31 Notification 61/2020-Central Tax (SEZ units exempt from e-invoicing)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://gstcouncil.gov.in/sites/default/files/2024-05/notfctn-61-central-tax-english-2020.pdf
- Section: first paragraph of 13/2020-CT
- Governs: who is exempt from e-invoicing
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "before the words “those referred to in sub-rules”, the words “a Special Economic Zone unit and” shall be inserted;" || p.1: "for the words “one hundred crore rupees”, the words “five hundred crore rupees” shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-32 Notification 23/2021-Central Tax (government departments and local authorities exempt from e-invoicing)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://tutorial.gst.gov.in/einvoice/files/Notification_No._23_2021.pdf
- Section: first paragraph of 13/2020-CT
- Governs: who is exempt from e-invoicing
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "after the words “notifies registered person, other than”, the words “a government department, a local authority,” shall be inserted."
- Status: DRAFT; reviewer: (empty)

### IN-33 Notification 88/2020-Central Tax (threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://gstcouncil.gov.in/sites/default/files/2024-05/notfctn-88-central-tax-english-2020.pdf
- Section: first paragraph of 13/2020-CT
- Governs: e-invoice turnover threshold (history)
- Effective date: p.1: "with effect from the 1st day of January, 2021"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of January, 2021, for the words “five hundred crore rupees”, the words “one hundred crore rupees” shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-34 Notification 05/2021-Central Tax (threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/central-tax/notfctn-05-central-tax-english-2021.pdf
- Section: first paragraph of 13/2020-CT
- Governs: e-invoice turnover threshold (history)
- Effective date: p.1: "with effect from the 1st day of April, 2021"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of April, 2021, for the words “one hundred crore rupees”, the words “fifty crore rupees” shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-35 Notification 01/2022-Central Tax (threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/central-tax/notfctn-01-2022-English.pdf
- Section: first paragraph of 13/2020-CT
- Governs: e-invoice turnover threshold (history)
- Effective date: p.1: "with effect from the 1st day of April, 2022"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of April, 2022, for the words “fifty crore rupees”, the words “twenty crore rupees” shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-36 Notification 17/2022-Central Tax (threshold)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://tutorial.gst.gov.in/einvoice/files/Notification_No._17_2022.pdf
- Section: first paragraph of 13/2020-CT
- Governs: e-invoice turnover threshold (history)
- Effective date: p.1: "with effect from the 1st day of October, 2022"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "with effect from the 1st day of October, 2022, for the words “twenty crore rupees”, the words “ten crore rupees” shall be substituted."
- Status: DRAFT; reviewer: (empty)

### IN-37 Circular 186/18/2022-GST (e-invoice exemption covers the whole entity)
- Authority: Government of India, Ministry of Finance (CBIC)
- URL: https://cbic-gst.gov.in/pdf/circular-186.pdf
- Section: Table, serial 3
- Governs: how far the e-invoice exemption reaches
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.3: "It is hereby clarified that the said exemption from generation of e-invoices is for the entity as a whole and is not restricted by the nature of supply being made by the said entity."
- Status: DRAFT; reviewer: (empty)

### IN-38 GST portal manual: e-Invoice Exemption Declaration
- Authority: Goods and Services Tax Network (GST portal)
- URL: https://tutorial.gst.gov.in/einvoice/files/Manual_on_e-invocie_exemption.pdf
- Section: para 3
- Governs: list of exempt categories (guidance; support only)
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "the following entities/ sectors of taxpayers are exempted from the mandate of e-Invoicing" || Supporting evidence only. The categories come from IN-05a, IN-31, IN-32 and rule 54 (IN-21 p.49).
- Status: DRAFT; reviewer: (empty)

### IN-39 GSTN advisory of 17 November 2026: e-invoicing for RCMDOM and RCMIMP from 1 January 2027
- Authority: Goods and Services Tax Network (GST portal)
- URL: https://einv-apisandbox.nic.in/downloads/RCM%20Advisory%2001012027.pdf
- Section: introduction; points 1 to 4
- Governs: start of the new recipient-side supply types; confirms the schema change was notified by 05/2026-CT
- Effective date: p.1: "mandatory e-Invoicing for these two supply types would take effect from 1 January 2027 only"
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "The corresponding amendments to the CGST Rules and e-Invoice schema have also been notified vide Notification No. 05/2026-Central Tax dated 26 October 2026." || p.1: "the system will accept documents dated 15 December 2026 or later, for IRN generation in the production environment." || NOT FOUND IN SOURCES: this advisory does not name version 1.2, SEZWPA or SEZWPNA. An advisory is guidance, not a notification.
- Status: DRAFT; reviewer: (empty)

### IN-40 GSTN advisory of 16 October 2026: e-invoicing for recipient-generated self-invoices (RCMDOM, RCMIMP)
- Authority: Goods and Services Tax Network (GST portal)
- URL: https://einv-apisandbox.nic.in/downloads/RCM%20Advisory.pdf
- Section: points 1 and 3
- Governs: who reports the new supply types
- Effective date: EMPTY
- Retrieved: 2026-12-29 (ORIGINAL_PDF)
- Facts / what to fetch: EMPTY effective date: no date is given here; IN-39 continues this advisory and gives it. || p.1 (RCMIMP): "Recipient generated self-invoices for import of services from suppliers located outside India, where the registered recipient is liable to pay tax under RCM." || p.1 (point 3): "Under the existing B2B e-Invoice framework, invoices are ordinarily reported by registered suppliers." || An advisory is guidance, not a notification.
- Status: DRAFT; reviewer: (empty)

### IN-41 Notification No. 11/2017-Central Tax (Rate), updated version as amended up to 1 April 2019
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://www.gstcouncil.gov.in/sites/default/files/2024-02/11-rate_notification-cgst-01.04.2019.pdf
- Section: Table serials 21 and 22, p.34
- Governs: CGST rate, history check
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "has no legal binding or force" (this copy is a convenience text; the Gazette has the force of law) || p.34, serial 21(ii): "Other professional, technical and business services other than (i) above [and serial number 38 below]", rate 9 || p.34, serial 22: "(i) Supply consisting only of e-book.", rate 2.5; "(ii) Telecommunications, broadcasting and information supply services other than (i) above.", rate 9 || p.34 (footnote 79): "Substituted vide notification No. 13/2018-Central Tax (Rate) dt 26.07.2018" || No later consolidated text was found on the CBIC or GST Council sites on 30 December 2026.
- Status: DRAFT; reviewer: (empty)

### IN-42 Notification No. 8/2017-Integrated Tax (Rate), updated version as amended up to 1 April 2019
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://www.gstcouncil.gov.in/sites/default/files/2024-02/8-rate_notification-igst-01.04.2019.pdf
- Section: Table serials 21 and 22, p.33 and p.34
- Governs: IGST rate, history check
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "has no legal binding or force" (this copy is a convenience text; the Gazette has the force of law) || p.33, serial 21(ii): "Other professional, technical and business services other than (i) above [and serial number 38 below]", rate 18 || p.34, serial 22(ii): "Telecommunications, broadcasting and information supply services other than (i) above.", rate 18 || p.34 (footnote 80): "Substituted vide notification No. 14/2018- Integrated Tax (Rate) dt 26.07.2018" || The later amendments are in IN-45.
- Status: DRAFT; reviewer: (empty)

### IN-43 Notification No. 11/2017-Union Territory Tax (Rate), updated version as amended up to 25 January 2018
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://www.gstcouncil.gov.in/sites/default/files/2024-02/consolidated_notification_ugst_11.pdf
- Section: Table serials 21 and 22, p.21
- Governs: UTGST rate, history check
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: p.1: "has no legal binding or force" (this copy is a convenience text; the Gazette has the force of law) || p.21, serial 21(ii): "Other professional, technical and business services other than (i) above.", rate 9 || p.21, serial 22: "Telecommunications, broadcasting and information supply services.", rate 9 || Older than the change of serial 22 in July 2018. The later amendments are in IN-46.
- Status: DRAFT; reviewer: (empty)

### IN-44 Amendments to 11/2017-Central Tax (Rate) from July 2018 to October 2024 (19 notifications)
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://www.gstcouncil.gov.in/sites/default/files/2024-05/download_2024-05-17t160210.063.pdf
- Section: serials 21 and 22; the note at the end of each
- Governs: CGST rate: shows which amendments touch serials 21 and 22
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: IN-44a p.3 (13/2018), for serial 22: "Supply consisting only of e-book", then item (ii) for the rest || IN-44b p.2 (27/2018), in serial 21(ii): "and serial number 38 below" || IN-44e p.3 (20/2019), new item 21(ia): "exploration, mining or drilling of petroleum crude or natural gas or both", omitted again by 15/2025 (IN-04-amend-2 p.5) || None of the others changes serial 21 or 22 || Order: 13/2018, 17/2018, 27/2018, 30/2018, 03/2019 and on to 07/2024; IN-04-amend-1, 2 and 3 continue it to 06/2026. Each names the one before it, except two pairs of the same date: 17/2018 names 1/2018, not 13/2018 (both 26 July 2018), and 30/2018 names 17/2018, not 27/2018 (both 31 December 2018). IN-44r p.1 (17/2018) changes serial 3 only: "against serial number 3, in column (3), in item (vi)" || IN-44s p.1 (30/2018) changes serial 9 only: "against serial number 9, in column (3), in item (vi)". 15/2021 and 22/2021 name the same one because 22/2021 supersedes 15/2021 || IN-44a p.3 (13/2018): "was last amended by notification No. 1/2018-Central Tax (Rate), dated the 25thJanuary" || IN-44b p.3 (27/2018): "was last amended by notification No. 17/2018-Central Tax (Rate), dated the 26th July" || IN-44c p.12 (03/2019): "was last amended by notification No. 30/2018-Central Tax (Rate)" || IN-44d p.1 (10/2019): "was last amended by notification No.3/2019-Central Tax (Rate), dated the 29th March" || IN-44e p.5 (20/2019): "was last amended by notification No. 10/2019-Central Tax (Rate), dated the 10th May" || IN-44f p.1 (26/2019): "was last amended by notification No. 20/2019-Central Tax (Rate)" || IN-44g p.1 (02/2020): "was last amended by notification No. 26/2019 - Central Tax (Rate)" || IN-44h p.2 (02/2021): "was last amended by notification No. 02/2020 - Central Tax (Rate), dated the 26th March" || IN-44i p.1 (04/2021): "was last amended by notification No. 02/2021 - Central Tax (Rate), dated the 2nd June" || IN-44j p.3 (06/2021): "was last amended by notification No. 04/2021 - Central Tax (Rate), dated the 14th June" || IN-44k p.2 (15/2021): "last amended by notification No. 06/2021 - Central Tax (Rate), dated the 30th September" || IN-44l p.1 (22/2021): "last amended by notification No. 06/2021 - Central Tax (Rate), dated the 30th September" || IN-44m p.8 (03/2022): "last amended vide notification no. 22/2021-Central Tax (Rate), dated the 31st December" || IN-44n p.1 (05/2023): "last amended vide notification number 03/2022-Central Tax (Rate), dated the 13th July" || IN-44o p.3 (06/2023): "last amended vide notification number 05/2023-Central Tax (Rate), dated the 9th May" || IN-44p p.2 (12/2023): "was last amended vide notification number 06/2023-Central Tax (Rate)" || IN-44q p.1 (07/2024): "last amended vide notification number 12/2023-Central Tax (Rate)"
- Status: DRAFT; reviewer: (empty)

### IN-45 Amendments to 8/2017-Integrated Tax (Rate), July 2018 to January 2025 (21 notifications)
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://cbic-gst.gov.in/pdf/integrated-tax-rate/notfctn-02-2021-igst-rate-english.pdf
- Section: serials 21 and 22; the note at the end of each
- Governs: IGST rate: part of the amendment chain
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: IN-45a to IN-45f: none changes serial 21 or 22 || IN-45a p.1 (02/2021): "last amended by Notification No. 02/2020" || IN-45b p.1 (04/2021): "last amended by Notification No. 02/2021" || IN-45c p.2 (06/2021): "last amended by notification No. 04/2021" || IN-45d p.1 (15/2021): "last amended by notification No. 06/2021" || IN-45e p.1 (22/2021): "last amended by notification No. 06/2021" || IN-45f p.8 (03/2022): "last amended vide notification no. 22/2021" || IN-45g p.3 (14/2018): "last amended by notification No. 1/2018" || IN-45h p.1 (18/2018): "last amended by notification No. 1/2018" || IN-45i p.3 (28/2018): "last amended by notification No. 14/2018" || IN-45j p.1 (31/2018): "last amended by notification No. 14/2018" || IN-45k p.12 (03/2019): "last amended by notification No. 31/2018" || IN-45l p.1 (09/2019): "last amended by notification No. 3/2019" || IN-45m p.5 (19/2019): "last amended by notification No. 9/2019" || IN-45n p.1 (25/2019): "last amended by notification No. 19/2019" || IN-45o p.1 (02/2020): "last amended by notification No. 25/2019" || IN-45p p.1 (05/2023): "last amended vide notification number 03/2022" || IN-45q p.3 (06/2023): "last amended vide notification number 05/2023" || IN-45r p.1 (11/2023): "last amended vide notification number 06/2023" || IN-45s p.2 (15/2023): "last amended vide notification number 11/2023" || IN-45t p.2 (07/2024): "last amended vide notification no. 15/2023" || IN-45u p.4 (05/2025): "last amended vide notification no. 07/2024" || IN-45g p.3 (14/2018) replaces serial 22: "Supply consisting only of e-book", rate 5; "(ii) Telecommunications, broadcasting and information supply services other than (i) above.", rate 18 || None of the later ones changes serial 22. 28/2018 and 19/2019 change serial 21, as 27/2018 and 20/2019 do for CGST || Same-day pairs that do not name each other: 14/2018 and 18/2018 (28/2018 names 14/2018); 28/2018 and 31/2018 (03/2019 names 31/2018) || The chain is complete: IN-09-amend-2 (15/2025) names 05/2025 and IN-09-amend-3 (06/2026) names 15/2025.
- Status: DRAFT; reviewer: (empty)

### IN-46 Amendments to 11/2017-Union Territory Tax (Rate), July 2018 to January 2025 (19 notifications)
- Authority: Central Board of Indirect Taxes and Customs (Government of India)
- URL: https://cbic-gst.gov.in/pdf/ut-tax/notfctn-02-2021-utgst-rate.pdf
- Section: serials 21 and 22; the note at the end of each
- Governs: UTGST rate: part of the amendment chain
- Effective date: EMPTY
- Retrieved: 2026-12-30 (ORIGINAL_PDF)
- Facts / what to fetch: IN-46a to IN-46e: none changes serial 21 or 22 || IN-46a p.2 (02/2021): "last amended by Notification No. 02/2020" || IN-46b p.1 (04/2021): "last amended by Notification No. 02/2021" || IN-46c p.2 (06/2021): "last amended by notification No. 04/2021" || IN-46d p.1 (22/2021): "last amended by notification No. 06/2021" || IN-46e p.8 (03/2022): "last amended vide notification no. 22/2021" || IN-46f p.3 (13/2018): "last amended by notification No. 1/2018" || IN-46g p.1 (17/2018): "last amended by notification No. 1/2018" || IN-46h p.3 (27/2018): "last amended by notification No. 17/2018" || IN-46i p.1 (30/2018): "last amended by notification No. 17/2018" || IN-46j p.12 (03/2019): "last amended by notification No. 27/2018" || IN-46k p.1 (10/2019): "last amended by notification No. 3/2019" || IN-46l p.5 (20/2019): "last amended by notification No. 10/2019" || IN-46m p.1 (26/2019): "last amended by notification No. 20/2019" || IN-46n p.1 (02/2020): "last amended by notification No. 26/2019" || IN-46o p.1 (05/2023): "last amended vide notification number 03/2022" || IN-46p p.3 (06/2023): "last amended vide notification number 05/2023" || IN-46q p.2 (12/2023): "last amended vide notification number 06/2023" || IN-46r p.1 (07/2024): "last amended vide notification number 12/2023" || IN-46s p.4 (05/2025): "last amended vide notification number 07/2024" || IN-46f p.3 (13/2018) replaces serial 22: "Supply consisting only of e-book.", rate 2.5; "(ii) Telecommunications, broadcasting and information supply services other than (i) above.", rate 9 || None of the later ones changes serial 22. 27/2018 and 20/2019 change serial 21, as for CGST || Same-day pairs that do not name each other: 13/2018 and 17/2018 (27/2018 names 17/2018); 27/2018 and 30/2018 (03/2019 names 27/2018) || The chain is complete: IN-10-amend-2 (15/2025) names 05/2025 and IN-10-amend-3 (06/2026) names 15/2025. CBIC's UTGST link for 15/2021 opens the Central Tax notification, so it is not recorded here; 22/2021 supersedes 15/2021.
- Status: DRAFT; reviewer: (empty)

## Licences: Australian sources

Read 28 December 2026 (AU-21 to AU-23: 29 December 2026). "In the app" is the Redistribution permission to choose when the evidence is captured, as the Tax Lead
decided (28 Dec 2026): each publisher's own terms decide; where ATO terms are not clear, Denied, keeping only the link and hash.

| Sources | Publisher | Licence text (quoted) | Where | In the app |
|---|---|---|---|---|
| AU-10, AU-17, AU-19, AU-20 | Federal Register of Legislation | "With the exception of the Commonwealth Coat of Arms, and where otherwise noted, all content on the Federal Register of Legislation (the Legislation Register) is provided under Creative Commons Attribution 4.0 International (the CC BY 4.0 licence)." | https://www.legislation.gov.au/terms-of-use, "Copyright" | **Permitted**, with the attribution below |
| S16 (AU-01, AU-04), AU-02, AU-03 (AU-06), AU-05 | Australian Taxation Office | "You are free to copy, adapt, modify, transmit and distribute this material as you wish (but not in any way that suggests the ATO or the Commonwealth endorses you or any of your services or products)." | "Copyright notice" on the last page of each PDF: S16 p.98, AU-02 p.54, AU-02b p.65, AU-03 p.11, AU-05 p.22 | **Permitted** |
| AU-07 (GSTR 2001/2) | Australian Taxation Office | NOT FOUND IN SOURCES: no copyright notice in the PDF's text, and the ATO's copyright page refuses automated reading (HTTP 403) | – | **Denied** if ever registered: link and hash only |
| AU-21 (LCR 2016/1), AU-23 (GSTR 2013/2) | Australian Taxation Office | "You are free to copy, adapt, modify, transmit and distribute this material as you wish (but not in any way that suggests the ATO or the Commonwealth endorses you or any of your services or products)." | Last page of each PDF: AU-21 p.15, AU-23 p.26 | **Permitted** |
| AU-22 (GSTR 2013/1) | Australian Taxation Office | NOT FOUND IN SOURCES: no copyright notice in the PDF's text, although AU-21 and AU-23 have one | – | **Denied** if ever registered: link and hash only, as for AU-07 |
| AU-08, AU-09, AU-18 | Australian Business Register; Australia Post | Not checked | – | Not registered in the app |

Attribution the Legislation Register asks for, unchanged content: "Sourced from the Federal Register of Legislation at [full date
of download]. For the latest information on Australian Government law please go to https://www.legislation.gov.au." It also asks
for a link to the relevant pages and to the licence (https://creativecommons.org/licenses/by/4.0/).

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
