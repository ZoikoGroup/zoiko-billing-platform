# EU VIES (VAT number validation): vendor readiness kit

Status: **kit ready, vendor not contracted or connected.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned).

## What to request from the vendor
- Confirmation that the European Commission's public VIES REST service may be used for production checks (no key is normally needed; confirm current terms) and its rate and concurrency limits.
- Test VAT numbers for a valid and an invalid case in a Member State of your choice.
- How each Member State's temporary outage is reported (MS_UNAVAILABLE, timeouts): the adapter treats all of them as UNAVAILABLE.

## Secret names (names only; never in this repository)
- None expected (public service). If a proxy or gateway credential is ever required, create it by name in the secret manager.
- For a sandbox contract run only: `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_VIES` (returns a transport: a callable taking the request dict and returning `{"status": int, "json": dict|None}`), `VENDOR_VIES_TEST_COUNTRY`, `VENDOR_VIES_TEST_NUMBER`.

## The switch
`VIES_VERIFY_ENABLED=true` turns the check on (default off). A reviewed transport is registered with `register_transport(VIES, ...)`; without it the result is UNAVAILABLE.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k VIES` runs the contract against the fake (tests/fixtures/verification/vies_*.json via a fake transport).
- Sandbox: set the settings above; the same assertions run against the vendor. Without them the sandbox case is skipped, never failed.
- Record: also set `VENDOR_RECORD=1` and wrap each call with `tests.vendor_kits.Recorder("VIES")`. Replies are saved redacted (secrets, names, addresses, tax IDs, emails) to tests/fixtures/vendor_recordings/VIES/. A person reviews them before they are committed.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | a valid number (VERIFIED) |
| invalid_input | a malformed number (no call) and an invalid number (NOT_VALID) |
| duplicate | the same number checked twice |
| timeout | a transport timeout (UNAVAILABLE) |
| outage | Member State unavailable and 429/5xx (UNAVAILABLE, never a guess)

## Go-live checks
1. Contract suite green against VIES.
2. Greek prefix (EL) and non-EU countries behave as in the tests.
3. A Member State outage never marks a customer invalid.
4. Flag turned on for one environment first.
