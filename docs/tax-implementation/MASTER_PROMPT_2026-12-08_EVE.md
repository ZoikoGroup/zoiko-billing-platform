# Master prompt: 8 December 2026 — evening / next run

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-08_EVE.md. In a NEW
chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-08_EVE.md,
    MASTER_PROMPT_2026-12-08.md (Rules section) and NEXT_MAJOR_TASKS.md
    fully, then carry out this prompt from start to finish without
    stopping between parts unless a STOP rule says so.

All Rules from MASTER_PROMPT_2026-12-08.md apply unchanged. Extra rules:
- Stripe is owned by someone else now: do not edit Stripe Connect / webhook
  files, STRIPE_SANDBOX_EVIDENCE.md, or the P10/P13 rows.
- Don't touch the two old stashes.
- `test_credentials_need_a_dedicated_key` fails locally only because of an
  empty local MFA key — ignore it locally; CI is the judge.

Status at 13:57: PM run done, last commit cb1e255. Register TESTED 126 /
IN_PROGRESS 33 / BLOCKED 38 / OPEN 13. Matrix 48 proven.

---

## Part 0: Sync and CI

`git fetch origin`; `git merge origin/main` (STOP on someone else's
migration conflicts); `test_alembic_graph.py`. If the user pasted the CI
result for cb1e255, fix any failures caused by our work (targeted re-runs
only). Commit, push.

## Part A: Tenant tax report screens (Task 13 remainder)

Build the Org Admin / Finance Approver screens for the three APIs from
6dc3474: tax liabilities (by seller, authority, currency, period; labelled
liability, CSV export via the audited endpoint), effective rule history,
and the failed-calculation queue (owner, severity, next action). Put them
in the existing tenant tax area (see TAX_ROLES_GUIDE.md "Where each tax
screen lives"); no new top-level module. Backend values only — no
client-side tax maths. Empty, loading and error states; role-gated (other
tenant roles don't see the menu item; API already refuses). Frontend tests
for rendering, role gating and the export call. Update
TAX_ROLES_GUIDE.md and TENANT_TAX_GUIDE.md.
Commit: `feat(tax-ui): tenant liability, rule history and failed-calculation screens`.

## Part B: India export / SEZ / OIDAR — make sure it fails closed

We don't have the Tax Lead's rules yet, so do NOT encode tax treatment.
Instead:
1. Find out what the engine does TODAY for: export of services by an
   Indian seller; supply to an SEZ unit; B2C digital services to
   unregistered Indian buyers from a foreign seller (OIDAR). Write tests
   that pin that behaviour.
2. If any of them currently produces a tax result (e.g. 0% or IGST
   treated as final) instead of NOT_DETERMINED / held → change it to fail
   closed with a clear reason code ("INDIA_EXPORT_RULES_NOT_APPROVED",
   etc.) and an exception in the Exceptions page.
3. Add the evidence fields and fixture slots the rules will need (LUT/bond
   reference, foreign-currency receipt, SEZ unit/authorisation, OIDAR
   buyer status) as data model + validation only, behind the existing
   governed regime, so signed rules can be dropped in later.
4. Rows D03-T12 / C04-T19 stay NEEDS PEOPLE, with the exact inputs the Tax
   Lead must provide written in the row.
Commit: `fix(tax-india): fail closed for export/SEZ/OIDAR until rules are approved`.
**Push after Part B.**

## Part C: Task 5 — Vendor readiness kits (except Stripe)

Do Task 5 from NEXT_MAJOR_TASKS.md for AvaTax, Vertex, India IRP provider,
HMRC VAT API, ABN Lookup, VIES and ZoikoSuite. Skip Stripe. Contract tests
against the fakes, sandbox mode skipped cleanly without credentials,
recorder, and vendors/<VENDOR>.md each.
Commit per 2–3 vendors.

## Part D: Release preparation for the Round 3 PR (docs only)

Nothing is opened or merged — prepare so a human can do it.
1. docs/tax-implementation/ROUND3_RELEASE_PACK.md:
   - What tax/p0-gaps contains vs main (features, by area), the new
     migrations in order with what each does and whether downgrade is
     safe, new env vars / secrets (names only), new roles, flags and their
     default modes (all unchanged).
   - Staging rehearsal steps: run "Deploy Staging" (workflow_dispatch, ref
     tax/p0-gaps, seed_rehearsal) — what to click, what the new pre-flight
     and smoke test should show, a 20-item manual check list (Org Admin,
     Super Admin, invoices, PDFs with full tax numbers, payments page,
     exceptions, certification screens, new reports), and pass/fail
     criteria.
   - Production plan: DB backup, merge window, who watches, how to roll
     back code, what NOT to roll back (migrations), and the first-hour
     checks.
2. A PR description draft (title + body) in the same file, ending with
   the attribution lines from the repo rules. Do not open the PR.
Commit: `docs: Round 3 release pack and staging rehearsal checklist`.

## Part E: Refresh, push, report

Update CLOSEOUT_REGISTER (rows + narrative), ACCEPTANCE_MATRIX,
NEXT_MAJOR_TASKS status, PROGRESS.md. `npm run build`. Push `tax/p0-gaps`.
Final report: commits; register totals before/after; matrix totals;
India fail-closed findings (what it did before, what it does now);
vendor kits done; release-pack summary; parts not done; numbered actions
for people. Remind the user to check CI for the last commit.
