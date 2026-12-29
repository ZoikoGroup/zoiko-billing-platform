# Australian GST pilot: test matrix T01 to T30

**DRAFT, prepared by engineering for the Tax Lead.** Scope: Australian seller, customer in Australia, AUD, `DIG-STD` and `SVC-STD`
at the standard rate. The T01 to T30 list is the one used for the [UK pilot](../uk_pilot_evidence/TEST_MATRIX.md).
A row is **Covered** only when an Australian test proves both the right answer and, where there is one, the refusal.

| Status | Meaning |
|---|---|
| Covered | An automated Australian test proves it, including the refusal |
| Partly | Part is proven for Australia; the rest is in [GAPS.md](GAPS.md) |
| Blocked | Not in the pilot. A test proves the app refuses it |
| Not covered | No test |
| Out of scope | Not in the pilot and not tested here |

Files are under `backend/tests/`. **EV** = `privacy/test_au_pilot_evidence.py` (new), **B5** = `test_au_b5_digital_pack.py`,
**J** = `privacy/test_au_full_journey.py`, **INV** = `test_au_tax_invoice.py`, **ADJ** = `test_au_adjustment_notes.py`,
**SET** = `test_au_production_setup.py`. EV sets the company up and bills through the API with the real two-person approvals, on
PostgreSQL, with every publishing gate on.

