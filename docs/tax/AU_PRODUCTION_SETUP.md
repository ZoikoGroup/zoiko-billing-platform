# Australia: setting up GST in the live app

**Status: DRAFT for the Tax Lead.** Follow the steps in order and tick each box only after doing it. This page approves
nothing: approvals are made in the app by the people named. Steps 1 to 5 were rehearsed on a test database with every approval
check switched on (`backend/tests/test_au_production_setup.py`). Nobody has run them in production from this page.

## Who does what

| Short name | Role in the app | Does |
|---|---|---|
| **Maker** | Tax Reviewer | Registers, types, validates, runs checks, submits |
| **Checker** | Tax Publisher (Tax Lead) | Signs fixtures, approves, publishes. Never their own work |
| **Tenant approver** | Tenant Tax Approver | Approves the test company's sale types and its switch to automatic tax |
| **Org Admin, Billing Admin, Finance Approver** | Roles in the test organization | Set the company up, bill, approve |

- Steps 1 to 5 need two people. One person can't be both Tax Reviewer and Tax Publisher.
- **Step 6 needs a third Zoiko person.** Whoever drafted, submitted, approved or published an Australian market can't decide a
  company's request for that market. The app says "You authored or published this market; a different approver must decide tenant
  proposals for it." So neither the Maker nor the Checker of step 5 can be the Tenant approver.
- Approve, reject and publish ask for an MFA code when MFA step-up is on. Set MFA up in advance: a new device has a waiting
  period.
- Every approve, reject and publish needs a reason of at least 10 characters.

**My actions** (the bell list at the top of every page) shows what waits for you, opens it in place, and says who has to decide
the rest. This page describes the app with the release of items 203 to 235 (29 December 2026). Where the older app differs, it
says "before that release".

**Less typing, with the release of items 236 to 279** (30 December 2026). These fill in, suggest and check. A person still
confirms, signs, approves and publishes every step below, and can change what was filled in:

- **Launch a country** (a tab of the Tax Control Center) shows every step from the sources to the pilot, who owns it and what is next.
- Step 1: **Compare with manifest** on the Source register compares a list of file hashes with the captured evidence.
- Step 5: choose Australia in the country filter, then **Draft all sale types for Australia** makes the four drafts. In a draft,
  **Fill from records** fills a gate from what the app already holds, and says so when a record is missing.
- After step 5: **Pilot readiness** has the go/no-go record (PDF and Word), its named sign-offs and the pause rehearsal.

All pages in steps 1 to 5 are under **Super Admin → Tax & Compliance → Tax Control Center**.

## Before you start

- [ ] Pull requests #230 (adjustment notes), #236 (double-credit fix) and #238 (ABN check) are merged and deployed. The deploy also loads the authority
      `AU-LEG`, which step 1 needs.
- [ ] The P0 gaps in [au_pilot_evidence/GAPS.md](au_pilot_evidence/GAPS.md) have been read.
- [ ] **The pilot company is not a GST branch and not in a GST group.** Ask the company and write down who confirmed it and when:
      name ____________ date ____________. If it is either, stop: it stays out of the pilot until the app has a branch-number
      field (Tax Lead, 29 Dec 2026).
- [ ] The maker has the original PDFs. They are not in git. File names and SHA-256 values are in
      [MANIFEST_AU.csv](../tax-implementation/sources/MANIFEST_AU.csv).
- [ ] The Tax Lead has reviewed the quotes in [SOURCE_REGISTER.md](../tax-implementation/sources/SOURCE_REGISTER.md) and the
      decisions at the end of this page.

## 1. Sources

Page: **Source register**.

**There is no "Approve" button for a source.** Capturing the evidence records the person who uploads it as its reviewer, and the
app then counts the source as approved. The second person's check happens when the Checker approves the rate and the rule pack
that cite it. So the Checker should open each source and compare its SHA-256 with the manifest before step 2.

**Needed before the rule pack can be validated: S16, AU-05, AU-06 and AU-10.**

