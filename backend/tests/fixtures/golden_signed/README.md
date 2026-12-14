# Signed golden fixtures (slot for the Tax Lead)

Spec 04 s9.1 and spec 05 s11: a tax-facts acceptance row is PROVEN only against an expected result that the
Tax Lead has SIGNED. Engineering may not invent that expectation. This folder is the slot; the harness is
`backend/tests/test_golden_signed_fixtures.py`.

## How a signed fixture gets here

1. The Tax Lead (or a delegate named in the signed delegation) writes the expected result and signs it.
2. Engineering copies it to `<scope>_<id>.json` here (not starting with `_`). Do NOT edit the numbers.
3. `pytest backend/tests/test_golden_signed_fixtures.py` runs it through the real native rule pack and compares
   outcome, rate and tax per line and for the document. A mismatch is a failing test, not a fixture edit.
4. The matching row in ACCEPTANCE_MATRIX.md moves from NEEDS PEOPLE to PROVEN with the fixture id.

## Format

See `_TEMPLATE.json` (ignored by the harness). Required: `id`, `scope`, `signed.role` (a Tax Lead role),
`signed.signature_ref` (a reference to the signed record, never a name or a secret), `signed.signed_on`,
`signed.status` = `SIGNED`, `registry` (the published rate the fixture assumes), `case`, `expected`.
A fixture with `synthetic: true` is refused here: synthetic fixtures live only inside tests.

Today this folder holds no signed fixture, so the signed-fixture test is skipped with the reason
"NEEDS PEOPLE (Tax Lead)". The skip is the honest status.
