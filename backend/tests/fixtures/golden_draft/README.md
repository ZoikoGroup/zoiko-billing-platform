# Draft golden fixtures (UK / AU / IN)

DRAFT - expected values pending Tax Lead signature. Prepared by engineering, not tax advice.

These are NOT signed fixtures and the slot test in `tests/fixtures/golden_signed/` never reads this folder. A fixture
moves to `golden_signed/` only when the Tax Lead signs it. Where a source could not be read, `expected` is null and
`blocked` says why; no value is taken from memory. Synthetic rates are marked and prove date selection only.

## Superseded

`uk_b5_draft_v3.json`: on 29 Dec 2026 the Tax Lead approved all 8 cases as written (decision `DEC-2026-12-29-UK-GOLDEN` in
`docs/tax-implementation/DECISIONS.md`). Case `DRAFT-UKB5-00N` is superseded by `golden_signed/GB_UKB5-00N.json`. The draft file is
kept, unchanged apart from its label, as the record of what was reviewed.

`au_b5_draft_v3.json`: on the same day the Tax Lead approved all 9 cases as written (decision `DEC-2026-12-29-AU-GOLDEN`). Case
`DRAFT-AUB5-00N` is superseded by `golden_signed/AU_AUB5-00N.json`. The draft file is kept in the same way.

`uk_au_draft_v1.json` is still an unsigned draft.

## Waiting for the Tax Lead

`in_b5_draft_v2.json`: 23 cases for India, `IN-GST-DOMESTIC-SERVICES` version 2. Twenty-two can be signed. Case 005 has no expected
value, because the SGST rate is NOT FOUND in the sources. Cases 015 to 018 follow the Tax Lead's decisions of 30 Dec 2026 on
place of supply and start date (`DEC-2026-12-29-IN-B5`). Cases 019, 020 and 023
hold what can be an e-book, advertising space in print media, and telecommunication. Cases 021 and 022 tax Heading 9984.