| Handoff ref | Authority | Source tier | Permanent URL | File to upload |
|---|---|---|---|---|
| S16 | `AU-ATO` | Official guidance | Already registered by Zoiko's seed. **Don't register it again**; open it | `S16_GST-topic_2026-12-28.pdf` |
| AU-05 | `AU-ATO` | Official guidance | `https://www.ato.gov.au/businesses-and-organisations/international-tax-for-business/australians-doing-business-overseas/exports-and-gst` | `AU-05_Australians-doing-business-overseas-topic_2026-12-28.pdf` |
| AU-06 | `AU-ATO` | Official guidance | `https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/tax-invoices/when-and-how-to-issue-tax-invoices` | `AU-03_Tax-invoices-topic_2026-12-28.pdf` (the rounding section is inside this file, p.2-3) |
| AU-10 | `AU-LEG` | Primary legal instrument | `https://www.legislation.gov.au/C2004A00446/2026-01-01/2026-01-01/text/original/pdf/1` | Volume 1 of the GST Act: `AU-10a_GST-Act-1999-Vol1-C96_2026-12-28.pdf` |

For each one:

- [ ] **Maker:** click **Register source** (not for S16). Choose the authority and tier above. **Acquisition method**: "Manual
      verified extraction". **Language**: `en`. Copy the title and URL from the source register. **Citation**: the title and the
      section, for example "GST Act 1999, Compilation No. 96, s 1-2 and s 9-70". Click **Register**.
      For AU-10, add the attribution to **Internal notes**: "Sourced from the Federal Register of Legislation at 23 December 2026.
      For the latest information on Australian Government law please go to https://www.legislation.gov.au. Licence: CC BY 4.0,
      https://creativecommons.org/licenses/by/4.0/"
- [ ] **Maker:** open the source. Under **Capture evidence**, choose the file and the **Redistribution permission**.
      - Choose **Permitted** for all four. The publishers' own terms allow it: legislation.gov.au is CC BY 4.0, and each ATO file
        prints a notice allowing copying and distribution. Both are quoted in the source register, "Licences".
      - Don't choose "Denied" or "Unknown" here: "Denied" blocks the rule pack, and "Unknown" blocks the rate.
- [ ] **Maker:** submit. Check the file twice first: evidence can't be changed. A mistake needs a new revision of the source.
- [ ] **Checker:** open the source and compare "SHA-256 (computed by the server)" with the manifest. AU-06 uses the hash in the
      manifest's AU-03 row, and AU-10 uses the row "AU-10a (check)". Then fill in the table. **Don't start step 2 until all four
      rows are signed.**

| Source | SHA-256 matches the manifest (yes / no) | Checker's name | Date |
|---|---|---|---|
| S16 | | | |
| AU-05 | | | |
| AU-06 | | | |
| AU-10 | | | |

**For the record only. Going live doesn't depend on these:**

| Handoff ref | Authority | Tier | State |
|---|---|---|---|
| AU-19 Adjustment Note determination | `AU-LEG` | Primary legal instrument | Ready to register: `AU-19_F2022L01272-Adjustment-Note-Determination_2026-12-28.pdf` |
| AU-20 Australia's territories | `AU-LEG` | Official guidance | Ready to register: `AU-20_FRL-Territories_2026-12-28.pdf` |
| AU-18 Australia Post postcodes | – | – | Kept in the repository's source register only (Tax Lead). Don't register it |
| AU-21 LCR 2016/1, AU-23 GSTR 2013/2 | `AU-ATO` | Official guidance | Ready to register: `AU-21_LCR-2016-1-GST-and-carrying-on-an-enterprise-in-Australia_2026-12-29.pdf`, `AU-23_GSTR-2013-2-adjustment-notes_2026-12-29.pdf` |
| AU-22 GSTR 2013/1 | `AU-ATO` | Official guidance | Read, but the PDF has no copyright notice: keep the link and hash only (repository register). Don't upload it |

## 2. Rate: 10%

Page: **Rates & change review**. An empty Australian row is already there (AU-GST, tax code STANDARD). **Fill that row in; don't
click "Stage rate"**.

- [ ] **Maker:** open the AU-GST row and click **Enter the rate**.

| Field | Type or choose |
|---|---|
| Component, tax code, product scope, rate kind | Already set: `AU-GST`, `STANDARD`, `GENERAL`, Standard |
| Rate % | `10` |
| Legal source | **AU-10** |
| Valid from | 1 July 2000 |
| Valid to | Leave empty |
| Owner | The Tax Lead |

AU-10 states both facts. S16 supports the 10% but doesn't give the date.
  - Rate, s 9-70 (Vol 1 p.56): "The amount of GST on a *taxable supply is 10% of the *value of the taxable supply."
  - Date, s 1-2 (Vol 1 p.31): "This Act commences on 1 July 2000."

