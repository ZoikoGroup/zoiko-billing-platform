# ZoikoSuite accounting endpoint: vendor readiness kit

Status: **kit ready, vendor not contracted or connected.** Nothing here is an approval, a contract or a credential. Owner (role): Finance owner (unassigned) with the CTO.

## What to request from the vendor
- The **endpoint specification** for posting accounting entries (the entry shape in the repo is a proposal: externalId, kind, currency, amount, replaces, fields) and a sandbox instance.
- Confirmation that the endpoint is **idempotent on externalId**: a repeat must answer duplicate, never a second entry.
- The chart-of-accounts mapping and the error code for an unmapped account (the contract expects `ACCOUNT_NOT_MAPPED`).
- An access token or mTLS identity, the allowed source addresses, and the outage and retry behaviour.

## Secret names (names only; never in this repository)
- ZoikoSuite endpoint URL and access token in the secret manager (names to be created at go-live; nothing committed).
- For a sandbox contract run only: `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_ZOIKOSUITE` (returns a `ZoikoSuiteTransport` whose `post_entries(batch_ref, entries)` calls the sandbox), `VENDOR_ZOIKOSUITE_ENDPOINT`, `VENDOR_ZOIKOSUITE_TOKEN`.

## The switch
The default transport refuses every call. A reviewed transport is added to the sink; `ACCOUNTING_EXPORT_ZOIKOSUITE_LIVE` alone never creates one. The REPORTING certification flag governs exports per organisation and period.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k ZOIKOSUITE` runs the contract against the fake (tests/fixtures/zoikosuite_fake_sink.py).
- Sandbox: set the settings above; the same assertions run against the vendor. Without them the sandbox case is skipped, never failed.
- Record: also set `VENDOR_RECORD=1` and wrap each call with `tests.vendor_kits.Recorder("ZOIKOSUITE")`. Replies are saved redacted (secrets, names, addresses, tax IDs, emails) to tests/fixtures/vendor_recordings/ZOIKOSUITE/. A person reviews them before they are committed.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | one entry accepted with a reference |
| invalid_input | an entry for an unmapped account (rejected with a code) |
| duplicate | the same externalId again (duplicate, no second entry) |
| timeout | an entry stored but the reply lost, then the retry answers duplicate |
| outage | the endpoint down (nothing stored, the batch can be retried)

## Go-live checks
1. Contract suite green against the sandbox.
2. Idempotency proven: a repeat batch creates nothing new.
3. A lost reply followed by a retry produces one entry.
4. Account mapping agreed with Finance; reconciliation of an exported batch to the ledger done by a person.
5. Credentials in the secret manager; the export flag decision recorded.
