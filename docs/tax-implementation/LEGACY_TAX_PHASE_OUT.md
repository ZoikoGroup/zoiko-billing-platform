# Proposal: phasing legacy manual tax into certified scopes

Dec 4, 2026. For the Tax Lead. A proposal for decision; nothing in it is switched on, and no dates are promised.

## Why

Today a seller entity that has not moved to governed tax still uses legacy manual tax: the tenant's own rates, entered by hand. The certification flags decided on 2026-12-03 deliberately do not gate it. "Tenant-managed" tax covers only the governed, tenant-configured engine; legacy manual tax is only logged in audit mode, at invoice finalize. Doc 02 says tenant-managed mode needs an approved seller and scenario. This proposal sets out how to bring legacy manual tax under that rule, or move it onto a governed engine, without breaking any tenant's invoicing.

Hard constraints that shape every phase:
- Legacy manual tax is the default for every existing seller entity. Enforcing a flag with no scopes would block all existing invoicing, so enforcement comes last and only after the audit log shows no unexplained gaps.
- Tax fails closed (not determined, never 0%). A tenant is never moved onto a path that guesses.
- Credit notes, debit notes, refunds, cancellations and voids stay allowed whatever the flags say.
- Nothing here changes an issued invoice.

## Two end states (decision 1)

| Option | What it means | When it fits |
| --- | --- | --- |
| A. Certify legacy manual tax as a TENANT_MANAGED scope | The tenant keeps entering its own rates. Each seller entity, jurisdiction and scenario that uses legacy manual tax gets a certified scope (all gates signed), and the tenant-managed flag is enforced for it. | Markets where Zoiko has no published rule pack, or the tenant must keep control of its rates. |
| B. Move the entity onto a governed engine | The tenant proposes the governed regime and an activation; Zoiko's approver approves; tax comes from published, source-backed rates. The legacy path stops being used by that entity. | Markets with a published pack (for example UK and Australia once their packs are published). Preferred where available. |

The recommendation is B wherever a published pack exists, and A only for the remainder. Option A is a certification of the process, not a claim that the tenant's rates are right.

## Phase 0: inventory (read-only)

Use `backend/scripts/cert_flag_inventory.py`. DevOps runs it from a controlled host against a database they choose, with an explicit `--database-url` and a read-only user. It issues SELECT statements only (a guard refuses anything else; PostgreSQL sessions open read-only) and prints ids and counts only (no names, tax numbers, account ids or emails). It is never run by the development agent against a remote database.

It reports, per organization: seller entities by tax regime (governed or legacy manual) and country; approved governed activations (seller entity id, jurisdiction code, transaction class, mode); organizations with an active Stripe account with charges enabled; and certification scopes that cannot match a request yet.

Output of this phase, for the Tax Lead:
- the number of seller entities still on legacy manual tax, by country;
- for each, whether a published pack exists for that country (option B available) or not (option A only);
- the tenants with live Stripe payments (they need a payments scope before Payments is enforced).

## Phase 1: classify and prepare

For each seller entity on legacy manual tax, decide A or B with the tenant's Org Admin. Prepare:
- Option B: the tenant proposes governed tax and activations (TENANT_TAX_GUIDE.md); the approver decides. No flag change.
- Option A: register a scope for the entity (seller, jurisdiction, scenario, tax route "tenant_config", FX policy, document capability, pack version "tenant-config@1") through Certification & Release, and run the gates.
- Backfill any old scope that lacks a seller or registration (Certification modes, backfill panel; platform administrator, MFA). This is required before any flag leaves audit mode.

## Phase 2: observe in audit mode

All flags stay in audit mode (E-invoice already enforces; nothing uses it live). Legacy manual tax is logged at finalize. Over an agreed observation period, review the "would have blocked" entries on the Audit & Evidence screen and the counts on the Compliance Dashboard. The audit log shows, per request: the point that was checked, the flag, the reason code and the scope outcome. What to look for:
- "No scope" for a seller that should have one: a gap to prepare in Phase 1.
- "Input missing": a seller or jurisdiction that cannot be derived. Fix the data.
- "Flag off" or "gate failing": a scope exists but is not ready.
- "Approval expired": a gate to re-sign.
- Nothing unexplained for a full billing cycle of the tenants concerned (the exit test for the phase).