- [ ] **Maker:** click **Save changes**, then **Validate**.
- [ ] **Maker:** click **Run regression**.
- [ ] **Maker:** under "Retroactive analysis preview", click **Run preview**. It is required because the rate covers past dates.
      Read the result.
- [ ] **Maker:** click **Submit for approval** and give a reason, for example "Australian GST standard rate, GST Act s 9-70".
- [ ] **Checker:** check the rate, date, source, regression and preview, then **Approve**, then **Publish**.
- [ ] **Result:** the row says Published, at 10% from 1 July 2000.

**Finish this step before step 3.** The rule pack's fixtures can't be signed until the rate is published.

## 3. Rule pack: AU-GST-DOMESTIC-SERVICES version 3

Page: **Rule packs**.

- [ ] **Maker:** under "Available in code", find `AU-GST-DOMESTIC-SERVICES` and register **version 3** as a draft. Check that its
      code hash is `6268210730fa945de22c2f67ab77f5deb49c113ac538f26561bb22d13cecace8`.
- [ ] **Maker:** attach the golden report:

| Field | Value |
|---|---|
| Suite | `tests/test_au_b5_digital_pack.py` |
| Commit | The commit on `main` that was deployed |
| Passed | `39` (check it against that CI run) |
| Failed | `0` |
| CI run URL | The green CI run for that code |
| Notes | "Fixtures DRAFT-AUB5-001 to 009, also run on PostgreSQL" |

- [ ] **Leave the start date empty.** Australia has several time zones, and "Publish now" doesn't ask for one, so publishing a
      version with a start date is refused ("This pack's jurisdiction spans several time zones"). An empty start date is safe:
      a company is only taxed from the start date of its own approved sale types.
- [ ] **Maker:** click **Validate**. If it says a source is not approved, go back to step 1.
- [ ] **Maker:** click **Run regression**, then **Submit for approval** with a reason.
- [ ] **Checker:** open **Fixtures**. Read all nine and compare each result with its source line. Then click
      **Sign all pending (9)** and give a reason. If one looks wrong, reject it and stop.
- [ ] **Checker:** click **Approve**, then **Publish** → **Publish now**.
- [ ] **Result:** version 3 is Active. Versions 1 and 2 are not needed; don't register them.

## 4. Tax codes: nothing to add

Page: **Tax codes**. Australia needs no new codes. `DIG-STD` (digital services) and `SVC-STD` (services) are shared by all
countries.

- [ ] **Maker:** check that the published set contains both codes, with supply types "Digital services" and "Services" and the
      general rate band. If one is missing, stop and tell the Tax Lead. Don't draft a set just for Australia.

## 5. Markets: all four sale types

Page: **Market availability**. Do this four times, once for each transaction class:

- [ ] Services to businesses
- [ ] Services to consumers
- [ ] Digital services (such as software or SaaS) to businesses
- [ ] Digital services (such as software or SaaS) to consumers

For each one:

1. **Maker:** click **Draft availability**. Jurisdiction **AU — Australia**, tax type **GST**, the class above, mode
   **Native rulepack approved**. Leave "Tenants may configure their own approved rate here" unticked.
2. **Maker:** fill in gates 01 to 06 with the table below. Replace the parts in `<…>` with the real numbers from the app. Leave
   gate 07 as it is.
3. **Maker:** **Save draft**. The market now has its own number: it is in the title of the panel, for example "#9 · AU GST".
4. **Maker:** fill in gate 07 with that number: click **Mark gate 07 passed with it**, or use **Amend** and type
   `Market availability #9, AU GST`. Never leave the text `#<number>` in it.
5. **Maker:** **Validate**, then **Submit for approval** with a reason. The message says who it was sent to.
6. **Checker:** open each reference. For gate 07, check that the number is this market's own number. Then **Approve**, then
   **Publish** → **Publish now**. Several markets of one country can be decided on one screen with one reason (Approvals inbox,
   **Approve or reject together**; Market availability, **Publish together**). Untick a market to leave it out.

**A rejected market is final.** It can't be corrected or sent again. The Maker opens it and clicks **Draft a corrected copy**. The
copy gets a new number, so gate 07 must be filled in again with the new number.

