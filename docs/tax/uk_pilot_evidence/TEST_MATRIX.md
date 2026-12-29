# UK VAT pilot: test matrix T01 to T30

Memo: ZB-PC-03-UKVAT-001. Scope: UK seller, UK customer, sterling, `DIG-STD` and `SVC-STD` at the standard rate.
A row is **Covered** only when a test proves both the right answer and, where the memo asks for one, the refusal.

| Status | Meaning |
|---|---|
| Covered | An automated test proves it, including the refusal |
| Fixed | It failed when first tested. It was fixed on this branch and the test now passes |
| Partly | Part is proven; the rest is listed in [GAPS.md](GAPS.md) |
| Fails | A test shows it is wrong and it is not fixed here |
| Blocked | Not in the pilot. A test proves the app refuses it |
| Out of scope | Not in the pilot and not tested here |

Files are under `backend/tests/`. **EV** = `privacy/test_uk_pilot_evidence.py` (new), **FC** = `privacy/test_uk_vat_full_check.py`,
**B5** = `test_uk_b5_digital_pack.py` (the "46/46"), **D8** = `privacy/test_uk_d8_full_journey.py`. EV, FC and D8 act through
the API with the real two-person approvals; EV and FC run on PostgreSQL.

| ID | What the memo asks | Tests | Status |
|---|---|---|---|
| T01 | Rule pack and code integrity | B5 `test_version_three_is_the_only_uk_version_in_retention_with_its_exact_hash`, `test_with_the_retention_gate_on_v3_publishes_after_two_people_and_v1_is_refused`; `test_tax_rule_pack_retention.py` (3); EV `test_t01_t29_…` (the hash stored on an issued invoice equals the retained one) | Covered. The 8 UK golden cases are signed (`DEC-2026-12-29-UK-GOLDEN`) and run against version 3 by `test_golden_signed_fixtures.py` |
| T02 | UK business, digital | B5 `test_v3_charges_20_on_100_for_uk_digital_to_a_consumer_and_a_business`; FC `test_05_…`; EV `test_t21_the_pdf_…` | Covered |
| T03 | UK consumer, digital | B5 same test; FC `test_04_a_private_person_pays_20_percent_and_gets_every_required_detail` | Covered |
| T04 | UK business, services | FC `test_01_…`, `test_02_a_setup_fee_is_held_until_its_code_and_the_sale_type_are_approved`; EV `test_t21_the_pdf_…` | Covered |
| T05 | UK consumer, services | EV `test_t01_t29_…` (`B2C_SERVICES` line at 20%); FC `test_04_…` | Covered |
| T06 | Seller not registered, or registration not in force | EV `test_t06_a_company_without_a_vat_registration_…`, `test_t06_an_invoice_dated_before_…`, `test_t06_an_invoice_dated_after_…` | Covered. A UK company on manual tax needs a VAT number to charge VAT: `test_uk_pilot_gaps_103_114.py` `test_109_…` |
| T07 | Wrong seller company | EV `test_t07_another_organizations_company_cannot_be_the_seller`; FC `test_10_…`, `test_10b_…` | Covered |
| T08 | Seller name, address or VAT number missing | EV `test_t08_a_governed_uk_company_without_…` (each missing item, and a number that is not the registered one), `test_t08_a_company_cannot_lose_its_legal_name` | **Fixed** |
| T09 | Business customer's name or address missing | EV `test_t09_a_business_customer_without_an_address_is_blocked_until_it_is_added`, `test_t09_a_blank_customer_name_never_reaches_an_invoice`; FC `test_05b_…`; `test_uk_reg14_buyer_address.py` (7) | **Fixed** |
| T10 | UK to overseas business | EV `test_t10_t11_…` (Germany, Australia, Ireland; SaaS and setup fee); B5 `test_overseas_buyers_are_held` | Blocked |
| T11 | UK to overseas consumer | EV `test_t10_t11_…` (France); D8 `test_a_french_customer_is_held` | Blocked |
| T12 | Overseas seller to UK customer | EV `test_t12_a_company_outside_the_uk_cannot_charge_uk_vat`; B5 `test_a_non_uk_seller_entity_with_a_uk_buyer_is_held` | Blocked |
| T13 | Reverse-charge wording | None: such a sale is refused before a document exists (T10, T12) | Out of scope |
| T14 | Exempt or zero-rated | EV `test_t14_t16_t17_…`, `test_t14_a_line_typed_by_hand_is_held`; B5 `test_reduced_zero_rated_and_exempt_digital_are_held`, `test_missing_or_zero_digital_rate_row_is_held_never_zero` | Blocked |
| T15 | Digital and services on one invoice | B5 `test_a_mixed_invoice_of_services_and_digital_works`; FC `test_06_…`, `test_07_…`; EV `test_t21_the_pdf_…` | Covered |
| T16 | Training or education | EV `test_t14_t16_t17_…` | Blocked until a person approves a code. That person is warned: `test_uk_pilot_gaps_103_114.py` `test_112_…` |
| T17 | Unclear bundle | EV `test_t14_t16_t17_…` | Blocked, same warning as T16 |
| T18 | Prices with and without VAT | EV `test_t18_100_pounds_including_vat_is_83_33_plus_16_67`, `test_t18_inclusive_and_exclusive_prices_on_one_invoice_are_held`; FC `test_03_…` to `test_03d_…` | Covered |
| T19 | Tax point across a rate change | EV `test_t19_t30_…` (a test-only 25% from tomorrow); B5 fixture `DRAFT-UK-005` | Covered |
| T20 | Same number twice | EV `test_t20_…` (two issues at once, two emails at once, issue and email at once, retry, six invoices at once, two full credits at once, two partial credits, duplicates stored earlier, two debit notes, a manual-tax invoice; retries with a request key in `test_uk_pilot_gaps_103_114.py` `test_110_…`); `test_finalize_race_pg.py` (3); `test_governed_numbering*.py` | **Fixed** for invoices, credit notes, debit notes and emails (GAPS P0-5, P1-3, P1-8, closed) |
| T21 | PDF, page, email and API say the same | EV `test_t21_the_pdf_the_public_page_the_email_and_the_api_agree`, `test_t21_a_credit_notes_pdf_email_and_api_agree` | Covered |
| T22 | Full and partial credit | FC `test_06_…` (full and half); EV `test_t22_credits_can_never_add_up_to_more_than_the_invoice`; `privacy/test_credit_note_flow.py` | Partly. VAT, audit and two requests at once proven; the 100% limit is checked again at approval and issue. Ledger postings are out of scope |
| T23 | Payment event replayed | EV `test_t23_a_replayed_payment_settles_once`; `test_uk_b1_payment_currency.py` (Stripe events); `test_payment_attempts_race_pg.py` | **Fixed**. A retry with no bank reference is recognised by its request key: `test_uk_pilot_gaps_103_114.py` `test_110_…` |
| T24 | Other organizations | EV `test_t24_…` (4: another organization, Zoiko staff, stale and expired tokens, guessed and withdrawn links); `privacy/test_idor_r314.py`, `privacy/test_idor_billing_r314b.py`, `privacy/test_public_links.py` | Covered |
| T25 | Tax changed by hand | EV `test_t25_nobody_can_change_the_vat_of_an_issued_invoice` (organization admin, billing admin, support, super admin), `test_t25_a_typed_rate_on_a_draft_is_ignored` | Covered |
| T26 | Accessibility and local formats | Frontend `Round2Screens.a11y`, `Round4Screens.a11y`, `TaxScreens.a11y` tests; dates and £ amounts in EV T21 | Partly. PDFs and emails have no accessibility test: GAPS P1-6 |
| T27 | PDF or email fails | EV `test_t27_a_failed_pdf_or_email_leaves_a_draft_and_the_retry_works` | Covered |
| T28 | Switching the pilot off | EV `test_t28_suspending_the_uk_market_…`, `test_t28_the_emergency_breaker_…`: new invoices stop; old invoices, PDFs, links and credit notes keep working | Covered. One action for the UK: "Pause UK VAT", `test_uk_pilot_gaps_103_114.py` `test_111_…` |
| T29 | Trail from product to invoice | EV `test_t01_t29_…` (product code, rate, sale type, rule pack hash, history) | Partly. Ledger end out of scope |
| T30 | A rule enacted later | EV `test_t19_t30_…`: issued invoices and earlier tax dates do not move | Partly. The mechanism is proven; the April 2027 reform itself is not in any pack |

