# India: setting up GST in the live app

**Status: DRAFT for the Tax Lead. Every step below is DRAFT until signed.** Follow the steps in order and tick each box only after doing it. This page approves nothing: approvals are made in the app by the people named. Steps 1 to 5 were rehearsed on a test database with the approval checks switched on (`backend/tests/test_in_production_setup.py`). Step 6 has not been rehearsed for India, and nobody has run any step in production.

## Stop: what must be settled first

Don't start step 1 until every row is done.

| # | What | Who | Why it stops the setup |
|---|---|---|---|
| 1 | Place of supply for a registered buyer (question 1 in `DEC-2026-12-29-IN-B5`) | Tax Lead | It decides IGST or CGST + SGST/UTGST. Another choice than today's changes the pack's code and its hash |
| 2 | Rounding to paise or to the rupee (question 2) | Tax Lead | The same: it is part of the pack |
| 3 | The SGST rate notification of the pilot company's State (question 3) | Tax Lead names the State; Rugvedh captures it | Without it, every sale within a State is held |
| 4 | Redistribution permission for the Indian documents (question 4) | Tax Lead | The app refuses a rate whose source is "Unknown", and a rule pack whose source is "Denied" |
| 5 | Version 2 added to `retention.json` with its code hash, in a reviewed pull request | Rugvedh, Tax Lead | **Publish** is refused without it |
| 6 | The India B5 pull request is merged and deployed | Tax Lead | The deploy loads India's authority `IN-CBIC` and the four tax components |

E-invoicing stays **off** for the pilot. Don't switch on `india_einvoice_inv01_v12` or live e-invoicing.

## Who does what

| Short name | Role in the app | Does |
|---|---|---|
| **Maker** | Tax Reviewer | Registers, types, validates, runs checks, submits |
| **Checker** | Tax Publisher (Tax Lead) | Signs fixtures, approves, publishes. Never their own work |
| **Tenant approver** | Tenant Tax Approver | Approves the test company's sale types and its switch to automatic tax |
| **Org Admin, Billing Admin, Finance Approver** | Roles in the test organization | Set the company up, bill, approve |

- Steps 1 to 5 need two people. Step 6 needs a third Zoiko person: whoever drafted, submitted, approved or published an Indian market can't decide a company's request for it.
- Approve, reject and publish ask for an MFA code when MFA step-up is on, and need a reason of at least 10 characters.

All pages in steps 1 to 5 are under **Super Admin → Tax & Compliance → Tax Control Center**.

## Before you start

- [ ] **The pilot company is not exempt from e-invoicing.** Ask the company: "Is the company exempt from e-invoicing under a notified category?" Write down the answer, who confirmed it and when:
      answer ____________ name ____________ date ____________.
      If yes, stop: it stays out of the pilot (Tax Lead, 29 Dec 2026).
- [ ] **The pilot company has never been above Rs 5 crore.** Ask the company: "Has turnover been above Rs 5 crore in any financial year since 2017-18?" Write down the answer, who confirmed it and when:
      answer ____________ name ____________ date ____________.
      If yes, stop: it stays out of the pilot (Tax Lead, 29 Dec 2026).

**Why these two checks:** a company above Rs 5 crore may have to e-invoice, and must print the rule 46(s) declaration on invoices that are not e-invoiced. The app does neither live yet. That reading of rule 46(s) is DRAFT: a tax adviser must confirm it before any Indian company above Rs 5 crore is onboarded. Details: IN-GAP-10 in [GAP_MAP.md](../tax-implementation/GAP_MAP.md).

The categories exempt from e-invoicing, for the first check (DRAFT, not yet reviewed):

| Category | Source |
|---|---|
| Special Economic Zone unit | 61/2020-CT (IN-31 p.1) |
| Government department, local authority | 23/2021-CT (IN-32 p.1) |
| Insurer, banking company, financial institution, non-banking financial company | 13/2020-CT (IN-05a p.1), rule 54(2) (IN-21 p.49) |
| Goods transport agency moving goods by road in a goods carriage | 13/2020-CT, rule 54(3) (IN-21 p.49) |
| Passenger transport | 13/2020-CT, rule 54(4) (IN-21 p.49) |
| Admission to films in multiplex screens | 13/2020-CT, rule 54(4A) (IN-21 p.49) |

