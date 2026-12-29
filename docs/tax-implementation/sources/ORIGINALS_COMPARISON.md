# Code vs official originals: comparison (DRAFT)

Prepared 23 December 2026 by engineering; **not tax advice; pending review by the Tax Reviewer**. Every "value in original" is a
quote from a file listed in `ORIGINALS_INVENTORY.md` (file id, page, section). Files live in
`docs/tax-implementation/specs/originals/` (git-ignored). Nothing here changes a calculation, a rule pack, a registry row or a
fixture.

Result codes: **MATCH** (code agrees with the original), **DIFFERENT** (code disagrees with the original), **NOT IN ORIGINALS**
(the original that would settle it was not collected), **CODE MISSING** (the original states a value or rule the code does not
hold or enforce).

Where code values live today: the rule packs hold **no rates** (rates come from published registry rows, and none are
published); `registry_seed.py` stages UK and AU standard rates with **no value**; the only concrete rates in the repository are
in **test fixtures** and the **draft rules** review list (`draft_rules_uk_au.py`). So no live tenant result depends on any value
below.

## 1. DIFFERENT (read these first)

| # | market | item | value in code (file:line) | value in original (quote, file, page) | result |
|---|---|---|---|---|---|
| D1 | IN | Which invoices need an e-invoice: **exports** | `backend/app/modules/tax/einvoice_service.py:175-179`: e-invoicing applies only when "An approved obligation covers this document AND the buyer is a GSTIN (B2B) buyer." An export invoice (foreign buyer, no GSTIN) is never e-invoiced. | IN-05a (13/2020-CT p.1) as worded until 31 Dec 2026: "in respect of supply of goods or services or both to a registered person **or for exports**". IN-05c (04/2026-CT p.1) keeps it: "(ii) supply of goods or services or both for exports". | **DIFFERENT** |
| D2 | IN | Which invoices need an e-invoice from **1 Jan 2027** | Same lines: only B2B supplies to a GSTIN buyer. | IN-05c (04/2026-CT p.1): adds "(iii) supply of goods or services or both received from an unregistered person where the tax is payable on reverse charge basis by the recipient ... or (iv) import of services"; "This notification shall come into force on the first day of January, 2027." | **DIFFERENT from 2027-01-01** (9 days away) |
| D3 | IN | Number of digits of the SAC on an invoice line | `backend/app/modules/tax/india_gst.py:97` `_SAC_RE = r"^99\d{4}$"`: exactly 6 digits, always. The India pack (`rule_packs/in_gst.py:91`) and the e-invoice builder (`einvoice_service.py:223`) refuse a line without it. | IN-11 (78/2020-CT p.1): "1. Up to rupees five crores 4 2. more than rupees five crores 6", and a seller up to ₹5 crore "may not mention the number of digits of HSN Code ... in a tax invoice issued ... to unregistered persons". | **DIFFERENT** (code is stricter: a legally valid 4-digit SAC such as 9983 is refused; no wrong tax results, but valid invoices are blocked) |

No DIFFERENT rows were found for the UK or Australia.

## 2. India: the 22 September 2025 rate changes, checked

The originals include the September 2025 rate notifications for services: **15/2025-Central Tax (Rate)**, **15/2025-Integrated
Tax (Rate)** and **15/2025-Union Territory Tax (Rate)**, all dated 17 Sep 2025 and in force "with effect from the 22nd day of
September, 2025" (IN-04-amend-2 p.1), plus 16/2025-CTR (exemptions, same date). Also the later 06/2026, 07/2026 and 08/2026
notifications (in force 1 Nov 2026).

Every India rate the code uses (all in tests; no India rate is in app code or the registry seed):

