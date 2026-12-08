# Open rows triage (8 December 2026)

Scope: the 43 CLOSEOUT_REGISTER rows that were IN_PROGRESS (33) or OPEN (10) at commit 6a66ff6. Class: **(a)** engineering can finish now, **(b)** blocked on people, vendor or Stripe (moved to BLOCKED), **(c)** needs a decision. Stripe files, STRIPE_SANDBOX_EVIDENCE.md and the P10/P13 rows were not touched.

Register totals: before TESTED 126, IN_PROGRESS 33, BLOCKED 41, OPEN 10 (210). After TESTED 133, IN_PROGRESS 8, BLOCKED 69, OPEN 0 (210).

## (a) Engineering finished

| ID | Requirement | What was missing | Done |
| --- | --- | --- | --- |
| ARCH-08-QUOTE | Stale quote cannot issue | Only the classification trigger was tested | test_tax_quote_staleness.py (price, date, currency, address; a fresh quote finalizes) |
| D03-T07, CL-T07 | Overlapping rules rejected | No test for pack-version overlap | test_d03_t07_a_version_cannot_overlap_a_closed_active_version |
| D03-S01, CL-S01, C04-T29, ARCH-12-TENANT, C04-SECURITY | Cross-tenant denied (cache, storage, workers) | Paths not driven | test_tax_tenant_isolation_guards.py (no shared cache/object store in tax code; file download re-checks tenant; review sweep keeps two tenants apart). Left: decision Q3 |
| D03-S03, CL-S03 | No secrets/PII in logs | No scan | test_tax_log_hygiene.py. Vault evidence is people (now BLOCKED) |
| C04-T17 | EU B2C destination and OSS | Not asserted by name | Mapped to test_oss_charges_the_buyers_member_state_rate |
| ARCH-11-UI, C04-UI-REPORT, C04-UI-SELLER | Tenant screens | Status was stale: screens are built | Marked TESTED |

## (b) Blocked on people, vendor or Stripe (BLOCKED, exact input and owner in the register)

| Owner | Rows | Input needed |
| --- | --- | --- |
| Tax Lead | ARCH-06-FEEDS, E02-FX, CL-S10-FX, C04-A03, C04-T02, T03, T05, T08, T10, T14, T20 | Approved sources and sample documents; FX policy per jurisdiction and supply class; signed rules (UK reverse charge, UK B2C location evidence, AU non-resident, US nexus, US no-obligation reason, CA registration scheme, India PAN threshold); approve packs and sign golden fixtures |
| Security lead | ARCH-12-SECRETS, D03-S03, CL-S03 | Vault permission and rotation evidence |
| QA lead | ARCH-11-A11Y, C04-A05 | Browser accessibility audit; independent evidence review |
| CFO / Finance | C04-SELLER-REG, CL-S06-SELLER, C04-A01 | Verified seller registrations; name Tax Lead, Entity Controllers, signatory |
| CTO + Release | D03-GATES, D03-SIGNOFF, C04-A06, C04-A07 | Gate signatures, pilot tenants, G8 sign-offs |
| Procurement | C04-A02 | AvaTax/Vertex RFI, legal and security review |
| Engineering lead | CL-S12-REGISTER, E02-DONE | Named owners and due dates; E02-DONE closes when the rest close |
| Stripe owner | E02-WEBHOOK, CL-S05-EVENTS | balance.available decision; sandbox run |

## (c) Needs a decision (rows stay IN_PROGRESS)

1. **ARCH-09-API**: should commit, void and adjust be separate endpoints, and `expected_revision` mandatory on finalize? (with the CTO)
2. **E02-MODEL**: should invoice and credit-note numbers be unique per seller/series/period (today per organization)?
3. **D03-S01, CL-S01, C04-T29, ARCH-12-TENANT, C04-SECURITY**: should the three child-list routes (`/billing/contracts/{id}/amendments`, `/billing/currency-pricing/by-product/{id}`, `/billing/customers/{id}/activity`) return 404 instead of 200 with an empty list for a parent that is not the caller's? (No data leaks today.)
4. **C04-T30**: does Billing need its own ledger/GL reconciliation, or is the ZoikoSuite file export the boundary?
5. **Stripe owner**: balance.available handling (routed to E02-WEBHOOK / CL-S05-EVENTS, BLOCKED).
6. **ARCH-08-QUOTE finding**: an invoice with no seller entity falls to the legacy path and finalizes after a governed quote. Should that be refused?
