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

## (c) Decisions: taken on 9 December (pending CTO / Tax Lead confirmation where noted)

| # | Row | Decision | Built | Confirmation |
| --- | --- | --- | --- | --- |
| 1 | ARCH-09-API | Separate commit, void and adjust endpoints; the existing ones keep working. `expected_revision` stays optional on finalize, with a warning log and a metric when it is missing; the UI sends it everywhere; mandatory later (ROUND3_RELEASE_PACK.md section 7) | `POST /api/v1/tax/invoices/{id}/commit`, `/void`, `/adjust`; `core/revision_metrics.py`; bulk finalize in the list sends the revision | CTO: the date it becomes mandatory |
| 2 | E02-MODEL | Numbering per seller entity + series + period for GOVERNED sellers only; legacy sellers and existing numbers untouched; period rules configurable per seller | Migration `a4c6e8b0d2f3`, partial unique indexes, `document_numbering.allocate_document_number`, `GET/PUT /legal-entities/{id}/numbering`, concurrency test on Postgres (CI) | Tax Lead: the period rules and default series (shown as PENDING_TAX_LEAD_CONFIRMATION) |
| 3 | D03-S01, CL-S01, C04-T29, ARCH-12-TENANT, C04-SECURITY | The three child-list routes answer 404 for another tenant's parent (no existence signal); an owner's empty parent still answers 200 | Routes changed; the cross-tenant matrix no longer allows an empty 200; explicit test | CTO |
| 4 | C04-T30 | No Billing ledger; the ZoikoSuite export is the boundary | `test_accounting_export_boundary.py` (no ledger tables, reconciliation per record type and currency, revisions name the key they replace) | CTO |
| 5 | E02-WEBHOOK, CL-S05-EVENTS | `balance.available` handling stays with the Stripe owner | none (not touched) | Stripe owner |
| 6 | ARCH-08-QUOTE finding | Finalize is refused for an invoice with no seller entity when the organization has a GOVERNED seller (400 `SELLER_ENTITY_MISSING`); legacy organizations unchanged | Refusal holds the operation and the draft is listed in Exceptions (owner: org admin); also on the email-send path | Tax Lead / CTO |

Register after the 9 Dec work: TESTED 141, IN_PROGRESS 0, BLOCKED 69, OPEN 0 (210). The eight rows that were IN_PROGRESS (ARCH-09-API, ARCH-12-TENANT, E02-MODEL, C04-SECURITY, D03-S01, CL-S01, C04-T29, C04-T30) are TESTED; their "pending confirmation" notes are in the Gap column. BLOCKED rows are unchanged (people, vendor or Stripe).

## (d) Added 9 Dec after the decisions (tools only; no row changed status)

- Release evidence bundle and gate evidence view (`release_evidence_bundle.py`, screen "Release evidence"): lets the Release Manager see per scope which of G1-G8 have evidence. It does not close C04-A06 / C04-A07 / D03-GATES: those stay BLOCKED until people sign.
- UK/AU pilot readiness, pilot tenant allow-list, daily reconciliation, simulated filing preview (`pilot_service.py`, migration `b6d8f0a2c4e7`, `PILOT_RUNBOOK_UK_AU.md`): the tooling for C04-A06 (pilot tenants) exists; naming tenants and signing remain people actions.
- Automated accessibility scan extended to the two new screens (`Round4Screens.a11y.test.jsx`). ARCH-11-A11Y / C04-A05 stay BLOCKED on the browser audit by the QA lead.
- Register totals unchanged: TESTED 141, IN_PROGRESS 0, BLOCKED 69, OPEN 0 (210). Matrix unchanged: PROVEN 50, NEEDS VENDOR 7, NEEDS PEOPLE 5.