Memo examples: A = T02, B = T03, C = T04, D = T15, E = T18, F = T22, G = T20 and T23, H = T06.

## The 46 tests of the "46/46" run

All 46 are in `test_uk_b5_digital_pack.py`. They test the **rule pack and the calculation**. They do not test the PDF, emails,
permissions, payments, duplicate requests or the off switch. The Tax Lead approved the expected values of the 8
`UKB5` cases on 29 Dec 2026 (`DEC-2026-12-29-UK-GOLDEN`). The signed copies are in `fixtures/golden_signed/` and run in
`test_golden_signed_fixtures.py`. The seven shared `DRAFT-UK` cases are still unsigned.

| Test (number of cases) | What it proves |
|---|---|
| `test_version_three_is_registered_by_version_and_is_not_the_default` | v3 is used only when named |
| `test_version_three_is_the_only_uk_version_in_retention_with_its_exact_hash` | The retained hash is the code's hash |
| `test_with_the_retention_gate_on_v3_publishes_after_two_people_and_v1_is_refused` | Publishing needs two people and a retained version |
| `test_other_packs_do_not_include_the_new_module` | The change did not touch other countries |
| `test_v3_charges_20_on_100_for_uk_digital_to_a_consumer_and_a_business` | £100 gives £20 VAT for both |
| `test_v1_and_v2_still_hold_digital` | Older versions are unchanged |
| `test_every_v2_result_is_the_same_on_v3` | v3 changes nothing v2 decided |
| `test_missing_or_zero_digital_rate_row_is_held_never_zero` | **Refusal:** no rate means held, never 0% |
| `test_reduced_zero_rated_and_exempt_digital_are_held` (3) | **Refusal** |
| `test_conflicting_location_evidence_is_held` | **Refusal** |
| `test_a_mixed_invoice_of_services_and_digital_works` | Two kinds on one invoice |
| `test_governed_route_matches_the_manual_route_with_discount_before_tax` | Discount is taken before VAT |
| `test_belfast_services_and_digital_are_treated_like_the_rest_of_the_uk` | Northern Ireland services at 20% |
| `test_northern_ireland_goods_are_held` | **Refusal** |
| `test_channel_islands_and_gibraltar_entered_as_gb_are_held` (4) | **Refusal** |
| `test_isle_of_man_is_inside_the_uk_for_vat` | 20% |
| `test_overseas_buyers_are_held` (3) | **Refusal:** France, United States, Australia |
| `test_uk_to_uk_in_a_foreign_currency_is_held` (2) | **Refusal:** euro and dollar |
| `test_a_non_uk_seller_entity_with_a_uk_buyer_is_held` | **Refusal** |
| `test_an_ungoverned_seller_gets_no_governed_quote_at_all` | Manual companies are left alone |
| `test_a_buyer_with_no_country_is_held` | **Refusal** |
| `test_ukb5_fixture_runs_on_version_three` (8): `DRAFT-UKB5-001` | Digital to a consumer, 20% |
| `DRAFT-UKB5-002` | Digital to a VAT-registered business, 20% |
| `DRAFT-UKB5-003` | **Refusal:** reduced-rate digital |
| `DRAFT-UKB5-004` | Services to Northern Ireland, 20% |
| `DRAFT-UKB5-005` | **Refusal:** goods to Northern Ireland |
| `DRAFT-UKB5-006` | **Refusal:** Jersey entered as GB |
| `DRAFT-UKB5-007` | **Refusal:** digital to a French consumer |
| `DRAFT-UKB5-008` | **Refusal:** priced in euro |
| `test_shared_uk_fixture_runs_on_version_three` (7): `DRAFT-UK-001` | Standard rate, price without VAT |
| `DRAFT-UK-003` | **Refusal:** business customer in another country |
| `DRAFT-UK-009` | Rounding on each of three lines |
| `DRAFT-UK-005` (2) | Last day of an old rate, first day of a new one |
| `DRAFT-UK-007` (2) | Each renewal takes the rate of its own date |
| `test_every_ukb5_fixture_is_executed` | No draft case is skipped |
| `test_draft_golden_cases_are_draft_unsigned_and_cite_register_rows` | The draft file still says it is a draft. The signed copies are separate files |
