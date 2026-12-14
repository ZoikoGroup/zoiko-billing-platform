# AvaTax (Avalara): vendor readiness kit

Status: **kit ready, vendor not contracted.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned) with Procurement. Decision 03 in CLOSEOUT_REGISTER.md is OPEN.

## What to request from the vendor
- An AvaTax account with **embedded/OEM (reseller) rights** so each Zoiko tenant's seller entity can be a separate company (the legal question is the first thing to settle).
- A **sandbox** account (endpoint https://sandbox-rest.avatax.com) and a production account later (https://rest.avatax.com).
- An **account ID and license key** per environment (or the OAuth equivalent), one company code per seller entity.
- The **coverage matrix** for the markets in scope (US states and local jurisdictions, CA provinces), the data-processing terms (what personal data leaves Zoiko; the adapter already sends the minimum fields), and the IP allow-list requirements, if any.
- Their written position on document retention and on how a committed transaction is adjusted or voided.

## Secret names (names only; never in this repository)
- `TAX_PROVIDER_ENCRYPTION_KEY`: dedicated Fernet key that encrypts the stored provider credential (not the MFA key).
- The tenant's AvaTax credential is entered once in Tax Governance > Provider connections (write-only, then held encrypted).
- For a sandbox contract run only: `VENDOR_AVATAX_CREDENTIALS` (`account:license:company`), `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_AVATAX` (`package.module:make_adapter`).

## The switch
Provider connections screen: the tenant proposes an AvaTax connection (sandbox first), a different person approves it, then the activation for the market moves to provider-approved. The adapter ships with the transport disabled; a reviewed network transport is registered at go-live (`AvaTaxAdapter(transport=...)`). The certification flag TAX_PROVIDER stays in audit until FLAG_ROLLOUT_RUNBOOK.md is followed.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k AVATAX` runs the shared conformance suite against the fake transport (tests/fixtures/avatax_fake_transport.py).
- Sandbox: set the three settings above; the same suite runs against AvaTax. Without them it is skipped.
- Record: also set `VENDOR_RECORD=1` and use `tests.vendor_kits.Recorder("AVATAX")` around each call. Replies are saved redacted to tests/fixtures/vendor_recordings/AVATAX/.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | an estimate and a committed document for a taxable US line |
| invalid_input | an unknown tax code or a bad address (400) |
| duplicate | the same document code sent twice (must be recognised, not double-booked) |
| timeout | a call that times out after the vendor stored it, then look it up by code |
| outage | a 5xx and a 429 with Retry-After |

## Go-live checks
1. Contract suite green against the sandbox with no skipped check.
2. Recordings reviewed by a person for leftover personal data before they are committed.
3. Credential stored through the screen, not the environment; `TAX_PROVIDER_ENCRYPTION_KEY` set and dedicated.
4. Void and adjust tested on a committed sandbox document; reconciliation shows no drift.
5. G1 to G8 signed for the market scope; TAX_PROVIDER flag decision recorded.