| item | value in code (file:line) | value in original | result |
|---|---|---|---|
| CGST on SAC 9983 item (ii) / 9984 | 9% (`backend/tests/test_tax_india_gst.py:64`; `test_tax_india_einvoice.py:348`) | IN-04 (11/2017-CTR p.9): "(ii) Other professional, technical and business services other than (i) above. **9** - 22 Heading 9984 ... **9**". 15/2025-CTR (p.5) changes only the **description** of item (ii) ("... other than (i) above and serial number 38 below") and omits item (ia); it does not change column (4). 05/2025-CTR and 06/2026-CTR do not touch serials 21-22. | **MATCH**, with the caveat below |
| UTGST on 9983 (ii) / 9984 | 9% (`test_tax_india_gst.py:64`) | IN-10 (11/2017-UTR p.9): "... other than (i) above. **9** - 22 Heading 9984 ... **9**"; 15/2025-UTR amends serial 21 the same way as the CGST one. | **MATCH**, with the caveat below |
| IGST on 9983 (ii) | 18% (`test_tax_india_gst.py:64`; `test_tax_india_einvoice.py:362`) | IN-09 (08/2017-ITR p.9): "(ii) Other professional, technical and business services other than (i) above. **18**"; 15/2025-ITR amends serial 21 the same way. | **MATCH**, with the caveat below |
| SGST on 9983 (ii) / 9984 | 9% (`test_tax_india_gst.py:64`) | State SGST rate notifications (IN-12) not collected. | **NOT IN ORIGINALS** |

**Caveat (important):** the base files are 11/2017, 08/2017 and 11/2017-UTR **as issued in June 2017**. They were amended many
times between 2017 and 2024; those amendments are **not** in the originals. 15/2025 itself refers to entries those amendments
created (serial 21 item (ia), serial 38), which proves they exist. The 9%/18% conclusion therefore rests on: 2017 rate 9/18, plus
05/2025, 15/2025 and 06/2026 not changing column (4) for serials 21-22. An intervening amendment could still have changed it.
**Still needed:** the CBIC consolidated ("as amended") text of 11/2017-CTR, 08/2017-ITR and 11/2017-UTR.

Other 2025/2026 India changes that the code does not use today (recorded so nobody misses them):

| item | value in original | code | result |
|---|---|---|---|
| Domestic reverse charge, 13/2017-CTR serial 15 | IN-20-amend (08/2026-CTR p.1): "for the figure "6", the figure "9" shall be substituted", from 1 Nov 2026 | No reverse-charge rule in code (`rule_packs/in_gst.py` refuses RCM) | CODE MISSING (matters only when an RCM pack is built) |
| Import reverse charge, 10/2017-ITR serial 17 | IN-18-amend (08/2026-ITR p.1): "for the figure "12", the figure "18" shall be substituted", from 1 Nov 2026 | No import/RCM rule in code | CODE MISSING (same) |
| 11/2017-CTR serials 7, 8, 10, 12 (accommodation, transport and related) | IN-04-amend-3 (06/2026-CTR) from 1 Nov 2026 | Not used by any code or fixture | not applicable to SaaS today |
| New exemption 36C (individual life insurance) | IN-19-amend-1 (16/2025-CTR p.1) from 22 Sep 2025 | Not used | not applicable to SaaS today |

## 3. United Kingdom

