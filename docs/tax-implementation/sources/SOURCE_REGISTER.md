# Official source register (DRAFT)

**Draft prepared by engineering - not tax advice - pending Tax Lead review.** Retrieved 14 December 2026. Every row is status DRAFT with no reviewer; only the Tax Lead approves a source. Values were taken only from pages that loaded; where a page refused or could not be read the value is EMPTY and the source is listed to fetch. Nothing here was filled from memory. The same rows are in `SOURCE_REGISTER.csv`.

Existing record: sources S9, S10, S11, S12 and S16 already exist in the source-governance model (`registry_seed.py`, `TaxLegalSourceRevision`). Rows that match one name it in the `existing_ref` column; nothing new was written to the database.

Retrieval: VERIFIED = page loaded and facts quoted; NOT_ACCESSIBLE = fetch refused or empty (fetch manually); NOT_RETRIEVED = lead only, page not read.

| Market | VERIFIED | NOT_ACCESSIBLE | NOT_RETRIEVED |
|---|---|---|---|
| GB | 7 | 1 | 2 |
| AU | 0 | 9 | 0 |
| EU | 4 | 1 | 0 |
| IN | 2 | 2 | 0 |
| CA | 3 | 1 | 0 |
| US | 2 | 0 | 0 |

## United Kingdom

### UK-01 VAT rates
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/vat-rates
- Section: VAT rates for goods and services
- Governs: rate: standard, reduced, zero
- Effective date: Standard 20% from 4 January 2011 (per page); no start dates for reduced or zero on this page
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Standard rate | 20% | Most goods and services || Reduced rate | 5% | Some goods and services || Zero rate | 0% || The standard rate of VAT increased to 20% on 4 January 2011 (from 17.5%).
- Status: DRAFT; reviewer: (empty)

### UK-02 VAT rates on different goods and services
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-rates-on-different-goods-and-services
- Section: whole page
- Governs: rate category lookup; reduced, zero, exempt lists
- Effective date: Last updated 10 July 2026
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Page carries no statement on electronic, digital or software supplies; it points to VAT Notice 700.
- Existing record: S11
- Status: DRAFT; reviewer: (empty)

### UK-03 Register for VAT: When to register for VAT
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/vat-registration/when-to-register
- Section: When to register for VAT
- Governs: registration threshold; overseas suppliers
- Effective date: No date shown on page
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: your total taxable turnover for the last 12 months goes over £90,000 (the VAT threshold) || Your effective date of registration is the first day of the second month after you go over the threshold. || Deregistration threshold: not on this page (EMPTY, source to fetch).
- Status: DRAFT; reviewer: (empty)

### UK-04 VAT guide (VAT Notice 700)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-guide-notice-700
- Section: 14-15 time of supply; 16-17 VAT invoices; 17.5 rounding
- Governs: general rules: tax point, VAT invoices, rounding
- Effective date: Published 17 December 2014; last updated 25 November 2026
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Contents verbatim: '14. Time of supply (tax point) rules', '16. VAT invoices'. Rounding at 17.5 'Calculation of VAT on invoices - rounding of amounts' is from a model summary, NOT verbatim: confirm the rounding rule from the page before relying on it.
- Status: DRAFT; reviewer: (empty)

### UK-05 Record keeping for VAT (VAT Notice 700/21)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/record-keeping-for-vat-notice-70021
- Section: VAT invoices and records
- Governs: invoice fields; record keeping
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_RETRIEVED)
- Facts / what to fetch: Page not read. The URL guessed first (vat-records-notice-70021) returned 404; this URL is a lead taken from Notice 700 and is unconfirmed. Fetch it and list the required invoice fields.
- Status: DRAFT; reviewer: (empty)

### UK-06 Place of supply of services (VAT Notice 741A)
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 6.2 B2C supplies; 6.3 B2B supplies
- Governs: place of supply of services, B2B vs B2C
- Effective date: Published 24 February 2010; last updated 29 September 2022
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: The general rule for B2C supplies of services is that the place of supply is where the supplier belongs || The B2B general rule for supplies of services is that the supply is made where the customer belongs.
- Status: DRAFT; reviewer: (empty)

