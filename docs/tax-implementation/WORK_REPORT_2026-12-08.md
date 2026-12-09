# Detailed work report: global tax close-out, 8 December 2026

Branch: `tax/p0-gaps` (now merged). Key commits: `5b4fdc7` (evening master prompt, Parts 0 and A to E), `6a66ff6` (India evidence and release pack re-check), `58a4ad6`, `cfe3da0`, `cf52f4d`, `14e01c0`, `1329365` (open-rows task and CI fixes).

Audience: management and reviewers who were not in the working sessions. Engineers will find file names, routes and test names throughout so every claim can be checked.

## 0. Ground rules that applied to all work

- Work only on `tax/p0-gaps`; never touch `main`.
- No secrets in code, docs, logs or tests. Vendor credentials are named, never stored.
- Targeted tests only (not the whole suite) during development; CI runs the full suite.
- Stripe Connect and webhook files, `STRIPE_SANDBOX_EVIDENCE.md` and the P10/P13 register rows were left to their owner and not edited.
- Fail closed: where a rule is not signed by the Tax Lead, the system holds the invoice (NOT_DETERMINED) instead of charging zero or guessing.
- Tenant scoped: every new route resolves the organization from the login, and a foreign id answers 404.
- Engineering never sets APPROVED or LIVE. No gate signatures or named approvals exist in the repository, so no record is in those states.

## 1. Executive summary

| Area | Outcome |
| --- | --- |
| Tenant tax reporting | Three reports with API, audited CSV export and tenant screens |
| Certification enforcement | "Would-have-blocked" report, dry-run grandfather baseline, Super Admin screen, rollout runbook |
| India | Export, SEZ and OIDAR supplies fail closed; tenant evidence API and screen; "Buyer is an SEZ unit" answer |
| Vendor readiness | Sandbox kits and contract tests for seven vendors (Stripe excluded) |
| Release pack | `ROUND3_RELEASE_PACK.md` re-checked against the branch |
| Open rows | 43 close-out rows triaged; engineering items finished; the rest moved to BLOCKED with owner and exact input, or turned into numbered decisions |
| CI | Two failures caused by our work diagnosed and fixed |

Close-out register (210 rows):

| | TESTED | IN_PROGRESS | BLOCKED | OPEN |
| --- | --- | --- | --- | --- |
| Start of open-rows task | 126 | 33 | 41 | 10 |
| End | 133 | 8 | 69 | 0 |

Base acceptance matrix (62 rows): PROVEN 40 (4 Dec) to 49 now; PARTIAL 19 to 1; NOT PROVEN 1 to 0; NEEDS VENDOR 1 to 7; NEEDS PEOPLE 1 to 5. Close-out matrix F (30 rows, C04-T01 to T30): PROVEN 12, PARTIAL 3, NEEDS VENDOR 6, NOT PROVEN 0, NEEDS PEOPLE 9.

The register total of IN_PROGRESS fell by 25, but BLOCKED rose by 28. That is deliberate and honest: those rows can no longer be advanced by engineering, and each now names its owner and the exact input needed. It is not progress on the underlying legal or commercial work.

## 2. Timeline

1. Evening master prompt (EVE), Parts 0 and A to E, ending at `5b4fdc7`: Would-have-blocked and grandfather tooling, tenant reports, vendor kits, release pack, register regeneration.
2. Pasted follow-up, ending at `6a66ff6`: India evidence API and screen, the SEZ Yes/No answer, release pack re-check, docs.
3. Open-rows task: triage of 43 rows, then engineering work in priority order (commits `58a4ad6`, `cfe3da0`, `cf52f4d`).
4. CI result pasted for `6a66ff6` with three failing checks: fixed first (`14e01c0`) and pushed, then the open-rows task resumed and closed (`1329365`).

Earlier afternoon work (operations metrics, exception ownership, period-close maker-checker) is recorded in `PROGRESS.md` and is not repeated here.

## 3. Features built

### 3.1 Tenant tax reports (liabilities, rule history, failed calculations)

**Purpose:** the close-out spec (C04 s7.1 and s8.1) asks a tenant to see tax liabilities by seller, authority, currency and period, the rules that applied, and a queue of calculations that failed.

