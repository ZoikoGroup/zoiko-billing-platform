# Vertex: vendor readiness kit

Status: **kit ready, vendor not contracted.** Nothing here is an approval, a contract or a credential. Owner (role): Tax Lead (unassigned) with Procurement. Decision 03 (AvaTax first, Vertex as fallback) is OPEN.

## What to request from the vendor
- A Vertex account with **embedded/OEM (reseller) rights** so each Zoiko tenant's seller entity can be a separate company (the legal question is the first thing to settle).
- A **sandbox** tenant and a production tenant later; the endpoint host is the one Vertex issues for the account (the repo holds no default).
- OAuth **client ID and secret** per environment, one company or trusted ID per seller entity.
- The **coverage matrix** for the markets in scope (US states and local jurisdictions, CA provinces), the data-processing terms (what personal data leaves Zoiko; the adapter already sends the minimum fields), and the IP allow-list requirements, if any.
- Their written position on document retention and on how a committed transaction is adjusted or voided.

## Secret names (names only; never in this repository)
- `TAX_PROVIDER_ENCRYPTION_KEY`: dedicated Fernet key that encrypts the stored provider credential (not the MFA key).
- The tenant's Vertex credential is entered once in Tax Governance > Provider connections (write-only, then held encrypted).
- For a sandbox contract run only: `VENDOR_VERTEX_CREDENTIALS` (`client_id:client_secret:company`), `VENDOR_SANDBOX=1`, `VENDOR_FACTORY_VERTEX` (`package.module:make_adapter`).

## The switch
Provider connections screen: the tenant proposes an Vertex connection (sandbox first), a different person approves it, then the activation for the market moves to provider-approved. The adapter ships with the transport disabled; a reviewed network transport is registered at go-live (`VertexAdapter(transport=...)`). The certification flag TAX_PROVIDER stays in audit until FLAG_ROLLOUT_RUNBOOK.md is followed.

## Contract run
- Today: `pytest tests/test_vendor_contracts.py -k VERTEX` runs the shared conformance suite against the fake transport (tests/fixtures/vertex_fake_transport.py).
- Sandbox: set the three settings above; the same suite runs against Vertex. Without them it is skipped.
- Record: also set `VENDOR_RECORD=1` and use `tests.vendor_kits.Recorder("VERTEX")` around each call. Replies are saved redacted to tests/fixtures/vendor_recordings/VERTEX/.

## Scenarios to record
| Scenario | What to do |
| --- | --- |
| success | an estimate and a committed document for a taxable US line |
| invalid_input | an unmappable product class or a bad address |
| duplicate | the same document id sent twice (must be recognised, not double-booked) |
| timeout | a call that times out after the vendor stored it, then look it up by document id |
| outage | a 5xx and a 429 with Retry-After |

## Go-live checks
1. Contract suite green against the sandbox with no skipped check.
2. Recordings reviewed by a person for leftover personal data before they are committed.
3. Credential stored through the screen, not the environment; `TAX_PROVIDER_ENCRYPTION_KEY` set and dedicated.
4. Void and adjust tested on a committed sandbox document; reconciliation shows no drift.
5. G1 to G8 signed for the market scope; TAX_PROVIDER flag decision recorded.