The exemption covers the whole company, whatever it supplies (Circular 186/18/2022-GST, IN-37 p.3). Quotes are in [SOURCE_REGISTER.md](../tax-implementation/sources/SOURCE_REGISTER.md).

- [ ] The Maker has the original PDFs. They are not in git. File names and SHA-256 values are in [MANIFEST_IN.csv](in_pilot_evidence/MANIFEST_IN.csv). Don't rename or re-save a PDF: its hash would change.

## 1. Sources (DRAFT)

Page: **Source register**. No Indian source is registered yet. **There is no "Approve" button for a source**: uploading the evidence records the uploader as its reviewer. The second person's check is **Compare with expected SHA-256**, which the app records but doesn't require, and the table below.

The rule pack can't be validated until all eight are captured. For each: authority `IN-CBIC`, acquisition method "Manual verified extraction", language `en`. The tier proposed is "Primary legal instrument".

| Handoff ref | Title | Permanent URL | File to upload |
|---|---|---|---|
| IN-01a | CGST Act 2017 (CBIC text to 28 September 2022) | `https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/acts/2017_CGST_act/documents/Central_Goods_and_Services_Tax_Act__2017_28-September-2022.pdf` | `IN-01a_CGST-Act-2017-CBIC-as-amended-28Sep2022_2026-12-29.pdf` |
| IN-01g | IGST Act 2017 (CBIC text to 27 March 2020) | `https://taxinformation.cbic.gov.in/content/pdf/tax_repository/gst/acts/2017_IGST_Act/documents/Integrated_Goods_And_Services_Tax_Act,_2017_27-March-2020.pdf` | `IN-01g_IGST-Act-2017-CBIC-as-amended-27Mar2020_2026-12-29.pdf` |
| IN-04 | Notification No. 11/2017-Central Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000997/ENG` | `IN-04_Notification-11-2017-CTR-services-rates_2026-12-22.pdf` |
| IN-09 | Notification No. 08/2017-Integrated Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001191/ENG` | `IN-09_Notification-08-2017-ITR-services-rates_2026-12-22.pdf` |
| IN-10 | Notification No. 11/2017-Union Territory Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001366/ENG` | `IN-10_Notification-11-2017-UTR-services-rates_2026-12-22.pdf` |
| IN-11 | Notification No. 78/2020-Central Tax | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000553/ENG` | `IN-11_Notification-78-2020-CT-HSN-digits_2026-12-22.pdf` |
| IN-15 | Notification No. 60/2020-Central Tax | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1000574/ENG` | `IN-15_Notification-60-2020-CT-INV-01-schema_2026-12-22.pdf` |
| IN-21 | CGST Rules 2017 (CBIC text to 26 December 2022) | `https://taxinformation.cbic.gov.in/api/cbic-rule-msts/download/1000006` | `IN-21_CGST-Rules-2017-CBIC-as-amended-26Dec2022_2026-12-29.pdf` |

- [ ] **Maker:** click **Register source** for each row, with the citation (document, section, page) from step 2 or from the pack's own source list.
- [ ] **Maker:** open each source and use **Capture evidence**. Set the **Redistribution permission** the Tax Lead decided (question 4).
- [ ] **Checker:** open each source. Under **Compare with expected SHA-256**, paste the value from the manifest and click **Compare**. It must say "Matches". Then fill in the table.
- [ ] If a source was registered by mistake and has no evidence yet, retire it with a reason and register it again. A source with evidence can't be retired. **Don't start step 2 until all eight rows are signed.**

| Source | SHA-256 matches the manifest (yes / no) | Checker's name | Date |
|---|---|---|---|
| IN-01a | | | |
| IN-01g | | | |
| IN-04 | | | |
| IN-09 | | | |
| IN-10 | | | |
| IN-11 | | | |
| IN-15 | | | |
| IN-21 | | | |

## 2. Rates (DRAFT)

Page: **Rates & change review**. There is no Indian row to fill in: click **Stage rate** once for each row of this table. For all of them: tax code `STANDARD`, product scope `GENERAL`, rate kind Standard, valid to empty, owner the Tax Lead.