| Gate | Status | Evidence ref |
|---|---|---|
| 01 Legal authority and usage rights (required) | Passed | `AU-LEG: GST Act 1999 s 9-70 (AU-10)` |
| 02 Source provenance and freshness (required) | Passed | `S16, AU-05, AU-06, AU-10: captured <date>` |
| 03 Resolution and determination tested | Passed | `Regression run <number>: 0 differences` |
| 04 Golden tests signed off (required) | Passed | `AU-GST-DOMESTIC-SERVICES v3: 9 fixtures signed` |
| 05 Provider contract, SLA, failure and recovery | Not applicable | Leave empty. **Notes**: "No tax provider is used: Zoiko's own rule pack works out the tax." |
| 06 UI explains states; audit evidence exportable | Passed | `Evidence export of rule pack #<number>, <date>` (export it from the rule pack's Evidence section first) |
| 07 Availability registry updated and visible | Passed, **only after Save draft** | `Market availability #9, AU GST`, with the real number from the panel title instead of 9 |

Mark a gate Passed only if it is true. If the regression shows differences, stop and ask the Tax Lead.

- [ ] **Result:** open **Pilot readiness** (`/super-admin/pilot-readiness`), Australia. Sources, rates, rule pack, tax codes and
      market all show as done. The company's page now shows Australia as ready instead of "preparing".

## 6. Test in the test organization

Use the **test organization only**. Send nothing to a real customer.

**Test ABN: `80 000 000 001`.** It is made up and passes the ABN check digits (AU-09). It hasn't been looked up, so it could
belong to a real business: never use it outside the test organization.

### 6a. Set the company up

**Who does what, and who it waits for next.** One person never does two halves of the same request.

| # | Action | Role | Screen | Waits for next |
|---|---|---|---|---|
| 1 | Ask to open the move for the test organization | Platform administrator | Super Admin → Rollout controls | A **different** platform administrator |
| 2 | Confirm it | The second platform administrator | Rollout controls, "Waiting for a decision" | Org Admin |
| 3 | Add the company; record the ABN | Org Admin | Set up a country, steps 2 and 3 | Finance Approver (ABN) |
| 4 | Approve the ABN | Finance Approver | Approvals | Nobody |
| 5 | Send the four sale types | Org Admin | Set up a country, step 4 | **Zoiko's Tenant Tax Approver** (not the Finance Approver) |
| 6 | Add the product with its tax code | Org Admin or Billing Admin | Products & Pricing, or step 5 | Finance Approver (tax code) |
| 7 | Approve the tax code | Finance Approver | Approvals | Nobody |
| 8 | Add the customer; confirm its address | Org Admin or Billing Admin | Customers, then step 6 | Nobody |
| 9 | Request the move | Org Admin | Set up a country, step 7 | Finance Approver |
| 10 | Approve the move | Finance Approver | Approvals | Zoiko's Tenant Tax Approver |
| 11 | Decide the sale types and the move | Tenant Tax Approver | Super Admin → Tenant Approvals | Nobody: automatic GST is on |

- [ ] **Two platform administrators, before anything else:** open the move for the **test organization only**. Without it, step 7
      of the setup page can't be sent.
  - First administrator: Super Admin → **Rollout controls** → **Moving a company to automatic tax** → **Turn on for…**. Tick the
    test organization only, type a reason, and click **Ask for the second confirmation**. The form names who can confirm.
  - A **different** platform administrator: the same page, **Waiting for a decision** at the top (also in My actions), then
    **Confirm**.
  - The full list is under the **Advanced** tab: Tax → "Tenant move from legacy to governed tax", **Applies to** = the test
    organization, **New mode** = On, a reason, **Ask for a second confirmation**. The amber box under the same row has the same
    Confirm. Before that release this was the **Rules** tab, and the box was not on the Summary tab.
- [ ] **Org Admin:** **Tax overview → Set up a country → Australia**. The page opens at the country and company you used last. To
      start Australia, open step 1 and pick it, use the country buttons at the top, or go to
      `…/billing/tax/governance/country-setup?country=AU`. **What's left** at the top lists what still has to be done and who it
      waits for.
- [ ] **Org Admin**, Company: click **Add a company in Australia**. Every part of the address has its own field:

| Field | Type |
|---|---|
| Legal name | Test AU Pty Ltd |
| Short code | `AU1` (the page suggests the next free one) |
| Street address | 1 George Street. **Only the street**: not the town, state or postcode |
| Town or city | Sydney |
| State or territory | New South Wales |
| Postcode | 2000 |
| Contact email | `au-test@example.com` |
| Contact phone | `+61 2 0000 0000` |

Click **Check and add**, read the summary, then **Add company**.

- [ ] **Fill in the AU company's legal name, address, ABN, contact email and phone before the first invoice.** The ABN is the
      next step. This is what the app does if something is missing:

| Missing | Automatic Australian GST | Automatic UK VAT |
|---|---|---|
| Legal name | Can't be saved without one | Can't be saved without one |
| ABN / VAT number | **Blocked** at issue; also when the check digits are wrong | **Blocked** at issue |
| ABN / VAT number is not the registered one | **Blocked** at issue | **Blocked** at issue |
| Address | A warning on the invoice page; it can still be issued | **Blocked** at issue |
| Contact email or phone | Not blocked, marked "(optional)". The PDF prints without them | The same: not blocked |

- [ ] **Org Admin**, ABN: enter the test ABN and a "Effective date of registration". **Finance Approver:** approve it in **Approvals**.
  - The organization must have its Finance Approver **before** the ABN is recorded.
  - Before that release, an ABN could be saved here without the Finance Approver's step and was then shown as "No tenant check
    (recorded while the organization had no Finance Approver)", although there was one. The cause was a rollout switch that was
    off (item 212). That switch is gone. Now an ABN waits for the Finance Approver whenever the organization has one, whether it
    is recorded on this page or in Tax governance > **Registrations**, and so does any change to it. An organization without a
    Finance Approver works as before: the ABN is used at once and is marked "No tenant check". An ABN that was
    recorded earlier keeps its record and says "No tenant check (the Finance Approver check for tax numbers was not switched
    on when this was recorded)".
