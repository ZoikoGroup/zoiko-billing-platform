# Master prompt: 14 December 2026 — core global tax: everything up to the Tax Lead's signature

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-14_TAX.md. In a NEW
chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-14_TAX.md,
    MASTER_PROMPT_2026-12-08.md (Rules section), CLOSEOUT_REGISTER.md,
    TAX_CONFORMANCE_REVIEW.md and PROGRESS.md fully, then carry out this
    prompt from start to finish without stopping between parts unless a
    STOP rule says so.

## Rules

All Rules from MASTER_PROMPT_2026-12-08.md apply (tax/p0-gaps only, never
main, no PR, localhost DB only, never read backend/.env, no secrets,
targeted tests only, PROGRESS.md after each part). No ZoikoSuite work today.
Don't touch Stripe files.

The key rule for today (specs 04 "Direction to engineering", 05 "Source
governance"): engineering may PREPARE sources, draft packs and draft
fixtures, but **only the Tax Lead approves them**. Everything you create is
status DRAFT, never ACTIVE/APPROVED/PUBLISHED, never activated for any
tenant, and clearly labelled "Draft prepared by engineering — not tax
advice — pending Tax Lead review". Never invent a rate, threshold or rule:
every value must cite an official source (authority, URL, document title,
section, date retrieved/effective date). If you cannot access a source,
leave the value EMPTY with the source to fetch — never fill it from memory.

Context: register 232 rows — TESTED 152 / IN_PROGRESS 2 / BLOCKED 78 /
OPEN 0. Most BLOCKED rows wait for signed packs and golden fixtures.

---

## Part 0: Sync

`git fetch origin`; `git merge origin/main` (STOP on someone else's
migration conflicts); `test_alembic_graph.py`. Commit the four ZoikoSuite
.docx files (if present, untracked) into docs/tax-implementation/specs/ as
06–09 (names in MASTER_PROMPT_2026-12-14.md) plus MASTER_PROMPT_2026-12-14.md.
Push.

## Part 1: Official source register (UK, Australia first)

docs/tax-implementation/sources/SOURCE_REGISTER.md + .csv, using the
existing source-governance model if one exists in code (reuse it; don't
build a second one). One row per source: jurisdiction, authority, title,
URL, section, what it governs (rate, place of supply, invoice fields,
registration threshold, reverse charge, digital services, rounding,
FX), effective date, retrieved date, status DRAFT, reviewer (empty).
UK: HMRC VAT rates, VAT Notice 700 (general), 700/21 (records/invoices),
741A (place of supply of services), digital services to consumers,
reverse charge for B2B services, registration threshold, HMRC exchange rates.
Australia: ATO GST rate, GST on imported services and digital products
(non-resident / simplified GST), tax invoice requirements, registration
threshold, ABN rules.
Also list (sources only, no packs today): US (state SaaS taxability via
AvaTax — provider-routed), Canada (GST/HST/PST/QST), EU (VAT Directive,
OSS, VIES, member-state rates), India (CGST/IGST Acts, place of supply,
e-invoice applicability, export/SEZ/OIDAR).
Commit: `docs(tax): official source register (draft)`.

## Part 2: Draft UK and AU rule packs (status DRAFT)

Using the existing pack format and loader (no new format), create
UK-VAT and AU-GST packs with every rule citing a Part 1 source row:
standard / reduced / zero / exempt as applicable to SaaS and digital
services, place-of-supply for B2B vs B2C, reverse charge, inclusive vs
exclusive pricing and rounding, invoice field requirements, registration
dependency (no registration = NOT_DETERMINED, never 0%), effective dates.
Load them as DRAFT only: they must not resolve for any quote/invoice until
published by the Tax Lead through the existing maker-checker publish flow
(prove with a test that a DRAFT pack never affects a calculation).
Commit: `feat(tax-packs): draft UK VAT and AU GST packs for Tax Lead review`.

## Part 3: Draft golden fixtures (UK/AU) for signature

Using the signed-fixture slot built earlier, create draft fixtures for
spec 04 T01–T05 and spec 05 T01–T10 UK/AU cases: UK standard
inclusive/exclusive, UK B2B cross-border reverse charge, UK B2C digital
location evidence, AU consumer taxable, AU GST-registered business, AU
non-resident regime, rate boundary before/after, overlapping rules
rejected, recurring renewal across a rate change, partial credit note using
the original tax basis, rounding. Each fixture: inputs, expected output,
source rows, "DRAFT — expected values pending Tax Lead signature".
Run them against the DRAFT packs in a test-only mode and report any
mismatch as a finding (do not "fix" expected values to match the code
without a source).
Commit: `test(tax): draft UK/AU golden fixtures pending signature`.
**Push after Part 3.**

## Part 4: Tax Lead review pack and sign-off flow

1. Check the existing review/publish flow (tax_reviewer → tax_publisher,
   maker-checker) supports exactly what the Tax Lead must do: review each
   pack rule with its source, comment, request changes, approve; sign each
   fixture; publish a pack version with an effective date. Fill any gap
   (fail-closed, audited, MFA where the existing flow uses it).
2. Generate docs/tax-implementation/TAX_LEAD_REVIEW_PACK_UK_AU.md: a
   plain-English review document — each rule, the cited source text
   reference, the draft value, the test fixtures that depend on it, open
   questions for the Tax Lead (numbered), and exactly how to approve in the
   app (screens, roles). Short enough to review in one sitting.
Commit: `docs(tax): Tax Lead review pack for UK VAT and AU GST`.

## Part 5: End-to-end dry run (local, synthetic tenant)

On the local DB with a synthetic tenant and synthetic UK and AU seller
entities: publish the DRAFT packs **in the test database only** (fixture
setup, never a migration or seed that reaches staging/production), then
run the full governed flow per market — quote → invoice issue → PDF with
full tax numbers → partial credit note → tenant tax liability report →
simulated VAT return / BAS preview → accounting export v2 manifest — and
assert the numbers tie out end to end. Save the run as an automated test
(test_e2e_governed_uk_au.py) and a short evidence note. Any break is a
finding to fix (engineering bug) or record (needs Tax Lead).
Commit: `test(tax): end-to-end governed UK/AU dry run on draft packs`.

## Part 6: Vendor sandbox readiness for free government APIs

HMRC VAT (sandbox), ABN Lookup (GUID) and VIES need only registration, no
contract. Make sure each vendor kit (from Task 5) runs against the real
sandbox with one command once the credentials exist (env names only),
and write docs/tax-implementation/vendors/FREE_SANDBOX_SETUP.md: step by
step registration for DevOps, which secret names to create, the command to
run, and which register/matrix rows turn PROVEN when it passes. Do not
register anything or call any vendor yourself.
Commit: `docs(vendors): free government sandbox setup (HMRC, ABN, VIES)`.

## Part 7: Refresh, push, report

Update CLOSEOUT_REGISTER (rows + narrative: which BLOCKED rows are now
"ready for Tax Lead signature" vs still blocked on contracts/people),
ACCEPTANCE_MATRIX, TAX_CONFORMANCE_REVIEW, PROGRESS.md. Push tax/p0-gaps.
No PR.
Final report: commits; sources registered (count per market, any that
couldn't be accessed); draft pack rules (count, any EMPTY values); draft
fixtures (count, any mismatches vs code); e2e dry-run result; register
totals before/after with the count of rows now waiting only for a Tax
Lead signature; numbered questions for the Tax Lead; actions for DevOps.
Remind me to check CI for the last commit.