## Phase 3: grandfather what is live

For tenants that are live and not yet certified, record a signed exception rather than stopping them.
- A release signatory requests the exception on the scope, with a reason, naming the flags. Expiry at most 90 days.
- It needs two signatures from different people with MFA: the Tax Lead (`tax_publisher`) and a release signatory holding G8 (CTO / Release). Active only with both and before expiry.
- It is shown as GRANDFATHERED, never CERTIFIED, with days left on Certification & Release, and counted on the Compliance Dashboard.
- At expiry the flag falls back to its normal result. If the scope is still not certified at that point, in audit mode that only logs; in enforce mode the tenant is blocked. So nothing may be left to expire under enforce unless the tenant has been told.
- Renewal is a new exception with both signatures again. A blocked or suspended scope is never grandfathered.
- Keep a register of who holds an exception and why; the expiry list is the Tax Lead's work queue.

Pace: no more exceptions than the signers can review. Each renewal should show progress toward certification or a move to option B; repeated renewal without progress is a decision to bring to the Tax Lead.

## Phase 4: order of moving flags to enforce

One flag at a time, by a platform administrator with MFA, a reason and an audit entry; rolling back is setting the mode back (audited), with no scope state change. Between moves, observe for a full cycle.

1. E-invoice: already enforcing.
2. Reporting (accounting export): the whole run is gated per organization, never per record.
3. Provider tax.
4. Native tax.
5. Tenant-managed tax: this is the flag the legacy phase-out feeds. Enforce only after every legacy seller entity is either on a governed engine (option B), certified (option A) or covered by an unexpired exception, and the unmatched-scope count is zero (the system refuses the move while any scope has no seller).
6. Payments last, because it affects every card payment, including public pay links.

Before each move: run the inventory again, confirm no "would have blocked" entry in the last cycle that is not explained, and tell the affected tenants.

An open point: whether enforcing tenant-managed tax should also cover the legacy manual engine itself (an extra check at invoice finalize). The current build only logs it. That is a build decision that follows the Tax Lead's choice below.

## Criteria per seller entity

A seller entity is ready to leave legacy manual tax when all of these hold:
- Option B: the governed regime is approved, an activation for each market it sells in is approved by Zoiko, its registrations are recorded and not expiring, products are classified and a test invoice is quoted without "not determined".
- Option A: a scope exists for its exact seller, jurisdiction, scenario, route, FX policy and pack version, all gates signed and not expired, state certified or live, the tenant-managed flag on for that scope.
- The seller entity's registration (or recorded legal basis) is current.
- No blocked invoices from tax for the entity in the last cycle (Tax > Exceptions on the tenant side; the count on the Compliance Dashboard on ours).
- The Org Admin has confirmed the entity list is complete (an organization with no seller entity cannot be matched).
- A restore of its history shows no invoice changed (nothing is repriced).

## Risks

| Risk | Mitigation |
| --- | --- |
| Enforcing with no scope blocks all invoicing for legacy sellers. | Enforcement last, only after audit review and grandfathering; rollback is one setting. |
| A grandfather exception expires under enforce and blocks a live tenant. | Expiry list reviewed weekly by the Tax Lead; renewal needs two signatures well before expiry; tenants told in advance. |
| Tenants rate-enter wrong values and a certified scope hides it. | Option A certifies the process, not the rates; keep the regime-change and activation reviews, and encourage option B where packs exist. |
| Scope vocabulary does not match a real case (for example a scenario not in the closed list). | The request is NOT_DETERMINED, never allowed; add the value through Tax Lead review, never by wildcard. |
| Few holders of the approver or signatory role. | Last-holder rule refuses removal; name at least two holders each before Phase 3. |
| Signers overloaded with exceptions. | Cap on exceptions per cycle; prefer option B. |
| Stripe tenants blocked at Payments enforce. | Payments last; every tenant with an active Stripe account is in the inventory and has a payments scope or exception first. |
| Backfill errors map a scope to the wrong organization. | The backfill checks that seller and registration belong to the named organization, refuses unknown ids and is all-or-nothing; audited. |