| item | value in code (file:line) | value in original (quote, file, page) | result |
|---|---|---|---|
| Standard rate in the registry seed | `backend/app/modules/tax/registry_seed.py:185` `("GB-VAT", "S11", None)`: staged with no rate | UK-01 p.1: "Standard rate 20% Most goods and services" | CODE MISSING (seed stays empty by design until a reviewer stages the value) |
| Standard rate and start date in fixtures | 20% from 2011-01-04 (`backend/tests/fixtures/golden_draft/uk_au_draft_v1.json:23-24`; `backend/tests/test_tax_phase3b_packs.py:186`) | UK-01 p.1: "The standard rate of VAT increased to 20% on 4 January 2011 (from 17.5%)." | MATCH |
| UK-R01 / R02 / R03 rates | "20%", "5%", "0%" (`backend/app/modules/tax/draft_rules_uk_au.py:30-36`) | UK-01 p.1: "Standard rate 20%", "Reduced rate 5%", "Zero rate 0%" | MATCH |
| UK-R04 exempt is distinct from zero-rated | statement (`draft_rules_uk_au.py:37`) | UK-01 p.1: "Some things are exempt from VAT, such as postage stamps, financial and property transactions." | MATCH |
| UK-R05 / R06 place of supply | statements (`draft_rules_uk_au.py:39-42`) | UK-06 (Notice 741A) p.6: "B2B general rule services: supplied where the customer belongs ... B2C general rule services: supplied where the supplier belongs" | MATCH |
| UK-R07 reverse charge | statement (`draft_rules_uk_au.py:43`) | UK-06 p.11: "The reverse charge applies to almost all B2B supplies of services except exempt supplies." | MATCH |
| UK-R08 digital services to consumers, location evidence | EMPTY, NOT_IMPLEMENTED (`draft_rules_uk_au.py:45`) | UK-13 p.8: "must get and keep 2 pieces of information as evidence of where a consumer normally lives." | CODE MISSING |
| UK-R09 rounding | pack: PER_LINE, HALF_UP (`backend/app/modules/tax/rule_packs/gb_vat_v2.py:21-22`); draft rule EMPTY (`draft_rules_uk_au.py:47`) | UK-04 (Notice 700) 17.5.1 p.70: per line "down to the nearest 0.1 pence ... to the nearest 1 pence or 0.5 pence ... Whatever you decide, you must be consistent." 17.5 p.70: "You may round down the total VAT payable on all goods and services shown on a VAT invoice to a whole penny." | MATCH (per-line rounding to the nearest 1p is one of the permitted methods; the Tax Reviewer still chooses) |
| UK-R10 invoice fields | EMPTY, NOT_IMPLEMENTED (`draft_rules_uk_au.py:50`), cites UK-05 | UK-05 (Notice 700/21) 4.1 p.6: "Details to include on a VAT invoice You must show the following details on any VAT invoices you issue: a sequential number ..."; same list in UK-04 16.3.1 p.64. | CODE MISSING. Note: the citation of UK-05 is **correct** (700/21 §4.1 has the list); an earlier engineering note said it was wrong. |
| UK-R13 FX for VAT | EMPTY, NOT_IMPLEMENTED (`draft_rules_uk_au.py:56`) | UK-04 7.6 p.29 (force of law, VATA 1994 Sch 6 para 11): "(a) ... you must use the UK market selling rate at the time of the supply ... (b) as an alternative, you may use the period rate of exchange published by HMRC for customs purposes"; UK-09 monthly CSV Dec 2026: "Eurozone,Euro,EUR,1.2003", "Australia,Dollar,AUD,1.9556", "India,Rupee,INR,122.8959" (per £1, 01/12/2026-31/12/2026) | CODE MISSING |
| VAT registration threshold | not in code (registration is a human-approved activation) | UK-03 p.1: "your total taxable turnover for the last 12 months goes over £90,000 (the VAT threshold)" | CODE MISSING (information only) |
| VAT Notice 741A section 14 (B2C digital) | register row UK-07 previously NOT_RETRIEVED | Read: UK-06 file covers it; evidence rule quoted from UK-13 | resolved in register |

## 4. Australia