**Backend**
- `backend/app/modules/tax/liability_report.py`.
- Routes in `tax/router.py`: `GET /reports/liabilities`, `GET /rule-history`, `GET /failed-calculations`.
- Access: `require_tax_report_role` allows `org_admin` and `finance_approver` only. Platform staff are refused and cannot read tenant liabilities.
- Credit-note tax lines are stored with sign, so the report takes absolute values and counts only issued credit notes (a draft note must not reduce a liability).
- Date ranges are capped at ten years to bound the query.
- CSV export is written to the audit log and carries a SHA-256 seal so a recipient can verify the file was not altered.
- Failed calculations reuse `TaxExceptionService._owner` and the `OWNERS` map, so each row shows an owner, a severity (the `HIGH_SEVERITY` set) and a next action.

**Frontend**
- `tax-governance/LiabilityScreens.jsx` adds three sections to Tax Governance (Tax liabilities, Rule history, Failed calculations) using the existing sections list and its `visibleTo(role)` filter.
- `governanceService.js`: `getLiabilityReport`, `getRuleHistoryReport`, `getFailedCalculationsReport`.

**Tests:** `privacy/test_tax_liability_report.py` (23 pass) covers roles, tenant scope (another tenant's documents never appear), platform-staff refusal, credit-note handling, the range cap and the CSV seal. A vitest covers the screens.

### 3.2 Certification enforcement: would-have-blocked and grandfather baseline

**Purpose:** certification enforcement has modes off, audit and enforce. Before switching to enforce, operators must see what would have been blocked in audit mode, and which existing activity needs a documented exception.

**Backend**
- `tax/would_have_blocked.py`; routes in `certification_router.py`.
- `GET /would-have-blocked` needs capability `tax_certification.read`. It reads existing audit rows of kind `would_have_blocked`; no new index or migration.
- `POST /grandfather-baseline` is platform-administrator only, requires MFA and is dry-run only. A non-dry-run is refused with 409 `GRANDFATHER_CREATE_NEEDS_SIGNATURES`, because real grandfather exceptions need the gate signatures that do not yet exist.

**Frontend:** `WouldHaveBlockedPage.jsx` (Super Admin, read-only), a nav entry in `BillingShell.jsx`, a route in `App.jsx`, with service functions and a test.

**Docs:** `FLAG_ROLLOUT_RUNBOOK.md` describes the audit-then-enforce sequence for each of the six flags.

**Tests:** `privacy/test_would_have_blocked.py` (roles, MFA, dry-run refusal, aggregate content).

### 3.3 India: fail-closed rules and evidence capture

**Problem:** the India GST pack previously handled domestic services only. A non-domestic supply (export, SEZ, OIDAR digital service) could fall through to a wrong or zero outcome.

**Rule pack change** (`rule_packs/in_gst.py`, class `IndiaGstDomesticServices`)
- New `_unapproved_supply` check, run before the outside-coverage check.
- Export, SEZ and OIDAR supplies return NOT_DETERMINED with explanation codes `INDIA_EXPORT_RULES_NOT_APPROVED`, `INDIA_SEZ_RULES_NOT_APPROVED`, `INDIA_OIDAR_RULES_NOT_APPROVED`. No components are produced, so tax is never silently zero.

**Evidence store**
- Model `IndiaSupplyEvidence` (table `india_supply_evidence`) in `tax/models.py`; migration `alembic/versions/f9c4e6a8b0d2_india_supply_evidence.py`, additive with `_has_table` guards.
- Evidence kinds, stored as text: LUT_BOND, FOREIGN_CURRENCY_RECEIPT, SEZ_AUTHORISATION, OIDAR_BUYER_STATUS, SEZ_BUYER_FLAG.
- Service `tax/india_evidence.py`: `validate`, `record`, `record_for_tenant`, `buyer_facts`, `sez_flag`, `view`, `list_for_tenant`, `has_indian_address`, `_check_subjects`.
- The context builder adds `buyer["india_supply_evidence"]` only when records exist, so existing flows are unchanged.

**API** (org admin and finance approver, audited, tenant-scoped, foreign ids answer 404)
- `GET/POST /api/v1/tax/india-evidence`
- `GET/PUT /api/v1/tax/customers/{id}/india-sez`

**Behaviour:** a buyer flagged "SEZ unit: Yes" routes to `INDIA_SEZ_RULES_NOT_APPROVED`, so the invoice is held until the Tax Lead approves SEZ rules.

**Frontend:** `IndiaEvidenceScreen.jsx` (Tax Governance > India evidence) and a "Buyer is an SEZ unit: Yes / No" block in `CustomerEvidenceScreen` (`EvidenceScreens.jsx`); `SearchPicker` is now exported for reuse.

**Tests:** `test_tax_india_failclosed.py`, `privacy/test_india_evidence_api.py` (including another tenant getting 404 and empty lists), and `test_tax_india_gst.py` updated so a non-IN buyer country expects the export hold code.

**Not built, needs Tax Lead rules:** PAN-level turnover (AATO) threshold, export/SEZ/OIDAR tax treatment, relief rules, credit/debit-note IRN, deadline alerts.

### 3.4 Vendor readiness kits

- `tests/vendor_kits/__init__.py`: a sandbox case runs only when `VENDOR_SANDBOX=1`, the vendor's named environment variables and `VENDOR_FACTORY_<VENDOR>` are all set; otherwise it skips. The recorder redacts values before writing anything.
- `tests/test_vendor_contracts.py`: contract cases for AvaTax, Vertex, IRP, HMRC, ABN, VIES and ZoikoSuite; seven sandbox cases skip cleanly without credentials. `tests/test_vendor_recorder.py` checks redaction.
- Kit documents in `docs/tax-implementation/vendors/` (AVATAX, VERTEX, IRP, HMRC, ABN, VIES, ZOIKOSUITE, README): five-scenario checklist per vendor and how to plug in the real client.
- People still have to request contracts, sandboxes and credentials. Stripe is excluded.

### 3.5 Release pack re-check

`ROUND3_RELEASE_PACK.md` was verified against the branch:
- Migrations in order: `d7a2c4e6f8b1`, `e8b3d5f7a9c2`, `f9c4e6a8b0d2`, chained from `b5d7f9a1c3e6` (main). All additive; downgrade notes written (downgrading `f9c4e6a8b0d2` discards SEZ answers, so it is unsafe once used). No migration was added after `f9c4e6a8b0d2`.
- Every new setting and secret name is listed.
- New section 4a: the staging environment needs its own `TAX_IDENTIFIER_ENCRYPTION_KEY` and `TAX_IDENTIFIER_HASH_KEY`, different from production, before the rehearsal.
- 22-item checklist, staging rehearsal steps, PR draft.
- Guides updated: `TAX_ROLES_GUIDE.md`, `TENANT_TAX_GUIDE.md`.

## 4. Open-rows task

Full row-by-row table: `OPEN_ROWS_TRIAGE.md`. The 43 rows were IN_PROGRESS (33) or OPEN (10). Each was classed (a) engineering can finish now, (b) blocked on people, vendor or Stripe, (c) needs a decision.

### 4.1 (a) Finished by engineering

| Rows | What was proven | Test |
| --- | --- | --- |
| ARCH-08-QUOTE | A change to price, date, currency or address after the quote makes `finalize` raise `TaxIssuanceBlocked` ("re-quote") and leaves the invoice DRAFT; an unchanged quote finalizes; a fresh quote after the change finalizes with the quote COMMITTED | `test_tax_quote_staleness.py` (6 pass) |
| D03-T07, CL-T07 | Two ACTIVE pack versions cannot share a day: a version starting inside a closed active version is refused ("would overlap v1") and stays inactive | `test_d03_t07_a_version_cannot_overlap_a_closed_active_version` in `privacy/test_tax_phase8_scheduled_activation.py` (suite 17 pass) |
| D03-S01, CL-S01, C04-T29, ARCH-12-TENANT, C04-SECURITY | No shared cache or object store in tax code (a source scan fails if one is added without a tenant key); evidence download checks the tenant on both the parent record and the file row; tenant services have no unscoped default; the daily review sweep files each tenant's items under that tenant only | `test_tax_tenant_isolation_guards.py` (4 pass) |
| D03-S03, CL-S03 | No log call interpolates a secret or raw identifier; the secret store logs error types, not messages | `test_tax_log_hygiene.py` (2 pass) |
| C04-T17 | EU B2C digital supplies charge the buyer's member-state rate with the right component | mapped to `test_tax_eu_vat.py::test_oss_charges_the_buyers_member_state_rate` |
| ARCH-11-UI, C04-UI-REPORT, C04-UI-SELLER | The screens exist and are tested; the register was stale | status corrected to TESTED |

### 4.2 (b) Moved to BLOCKED, by owner (exact input in the register)

- **Tax Lead:** ARCH-06-FEEDS (approved sources and sample documents; EU and US parsers wait for them), E02-FX and CL-S10-FX (FX policy per jurisdiction and supply class, India Rule 34), C04-A03 (approve packs, sign golden fixtures), and the signed rules behind C04-T02 (UK cross-border reverse charge), T03 (UK B2C location evidence), T05 (AU non-resident regime), T08 (US nexus), T10 (US no-obligation reason), T14 (CA simplified vs normal registration), T20 (India PAN threshold).
- **Security lead:** ARCH-12-SECRETS, D03-S03, CL-S03 (vault permission and rotation evidence).
- **QA lead:** ARCH-11-A11Y (browser accessibility audit and conformance statement), C04-A05 (independent evidence review).
- **CFO / Finance:** C04-SELLER-REG, CL-S06-SELLER (verified real seller registrations), C04-A01 (name the Tax Lead, Entity Controllers and contract signatory).
- **CTO + Release Manager:** D03-GATES, D03-SIGNOFF (gate signatures), C04-A06 (pilot tenants and release sequence), C04-A07 (G8 go/no-go sign-offs).
- **Procurement:** C04-A02 (AvaTax and Vertex RFI, legal and security review).
- **Engineering lead:** CL-S12-REGISTER (named owners and due dates), E02-DONE (closes when the other rows close).
- **Stripe owner:** E02-WEBHOOK, CL-S05-EVENTS (`balance.available` decision, sandbox run). These were routed, not edited.

### 4.3 (c) Decisions outstanding (rows stay IN_PROGRESS)

1. **ARCH-09-API:** should commit, void and adjust be separate endpoints, and `expected_revision` mandatory on finalize? (with the CTO)
2. **E02-MODEL:** should invoice and credit-note numbers be unique per seller, series and period? Today they are per organization (only debit notes are per seller).
3. **Child-list routes:** `/billing/contracts/{id}/amendments`, `/billing/currency-pricing/by-product/{id}` and `/billing/customers/{id}/activity` return 200 with an empty list for another tenant's parent. No data leaks, but the answer cannot be told apart from an empty parent. Should they return 404? This is the only thing keeping D03-S01, CL-S01, C04-T29, ARCH-12-TENANT and C04-SECURITY open.
4. **C04-T30:** does Billing need its own ledger and GL reconciliation, or is the ZoikoSuite file export the boundary?
5. **Stripe owner:** `balance.available` handling.
6. **Quote finding:** an invoice with no seller entity falls to the legacy path and still finalizes after a governed quote. Should that be refused? (Found while writing the staleness test; pre-existing behaviour, not changed.)

## 5. CI failures and how they were fixed (`14e01c0`)

The pasted results showed failing backend-gate shards and a failing aggregate check for `6a66ff6`. Cause and fix:

1. **IDOR gate** (`privacy/test_idor_r314.py::test_every_tax_route_with_an_id_is_listed`): the two new route families with a path id, `/customers/{}/india-sez` and `/market-capabilities/{}`, were in neither the tested list nor the exemption list. Fix: added india-sez GET and PUT to the cross-tenant matrix, so tenant B gets 404 on every role; exempted the country-keyed market-capabilities route with a stated reason (it holds no tenant data).
2. **Migration head test** (`test_billing_config_numbers_encrypted_r32.py::test_migration_is_chained_from_the_previous_head_with_a_single_head`): it hard-coded `b5d7f9a1c3e6` as the head, which was true only before our three migrations. Fix: it now asserts exactly one head and that `b5d7f9a1c3e6` is in the head's ancestry. This matches the intended design; the chain was already correct (no second head).
3. **Backend-gate aggregate:** failed because its shards failed. The pasted log gave no separate cause, so nothing further was changed.

Verification before pushing: both fixed test files (79 tests) passed locally, and the migration-graph and related tests (145) passed. The full suite was not run locally.

## 6. Problems met and how they were solved

| Problem | Resolution |
| --- | --- |
| Frontend tests would not start ("failed to find the runner") | Run vitest from a path with an uppercase drive letter |
| `Organization` has no `name` field | Use `organization_name` in the new code and tests |
| Report test asserted a word absent but matched the report's note text | Assert on the exact key set instead |
| Credit note not counted in the liability test | Only issued notes count; the test now issues the note |
| Second `build_world` collided on jurisdiction codes | Use `make_organization` for the second tenant |
| ZoikoSuite fake kept dropping replies | The contract test clears `drop_replies_for` before the retry |
| `LineInput` is a frozen dataclass | Use `dataclasses.replace` in the test |
| Select component passes a value, not an event | Fixed `onChange` in `IndiaEvidenceScreen` |
| Setting `valid_to` on an active pack version was refused (immutability) | The overlap test sets it with a raw SQL update to build the closed-version situation |
| Second pack registration reused version "2" | Dropped the "adjacent version" assertion; the refusal and non-activation are what the row needs |
| Seller-less invoice did not block finalize in the staleness test | Removed that case and recorded it as decision Q6 |

## 7. Test inventory

New or extended:
- Backend: `test_tax_quote_staleness.py` (6), overlap test in `test_tax_phase8_scheduled_activation.py`, `test_tax_tenant_isolation_guards.py` (4), `test_tax_log_hygiene.py` (2), `test_tax_india_failclosed.py`, `privacy/test_india_evidence_api.py`, `privacy/test_tax_liability_report.py` (23), `privacy/test_would_have_blocked.py`, `test_vendor_contracts.py`, `test_vendor_recorder.py`.
- Frontend (vitest): LiabilityScreens, IndiaEvidence, WouldHaveBlockedPage, service tests.
- Changed: `test_tax_india_gst.py`, `privacy/test_idor_r314.py`, `test_billing_config_numbers_encrypted_r32.py`.

Known local-only failure: `test_credentials_need_a_dedicated_key` (the local MFA key is empty). CI is the judge.

## 8. Documents created or updated

New: `OPEN_ROWS_TRIAGE.md`, `vendors/*`, this report. Updated: `CLOSEOUT_REGISTER.md/.csv` (regenerated rows and narrative), `ACCEPTANCE_MATRIX.md` (rows D03-T07, CL-T07, D03-S01, CL-S01, D03-S03, CL-S03, C04-T02, T03, T05, T08, T10, T14, T17, T20, T29; totals and narrative), `PROGRESS.md`, `ROUND3_RELEASE_PACK.md`, `FLAG_ROLLOUT_RUNBOOK.md`, `TAX_ROLES_GUIDE.md`, `TENANT_TAX_GUIDE.md`, `NEXT_MAJOR_TASKS.md`.

## 9. Risks and limits

- **Environment:** local tests use SQLite and fakes. PostgreSQL tests, race tests and the alembic upgrade and downgrade round trip run in CI only.
- **Law is fixtures:** rates, places of supply and thresholds in tests are plumbing fixtures, not signed legal statements.
- **Guard tests are static:** the cache/storage and log scans catch common patterns, not every possible leak. They are tripwires, not proofs.
- **Rows moved to BLOCKED are not finished.** They are waiting on people; the count rising to 69 means more of the remaining work is outside engineering's reach.
- **India:** until the Tax Lead approves export, SEZ and OIDAR rules, those invoices are held by design.
- **Release:** nothing is APPROVED or LIVE. Gate signatures, verified seller registrations, vendor credentials and the Stripe sandbox run are all still to come.

## 10. What happens next

1. Confirm CI is green on the merged branch.
2. Answer decisions Q1 to Q6 above (Q5 belongs to the Stripe owner).
3. Owners supply the (b) inputs; engineering then re-runs the register and moves rows to TESTED.
4. Run the flag rollout runbook per flag in audit mode, review the would-have-blocked report, then decide on enforcement.
5. For staging, set the separate tax identifier keys before the rehearsal.
