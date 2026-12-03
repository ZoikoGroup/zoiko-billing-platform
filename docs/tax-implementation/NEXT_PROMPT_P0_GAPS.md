You are continuing the Global Tax & Payments programme in the zoiko-billing-platform
repo. Read this whole message before doing anything.

## Current state (verified on GitHub, 3 Dec 2026)
- origin/main is at 463de5f "Merge pull request #172 from ZoikoGroup/feature/global-tax".
  All 27 backlog items from FINAL_REPORT.md are on main.
- Nothing has been pushed since. Your workflow commit 0995e76 (deploy keys) exists
  only locally.
- The production deploy of 463de5f failed at migration e1a7c3d9b5f2 because the
  TAX_IDENTIFIER_* keys are not on the VM. The database is still at c4d5e6f7a8b9.
  The VM already has the new code on disk (git reset --hard ran before alembic);
  the old processes are still running. The team is adding the keys and taking a
  database backup before re-running the deploy. Do not touch production, the VM,
  GitHub secrets or any remote database.

## Product context (unchanged)
Zoiko Billing is a multi-tenant money-in system. Each tenant bills its own customers
under its own seller entities and collects its own money. Zoiko's Super Admins
maintain global tax rules, approve tenant tax proposals and see counts-only
monitoring; tenant data entry stays in Org Admin. Billing has no ledger;
ZoikoSuite receives an accounting export.

Read first: docs/tax-implementation/README.md, GAP_MAP.md, TAX_ROLES_GUIDE.md,
PROGRESS.md, FINAL_REPORT.md and MASTER_PROMPT.md. Everything in MASTER_PROMPT.md
"Decisions already made" and "Rules" still applies unless this message changes it.

## Branches
1. Keep 0995e76 on its own branch: create tax/deploy-keys from origin/main and
   cherry-pick 0995e76 onto it. It will get its own PR after the keys are on the
   server. Do not push it now.
2. Do all work below on a new branch tax/p0-gaps from origin/main.
3. Never push, merge, rebase main, or touch main, nikhil or any remote branch.
   Do not commit until I say so; at the end propose one commit per numbered item.

## Stop and ask me only if
- you need a real secret, credential, account or a non-localhost database;
- a change could stop existing production behaviour for current tenants
  (payments, invoicing, current governed tax) - see item 2, which has a planned stop;
- two specs contradict each other in a way that changes money or legal behaviour;
- a migration could lose or rewrite existing data.
Otherwise decide, record the decision in PROGRESS.md under "Decisions", continue.

## Work items (in this order)

### 1. Role assignment screens (blocks go-live)
Backend already exists:
- PUT /api/super-admin/users/{user_id}/platform-role in
  app/modules/super_admin/router.py (capability platform_role.manage);
- the release-signatory gate list endpoint in app/modules/tax/certification_router.py.
Build:
- A Super Admin screen (in the existing users / platform-roles area of
  frontend/src/modules/super-admin) to set a Super Admin user's platform role,
  listing every PlatformRole value including tenant_tax_approver and
  release_signatory, with plain-language descriptions.
- For release_signatory, a checklist of gates G1-G8 the user may sign.
- Backend hardening: MFA step-up for these changes if not already required; full
  audit entry (actor, target, old role, new role, gates); block a user from
  assigning tenant_tax_approver, tax_publisher or release_signatory to
  themselves; block removing the last tenant_tax_approver while tenant tax
  proposals are pending (return a clear error).
- Write in FINAL_REPORT.md "Go-live runbook" the exact API call to assign the
  first tenant_tax_approver before the screen ships (no real user IDs or tokens).
Tests: only platform_role.manage can assign; self-assignment refused; last
approver protection; audit written; UI shows only to platform administrators.

### 2. Enforce the certification flags (planned stop)
Today nothing outside the certification module calls
certification_service.flag_enabled(). The six flags (PAYMENTS, TAX_NATIVE,
TAX_PROVIDER, TENANT_MANAGED, E_INVOICE, REPORTING) must actually gate behaviour.
Step A - inventory, no code yet:
- List every enforcement point: payment session/checkout creation, native pack
  determination, provider tax routes, tenant-managed (manual) tax mode, IRP /
  e-invoice submission, reporting/accounting export.
- Explain how a request is mapped to a certification scope (scope key =
  seller + registration + jurisdiction + scenario + route + FX policy + payment
  model + document capability + pack/provider version). Propose a resolver.