| item | value in code (file:line) | value in original (quote, file, page) | result |
|---|---|---|---|
| Standard rate in the registry seed | `backend/app/modules/tax/registry_seed.py:186` `("AU-GST", "S16", None)` | AU-10a (GST Act s 9-70, Vol 1 p.56): "The amount of GST on a *taxable supply is 10% of the *value of the taxable supply." | CODE MISSING (seed empty by design) |
| Rate and start date in tests | 10% from 2000-07-01 (`backend/tests/test_tax_phase3b_packs.py:187`) | s 9-70 (above); s 1-2 (Vol 1 p.31): "This Act commences on 1 July 2000." | MATCH |
| Golden fixture DRAFT-AU-001 | `uk_au_draft_v1.json:207`: "EMPTY: the GST rate source (AU-01) refused automated access (403); no rate is asserted." | s 9-70 now available (above) | CODE MISSING (the fixture could now carry 10%, citing AU-10 instead of AU-01) |
| AU-R01 GST rate | EMPTY (`draft_rules_uk_au.py:58`), cites AU-01 | s 9-70 (above) | CODE MISSING |
| AU-R02 / R03 offshore supplies, reverse charge | EMPTY, NOT_IMPLEMENTED (`draft_rules_uk_au.py:59-61`) | AU-10a s 84-10(1) (Vol 1 p.369): "The GST on a supply that is a *taxable supply because of section 84-5: (a) is payable by the *recipient of the supply; and (b) is not payable by the supplier." (ATO guidance AU-02 not collected) | CODE MISSING |
| AU-R04 GST-free exports of services | EMPTY (`draft_rules_uk_au.py:62`) | AU-10a s 38-190(1) (Vol 1 p.160): "The third column of this table sets out supplies that are GST-free (except to the extent that they are supplies of goods or *real property)" | CODE MISSING |
| AU-R05 tax invoice requirements | EMPTY, NOT_IMPLEMENTED (`draft_rules_uk_au.py:63`) | AU-10a s 29-70(1)(c) (Vol 1 p.116): "(i) the supplier's identity and the supplier's *ABN; (ii) if the total *price ... is at least $1,000 ... the recipient's identity or the recipient's A[BN]"; AU-17 reg 29-80.01 (p.11): "the amount of $75 is specified" (value below which no tax invoice is required) | CODE MISSING |
| AU-R06 registration threshold | EMPTY (`draft_rules_uk_au.py:64`) | AU-17 reg 23-15.01 (p.10): "the amount of $75,000 is specified"; reg 23-15.02: "$150,000" for non-profit bodies | CODE MISSING |
| AU-R07 rounding | pack: PER_DOCUMENT, HALF_UP (`backend/app/modules/tax/rule_packs/au_gst_v2.py:22-23`) | AU-10a s 9-90(2)(a) (Vol 1 p.59): "(i) working out the GST on each of the supplies (without rounding the amounts to the nearest cent); and (ii) adding the amounts together and, if the total is an amount that includes a fraction of a cent, rounding it to the nearest cent (rounding 0.5 cents upwards)"; AU-06 (file AU-03 p.2): "Where there is only one taxable sale on a tax invoice, the amount of GST should be rounded to the nearest cent (rounding 0.5 cents upwards)." AU-03 p.3: "Total invoice rule – total and then round GST for each taxable sale to the nearest cent (rounding 0.5 cents upwards)." and "Taxable sale rule – work out the amount of GST for each individual taxable sale. Where the unrounded amount of GST has more decimal places than your accounting system can record, round up or down as appropriate. Then add the individual amounts and round this total to the nearest cent (rounding 0.5 cents upwards)." AU-03 p.3: "You and your customers don't need to use the same rounding rules." | MATCH for one-line invoices; for several lines the pack's PER_DOCUMENT is closest to the total invoice rule (Tax Lead to confirm which rule we adopt) |
| AU-R08 FX for GST | EMPTY (`draft_rules_uk_au.py:66`) | AU-10a s 9-85(1) (Vol 1 p.59): "the *value of a *taxable supply is to be expressed in Australian currency"; s 9-85(2): foreign-currency consideration "is to be treated as if it were an amount of Australian currency worked out in the manner determined by ..." (the ATO determination itself, AU-07, not collected) | CODE MISSING (rule); method NOT IN ORIGINALS |
| AU-R09 ABN check digits | `backend/app/modules/tax/verification_services.py:126-129`: subtract 1 from first digit, weights (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19), sum mod 89 == 0 | AU-09 p.1: "Subtract 1 from the first (left-most) digit ... Multiply each of the digits ... by a "weighting factor" ... Divide the sum total by 89 ... If the remainder is zero the number is a valid ABN". The weight table did not extract as text, but the page's worked example "51 824 753 556 ... Sum (Digit * weight) to give a total of 534" gives exactly 534 with the code's weights. | MATCH |

## 5. Step 4: draft pack data. Not added; proposed here

**No rule pack, pack version or registry row was changed.** Reasons:

1. The rule packs hold no rates by design (`test_tax_phase3b_packs.py:328` asserts no rate literal in pack code), so "corrected
   values in a new draft version" has no place in pack code.
2. A draft pack version is a `TaxRulePackVersion` **database row**, created through the review workflow (`rule_pack_review.py`,
   `rule_pack_integrity.py`) in the app. This task may not write to any database, so the values below are for the Tax Reviewer
   to enter there.
