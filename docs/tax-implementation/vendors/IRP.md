# India IRP provider (ClearTax or Masters India): vendor readiness kit

Status: **kit ready, vendor not contracted or connected.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned) with Procurement; Decision 03 / India e-invoice scope.

## What to request from the vendor
- A signed agreement with a GSP/IRP-authorised provider (ClearTax preferred, Masters India as fallback) that allows our tenants' GSTINs to be registered through one integration.
- A **sandbox** with test GSTINs and the production onboarding steps; the API user and password flow, and which GSTINs may be used.
- **Client ID and secret** per environment, the **IP allow-list** they require for our outbound addresses, and the token lifetime.
- Their written position on the 24-hour IRN cancellation window, the e-way bill link, retry rules and how a lost reply is looked up by document (the contract requires lookup before any resubmission).
- Data-processing terms: the invoice payload carries buyer GSTIN and address; confirm where it is stored and for how long.

## Secret names (names only; never in this repository)
- The provider client ID and secret, held in the secret manager by name (to be created at go-live; no value is committed).
- `TAX_PROVIDER_ENCRYPTION_KEY`: dedicated key for stored tenant credentials, if tenants hold their own API users.
- For a sandbox contract run only: `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_IRP` (returns `(gateway, payload)`: the real gateway and a `payload(doc_no, bad_hsn=False)` builder), `VENDOR_IRP_CLIENT_ID`, `VENDOR_IRP_CLIENT_SECRET`, `VENDOR_IRP_TEST_GSTIN`.

## The switch
No network gateway ships in the repo. A reviewed gateway is registered in code with `register_gateway(...)`, and a live one is refused unless `IRP_LIVE_ENABLED` is on (`IRP_LIVE_ENABLED` alone never creates one). The E_INVOICE certification flag already enforces; a market scope must be certified (India is NEEDS PEOPLE) before use.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k IRP` runs the contract against the fake (tests/fixtures/irp_fake_gateway.py).
- Sandbox: set the settings above; the same assertions run against the vendor. Without them the sandbox case is skipped, never failed.
- Record: also set `VENDOR_RECORD=1` and wrap each call with `tests.vendor_kits.Recorder("IRP")`. Replies are saved redacted (secrets, names, addresses, tax IDs, emails) to tests/fixtures/vendor_recordings/IRP/. A person reviews them before they are committed.

## The payload
With the tenant flag `india_einvoice_inv01_v12` ON, `generate_irn` receives the complete FORM GST INV-01 in NIC's JSON names, exactly as stored, and can send it unchanged. With it OFF (default) it receives the earlier, incomplete payload, which no portal would accept. For a sandbox run, turn the flag on in the test environment only, with sample data. In production it stays OFF until the steps in `OPERATIONS_RUNBOOK.md` are done. See `INDIA_EINVOICE_V12_PLAN.md`.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | generate an IRN for a valid test invoice; verify the signed QR names the IRN and document |
| invalid_input | an invalid HSN/SAC or GSTIN (definite refusal, nothing registered) |
| duplicate | the same document twice (the existing acknowledgement comes back) |
| timeout | a call that times out after registering, then look it up by document before resubmitting |
| outage | the gateway down: lookup unavailable, no conclusion drawn

## Go-live checks
1. Contract suite green against the sandbox.
2. Cancel tested inside and after the 24-hour window.
3. Lost-reply drill: timeout then lookup, never a blind resubmission.
4. IP allow-list confirmed from the production egress addresses; credentials in the secret manager.
5. Tax Lead has approved the India rules and signed fixtures for the scope (export/SEZ/OIDAR still fail closed).