### UK-07 Place of supply of services (VAT Notice 741A), section 14 B2C digital services
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 14 B2C supplies of digital services
- Governs: digital services to consumers; evidence of customer location
- Effective date: Last updated 29 September 2022 (whole notice)
- Retrieved: 2026-12-14 (NOT_RETRIEVED)
- Facts / what to fetch: Section located in the contents (not read). Also Notice 700 section 4.8.4. Two other guessed URLs returned 404. Fetch and quote the consumer-location rule and the evidence rule.
- Status: DRAFT; reviewer: (empty)

### UK-08 Place of supply of services (VAT Notice 741A), section 5 reverse charge
- Authority: HM Revenue & Customs
- URL: https://www.gov.uk/guidance/vat-place-of-supply-of-services-notice-741a
- Section: 5.1 Introduction
- Governs: reverse charge for B2B services
- Effective date: Last updated 29 September 2022 (whole notice)
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: The reverse charge applies to almost all B2B supplies of services except exempt supplies.
- Status: DRAFT; reviewer: (empty)

### UK-09 HMRC exchange rates (trade tariff service)
- Authority: HM Revenue & Customs
- URL: https://www.trade-tariff.service.gov.uk/exchange_rates
- Section: monthly, average and spot rates
- Governs: FX for VAT
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch. The older GOV.UK collection 'Exchange rates from HMRC in CSV and XML format' is marked withdrawn 20 October 2023 and points to this service. Nothing taken from memory; the rule for which rate to use for VAT is EMPTY, source to fetch.
- Status: DRAFT; reviewer: (empty)

### UK-10 VAT (MTD) API, HMRC Developer Hub
- Authority: HM Revenue & Customs
- URL: https://developer.service.hmrc.gov.uk/api-documentation/docs/api/service/vat-api
- Section: API overview
- Governs: vendor kit: HMRC VAT sandbox
- Effective date: Page shows last updated 09 December 2026; version 1.0 - beta
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Title: VAT (MTD) - HMRC Developer Hub - GOV.UK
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
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually.
- Status: DRAFT; reviewer: (empty)

### AU-09 ABN format
- Authority: Australian Business Register
- URL: https://abr.business.gov.au/Help/AbnFormat
- Section: ABN structure
- Governs: ABN validation
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: HTTP 403 for automated fetch (the same refusal recorded for the existing source S16). No value taken from memory: EMPTY, source to fetch manually. The URL itself is a guess and unconfirmed.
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

### IN-02 CBIC home
- Authority: Central Board of Indirect Taxes and Customs
- URL: https://www.cbic.gov.in/
- Section: notifications and circulars
- Governs: rate and e-invoice notifications
- Effective date: EMPTY
- Retrieved: 2026-12-14 (NOT_ACCESSIBLE)
- Facts / what to fetch: TLS certificate could not be verified by the fetch tool; not retried.
- Status: DRAFT; reviewer: (empty)

### IN-03 GST portal
- Authority: GST Network
- URL: https://www.gst.gov.in/
- Section: home
- Governs: registration, returns
- Effective date: EMPTY
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: Title: 'Goods & Services Tax (GST) | Home'. Page text was unrendered template placeholders; nothing further extractable.
- Status: DRAFT; reviewer: (empty)

### IN-04 e-Invoice portal
- Authority: GST Network
- URL: https://einvoice1.gst.gov.in/
- Section: home
- Governs: e-invoice applicability
- Effective date: Footer 'Last Updated: 15-12-2022' (stale)
- Retrieved: 2026-12-14 (VERIFIED)
- Facts / what to fetch: The e-Invoice System is for GST registered person for uploading all the B2B invoices to the Invoice Registration Portal (IRP). Applicability thresholds: EMPTY, source to fetch.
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