3. The draft rules review list (`draft_rules_uk_au.py`) is shown on the review screen; it was left unchanged so that the Tax
   Reviewer, not engineering, decides which quoted values move into it.

Proposed values (each with its citation) for the Tax Reviewer to stage through the app:

| registry component / rule | proposed value | valid_from | citation |
|---|---|---|---|
| GB-VAT STANDARD | 20% | 2011-01-04 | UK-01 p.1 |
| GB-VAT REDUCED | 5% | (not stated on UK-01) | UK-01 p.1 |
| GB-VAT ZERO_RATED | 0% | (not stated on UK-01) | UK-01 p.1 |
| AU-GST STANDARD | 10% | 2000-07-01 | AU-10 s 9-70 (Vol 1 p.56); s 1-2 (Vol 1 p.31) |
| IN-CGST, SAC 9983 (ii) and 9984 | 9% | 2017-07-01 | IN-04 p.9; in force "1st day of July, 2017" (IN-04 last page) |
| IN-UTGST, same SACs | 9% | 2017-07-01 | IN-10 p.9 |
| IN-IGST, same SACs | 18% | 2017-07-01 | IN-09 p.9 |
| UK-R08, R09, R10, R13 statements | quotes in section 3 | | UK-13, UK-04, UK-05, UK-09 |
| AU-R01, R02/R03, R04, R05, R06, R08, R09 statements | quotes in section 4 | | AU-09, AU-10, AU-17 |

India rows depend on the caveat in section 2 (consolidated texts still needed before publishing).

## 6. Still needed (not in the originals)

| id | what exactly is missing | why it was not collected |
|---|---|---|
| AU-01 to AU-07 | Collected 28 Dec 2026 (ATO whole-topic PDFs and GSTR 2001/2; see MANIFEST_AU.csv) | - |
| AU-11 to AU-16 | ATO rulings GSTR 2013/1, 2013/2, (2001/2 now collected as AU-07), 2017/1 (updated draft flagged), 2003/7, 2004/7; accounting methods; BAS; record keeping | same (ato.gov.au) |
| UK-11 | VAT Act 1994: Sch 1 para 1, Sch 6 para 11 (s 2, s 7A, s 8, s 19 and F(No.2)A 2010 s 3 collected 26 Dec 2026 as UK-11a to UK-11f) | legislation.gov.uk had not generated these PDFs yet (HTTP 202); retry |
| UK-12 | VAT Regulations 1995 regs 13A, 15 (regs 13 and 14 collected 26 Dec 2026 as UK-12a, UK-12c) | same (HTTP 202); retry |
| UK-09 (page) | Trade Tariff exchange-rate web page | 403; the official CSV files were captured instead |
| IN-01, IN-02, IN-08 | Current CGST, IGST and UTGST Acts (consolidated). Partly collected 29 Dec 2026: CGST to 2022, IGST to 2020 and the amending Acts (register row IN-01) | indiacode.nic.in 403; CBIC's Act files require login (401); public PDFs are 2020/2022 as-enacted versions |
| IN-03 | Current CGST Rules (rules 34, 46, 48, 53, 96A). Partly collected 29 Dec 2026: Rules to 26 Dec 2022 and later changes to rule 46 (IN-21, IN-25 to IN-27) | same |
| IN-04, IN-09, IN-10 (consolidated) | "As amended" texts of 11/2017-CTR, 08/2017-ITR, 11/2017-UTR (see section 2 caveat) | only original + 2025/2026 amendments were collected |
| IN-12 | SGST Act and state rate notification for each seller state | seller states not yet named |
| IN-13 | GSTN advisory on the 30-day IRP reporting limit | GSTN news page, not a PDF; save from a browser |
| IN-16 | GSTN list of authorised IRPs | same |
| IN-06 | Official OIDAR guidance after 1 Oct 2023 | none found on CBIC |
| EU-01 | VAT Directive 2006/112/EC | eur-lex bot challenge |
| CA-04 | Revenu Québec GST/HST and QST page | 403 |