- Production risk: existing tenants already take payments and may already use
  governed UK/AU tax. Enforcing PAYMENTS or TAX_NATIVE with no scopes would
  block them. List what exists today (active activations, connected Stripe
  accounts) from the code and migrations, and propose a grandfathering plan,
  for example: enforcement switched on per flag by a platform setting that
  defaults OFF, plus a migration or admin action that creates LIVE scopes for
  current live behaviour.
STOP after step A and show me the plan.
Step B - after my approval: implement the resolver and the checks; fail closed
(NOT_DETERMINED / blocked with a clear reason) when a flag is OFF or its gates
are expired; one test per enforcement point plus a mutation check; a test that
current tenants keep working under the grandfathering plan.

### 3. Legal basis (obligation) approval moves to tenant_tax_approver (P1-5)
Today POST /tax/legal-bases/{basis_id}/approve (and reject) depend on
get_current_finance_approver and take organization_id from the caller's login.
Change to the same pattern as activations: the tenant proposes; a Super Admin
with tenant_tax_approver approves or rejects with MFA; the organization comes
from the legal-basis record; the approver cannot be the proposer; redacted view
(masked registration data, no customer or invoice data); audit entry.
Add the proposals to the Tenant Approvals inbox and to the compliance dashboard
counts. Legal bases already PENDING under the old flow must stay decidable by
the new approver. Update TAX_ROLES_GUIDE.md and the tenant-facing text.
Tests: tenant Finance Approver and general Super Admin refused; approver !=
proposer; cross-tenant access refused; pending items migrate correctly.

### 4. Finalize returns an operation (Doc 02 section 04)
POST /invoices/{id}/finalize accepts expected_revision, returns 202 with an
operation ID when work continues asynchronously (provider or IRP), and
GET /operations/{id} reports state, safe error and retryability. Keep the
current synchronous behaviour working for callers that do not send
expected_revision, unless the spec requires otherwise - record the decision.
Tests: revision conflict 409; 202 path; operation lookup tenant-scoped.

### 5. Stripe screens and payout handling
- Tenant screen for Stripe Account Links onboarding with requirements status
  (complete, missing items, restricted), in the tenant billing settings.
- Tenant screen for payout and fee reconciliation listing mismatches only, with
  links to the invoices and payouts involved.
- Handle payout.paid (and payout.failed if missing) through the webhook inbox;
  update reconciliation; idempotent.
Tests: frontend rendering per state; webhook idempotency; tenant isolation.

### 6. Remaining money columns
Contract, Quotation, Subscription and price columns still hold 2 decimals.
Plan the migration first (list it under "Migrations to review"), using the same
0/3-decimal model as the invoice columns; no data loss; working downgrade that
refuses if a 3-decimal value would be truncated. Then implement with tests for
JPY (0), GBP (2) and KWD (3) through quote -> contract -> invoice.

### 7. Hash key rotation (small)
Document in FINAL_REPORT.md that TAX_IDENTIFIER_HASH_KEY cannot be rotated yet.
Add a re-hash job design note (dual-key read window, batch re-hash, audit); do
not implement unless items 1-6 are done.

## Testing
- Backend: in-memory SQLite per test. Set BILLING_DATABASE_URL to
  postgresql://ci:ci@localhost:5433/zoiko_tax_test only to satisfy the local
  guard, plus locally generated MFA_ENCRYPTION_KEY, TAX_IDENTIFIER_ENCRYPTION_KEY
  and TAX_IDENTIFIER_HASH_KEY (never reuse production or previously shown
  values), STRIPE_SECRET_KEY=sk_test_ci_placeholder,
  STRIPE_PUBLISHABLE_KEY=pk_test_ci_placeholder.
- Frontend: npm test for touched modules.
- Postgres-only tests, race tests and the migration round trip run in CI on a
  draft PR later.
- Do not commit backend/evidence/privacy_control_report.json or backend/.env.

## When done (or blocked)
1. Run the full backend suite and frontend tests; only the 4 known baseline
   failures may remain.
2. Update PROGRESS.md, GAP_MAP.md and FINAL_REPORT.md (items, migrations to
   review, new settings, open decisions).
3. Reply with: items DONE / PARTIAL / BLOCKED, test counts, migrations to
   review, and the proposed commits. Then stop. Do not commit or push.
