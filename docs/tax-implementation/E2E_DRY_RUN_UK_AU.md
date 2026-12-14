# End-to-end dry run, UK and AU (14 December 2026)

DRAFT - pending Tax Lead review. Test: `backend/tests/test_e2e_governed_uk_au.py` (5 tests, all pass locally on SQLite; CI runs it on PostgreSQL).

Setup: synthetic tenant, synthetic UK and AU seller entities, the packs published **inside the test database only** by fixture code (no migration, no seed). The rates are fixtures: UK 20 is quoted in the source register (UK-01); the AU figure is a fixture that engineering could not check against the ATO page (refused, AU-01), so this run proves the numbers tie out, not that any rate is legally right.

| Step | UK (3 lines 33.33, 33.33, 33.34, per-line rounding) | AU (3 x 33.33, per-document rounding) |
|---|---|---|
| Quote then issue | tax 20.01, total 120.01 | tax 10.00, total 109.99 |
| PDF | contains the stored tax and total | same |
| Partial credit note (fraction 0.4, approved by a second person, issued) | credit tax 8.01 | credit tax 3.99 |
| Tenant liability report | collected 20.01, credited 8.01, net 12.00 | collected 10.00, credited 3.99, net 6.01 |
| VAT return / BAS preview (simulation, not filed) | box1 = 12.00 | 1A = 6.01 |
| Accounting export v2 | invoice tax 20.01, credit tax 8.01; component rows sum to the headers; manifest not posted to ZoikoSuite | 10.00 and 3.99 |

Also checked: an inclusive price of 120.00 extracts net 100.00 and tax 20.00 (DRAFT-UK-002); a credit after a later (synthetic) rate change keeps the original 20% basis, 8.00 not 8.40 (DRAFT-UK-008).

## Observations (not bugs, for the Tax Lead)

1. A governed credit note is created as DRAFT and counts toward the liability report only once it is approved by a different person and issued. The VAT / BAS preview counts a credit note in any status except DRAFT and VOIDED, so an APPROVED but unissued credit note reduces the preview but not the liability report. The two should use the same rule; this is recorded for the owner to decide (not changed today).
2. Per-line rounding on a credit note (0.4 of each line) gives 8.01, while 0.4 of the invoice total would be 8.00. The credit follows the original per-line basis, as designed; the Tax Lead should confirm that is the intended statutory treatment (question 3 in the review pack).
