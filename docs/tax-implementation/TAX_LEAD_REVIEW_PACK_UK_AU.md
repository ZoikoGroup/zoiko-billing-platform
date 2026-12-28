# Tax Lead review pack: UK VAT and AU GST (DRAFT)

**Draft prepared by engineering - not tax advice - pending Tax Lead review.** Prepared 14 December 2026. Nothing here is approved, signed or published; no tenant is affected.

## 1. What you are being asked to do

1. Read each rule below with the source it cites. Say agree, change, or reject.
2. Answer the numbered questions in section 4.
3. Sign (or reject) each fixture in section 3.
4. Approve and publish the pack versions and rates in the app (section 5). Until you do, no calculation can use any of this.

Where a source could not be read by engineering the value is **EMPTY**: it was not filled from memory. Australia is entirely EMPTY because the ATO website refused automated access.

## 2. Rules

### United Kingdom VAT (pack GB-VAT-DOMESTIC-SERVICES)

| Rule | Topic | Draft value | Cited source | In code today | Fixtures that depend on it |
|---|---|---|---|---|---|
| UK-R01 | standard rate | 20% | UK-01 (VERIFIED); UK-02 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES v1, v2, v3 (GENERAL -> STANDARD; the rate is a published registry row, never in code) | DRAFT-UK-001, DRAFT-UK-002, DRAFT-UK-005, DRAFT-UK-006, DRAFT-UK-007, DRAFT-UK-008 |
| UK-R02 | reduced rate | 5% | UK-01 (VERIFIED); UK-02 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES v2, v3 (REDUCED) | DRAFT-UK-001, DRAFT-UK-002, DRAFT-UK-005, DRAFT-UK-006, DRAFT-UK-007, DRAFT-UK-008 |
| UK-R03 | zero rate | 0% | UK-01 (VERIFIED); UK-02 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES v2, v3 (ZERO_RATED, needs a published row that states 0) | DRAFT-UK-001, DRAFT-UK-002, DRAFT-UK-005, DRAFT-UK-006, DRAFT-UK-007, DRAFT-UK-008 |
| UK-R04 | exempt | **EMPTY** | UK-02 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES v2, v3 (EXEMPT, needs a published row that states 0) | DRAFT-UK-001 |
| UK-R05 | place of supply, B2B | where the customer belongs | UK-06 (VERIFIED) | NOT_IMPLEMENTED | DRAFT-UK-003 |
| UK-R06 | place of supply, B2C | where the supplier belongs | UK-06 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES (UK seller, UK buyer only) | DRAFT-UK-003 |
| UK-R07 | reverse charge, B2B | almost all B2B services except exempt | UK-08 (VERIFIED) | NOT_IMPLEMENTED | DRAFT-UK-003 |
| UK-R08 | digital services to consumers, location evidence | **EMPTY** | UK-07 (NOT_RETRIEVED) | NOT_IMPLEMENTED | DRAFT-UK-004 |
| UK-R09 | pricing mode and rounding | **EMPTY** | UK-04 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES: PER_LINE / HALF_UP is an engineering PROPOSAL for the Tax Lead to confirm | DRAFT-UK-002, DRAFT-UK-009 |
| UK-R10 | invoice field requirements | **EMPTY** | UK-05 (NOT_RETRIEVED) | NOT_IMPLEMENTED | - |
| UK-R11 | registration dependency | **EMPTY** | UK-03 (VERIFIED) | GB-VAT-DOMESTIC-SERVICES (activation required) and the issuance gate | - |
| UK-R12 | effective dates | standard rate 20% from 4 January 2011 | UK-01 (VERIFIED) | registry rate versions and RulePackService (valid_from / valid_to) | DRAFT-UK-001, DRAFT-UK-002, DRAFT-UK-005, DRAFT-UK-006, DRAFT-UK-007, DRAFT-UK-008 |
| UK-R13 | FX for VAT | **EMPTY** | UK-09 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | - |

- **UK-R01**: Services in the standard-rated category are charged at the standard rate. Source quote: 'Standard rate | 20% | Most goods and services'; 20% since 4 January 2011.
- **UK-R02**: Services in the reduced-rated category are charged at the reduced rate. Which services qualify comes from UK-02; the Tax Lead assigns tax codes.
- **UK-R03**: Services in the zero-rated category are zero-rated: 0% with a legal reason, not 'no tax'. 
- **UK-R04**: Exempt services are exempt: a distinct outcome from zero-rated. No rate; the category list is on UK-02.
- **UK-R05**: B2B services: the place of supply is where the customer belongs. A UK seller to a non-UK business is outside this pack (NOT_DETERMINED). The Tax Lead decides the out-of-scope treatment and evidence.
- **UK-R06**: B2C services: the place of supply is where the supplier belongs (general rule). The digital-services exception is UK-R08.
- **UK-R07**: The reverse charge applies to almost all B2B supplies of services except exempt supplies. Applies to the buyer of a cross-border supply; outside this pack.
- **UK-R08**: EMPTY. Source not read (guessed URLs returned 404). Fetch Notice 741A section 14 and Notice 700 section 4.8.4.
- **UK-R09**: EMPTY. The Notice 700 rounding section (17.5) was only seen in a summary, not verbatim.
- **UK-R10**: EMPTY. Source not read. Fetch Notice 700/21 and list the required fields.
- **UK-R11**: A seller entity with no approved UK activation gets NOT_DETERMINED, never 0%. Registration threshold GBP 90,000 is information only; the engine does not test turnover.
- **UK-R12**: Rates and pack versions are effective-dated; the tax date selects the version. 
- **UK-R13**: EMPTY. Source refused (403) and the old collection is withdrawn. Fetch the trade-tariff exchange rates page.

### Australia GST (pack AU-GST-DOMESTIC-SERVICES)

| Rule | Topic | Draft value | Cited source | In code today | Fixtures that depend on it |
|---|---|---|---|---|---|
| AU-R01 | GST rate | **EMPTY** | AU-01 (NOT_ACCESSIBLE) | AU-GST-DOMESTIC-SERVICES v1, v2 (rate comes from a published registry row) | DRAFT-AU-001 |
| AU-R02 | B2C imported services and digital products (non-resident regime) | **EMPTY** | AU-02 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | DRAFT-AU-002, DRAFT-AU-003 |
| AU-R03 | B2B, GST-registered business customer | **EMPTY** | AU-02 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | DRAFT-AU-002, DRAFT-AU-003 |
| AU-R04 | GST-free export of services | **EMPTY** | AU-05 (NOT_ACCESSIBLE) | AU-GST-DOMESTIC-SERVICES v2 (GST_FREE row, only for domestic scope; exports are NOT_IMPLEMENTED) | - |
| AU-R05 | tax invoice requirements | **EMPTY** | AU-03 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | - |
| AU-R06 | registration threshold | **EMPTY** | AU-04 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | - |
| AU-R07 | rounding | **EMPTY** | AU-06 (NOT_ACCESSIBLE) | AU-GST-DOMESTIC-SERVICES: engineering PROPOSAL for the Tax Lead to confirm | - |
| AU-R08 | FX for GST | **EMPTY** | AU-07 (NOT_ACCESSIBLE) | NOT_IMPLEMENTED | - |
| AU-R09 | ABN rules and lookup | **EMPTY** | AU-08 (NOT_ACCESSIBLE); AU-09 (NOT_ACCESSIBLE) | vendor kit for ABN Lookup (needs a GUID) | - |
| AU-R10 | registration dependency | **EMPTY** | AU-04 (NOT_ACCESSIBLE) | AU-GST-DOMESTIC-SERVICES (activation required) and the issuance gate | - |
| AU-R11 | effective dates | **EMPTY** | AU-01 (NOT_ACCESSIBLE) | registry rate versions and RulePackService (valid_from / valid_to) | DRAFT-AU-001 |

