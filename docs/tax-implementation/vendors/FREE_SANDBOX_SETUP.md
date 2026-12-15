# Free government sandboxes: setup for DevOps (HMRC VAT check, ABN Lookup, EU VIES)

Written 14 December 2026. These three services need registration only, no contract. **Engineering has registered nothing and called no vendor.** Every vendor-specific value below (base URLs, token URL, parameter names) is something you copy from the vendor's own documentation: engineering could not verify them (the ABR and ATO sites refused automated access, and the VIES page is script-driven), so none is hard-coded in the repository.

## What was built

- `backend/tests/vendor_kits/http_transports.py`: real HTTP transports for the three services (standard library only). They enforce https, read every setting from the environment, never log or return a secret, and map timeouts and connection errors to "unavailable" (never to a verdict).
- `backend/scripts/free_sandbox.py`: the one command. It runs only services whose settings are present and says plainly which were NOT RUN. A skipped service is not a pass.
- Proven locally against a local test server only (`tests/test_free_sandbox_transports.py`, 11 tests). Not yet run against any real service.

## Step by step

1. **Register** (you, in a browser; keep the confirmation emails):
   - HMRC: create a developer-hub account and an application, subscribe it to the "Check a UK VAT number" API in the sandbox. Developer hub: https://developer.service.hmrc.gov.uk (source register UK-10). Note the sandbox client ID and secret, the sandbox base URL and the OAuth token URL from the API page, and the sandbox test VAT numbers.
   - ABN Lookup: register for a web services GUID with the Australian Business Register (AU-08 in the source register; open the page in a browser). Note the JSON endpoint base URL, the exact name of the GUID parameter, and a test ABN.
   - VIES: no key. Copy the REST endpoint base URL from the European Commission's VIES page (https://ec.europa.eu/taxation_customs/vies/, EU-03) and pick a test country and VAT number.
2. **Create the secrets** in the secret manager (names only; values never in git, chat or logs):
   `VENDOR_HMRC_CLIENT_ID`, `VENDOR_HMRC_CLIENT_SECRET`, `VENDOR_ABN_GUID`.
3. **Set the other settings** as plain environment variables on the machine that runs the check (a developer or CI machine, never production):

| Service | Settings (all required unless marked) |
|---|---|
| HMRC | `VENDOR_HMRC_BASE_URL`, `VENDOR_HMRC_TOKEN_URL`, `VENDOR_HMRC_CLIENT_ID`, `VENDOR_HMRC_CLIENT_SECRET`, `VENDOR_HMRC_TEST_VRN`; optional `VENDOR_HMRC_ACCEPT` (the vendor's required Accept header), `VENDOR_HMRC_SCOPE` |
| ABN | `VENDOR_ABN_BASE_URL`, `VENDOR_ABN_GUID`, `VENDOR_ABN_GUID_PARAM`, `VENDOR_ABN_TEST_ABN` |
| VIES | `VENDOR_VIES_BASE_URL`, `VENDOR_VIES_TEST_COUNTRY`, `VENDOR_VIES_TEST_NUMBER` |

4. **Run the one command** from the `backend` folder:

```
python scripts/free_sandbox.py            # every service that is configured
python scripts/free_sandbox.py HMRC ABN   # or choose
```

5. Add `VENDOR_RECORD=1` only if you want redacted replies saved under `tests/fixtures/vendor_recordings/` for a person to review before committing.

## What a pass means (and what it does not)

The contract run checks, against the real sandbox: a valid number is VERIFIED; an invalid or malformed number is NOT_VALID; the reply keeps only a status and a short code. It does not exercise timeouts or outages against the vendor (those are proven on the fake). The sandbox case for a service is skipped, not failed, when its settings are absent.

Register / matrix rows this can move, **only after a person records the result**: CL-S09-SOURCES (API accounts for HMRC, ABN GUID and VIES exist and answer), the "real ABN lookup" part of CL-T02, and the HMRC / ABN / VIES part of E02-FX. A green run does not by itself change any row; the Tax Lead or DevOps owner records it. The feature flags (`HMRC_VAT_VERIFY_ENABLED`, `ABN_LOOKUP_ENABLED`, `VIES_VERIFY_ENABLED`) stay off until the go-live checks in the vendor kits pass, and a reviewed transport still has to be registered in code before any production use.