- [ ] **Org Admin**, What you sell: tick **all four** sale types, set the start date to today or earlier, and click
      **Send for approval**. They go **straight to Zoiko's Tenant approver**. The Finance Approver doesn't approve sale types,
      unless the rollout rule "Activation request waits for the Finance Approver" was switched on for the organization (it is off by
      default).
- [ ] **Tenant approver:** decides them in Super Admin → **Tenant Approvals**. It can wait for the move and decide everything on
      one screen (last approval below). This person must not have drafted, submitted, approved or published an active Australian
      market. Since the release of items 236 to 279 the same rule covers the **move** to automatic tax, not only the sale types;
      the refusal names who can confirm.
- [ ] **Org Admin or Billing Admin**, Products: in **Products & Pricing**, create "SaaS plan". Set **Sold by** to Test AU Pty Ltd,
      **Default Price** 100.00, **Preferred Currency** AUD and **Tax code** DIG-STD. The tax code then waits for the Finance
      Approver. **Finance Approver:** approve it in **Approvals**.
- [ ] **Org Admin or Billing Admin**, Customers: first create the customer. Step 6 has **Add a customer in Australia**. Set currency
      AUD, **Billed by** Test AU Pty Ltd, country Australia, and an address in Melbourne, Victoria, 3000. Then, back in step 6,
      check the street, town, state and postcode, tick **Confirm** and click **Save confirmed addresses**. **Confirm all** does this
      for every Australian customer whose address is complete. Leave the customers of other countries alone.
- [ ] **Org Admin**, Review and send:
  - If the page says the INV or CN series is used by another company, type the short code as the new series. With `AU1`,
    invoices are numbered `AU1/2026/00001`.
  - Click **Run a dry run** and read the result. Nothing is saved.
  - Set the effective date to **today** and click **Request the move**. A past date is refused. With today's date the switch
    happens as soon as the Tenant approver confirms. A future date waits for the app's daily job, so it needs the scheduler
    (`ENABLE_RECURRING_BILLING_SCHEDULER`) to be on.
  - The person who asked sees "Waiting for: …" and **Cancel the request**, never Approve.
- [ ] **Finance Approver:** approve the move in **Approvals**. (Before that release it wasn't listed there: the Finance Approver
      approved it on the Set up a country page, step 7.)
- [ ] **Tenant approver:** Super Admin → **Tenant Approvals**. The company is one card with its sale types, the move, the readiness
      checklist and the dry run. Click **Approve all**, or untick a sale type and approve the rest. Each part is recorded
      separately. A move on its own has **Confirm the move**.
- [ ] **Result:** the page says "Automatic GST is on".

### 6b. Invoice

- [ ] **Billing Admin:** create an invoice from the Australian company, in **AUD**, for one "SaaS plan". Don't type any tax.
      Before saving, the wizard shows the GST as an "estimate, confirmed when you save". Save it.