| Component | Rate % | Valid from | Legal source | Quote and page |
|---|---|---|---|---|
| `IN-IGST` | `18` | 1 July 2017 | IN-09 | p.9, serial 21(ii), Heading 9983: "Other professional, technical and business services other than (i) above. 18"; serial 22, Heading 9984: "18". Start, p.14: "1st day of July, 2017" |
| `IN-CGST` | `9` | 1 July 2017 | IN-04 | p.9, serials 21(ii) and 22: "9". Start, p.14 |
| `IN-UTGST` | `9` | 1 July 2017 | IN-10 | p.9, serials 21(ii) and 22: "9". Start, p.14 |
| `IN-SGST` | **NOT FOUND** | **NOT FOUND** | The State's own notification | **Don't enter it.** The central notifications don't set it. Waits for question 3 |

What the originals do and don't show:

- **Only Headings 9983 and 9984.** Other service headings have other rates in the same table. A product outside 9983 and 9984 needs its own check before it gets the general rate.
- **9983 has an exception.** Serial 21(i), advertising space in print media, is 2.5% CGST and 5% IGST. Don't sell it under the general code.
- **The amendments held** (05/2025, 15/2025 from 22 September 2025, 06/2026 from 1 November 2026) don't change these rates. 15/2025 changes only the description of 21(ii) (IN-04-amend-2 p.5).
- **NOT FOUND:** the amendments between 2017 and 2024. That the rates have been the same without a break since 1 July 2017 isn't shown.

For each row:

- [ ] **Maker:** **Validate**, **Run regression**, then **Run preview** under "Retroactive analysis preview" (required, because the rate covers past dates), then **Submit for approval**.
- [ ] **Checker:** check the rate, date, source and preview, then **Approve**, then **Publish**.

**Finish this step before step 3.** The fixtures don't match until the rates are published.

## 3. Rule pack: IN-GST-DOMESTIC-SERVICES version 2 (DRAFT)

Page: **Rule packs**.

- [ ] **Maker:** register **version 2** as a draft. Today its code hash is `ea0c9119fe5e5740a523cc8f060377e1632493d40ee295877dc9b8b927bfa207`. It changes if question 1 or 2 changes the code, so compare it with `retention.json`.
- [ ] **Maker:** attach the golden report:

| Field | Value |
|---|---|
| Suite | `tests/test_in_b5_pack.py` |
| Commit | The commit on `main` that was deployed |
| Passed | `38` (check it against that CI run) |
| Failed | `0` |
| CI run URL | The green CI run for that code |
| Notes | "Draft cases DRAFT-INB5-001 to 016B, also run on PostgreSQL" |

- [ ] **Maker:** leave the start date empty, as for Australia. **Validate**, **Run regression**, then **Submit for approval**. The regression report has **0 cases** for India: the regression set holds only UK and Australian ones. It satisfies the app but proves nothing, so rely on the golden report.
- [ ] **Checker:** open **Fixtures**. Thirteen can be signed today. Compare each with its source line, then **Sign all pending**. These are not offered: 005 (needs the SGST rate), and 015A, 015B, 016A, 016B (need question 1). Add the decided ones before signing.
- [ ] **Checker:** **Approve**, then **Publish** → **Publish now**. If the app says the version is not in `retention.json`, stop: row 5 above isn't done.
- [ ] **Maker:** export the evidence from the rule pack's Evidence section.

## 4. Tax codes: nothing to add (DRAFT)

Page: **Tax codes**. `DIG-STD` (digital services) and `SVC-STD` (services) are shared by all countries.

- [ ] **Maker:** check that the published set has both. If one is missing, stop and tell the Tax Lead.

## 5. Markets: all four sale types (DRAFT)

Page: **Market availability**. Four times: services to businesses, services to consumers, digital services to businesses, digital services to consumers.

1. **Maker:** **Draft availability**. Jurisdiction **IN — India**, tax type **GST**, the class, mode **Native rulepack approved**. Leave "Tenants may configure their own approved rate here" unticked.
2. **Maker:** fill in the gates below, **Save draft**, **Validate**, **Submit for approval**.
3. **Checker:** open each reference, then **Approve**, then **Publish** → **Publish now**.

