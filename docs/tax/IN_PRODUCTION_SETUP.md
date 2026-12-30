# India: setting up GST in the live app

**Status: DRAFT for the Tax Lead. Every step below is DRAFT until signed.** Follow the steps in order and tick each box only after doing it. This page approves nothing: approvals are made in the app by the people named. Steps 1 to 5 were rehearsed on a test database with the approval checks switched on (`backend/tests/test_in_production_setup.py`). Step 6 was rehearsed the same way (`backend/tests/privacy/test_in_full_journey.py`), up to a draft credit note. Nobody has run any step in production.

## Stop: what must be settled first

Don't start step 1 until every row marked OPEN is done. The Tax Lead's decisions of 30 December 2026 are in `DEC-2026-12-29-IN-B5`. They are DRAFT: an Indian chartered accountant must confirm them before any real Indian invoice.

| # | What | Who | Why it stops the setup |
|---|---|---|---|
| 1 | DECIDED: a buyer with a GSTIN is taxed by the State of that GSTIN, only when it is verified | Done | It decides IGST or CGST + SGST/UTGST |
| 2 | DECIDED: rounding stays at 2 decimals per line | Done | It is part of the pack |
| 3 | OPEN, but doesn't stop step 1: the SGST rate notification of the pilot company's State. There is no Indian pilot company yet | Tax Lead names the State; Rugvedh captures it | Without it, every sale within a State is held |
| 4 | **OPEN, before step 2 only:** legal confirms the wording "Internal evidence copy, not redistributed". The sources can be captured now | Tax Lead | No Indian rate may be **approved in production** before this (IN-GAP-17) |
| 5 | OPEN: version 2 added to `retention.json` with its code hash, in a reviewed pull request | Rugvedh, Tax Lead | **Publish** is refused without it |
| 6 | OPEN: the pull request with these decisions is merged and deployed (#254 is merged) | Tax Lead | The deploy loads India's authority `IN-CBIC` and the four tax components, and the pack with the decisions |
| 7 | The Indian invoice and credit note layout (IN-GAP-19), in the same pull request as the decisions | Built; the Tax Lead reviews it | **A real company can't go live** without it |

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
- **My actions** (the bell list at the top of every page) shows what waits for you and who has to decide the rest.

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

- [ ] The Maker has the original PDFs. They are not in git. File names and SHA-256 values are in [MANIFEST_IN.csv](../tax-implementation/sources/MANIFEST_IN.csv). The rows this setup needs have "used_for" filled in. Don't rename or re-save a PDF: a re-saved file has another hash.

## 1. Sources (DRAFT)

Page: **Source register**. No Indian source is registered yet. **There is no "Approve" button for a source**: uploading the evidence records the uploader as its reviewer. The second person's check is **Compare with expected SHA-256**, which the app records but doesn't require, and the table below.

The rule pack can't be validated until the first twelve are captured. The last three show the start date of the rates; the pack doesn't name them, but register them too. The app's reference holds 10 characters, so they are shortened here. For each: authority `IN-CBIC`, acquisition method "Manual verified extraction", language `en`. The tier proposed is "Primary legal instrument".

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
| IN-29 | Annexure to Notification No. 11/2017-Central Tax (Rate) | `https://cbic-gst.gov.in/hindi/pdf/central-tax-rate/Notification11-CGST-Annexure.pdf` | `IN-29_Notification-11-2017-CTR-Annexure_2026-12-29.pdf` |
| IN-44a | Notification No. 13/2018-Central Tax (Rate) | `https://www.gstcouncil.gov.in/sites/default/files/2024-05/download_2024-05-17t160210.063.pdf` | `IN-44a_Notification-13-2018-CTR_2026-12-30.pdf` |
| IN-45g | Notification No. 14/2018-Integrated Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001134/ENG` | `IN-45g_Notification-14-2018-ITR_2026-12-30.pdf` |
| IN-46f | Notification No. 13/2018-Union Territory Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1001316/ENG` | `IN-46f_Notification-13-2018-UTR_2026-12-30.pdf` |
| IN-04-A2 | Notification No. 15/2025-Central Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1010453/ENG` | `IN-04-amend-2_Notification-15-2025-CTR-wef-22Sep2025_2026-12-22.pdf` |
| IN-09-A2 | Notification No. 15/2025-Integrated Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1010456/ENG` | `IN-09-amend-2_Notification-15-2025-ITR-wef-22Sep2025_2026-12-22.pdf` |
| IN-10-A2 | Notification No. 15/2025-Union Territory Tax (Rate) | `https://taxinformation.cbic.gov.in/api/cbic-notification-msts/download/1010459/ENG` | `IN-10-amend-2_Notification-15-2025-UTR-wef-22Sep2025_2026-12-22.pdf` |

- [ ] **Maker:** click **Register source** for each row, with the citation (document, section, page) from step 2 or from the pack's own source list.
- [ ] **Maker:** open each source and use **Capture evidence**. Under **Redistribution permission** choose **"Restricted: internal evidence copy, not redistributed"** for every Indian source. Not "Permitted": the documents carry no such licence.
- [ ] **Checker:** open each source. Under **Compare with expected SHA-256**, paste the value from the manifest and click **Compare**. It must say "Matches". Then fill in the table.
- [ ] If a source was registered by mistake and has no evidence yet, retire it with a reason and register it again. A source with evidence can't be retired. **Don't start step 2 until all fifteen rows are signed.**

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
| IN-29 | | | |
| IN-44a | | | |
| IN-45g | | | |
| IN-46f | | | |
| IN-04-A2 | | | |
| IN-09-A2 | | | |
| IN-10-A2 | | | |

## 2. Rates (DRAFT)

Page: **Rates & change review**. There is no Indian row to fill in: click **Stage rate** once for each row of this table. For all of them: tax code `STANDARD`, product scope `GENERAL`, rate kind Standard, valid to empty, owner the Tax Lead.

| Component | Rate % | Valid from | Legal source | Quote and page |
|---|---|---|---|---|
| `IN-IGST` | `18` | 22 September 2025 | IN-09 | p.9, serial 21(ii), Heading 9983: "Other professional, technical and business services other than (i) above. 18" Start, IN-09-A2 p.1: "with effect from the 22nd day of September, 2025" |
| `IN-CGST` | `9` | 22 September 2025 | IN-04 | p.9, serial 21(ii): "9". Start, IN-04-A2 p.1 |
| `IN-UTGST` | `9` | 22 September 2025 | IN-10 | p.9, serial 21(ii): "9". Start, IN-10-A2 p.1 |
| `IN-SGST` | **NOT FOUND** | **NOT FOUND** | The State's own notification | **Don't enter it.** The central notifications don't set it. Waits for a pilot company (decision 3) |

What the originals do and don't show:

- **Only Headings 9983 and 9984.** The pack holds every other service code, because no current rate is confirmed for it (IN-GAP-16). The same rate rows serve both headings. For 9984 the rate is printed in the notifications of 26 July 2018, p.3, serial 22(ii): 9% (IN-44a), 18% (IN-45g), 9% (IN-46f).
- **9984 has exceptions, which the pack holds.** E-books have another rate, so `998431` (on-line text, such as online books) and the 4-digit code `9984` are held. Telecommunication, internet access and broadcasting (codes starting 99841, 99842 and 99846) have their own place of supply rule.
- **9983 has two exceptions.** Advertising space in print media (998363) has another rate; the pack holds it. Work for renewable energy plants belongs to serial 38, and the service code doesn't show it: keep such a company out of the pilot.
- **The amendments held** (05/2025, 15/2025 from 22 September 2025, 06/2026 from 1 November 2026) don't change these rates. 15/2025 changes only the description of 21(ii) (IN-04-amend-2 p.5).
- **Why 22 September 2025** (decision 6): it is the date of the newest notification held that touches serial 21(ii). It replaces the description and doesn't print the 9% or 18% again. The rates themselves are printed only in the 2017 notifications.
- **An invoice with an earlier tax date is held**, because no rate is published for it.
- **No current consolidated text exists.** The rate of Heading 9984 is established by the complete chain of amendments from July 2018 to 06/2026 (IN-44, IN-45, IN-46). The accountant must confirm that method (DECISIONS.md, decisions 12, 14 and 15).

For each row:

- [ ] **Maker:** **Validate**, **Run regression**, then **Run preview** under "Retroactive analysis preview" (required, because the rate covers past dates), then **Submit for approval**.
- [ ] **Checker:** check the rate, date, source and preview, then **Approve**, then **Publish**.

**Finish this step before step 3.** The fixtures don't match until the rates are published.

## 3. Rule pack: IN-GST-DOMESTIC-SERVICES version 2 (DRAFT)

Page: **Rule packs**.

- [ ] **Maker:** register **version 2** as a draft. Today its code hash is `e9148474084c9c4c667a8b4ed8eeae4021951d8e63c389d29c1230b6090e8b03`. Any change to the pack changes it, so compare it with `retention.json`.
- [ ] **Maker:** attach the golden report:

| Field | Value |
|---|---|
| Suite | `tests/test_in_b5_pack.py` |
| Commit | The commit on `main` that was deployed |
| Passed | `86` (check it against that CI run) |
| Failed | `0` |
| CI run URL | The green CI run for that code |
| Notes | "Draft cases DRAFT-INB5-001 to 023, also run on PostgreSQL" |

- [ ] **Maker:** leave the start date empty, as for Australia. **Validate**, **Run regression**, then **Submit for approval**. The regression report has **0 cases** for India: the regression set holds only UK and Australian ones. It satisfies the app but proves nothing, so rely on the golden report.
- [ ] **Checker:** open **Fixtures**. Twenty-two can be signed. Compare each with its source line, then **Sign all pending**. 005 is not offered: it needs the SGST rate.
- [ ] **Checker:** **Approve**, then **Publish** → **Publish now**. If the app says the version is not in `retention.json`, stop: row 5 above isn't done.
- [ ] **Maker:** export the evidence from the rule pack's Evidence section.

## 4. Tax codes: nothing to add (DRAFT)

Page: **Tax codes**. `DIG-STD` (digital services) and `SVC-STD` (services) are shared by all countries.

- [ ] **Maker:** check that the published set has both. If one is missing, stop and tell the Tax Lead.

## 5. Markets: all four sale types (DRAFT)

Page: **Market availability**. Four times: services to businesses, services to consumers, digital services to businesses, digital services to consumers.

1. **Maker:** **Draft availability**. Jurisdiction **IN — India**, tax type **GST**, the class, mode **Native rulepack approved**. Leave "Tenants may configure their own approved rate here" unticked.
2. **Maker:** fill in gates 01 to 06 with the table below, with the real numbers from the app instead of `<…>`. Leave gate 07 as it is, then **Save draft**.
3. **Maker:** the market now has its own number, in the title of the panel, for example "#9 · IN GST". Fill in gate 07 with it: **Mark gate 07 passed with it**, or **Amend**. Validation refuses gate 07 without this market's own number.
4. **Maker:** **Validate**, then **Submit for approval** with a reason.
5. **Checker:** open each reference and check that gate 07 has this market's own number. Then **Approve**, then **Publish** → **Publish now**. The four markets can be decided together with one reason.

**A rejected market is final.** The Maker opens it and clicks **Draft a corrected copy**. The copy has a new number, so gate 07 must be filled in again.

The gate text is the same for all four, except gate 07. **Insert reference** offers ready-made references from the register; you can use those instead. **Validate** and **Submit for approval** refuse a required gate marked Passed that cites a source without captured evidence, a retired source or a replaced revision, so finish step 1 first.

| Gate | Status | Evidence ref |
|---|---|---|
| 01 Legal authority and usage rights (required) | Passed | `IN-CBIC: CGST Act s 9(1) (IN-01a), IGST Act s 5(1) (IN-01g)` |
| 02 Source provenance and freshness (required) | Passed | `IN-01a, IN-01g, IN-04, IN-09, IN-10, IN-11, IN-15, IN-21, IN-29, IN-44a, IN-45g, IN-46f: captured <date>` |
| 03 Resolution and determination tested | Passed | `Golden report tests/test_in_b5_pack.py, commit <commit>: <passed> passed, 0 failed` |
| 04 Golden tests signed off (required) | Passed | `IN-GST-DOMESTIC-SERVICES v2: <number> fixtures signed` |
| 05 Provider contract, SLA, failure and recovery | Not applicable | Leave empty. **Notes**: "No tax provider is used: Zoiko's own rule pack works out the tax." |
| 06 UI explains states; audit evidence exportable | Passed | `Evidence export of rule pack #<number>, <date>` |
| 07 Availability registry updated and visible | Passed, **only after Save draft** | `Market availability #9, IN GST`, with the real number from the panel title instead of 9 |

Mark a gate Passed only if it is true.

## 6. Test in the test organization (DRAFT)

Use the **test organization only**. Send nothing to a real customer. Use **Tax overview → Set up a country → India**. It shows **"Preparing"** with what is missing until steps 1 to 5 above are done: the CGST, IGST and UTGST rates, the rule pack and the four markets. It doesn't wait for the SGST rate. India isn't in Super Admin → Pilot readiness: that waits for an Indian pilot company.

**Which company to test with.** What a customer pays depends on the seller's State and the customer's. A customer with a GSTIN counts in the State of the GSTIN, any other customer in the State of the address:

| Customer | Seller in Chandigarh (IN1) | Seller in Maharashtra (IN2) |
|---|---|---|
| Karnataka | IGST 180.00 | IGST 180.00 |
| Chandigarh, a Union territory without a legislature | **CGST 90.00 + UTGST 90.00** | IGST 180.00 |
| Maharashtra | IGST 180.00 | **CGST 90.00 + SGST at the State's own rate.** Held until that rate is published |

So one seller can't show both CGST + SGST and CGST + UTGST. **Start with IN1.** IN2 can already sell to other States, with its own number series. Its sales within Maharashtra wait for the SGST rate (decision 3).

**Test GSTINs.** They are made up and pass the check character. They haven't been looked up: never use them outside the test organization.

| For | GSTIN |
|---|---|
| Seller IN1, and the buyer in Chandigarh | `04AAAAA0000A1ZA` |
| Buyer in Karnataka | `29AAAAA0000A1ZY` |

### 6a. Set the company up

| # | Action | Role | Screen | Waits for next |
|---|---|---|---|---|
| 1 | Open the move for the test organization | Platform administrator | Super Admin → Rollout controls | A **different** platform administrator |
| 2 | Confirm it | The second platform administrator | Rollout controls, "Waiting for a decision" | Org Admin |
| 3 | Add the company | Org Admin | Set up a country, step 2 | Nobody |
| 4 | Record the GSTIN | Org Admin | Set up a country, step 3 | Finance Approver |
| 5 | Approve the GSTIN | Finance Approver | Approvals | Nobody |
| 6 | Send the four sale types | Org Admin | Set up a country, step 4 | **Zoiko's Tenant Tax Approver** (not the Finance Approver) |
| 7 | Add the product, then its tax code and SAC | Billing Admin, then Org Admin | Products & Pricing, then Set up a country, step 5 | Finance Approver |
| 8 | Approve the tax code | Finance Approver | Approvals | Nobody |
| 9 | Add the customers, their tax addresses and GSTINs, and record the GSTIN check | Billing Admin, then Org Admin for the address | Customers, Set up a country step 6, then Customer tax evidence | Nobody |
| 10 | Set the number series, then request the move | Org Admin | Set up a country, step 7 | Finance Approver, then the Tenant Tax Approver |

- [ ] **Two platform administrators:** Rollout controls → **Moving a company to automatic tax** → **Turn on for…**, the test organization only, with a reason. A different administrator clicks **Confirm**.
- [ ] **Org Admin**, **Settings**, Tax: set the tax label to **GST**. The default is VAT. Indian invoices of a company on automatic GST always say GST, but other pages and documents use this label.
- [ ] **Org Admin**, **Tax overview → Set up a country → India**. Read the note at the top of the company step: it repeats the two pre-checks (Rs 5 crore, and exempt from e-invoicing).
- [ ] **Org Admin**, step 2 → **Add a company in India**:

| Field | Type |
|---|---|
| Short code, legal name | `IN1`, Test India IN1 Pvt Ltd |
| Street address, town, PIN code | 1 Sample Road, Chandigarh, 160017 |
| State or Union territory | Chandigarh. Required: it decides the tax |

- [ ] **Org Admin**, step 3: the GSTIN `04AAAAA0000A1ZA`, valid from 1 April 2026. The page refuses one with a wrong check character, or of another State than the company's. Once it is approved, the app fills in the number printed on invoices.
- [ ] **Finance Approver:** approve it in **Approvals**. Until then the GSTIN isn't active. This applies on every screen when the organization has a Finance Approver, so assign that role first.
- [ ] **Org Admin**, step 4: tick all four sale types, start date today or earlier, **Send for approval**. The page says that sales within the State are held until its SGST rate is published.
- [ ] **Tenant approver:** decide them in Super Admin → **Tenant Approvals**. This person must not have drafted, submitted, approved or published an Indian market.
- [ ] **Billing Admin**, **Products & Pricing**: "SaaS plan", INR 1,000.00.
- [ ] **Org Admin**, step 5: tax code `DIG-STD` and SAC `998314`, then **Send tax codes for approval**. Both are needed. A product whose approved tax code has no SAC is listed here too. The rule pack and the PDF take the SAC from here. **Finance Approver:** approve it.
- [ ] **Billing Admin**, **Customers**: a buyer in Karnataka and a buyer in Chandigarh, currency INR. **Org Admin**, step 6: confirm the address of each with its **State** and PIN code. A customer without a State is held.
- [ ] **Billing Admin**, **Customer tax evidence → Add tax ID**: the GSTIN of each, type `GSTIN`, country India. Then **Record GSTIN check**: what the official GST portal shows, the date, and the name and status shown there. **A customer whose GSTIN isn't checked is held.** For the made-up GSTINs of this test, write "Test data, not looked up" as the reference. Never do that for a real customer.
- [ ] **Number series**, step 7: the first Indian company needs nothing. Invoices are `IV/2026-27/00001` and credit notes `CN/2026-27/00001`, exactly the 16 characters rule 46(b) allows. A second one needs its own series of **at most 2 characters**: the page asks for it and suggests free ones, for example `I2` and `C2`. Set it before the first invoice: it can't change afterwards.
- [ ] **Org Admin**, step 7: ask for the move with today's date. **Finance Approver** approves, then the **Tenant approver** confirms.

### 6b. Invoices

One "SaaS plan", INR 1,000.00. Don't type any tax.

| Customer | Invoice must show |
|---|---|
| Karnataka | IGST 18%: 180.00. Total 1,180.00 |
| Chandigarh | CGST 9%: 90.00 and UTGST 9%: 90.00. Total 1,180.00 |

- [ ] Finalize each, download the PDF, and check it against rule 46 (IN-21 p.43):

| Rule 46 | Item | Today |
|---|---|---|
| (a) | Seller's name, address, GSTIN | Printed. Issue is blocked without the GSTIN |
| (b), (c) | Number of up to 16 characters; date | Printed |
| (d) | Buyer's name, address, GSTIN if registered | Printed: the verified GSTIN the tax was worked out with |
| (e), (f) | Unregistered buyer: State and its code | Printed, for example "State: Karnataka (29)" |
| (g), (h) | SAC; description | Printed |
| (j), (k) | Total value; taxable value | Printed |
| (l), (m) | Rate and amount of each tax | Printed |
| (n) | Place of supply with the name of the State, between States | Printed on every invoice, for example "Karnataka (29)" |
| (p) | Whether the tax is payable on reverse charge | Printed: "No" |
| (q) | Signature | "This is a computer-generated document issued electronically" instead of a signature. The rule waives it for an electronic invoice under the IT Act 2000 (p.44). For the accountant |

- [ ] The title is "Tax Invoice".
- [ ] **Review flag:** give the Karnataka customer a billing address in Chandigarh and make a new draft. The tax is still IGST 180.00, and the invoice page shows "Review before issuing" with both States. The flag isn't on the PDF. Then put the address back.

### 6c. Credit note

- [ ] **Billing Admin:** credit the Karnataka invoice in full, reason "Order cancelled". **Finance Approver:** approve it. **Billing Admin:** **Issue and apply**.
- [ ] Check the PDF against rule 53(1A) (IN-21 p.48):

| Rule 53(1A) | Item | Today |
|---|---|---|
| (a) to (d) | Seller with GSTIN; "Credit Note"; number; date | Printed |
| (e) | Buyer's name, address, GSTIN if registered | Printed |
| (f) | Unregistered buyer: State and its code | Printed |
| (g) | Number and date of the original invoice | Printed |
| (h) | Taxable value, **rate** and amount of the tax | Printed: 1,000.00, 18%, IGST 180.00 |
| (i) | Signature | The same statement. For the accountant: does the waiver cover credit notes? |

- [ ] **Debit note:** make one for the Chandigarh or Karnataka invoice. It prints the same place of supply as its invoice, and "This is a computer-generated document issued electronically".

### 6d. Held cases

Each one must be refused with its reason, and must never show 0%.

| Case | Reason shown |
|---|---|
| Product without a SAC | "the line needs a valid SAC" |
| Product with service code `998431`, which can be an e-book | "service code 998431 can be an e-book" |
| Product with a telecommunication code, for example `998413` | "Telecom services in India use special place-of-supply rules that aren't set up yet" |
| Company whose GSTIN is of another State than the company | "The company's GSTIN is registered in …", on **Finalize** |
| Customer outside India (export) | "… is not in the tax reference registry", or outside the pack's coverage for a country Zoiko knows |
| Buyer marked "Buyer is an SEZ unit: Yes" (set by an Org Admin or Finance Approver) | "SEZ supply rules are not approved" |
| Customer without a confirmed address | "The customer's tax address is not confirmed" |
| Customer with a GSTIN that isn't checked | "the buyer's GSTIN is not verified" |
| Tax date before 22 September 2025 | "no single positive published …" rate |
| Company without a GSTIN in Primary tax ID | "Add a valid GSTIN for the company that issues this invoice", on **Finalize** |
| Invoice in USD | "priced in USD, not INR" |
| Seller and customer in the same State | "no single positive published IN-SGST standard rate", until that rate is published |

## 7. Before a real company goes live (DRAFT)

- [ ] Everything in step 6 passed, and the Tax Lead has seen the PDFs.
- [ ] An Indian chartered accountant has confirmed the seven decisions in `DEC-2026-12-29-IN-B5`, and the signature question in 6b and 6c.
- [ ] Every customer GSTIN has a recorded check from the official GST portal.
- [ ] Both pre-checks above are answered for the real company.
- [ ] The real company's GSTIN is the same in Legal entities and in Registrations, and a person has checked it on the official GST portal. The app checks only its form.
- [ ] Its State has a published SGST rate, or it is in a Union territory without a legislature (UTGST).
- [ ] What it sells is in Heading 9983 or in a released code of Heading 9984 (starting 99843, 99844 or 99845, except 998431), isn't advertising in print media or work for renewable energy plants, and isn't one of the special cases of IGST Act s 12(3) to (14), such as training, events, property or telecommunication (IN-GAP-15).
- [ ] A different person approves: the account that published the Indian markets can't approve a company's Indian requests.

## If something goes wrong

- **Not yet submitted:** the Maker uses **Amend** or **Withdraw draft**. **Submitted:** the Checker rejects it with a reason.
- **To stop India at once:** Market availability, **Pause India GST**. A Tax Reviewer asks; a different Tax Publisher approves with MFA.
- **Wrong and published:** don't edit it. Stop, tell the Tax Lead, and issue no Indian invoices until it is settled.
