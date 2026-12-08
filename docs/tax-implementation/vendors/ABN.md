# ABN Lookup (Australia): vendor readiness kit

Status: **kit ready, vendor not contracted or connected.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned).

## What to request from the vendor
- Registration with the Australian Business Register for a **web services GUID** (free), with the terms of use and the permitted use of the data.
- The JSON endpoint, its rate limits, and test ABNs for active-with-GST, active-without-GST, cancelled and unknown.
- Confirmation of how GST registration status is returned, since a valid ABN without GST must go to review.

## Secret names (names only; never in this repository)
- ABN Lookup GUID in the secret manager (name to be created at go-live; nothing committed).
- For a sandbox contract run only: `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_ABN` (returns a transport: a callable taking the request dict and returning `{"status": int, "json": dict|None}`), `VENDOR_ABN_GUID`, `VENDOR_ABN_TEST_ABN`.

## The switch
`ABN_LOOKUP_ENABLED=true` turns the lookup on (default off). A reviewed transport must be registered with `register_transport(ABN, ...)`; without it the result is UNAVAILABLE. The checksum is checked locally first, so a bad number never costs a call.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k ABN` runs the contract against the fake (tests/fixtures/verification/abn_*.json via a fake transport).
- Sandbox: set the settings above; the same assertions run against the vendor. Without them the sandbox case is skipped, never failed.
- Record: also set `VENDOR_RECORD=1` and wrap each call with `tests.vendor_kits.Recorder("ABN")`. Replies are saved redacted (secrets, names, addresses, tax IDs, emails) to tests/fixtures/vendor_recordings/ABN/. A person reviews them before they are committed.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | an active ABN registered for GST (VERIFIED) |
| invalid_input | a bad-checksum ABN (no call) and an unknown ABN (NOT_VALID) |
| duplicate | the same ABN checked twice |
| timeout | a transport timeout (UNAVAILABLE) |
| outage | a 5xx (UNAVAILABLE)

## Go-live checks
1. Contract suite green against the lookup service.
2. Active without GST and cancelled ABNs go to REVIEW_REQUIRED.
3. GUID stored in the secret manager; never logged.
4. Flag turned on for one environment first.
