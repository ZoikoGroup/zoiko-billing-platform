# Pilot runbook: UK and Australia (Wave 1)

Status: prepared 9 Dec 2026. Names, dates and approvals below are placeholders for people to fill in. The system
approves nothing and invents no dates.

## What exists

| Piece | Where | Who sees it |
|---|---|---|
| Pilot readiness (every precondition, status, owner) | Super Admin → Pilot readiness (`GET /pilot/{UK|AU}/readiness`) | release_signatory, tax_publisher, auditor |
| Release evidence bundle and gate evidence view | Super Admin → Release evidence | release_signatory, auditor |
| Pilot tenant allow-list | API under `/api/v1/super-admin/tax-certification` (`/scopes/{id}/pilot-tenants`, `/pilot-tenants/{id}/sign-publisher`, `/sign-signatory`, `/revoke`) | Request/revoke: release_signatory. Signatures: tax_publisher (Tax Lead) and a release_signatory holding G8, two different people, MFA step-up |
| Daily pilot reconciliation | Scheduled job `tax_pilot_reconciliation_job` (daily), results at `/pilot/reconciliations` and on the readiness screen | release_signatory, tax_publisher, auditor |
| Simulated filing preview | `GET /scopes/{id}/filing-preview` and the readiness screen | release_signatory, tax_publisher, auditor |

Rules the system enforces: a scope in PILOT_LIVE that has any allow-list row is active only for tenants with an
ACTIVE row (both signatures, not revoked); a request without a tenant is refused; a scope with no allow-list rows and
every other state behave exactly as before. The reconciliation does nothing for a scope with no active pilot tenant.
The filing preview contains no submission code and is labelled "Simulation — not a filing, not submitted".

## Who does what

| Role | Responsibility |
|---|---|
| Tax Lead (tax_publisher) | Confirms rule-pack version and golden fixtures (G3); confirms the VAT / BAS box mapping; first pilot signature; reviews tax exceptions |
| Release Manager / CTO (release_signatory with G8) | Evidence bundle review; flags and modes; second pilot signature; go / no-go |
| Finance | FX source approval (G2); owns EXPORT_MISSING and PAYMENTS_UNCLEARED exceptions; compares the filing preview with the real return by hand |
| Operations | HMRC VAT and ABN Lookup configured and monitored (G6) |
| Engineering + QA | JUnit evidence, defect dispositions, independent reviewer (G4) |
| Auditor | Read-only review of bundle, audit entries and reconciliations |

## Before day 1 (people, in this order)

1. Seller legal entity and a registration verified with HMRC (UK) or ABN Lookup (AU) exist for each pilot seller.
2. Tax Lead approves the rule-pack version; golden fixtures loaded and signed off (G3).
3. Finance approves the FX source if invoices are not single-currency.
4. Operations enables HMRC / ABN verification in staging, then production.
5. Release Manager downloads the evidence bundle for each scope; every gate shows ATTACHED. The tester, independent
   reviewer and signatures in the bundle are filled in by people on the sign-off sheet (the system leaves them empty).
6. Open Pilot readiness: all nine preconditions are Met except "Pilot tenants named".
7. Name pilot tenants: Release Manager requests each tenant with a reason; Tax Lead signs; a different release signatory
   with G8 signs (both with MFA). Nobody else is affected.

## Day by day, first two weeks

| Day | Action | Owner |
|---|---|---|
| 1 | Move the scope to PILOT_LIVE through the register (G8). Turn on only the flags the pilot needs. Keep modes on audit | Release Manager |
| 1 | First pilot invoices issued by the pilot tenants | Tenant billing admins |
| 2 onward | Read the previous day's reconciliation each morning: CLEAN or exceptions with owner and severity | Finance, Tax Lead |
| 2 | Compare one issued invoice end to end (tax lines, number, required fields) | Tax Lead |
| 3 | Check the ZoikoSuite export: EXPORT_MISSING exceptions must be zero or explained | Finance |
| 5 | Review would-have-blocked counts; fix configuration gaps | Release Manager |
| 7 | Run the filing preview for the week; compare with a hand calculation. Record differences. Confirm or correct the box mapping | Tax Lead, Finance |
| 8–9 | Review exceptions trend; decide whether to widen the pilot (new allow-list entries need both signatures again) | Tax Lead, Release Manager |
| 10 | Switch a flag from audit to enforce only if exceptions are closed (platform administrator, MFA, reason) | Platform administrator |
| 14 | Pilot review: evidence bundle regenerated; go / no-go for the next step. Revoke any tenant that should stop | Release Manager, Tax Lead |

## Exceptions and owners

| Code | Meaning | Owner | Severity |
|---|---|---|---|
| EXPORT_MISSING | Issued invoice has no SENT ZoikoSuite export record | finance_ops | HIGH |
| TAX_WITHOUT_TAX_LINES | Invoice carries tax but has no tax lines | tax_lead | HIGH |
| TAX_LINES_MISMATCH | Invoice tax differs from the sum of its tax lines | tax_lead | HIGH |
| CREDIT_NOTE_TAX_LINES_MISSING | Credit note carries tax but has no tax lines | tax_lead | MEDIUM |
| PAYMENTS_UNCLEARED | Payments of the day still pending or processing | finance_ops | MEDIUM |

## Stopping the pilot

Revoke the tenant (reason required, audited). Its scope stops being active for that tenant at once. To stop everyone:
move the scope to SUSPENDED in the register (G8), or turn its flags off. Issued documents are never altered.

## Open confirmations

- Box mapping for UK VAT (boxes 1, 4, 6) and AU BAS (1A, 1B, G1): pending Tax Lead confirmation. The preview shows
  purchase-side boxes as "not available" because Billing holds no purchase ledger.
- Whether pilot reconciliation should read per-seller payments (today payments are counted per pilot tenant, not per seller).
- Production migration `b6d8f0a2c4e7` (two new tables) must be applied before the scheduled job runs.
