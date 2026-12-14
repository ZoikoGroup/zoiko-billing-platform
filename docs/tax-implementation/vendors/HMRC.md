# HMRC VAT API (UK VAT number check): vendor readiness kit

Status: **kit ready, vendor not contracted or connected.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned).

## What to request from the vendor
- A developer-hub application for the **Check a UK VAT number** API with a sandbox and, later, production credentials; confirm which API version applies and its rate limits (throttling shows as HTTP 429).
- The **client ID and secret** per environment and the OAuth token flow it requires (application-restricted).
- The sandbox's test VAT numbers for a found, a not-found and an invalid case.
- Their terms of use for storing the result (we keep only a status and a short code, never the reply body).

## Secret names (names only; never in this repository)
- HMRC client ID and secret in the secret manager (names to be created at go-live; nothing committed).
- For a sandbox contract run only: `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_HMRC` (returns a transport: a callable taking the request dict and returning `{"status": int, "json": dict|None}`), `VENDOR_HMRC_CLIENT_ID`, `VENDOR_HMRC_CLIENT_SECRET`, `VENDOR_HMRC_TEST_VRN`.

## The switch
`HMRC_VAT_VERIFY_ENABLED=true` turns the check on (default off). Even then there is no live path until reviewed code calls `register_transport(HMRC, ...)`; with the flag on and no transport the result is UNAVAILABLE, never VERIFIED.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k HMRC` runs the contract against the fake (tests/fixtures/verification/hmrc_*.json via a fake transport).
- Sandbox: set the settings above; the same assertions run against the vendor. Without them the sandbox case is skipped, never failed.
- Record: also set `VENDOR_RECORD=1` and wrap each call with `tests.vendor_kits.Recorder("HMRC")`. Replies are saved redacted (secrets, names, addresses, tax IDs, emails) to tests/fixtures/vendor_recordings/HMRC/. A person reviews them before they are committed.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | a valid VAT number (VERIFIED) |
| invalid_input | a malformed number (no call made) and a number HMRC says is invalid (400) |
| duplicate | the same number checked twice (same answer; nothing is created) |
| timeout | a transport timeout (UNAVAILABLE) |
| outage | 429 and 5xx (UNAVAILABLE, never NOT_VALID)

## Go-live checks
1. Contract suite green against the sandbox.
2. A not-found number is NOT_VALID; throttling and outages are UNAVAILABLE, so no customer is wrongly marked invalid.
3. Name mismatch routes to review, not to verified.
4. Flag turned on for one environment first; the verification page shows the service status.
5. Credentials in the secret manager only.