The gate text is the same for all four, except gate 07. **Insert reference** offers ready-made references from the register; you can use those instead. **Validate** and **Submit for approval** refuse a required gate marked Passed that cites a source without captured evidence, a retired source or a replaced revision, so finish step 1 first.

| Gate | Status | Evidence ref |
|---|---|---|
| 01 Legal authority and usage rights (required) | Passed | `IN-CBIC: CGST Act s 9(1) (IN-01a), IGST Act s 5(1) (IN-01g)` |
| 02 Source provenance and freshness (required) | Passed | `IN-01a, IN-01g, IN-04, IN-09, IN-10, IN-11, IN-15, IN-21: captured <date>` |
| 03 Resolution and determination tested | Passed | `Golden report tests/test_in_b5_pack.py, commit <commit>: <passed> passed, 0 failed` |
| 04 Golden tests signed off (required) | Passed | `IN-GST-DOMESTIC-SERVICES v2: <number> fixtures signed` |
| 05 Provider contract, SLA, failure and recovery | Not applicable | Leave empty. **Notes**: "No tax provider is used: Zoiko's own rule pack works out the tax." |
| 06 UI explains states; audit evidence exportable | Passed | `Evidence export of rule pack #<number>, <date>` |
| 07 Availability registry updated and visible | Passed | Services to businesses: `Market availability #<number>, IN GST B2B services`; to consumers: `… B2C services`; digital to businesses: `… B2B digital`; digital to consumers: `… B2C digital` |

Mark a gate Passed only if it is true.

## 6. Test in the test organization (DRAFT, not rehearsed)

Use the **test organization only**. "Set up a country" shows India as **"Not available yet"**, so use the separate pages under **Tax overview**. Adding India to that page, and to Pilot readiness, is question 5.

- [ ] **Zoiko:** the switch "Tenant move from legacy to governed tax" is on for the test organization.
- [ ] **Org Admin**, **Legal entities → Add entity**: legal name, address with its **State**, PIN code, country India, and the turnover band.
- [ ] **Org Admin**, **Registrations → Add registration**: a test GSTIN whose first two digits match the State. **Finance Approver** approves it.
- [ ] **Org Admin**, **Activations → Propose activation**: once for each of the four sale types. **Finance Approver** approves, then the **Tenant approver**.
- [ ] **Billing Admin**, **Product classification**: tax code `DIG-STD` and a 6-digit SAC. **Finance Approver** approves.
- [ ] **Billing Admin**, **Customer tax evidence**: three customers, one in another State, one in the same State, one outside India. Record the State of each address.
- [ ] **Org Admin**, **Regime**: ask for the switch to governed tax. **Finance Approver**, then the **Tenant approver**.

| Invoice (INR 1,000.00, SAC of 6 digits) | Expected |
|---|---|
| Customer in another State | IGST 18%: 180.00, total 1,180.00 |
| Customer in the same State | **Held** until the SGST rate is published. Then CGST 90.00 + SGST at the State's own rate |
| Customer outside India | Held. Never 0% |
| Product without a SAC | Held |
| Invoice in USD | Held |

- [ ] On the PDF, check against rule 46 (IN-21 p.43): supplier's name, address and GSTIN; serial number of up to 16 characters; date; recipient's name, address and GSTIN if registered; SAC; description; total and taxable value; rate and amount of each tax; place of supply with the name of the State for an inter-State sale.

## 7. Before a real company goes live (DRAFT)

- [ ] Everything in step 6 passed, and the Tax Lead has seen the PDFs.
- [ ] Both pre-checks above are answered for the real company.
- [ ] Its State has a published SGST rate, or it is in a Union territory without a legislature (UTGST).
- [ ] What it sells is in Heading 9983 or 9984 and isn't one of the special cases of IGST Act s 12(3) to (14), such as training, events, property or telecommunication (IN-GAP-15).
- [ ] A different person approves: the account that published the Indian markets can't approve a company's Indian requests.

## If something goes wrong

- **Not yet submitted:** the Maker uses **Amend** or **Withdraw draft**. **Submitted:** the Checker rejects it with a reason.
- **To stop India at once:** Market availability, **Pause India GST**. A Tax Reviewer asks; a different Tax Publisher approves with MFA.
- **Wrong and published:** don't edit it. Stop, tell the Tax Lead, and issue no Indian invoices until it is settled.