- **AU-R01**: EMPTY. Fetch the ATO GST page.
- **AU-R02**: EMPTY. Fetch the ATO page on GST on imported services and digital products.
- **AU-R03**: EMPTY. Same source as AU-R02.
- **AU-R07**: EMPTY. URL itself unconfirmed.
- **AU-R08**: EMPTY. URL itself unconfirmed.
- **AU-R10**: A seller entity with no approved AU activation gets NOT_DETERMINED, never 0%. The threshold value itself is EMPTY.
- **AU-R11**: Rates and pack versions are effective-dated; the tax date selects the version. 

Source rows (URLs, dates, quotes) are in `sources/SOURCE_REGISTER.md`.

## 3. Fixtures to sign

Files: `backend/tests/fixtures/golden_draft/uk_au_draft_v1.json`. Run result against the draft code: every fixture with an expected value matches the code; nothing was adjusted to fit. You can sign or reject each one in the app (section 5, step 6), which records your decision as gate-04 evidence. A fixture you do not sign stays a draft. The acceptance matrix moves a row to PROVEN only when the signed record is also placed in `backend/tests/fixtures/golden_signed/` (see the template there): the in-app signature does not replace that step.

| Fixture | Spec row | Case | Expected (draft) | State |
|---|---|---|---|---|
| DRAFT-UK-001 | spec04 T01 / spec05 T01 | UK standard rate, tax-exclusive price | {"tax": "20.00", "lines": [{"outcome": "STANDARD", "rate": "20", "tax": "20.00"}]} | matches the code |
| DRAFT-UK-002 | spec04 T01 / spec05 T01 | UK standard rate, tax-inclusive price (gross 120.00 contains 100.00 net) | {"net": "100.00", "tax": "20.00", "gross": "120.00"} | runs in the end-to-end test |
| DRAFT-UK-003 | spec04 T02 / spec05 T02 | UK seller, business buyer in another country (cross-border B2B services) | {"tax": null, "lines": [{"outcome": "NOT_DETERMINED", "rate": null, "tax": null}]} | matches the code |
| DRAFT-UK-004 | spec04 T03 / spec05 T03 | UK B2C digital service, location evidence | EMPTY | blocked: EMPTY: the location-evidence rule (UK-07) was not read; nothing is ass |
| DRAFT-AU-001 | spec04 T04 / spec05 T04 | Australia, consumer, taxable | EMPTY | blocked: EMPTY: the GST rate source (AU-01) refused automated access (403); no  |
| DRAFT-AU-002 | spec04 T05 / spec05 T05 | Australia, GST-registered business customer | EMPTY | blocked: EMPTY: AU-02 refused automated access (403). |
| DRAFT-AU-003 | spec04 T05 / spec05 T05 | Australia, non-resident regime (overseas seller, Australian consumer) | EMPTY | blocked: EMPTY: AU-02 refused automated access (403). The pack has no non-resid |
| DRAFT-UK-005 | spec05 T06 | Rate boundary: last day at the old rate, first day at the new rate | per date, see file | matches the code |
| DRAFT-UK-006 | spec05 T07 | Overlapping rules are rejected | {"rejected": true} | matches the code |
| DRAFT-UK-007 | spec05 T08 | Recurring renewal across a rate change: each period takes the rate of its own tax date | per date, see file | matches the code |
| DRAFT-UK-008 | spec05 T09 | Partial credit note uses the ORIGINAL invoice's tax basis even after a rate change | {"credit_tax": "-8.00"} | runs in the end-to-end test |
| DRAFT-UK-009 | spec05 T10 | Rounding: three lines, per-line rounding (the pack's declared rule is an engineering proposal, UK-R09) | {"tax": "20.01", "lines": [{"outcome": "STANDARD", "rate": "20", "tax": "6.67"}, {"outcome": "STANDARD", "rate": "20", "tax": "6.67"}, {"outcome": "STANDARD", "rate": "20", "tax": "6.67"}]} | matches the code |

## 4. Questions for the Tax Lead

1. UK B2B cross-border (UK-R05, DRAFT-UK-003): a UK seller to a business abroad. Which legal outcome and which buyer evidence do you want (out of scope, with what proof)? The code returns NOT_DETERMINED until you decide.
2. UK B2C digital services, location evidence (UK-R08): please supply or confirm the rule and evidence standard (Notice 741A section 14 was not read).
3. UK rounding (UK-R09, DRAFT-UK-009): confirm the proposal PER_LINE with half-up, or state the rule from Notice 700 section 17.5.
4. UK invoice fields (UK-R10): confirm the required VAT invoice fields from Notice 700/21 (not read).
5. UK FX for VAT (UK-R13): confirm which HMRC rate to use; the trade-tariff page refused automated access.
6. UK registration (UK-R11): the engine only checks that an approved UK activation exists; it does not test turnover against GBP 90,000. Is that acceptable?
7. UK reduced, zero and exempt (UK-R02 to R04): which tax codes should map to each treatment? Engineering assigns none.
8. Australia: please supply the GST rate and effective date (AU-R01) from the ATO; the page refused automated access.
9. Australia non-resident regime and GST-registered business customers (AU-R02, AU-R03): not implemented; please confirm the rule and evidence you want.
10. Australia GST-free exports, tax invoice fields, registration threshold, rounding, FX (AU-R04 to R08): all EMPTY; please supply or approve fetching.
11. ABN (AU-R09): confirm the validation rule; the ABR pages refused automated access.
12. Rate boundaries (DRAFT-UK-005, 007): the fixtures use SYNTHETIC rates to prove date selection. Do you want signed fixtures with a real historical rate change as well?
13. Which of the current pack versions (v1 domestic, v2 treatments) should be the default for the UK and for Australia when published?

## 5. How to approve in the app

Roles: a person with the **tax_reviewer** role prepares; you act as **tax_publisher** (a different person from the preparer, with a fresh MFA check). A reviewer cannot approve their own work.

1. Super Admin, Tax Control Center, **Rule packs**: the reviewer chooses the pack under the catalogue and selects **Register draft** (UK and AU, version 2 first), attaches the golden-test report, and selects Validate, then Submit for approval.
2. Tax Control Center, **Approvals inbox** (filter: Rule packs), or the pack's detail view: you read the declaration (coverage, rounding, required facts, source dependencies) and select **Approve** (MFA), or **Reject** with a written reason to send it back (this is the way to request changes).
3. After approval, select **Publish** (MFA) with the start date (the tax date from which the pack applies). Publishing is refused if a source it depends on is not approved or the regression report is not current.
4. Rates are separate: Tax Control Center, **Rates & change review**: the reviewer stages the rate with its source row, you approve and publish. No rate exists in code.
5. Market availability and tenant activation are separate steps in **Market availability**; until you publish them no tenant sees any of this.
6. **Review comments and fixtures, in the app** (Tax Control Center, Rule packs, open the pack, section **Review in the app**; shown while the pack is not yet approved):
   - Under **Rules**, each draft rule has a comment thread. A tax reviewer or a tax publisher can add a comment and reply. Use it for your questions; they are kept in the audit log.
   - Under **Fixtures**, each fixture shows the expected values and the code result side by side. As tax publisher choose **Sign** (MFA check) when they agree, or **Reject** with a reason when they do not. **Sign** is greyed out, with the reason beside it, if you drafted the pack or if the values differ.
   - The fixtures and code results belong to the version you opened: version 3 runs version 3's own code and also lists DRAFT-UKB5-001 to 008. A decision made earlier on another version's results does not count; decide it again.
   - **Review status** at the top counts fixtures signed, rejected and pending.
   - A signature records who, when, the fixture id and version, expected and actual values, the pack version and its code hash. It never approves, publishes or activates the pack: that stays steps 2 and 3.