- [ ] The screen shows **A$100.00 + A$10.00 GST = A$110.00**.
- [ ] Click **Finalize** and download the PDF. Check:
  - [ ] The title is **Tax Invoice**, with no "DRAFT" watermark
  - [ ] The Australian company's name, address, contact email and phone, not the organization's
  - [ ] **ABN 80 000 000 001**
  - [ ] Invoice number and issue date
  - [ ] The customer's name
  - [ ] Description, quantity and price; GST rate **10%** on the line
  - [ ] Total excluding GST 100.00, GST 10.00, total 110.00
  - [ ] It says GST and never VAT

### 6c. Adjustment note

- [ ] **Billing Admin:** open the invoice and click **Credit Note**. In the "Create credit note" window, choose the full
      credit and type the reason "Order cancelled". Click **Preview credit** (100.00 net, 10.00 tax, 110.00 gross), then
      **Confirm credit note**.
- [ ] **Finance Approver:** approve the credit note, with a reason of at least 10 characters. **Billing Admin:** click
      **Issue and apply to INV-…**, then confirm with **Issue and apply**.
- [ ] Download the PDF. Check:
  - [ ] The title is **Adjustment Note**, with "Credit note CN-…" under it
  - [ ] The same company name, address and ABN; the customer; the issue date; the original invoice number
  - [ ] The reason "Order cancelled"
  - [ ] GST credited 10.00 and total credited 110.00
  - [ ] No "DRAFT" watermark once it is issued
- [ ] Reason check: create a second invoice and credit it with the one-word reason "cancelled". Approving it is **refused**, and
      the message asks for a short reason of at least two words. **Finance Approver:** reject it, which voids it.

### 6d. Held cases

- [ ] A customer in New Zealand: GST is **not determined**, and the invoice can't be issued. It must not show 0%.
- [ ] A customer on Norfolk Island (postcode 2899): held in the same way.

## 7. Before a real company goes live

- [ ] Everything in step 6 passed, and the Tax Lead has seen both PDFs.
- [ ] The real company's legal name, address, ABN, contact email and phone are filled in and match its ABN record. The app
      doesn't stop an invoice for every one of these (table in step 6a).
- [ ] **Late fees:** a flat late fee is added only to invoices in the currency it was set in. An organization whose base currency
      isn't AUD charges Australian invoices only the percentage. Agree what the pilot company wants first.
- [ ] **A different person approves.** The account that published the Australian markets can't approve any company's Australian
      requests. A different Tenant Tax Approver must. Keep at least two.
- [ ] The real company's ABN has been checked by a person on the public ABN Lookup site. The app checks only the digits.

## If something goes wrong

- **Wrong draft, not yet submitted:** the Maker uses **Amend** or **Withdraw draft**.
- **Wrong and submitted:** the Checker rejects it with a reason, and the Maker starts again.
- **To stop Australia at once:** Market availability, **Pause Australia GST**. A Tax Reviewer asks with a reason; a different Tax
  Publisher approves with MFA. New invoices are held; issued invoices and their credit notes keep working. **Resume Australia
  GST** opens it again the same way. It reopens only what the pause closed: a sale type that was suspended separately stays
  suspended, and the card names it.
- **Wrong and published:** don't edit it. Stop, tell the Tax Lead, and don't issue Australian invoices until it is settled.

## Decided on 30 December 2026, for the pilot

1. **Tax numbers (item 212):** always wait for the organization's Finance Approver when there is one, on every screen.
2. **Notices for Zoiko staff (item 222):** the live count and the links in **My actions** are enough for the pilot. No notice is
   stored under the bell. *Follow-up after the pilot:* stored notices for staff need a database migration, because a notice must
   belong to an organization today (`InAppNotification.organization_id` can't be empty).
3. **Approval by policy (item 232):** stays **off** for both countries. It is decided after the pilot. Until then a person
   approves every sale type.

## Decided by the Tax Lead, 28 December 2026

1. **Rate source:** AU-10 (GST Act) for 10% from 1 July 2000, with S16 as supporting. That the rate has been 10% without a break
   since 2000 is **NOT FOUND IN SOURCES**; AU-10 is the 1 January 2026 compilation.
2. **Redistribution permission:** from each publisher's own terms. They are quoted under "Licences: Australian sources" in
   [SOURCE_REGISTER.md](../tax-implementation/sources/SOURCE_REGISTER.md).
3. **AU-18:** kept in the repository's source register only. Not needed to go live.
4. **Source approval:** for the pilot, the Checker compares the SHA-256 and signs the table in step 1. A proper second-person
   approval in the app is logged in [GAP_MAP.md](../tax-implementation/GAP_MAP.md).