| ID | What is asked | Australian tests | Status |
|---|---|---|---|
| T01 | Rule pack and code integrity | B5 `test_version_three_is_the_only_au_version_in_retention_with_its_exact_hash`; EV `test_t01_t29_…` (the hash on an issued invoice equals the retained one); SET `test_the_steps_in_order_…` | Covered. The 9 Australian golden cases are signed (`DEC-2026-12-29-AU-GOLDEN`) and run against version 3 by `test_golden_signed_fixtures.py` |
| T02 | Australian business, digital | EV `test_t02_t05_…[SaaS-business]`; `DRAFT-AUB5-004` | Covered |
| T03 | Australian consumer, digital | EV `test_t02_t05_…[SaaS-individual]`, `test_t03_jervis_bay_the_act_and_the_nt_…`; `DRAFT-AUB5-003` | Covered |
| T04 | Australian business, services | EV `test_t02_t05_…[Setup fee-business]`; `DRAFT-AUB5-002` | Covered |
| T05 | Australian consumer, services | EV `test_t02_t05_…[Setup fee-individual]`; `DRAFT-AUB5-001` | Covered |
| T06 | Seller not registered, or not registered on the tax date | EV `test_t06_a_company_without_an_abn_…`, `test_t06_no_gst_when_the_company_is_not_registered_…` (before it starts, after it ends): no GST is worked out and the invoice **can't be issued** | Covered on automatic GST. A company on manual tax can still type 10%: GAPS P1-1 |
| T07 | Wrong seller company | EV `test_t07_another_organizations_company_…`; ADJ `test_a_debit_adjustment_note_is_headed_by_…`; J `test_the_issuing_company_is_on_every_document_…` | Covered |
| T08 | Seller name, address or ABN missing | EV `test_t08_an_automatic_gst_company_without_a_valid_abn_…` (none, empty, wrong check digits, too short, a UK VAT number), `test_t08_an_abn_that_is_not_the_registered_one_…`, `test_t08_a_company_cannot_lose_its_legal_name`, `test_t08_without_an_address_…`; INV `test_automatic_gst_is_not_invoiced_…` (2) | Covered. A missing, invalid or unregistered ABN is blocked. A missing address is a warning, as decided (GAPS P1-3) |
| T09 | Buyer's identity from A$1,000 | EV `test_t09_from_1000_dollars_…` (A$1,000.00 blocked, A$999.99 issued); INV `test_a_buyer_must_be_named_or_have_an_abn_…` | Covered |
| T10 | Sale to an overseas business; external territories | EV `test_t10_t11_…` (New Zealand, India; SaaS and setup fee), `test_t10_an_external_territory_address_is_held` (9: by town, by postcode, by NF, CX and CC); `DRAFT-AUB5-007`, `-008` | Blocked |
| T11 | Sale to an overseas consumer | EV `test_t10_t11_…` (United Kingdom) | Blocked |
| T12 | Overseas seller to an Australian customer | EV `test_t12_a_company_outside_australia_cannot_charge_gst` | Blocked |
| T13 | Reverse-charge wording | None: such a sale is refused before a document exists (T10, T12) | Out of scope |
| T14 | GST-free or input-taxed | EV `test_t14_t16_t17_…`, `test_t14_a_line_typed_by_hand_is_held`; B5 `test_gst_free_and_input_taxed_need_a_published_row` | Blocked |
| T15 | Digital and services on one invoice | EV `test_t01_t29_…`, `test_t21_the_pdf_…` | Covered |
| T16 | Training or education | EV `test_t14_t16_t17_…` ("GST-free course") | Blocked until a person approves a code. That person is warned when the product reads like a course: GAPS P1-4 |
| T17 | Unclear bundle | EV `test_t14_t16_t17_…` | Blocked, same limit as T16 |
| T18 | Prices with and without GST | EV `test_t18_110_dollars_including_gst_is_100_plus_10`, `test_t18_inclusive_and_exclusive_prices_on_one_invoice_are_held` | Covered |
| T19 | Tax date across a rate change | EV `test_t19_t30_…` (a test-only 12% from tomorrow) | Covered |
| T20 | Same request or number twice | EV `test_t20_two_identical_issue_requests_…` (finalize, email), `test_t20_two_identical_full_credit_requests_…` | Covered for invoices and full credits (GAPS P0-5, closed). Many invoices at once is tested on the UK only; the numbering code is shared |
| T21 | PDF, public page, email and API say the same | EV `test_t21_the_pdf_…`, `test_t21_t22_an_adjustment_notes_pdf_…` | Covered |
| T22 | Full and partial credit | EV `test_t22_…`; B5 `test_a_partial_credit_note_is_rounded_once_…`; INV `test_a_credit_note_that_adjusts_gst_…`; ADJ (reason rule, debit notes) | Covered, including two full credits at once. Ledger postings are out of scope |
| T23 | Payment entered twice | EV `test_t23_a_replayed_payment_settles_once` | Partly. Proven with a bank reference. Retries without one, and Stripe events, are tested on the UK only; the code is shared |
| T24 | Other organizations | EV `test_t24_…` (another organization's admin, billing admin and finance approver, Zoiko staff, withdrawn and guessed links); J `test_the_abn_needs_…` | Covered. Expired tokens are tested on the UK only; the login code is shared |
| T25 | GST changed after issue | EV `test_t25_nobody_can_change_the_gst_…` (5 people, 10 ways each; an adjustment note works) | Covered |
| T26 | Accessibility and local formats | Frontend `*.a11y.test.jsx` (screens, not specific to Australia) | Partly. PDFs and emails have no accessibility test: GAPS P1-7 |
| T27 | PDF or email fails | EV `test_t27_…` (PDF, email) | Covered |
| T28 | Switching the pilot off | EV `test_t28_suspending_the_australian_market_…`: new invoices stop, issued ones and their credits keep working; `test_market_pause_any_country.py` (the one-action pause and resume) | Covered. The all-tenants emergency switch is tested on the UK only |
| T29 | Trail from product to invoice | EV `test_t01_t29_…` (product code, rate, rule pack hash, history) | Partly. The ledger end is out of scope |
| T30 | A rule enacted later | EV `test_t19_t30_…` | Partly. The date mechanism is proven; no future Australian rule is in any pack |

Also tested, outside T01 to T30: an invoice in US dollars is held (EV; `DRAFT-AUB5-009`), and GST is rounded once per document (EV; B5; `DRAFT-AUB5-005`).

## The Tax Lead's changes C1 to C7

| | Rule | Tests | Status |
|---|---|---|---|
| C1 | A missing item blocks on automatic GST only; manual tax gets a warning | B5 `test_an_approved_activation_alone_…`; INV `test_a_company_that_types_its_tax_is_warned_…` | Covered |
| C2 | What changed for manual-tax companies | `test_au_manual_documents.py` | Covered |
| C3 | UK documents unchanged | `test_uk_vat_documents.py`, `privacy/test_uk_d8_full_journey.py` | Covered |
| C4 | Golden suite in CI | B5; `test_golden_signed_fixtures.py` (the 9 signed cases) | Covered |
| C5 | "Adjustment Note" when a credit adjusts GST | INV `test_a_credit_note_that_adjusts_gst_…`, `…_adjusts_no_gst_…`, `test_a_seller_without_an_abn_…` | Covered |
| C6 | A reason of at least two words | ADJ (5 tests on credit notes) | Covered |
| C7 | Debit notes that add GST | ADJ (6 tests on debit notes) | Covered |

## The golden cases

They test the **rule pack and the calculation**, not the PDF, emails, permissions or payments. The Tax Lead
approved the expected values on 29 Dec 2026 (`DEC-2026-12-29-AU-GOLDEN`). The signed copies `AUB5-001` to `AUB5-009` are in
`fixtures/golden_signed/` and run in `test_golden_signed_fixtures.py`. The drafts below are what was reviewed; each still runs in B5
as `test_aub5_fixture_runs_on_version_three`.

| Case | What it proves |
|---|---|
| `DRAFT-AUB5-001` | Consumer, taxable service: 10% |
| `DRAFT-AUB5-002` | GST-registered business, taxable service: 10% |
| `DRAFT-AUB5-003` | SaaS to a consumer: 10% |
| `DRAFT-AUB5-004` | SaaS to a GST-registered business: 10% |
| `DRAFT-AUB5-005` | Three lines, added before rounding |
| `DRAFT-AUB5-006` | Exactly half a cent rounds up |
| `DRAFT-AUB5-007` | **Refusal:** buyer in New Zealand |
| `DRAFT-AUB5-008` | **Refusal:** Norfolk Island entered as Australia |
| `DRAFT-AUB5-009` | **Refusal:** priced in US dollars |