## Decisions needed from the Tax Lead

1. Option A, B or per-market: confirm B wherever a pack is published, A otherwise; or a different rule.
2. Whether legacy manual tax itself becomes gated by the tenant-managed flag at finalize (a build decision), or stays audit-logged only and is retired by moving entities to B.
3. The observation period in audit mode before the first flag moves (counted in billing cycles) and the exit test.
4. The cap and renewal policy for grandfather exceptions: how many at once, how many renewals before escalation.
5. The scope vocabulary: confirm the closed lists in CERT_FLAG_ENFORCEMENT_PLAN.md ("Scope vocabulary") cover legacy scenarios, or name additions.
6. Who holds the two release roles for this work (names, with at least two holders each), and who owns the weekly expiry review.
7. The notice to tenants before enforce moves, and who sends it.
8. What happens at the end: a date after which new legacy manual seller entities cannot be created, or no such date.

## Suggested timeline (phases, no dates)

| Phase | Output | Exit |
| --- | --- | --- |
| 0 Inventory | Counts by country and regime; packs available per country | Tax Lead accepts the inventory |
| 1 Classify and prepare | A or B per seller entity; scopes registered; backfill done | Unmatched scopes: zero |
| 2 Observe in audit | Reviewed "would have blocked" log | A full cycle with nothing unexplained |
| 3 Grandfather what is live | Signed exceptions for live, uncertified tenants | Every live legacy seller covered |
| 4 Enforce in order | Reporting, Provider, Native, Tenant-managed, Payments | Each move observed for a full cycle |
| 5 Close out | Legacy manual path retired or certified; report to the Tax Lead | Decision 8 executed |

Phases 1 to 3 overlap by organization; phase 4 is strictly one flag at a time.

## Moving one tenant's seller to governed tax (pilot steps, 17 Dec 2026)

Behind the rollout flag `tenant_regime_migration` (Super Admin > Rollout controls; off by default, per tenant). It uses the existing Regime screen: a panel "Move this seller to governed tax" appears for a seller on legacy manual tax once the flag is on for the organization.

1. **Readiness.** The panel lists, for the seller: entity details complete; registrations in force on the effective date; an approved activation; customers with no tax location; products with no approved tax class; open draft invoices; subscriptions that renew on or after the date. Each has a "Fix first" (blocker), "Check" (warning) or information mark and a link to fix it. Blockers stop the request; warnings only explain what would be NOT DETERMINED.
2. **Dry run.** The Org Admin runs it on the last N issued invoices. Governed tax is worked out in a step that is always undone: nothing is saved (no quote, no audit row, no setting). Differences are highlighted and NOT DETERMINED cases are listed with the reason.
3. **Request.** The Org Admin gives an effective date (not in the past) and a reason. Only one open request per seller.
4. **Approve.** The Finance Approver (a different person). With no Finance Approver, another Org Admin, or a sole Org Admin after "You are the only admin. Approve your own entry?" (audited `SINGLE_USER_SELF_APPROVED`).
5. **Zoiko confirms.** Zoiko's tenant tax approver confirms with MFA; readiness is checked again at that moment.
6. **Effective date.** On that date the seller becomes governed (applied at once if the date is today; otherwise by the hourly job `tenant_regime_migration_apply_job`, which does nothing for a tenant whose flag is off). Documents issued before are never touched. A draft made earlier cannot be issued on the old tax: it is re-quoted and then finalized. Renewals and new invoices on or after the date issue through the same governed gate.
7. **Rollback.** Until the first governed document (invoice or debit note) is issued for the seller, the Org Admin can roll back with a reason (audited). After that the panel says so and points to this manual process: stop issuing from the seller, correct with credit and debit notes, then ask Zoiko to propose the regime change back. Never edit an issued document.

Open: Zoiko's confirmation is available through the API (`POST /api/v1/tax/regime-migrations/{id}/confirm`); it does not yet have a card on Zoiko's Tenant approvals screen.
