# Prompts for Claude in VS Code — Tax & Payments P0

Place this file at `docs/tax-implementation/PROMPTS.md`.

Run the prompts in order, on branch `feature/global-tax` (fast-forwarded to `nikhil`). Start every new chat with Prompt 0. After each prompt, review the diff, run the tests it names, commit, then move to the next.

Two decisions are still open and affect some prompts:

- **ZoikoPay vs Stripe** — Prompts 6 and 7 harden Stripe Connect. Run them only if Stripe stays (alone or under ZoikoPay).
- **Ledger** — Billing will not build a ledger; ZoikoSuite (or the tenant's own accounting) receives an export. Not in P0.

---

## Prompt 0 — Session context (paste at the start of every chat)

```
You are working in the zoiko-billing-platform repo on branch feature/global-tax.

Zoiko Billing is a multi-tenant money-in system: each tenant organization bills
its own customers under its own seller legal entities and collects its own money.
Zoiko's Super Admins maintain global tax rules for all tenants; tenants decide how
they apply. Zoiko never holds tenant money.

Read these before changing anything:
- docs/tax-implementation/README.md
- docs/tax-implementation/GAP_MAP.md
- docs/tax-implementation/TAX_ROLES_GUIDE.md
- the spec section named in my request, under docs/tax-implementation/specs/

Rules:
1. Never push, merge or touch main. Commit only to feature/global-tax when I say so.
2. Every change ships with tests. For a guard or security fix, also prove the test
   fails when the protection is removed (mutation check), then restore it.
3. Never fake an open item (real credentials, contracts, seller registrations,
   Tax Lead approvals). Build against a sandbox or fake and leave live switches off.
4. Secrets never go in code, tests, docs, logs or chat.
5. Tax must fail closed: missing facts mean NOT_DETERMINED, never 0%.
6. Keep tenant isolation: every query is scoped by organization_id.
7. If a database migration is needed, show me the plan and wait before writing it.
8. When done, update the matching row in docs/tax-implementation/GAP_MAP.md and
   tick the backlog item, then summarise what changed and which tests ran.
9. Screen ownership is fixed (TAX_ROLES_GUIDE.md "Where each tax screen lives"):
   tenant data entry (legal entities, registrations, legal bases, activation and
   regime proposals, product classification, customer tax evidence) stays in
   Org Admin. Super Admin holds global rules, approvals and counts-only
   monitoring. Never move tenant screens or tenant data to Super Admin.

Test setup (mirrors .github/workflows/ci.yml):
- Normal suite uses in-memory SQLite per test: from backend/,
  BILLING_DATABASE_URL must still be set; use a local Postgres URL.
- Postgres-only tax tests need TAX_PG_TEST_URL and TAX_PG_TESTS_REQUIRED=1.
- Env for tests: BILLING_DATABASE_URL, MFA_ENCRYPTION_KEY (any valid Fernet key),
  STRIPE_SECRET_KEY=sk_test_ci_placeholder, STRIPE_PUBLISHABLE_KEY=pk_test_ci_placeholder.
```

---

## Prompt 1 — Baseline and docs

```
Set up the baseline for the tax work.

1. Confirm feature/global-tax contains origin/nikhil (git merge-base --is-ancestor).
   If not, fast-forward it with: git merge --ff-only origin/nikhil. Stop if that fails.
2. Make sure docs/tax-implementation/ is committed on this branch.
3. Run `python -m alembic upgrade head` against my local Postgres, then
   `python -m pytest tests -k tax --ignore=tests/ai_assistant -q` and the
   Postgres-only tax files listed in the CI "Tax framework on PostgreSQL" step.
4. Save a short report (pass/fail/skip counts, any failures with the cause) as
   docs/tax-implementation/evidence/baseline-<date>.md. Do not commit
   backend/evidence/privacy_control_report.json if the tests regenerate it.

Expected: all tax tests pass on the current code.
```

---

## Prompt 2 — P0: fence commercial FX out of tax

If you applied `0001-Tax-P0-fence-the-commercial-FX-service-out-of-tax-de.patch`, skip this prompt.

```
Implement GAP_MAP P0 "Fence exchange_rate_service.py out of every tax path"
(spec: docs/tax-implementation/specs/02_Tax_Engine_Payment_Integration.md, section 13).

Context: billing/services/exchange_rate_service.py uses open.er-api with a hardcoded
fallback. Doc 02 says that source is never acceptable for tax. Today tax is safe:
rule_packs/domestic.py refuses documents not in the pack currency, and
determination_service._check_provider_line sends a provider answer in another
currency to review. Lines priced from a foreign list price carry a stored
exchange_rate set at pricing time; that is commercial pricing, not tax FX.

Add backend/tests/test_tax_fx_fence.py with:
- a static AST scan: no module under app/modules/tax imports, names, or links to
  ExchangeRateService / exchange_rate_service / open.er-api;
- a test proving the scanner reports each forbidden form;
- a runtime test (reuse build_world, draft, govern, publish_pack, quote from
  tests/test_tax_phase3b_packs.py): every public ExchangeRateService method raises
  if called; a governed GBP invoice with a line USD 100 at stored rate 0.80 quotes
  subtotal 80.00, tax 16.00, with zero FX calls;
- a runtime test: a EUR invoice from the UK seller stays OUTSIDE_PACK_COVERAGE
  with zero FX calls.

Mutation check: temporarily call ExchangeRateService.get_rate inside
determination_service._line_price, confirm the static and runtime tests fail,
then restore the file. No production code changes.
```

---

## Prompt 3 — P0: encrypt and mask tax identifiers (plan first)

```
Implement GAP_MAP P0 "Encrypt CustomerTaxId.value_raw and
EntityTaxRegistration.registration_number; mask in UI and logs"
(spec: Doc 02 section 03; Doc 03 S03).

Step 1 — plan only, do not write code yet. Show me:
- every place these two columns are read, written, searched, compared, sent to a
  provider, shown in the frontend, exported or logged;
- which existing encryption helper to reuse (look at how MFA_ENCRYPTION_KEY and
  TAX_PROVIDER_ENCRYPTION_KEY are used, e.g. tax/secret_store.py), and the key name
  you propose;
- how lookups and duplicate checks keep working (e.g. a keyed hash column for
  equality, plus last-4 for display);
- the Alembic migration: new columns, backfill of existing rows, and downgrade;
- the masking format (e.g. GB•••••789) for API responses, UI and logs;
- which tests you will add.
Wait for my approval.

Step 2 — after approval: implement, add the migration, run the full tax suite on
SQLite and the Postgres-only tax tests, and add tests proving:
- the raw value is never stored in plaintext columns after the migration;
- API responses and logs show only the masked form;
- verification, duplicate detection and provider payloads still work;
- migration upgrade and downgrade both succeed on Postgres.
```

---

## Prompt 4 — P0: no insecure secret fallback

```
Implement GAP_MAP P0 "Refuse to boot in production when BILLING_SECRET_KEY is
empty" (Doc 03 gate G5).

billing/services/stripe_connect_service.py issue_oauth_state signs with
"insecure-dev-secret" when BILLING_SECRET_KEY is empty. Search the whole backend
for any other fallback secret, default key or placeholder used outside tests.

Make the app fail at startup when ENVIRONMENT/APP_ENV is not development and any
required secret is empty or a known placeholder. Keep local development working.
Remove the "insecure-dev-secret" fallback; in development use an explicit dev
value from settings, never a hardcoded string in the service.

Tests: production config with an empty key fails startup; development still boots;
OAuth state signing never uses a hardcoded secret. Mutation-check the guard.
```

---

## Prompt 5 — P0: committed CI logs

```
Implement GAP_MAP P0 "Review and remove ci_log.txt and ci_log2.txt" (Doc 03 S03).

1. Scan ci_log.txt and ci_log2.txt at the repo root for secrets, tokens, keys,
   connection strings, emails and other personal data. Report findings by line
   number and type only. Do not print secret values.
2. Delete both files and add patterns to .gitignore so CI logs are not committed.
3. If anything sensitive was found, tell me which credential to rotate. Do not
   rewrite git history; I will decide that with the team.
```

---

## Prompt 6 — P0: Stripe OAuth state and webhook checks (only if Stripe stays)

```
Implement GAP_MAP P0 items for Stripe Connect
(spec: docs/tax-implementation/specs/05_ZB-TAX-CL-001_Engineering_Closeout.md
sections 04-05; Doc 03 matrix A P01, P04, P05, P09).

1. OAuth state (P01): make the state one-time use and bound to user, organization,
   seller entity, environment and redirect URI, with a short expiry. Store a nonce
   server-side and consume it on callback; reject reuse, expiry, or any mismatch.
2. Webhook event uniqueness: unique on provider + environment + account + event ID
   instead of event ID only. Plan the migration first and wait for my approval.
3. livemode (P04): reject an event whose livemode does not match the environment.
4. Handle account.application.deauthorized (stop new online payments for that
   tenant at once), payment_intent.processing, checkout.session.async_payment_succeeded
   and _failed, refund.created and refund.failed.

Tests for each, including replayed state, cross-tenant state, test-mode event in
live, duplicate event, and deauthorization blocking new payment sessions.
```

---

## Prompt 7 — P0: durable webhook inbox (only if Stripe stays)

```
Implement GAP_MAP P0 "Webhooks: durable inbox before 2xx, async worker,
dead-letter queue, authorised replay" (Engineering Close-out 05.2).

Today billing/routers/webhook_router.py processes events inline and returns 500 on
handler failure. Plan first and wait for approval:
- inbox table and states (RECEIVED, PROCESSING, PROCESSED, FAILED, DEAD_LETTER);
- verify signature, store, return 2xx, then process in a worker;
- retry with backoff, then dead-letter;
- replay limited to a Super Admin role with an audit entry;
- out-of-order events (P08) handled by checking object state, not arrival order.

Then implement with tests for: handler crash, duplicate delivery, replay,
out-of-order delivery, and tenant isolation of inbox rows.
```

---

## Prompt 8 — P0: Tenant Tax Approver role

```
Implement the "Design change from the spec" section of
docs/tax-implementation/TAX_ROLES_GUIDE.md: tax activations and tax regime
changes are approved by a Super Admin with the new platform role
tenant_tax_approver, not by the tenant's Finance Approver.

Follow every checkbox in that section, including:
- tenant_tax_approver in PlatformRole, explicit-only (not implied by
  platform_administrator);
- approval endpoints load the organization from the proposal record;
- remove ROLE_SUPER_ADMIN from get_current_finance_approver in
  app/core/dependencies.py, and check nothing else relied on it;
- redacted proposal view with masked registration number;
- approver cannot be the proposer, nor the author or publisher of the market;
- MFA step-up and audit entries;
- Tenant approvals inbox in frontend/src/modules/tax-control-center reusing
  ApprovalsInboxScreen.jsx; tenant screens show "Waiting for Zoiko tax approval".

Also follow "Where each tax screen lives" in the same guide:
- Keep every tenant data-entry screen in Org Admin (frontend/src/modules/
  tax-governance): legal entities, registrations, legal bases, activations,
  regime, product classification, customer tax evidence. Do not move them and
  do not give Super Admin read access to their raw data.
- Add a Super Admin compliance dashboard in tax-control-center that shows
  counts only, per tenant: pending tax approvals, registrations expiring in
  30 days, invoices blocked by tax. No tax IDs, registration numbers, customer
  names or amounts. Back it with an aggregate-only endpoint.
- Change the Tax governance header text from "Every proposal needs a different
  finance approver" to "Every proposal is approved by Zoiko's tax approver",
  and update any other tenant-facing text that mentions a finance approver
  for tax activations or regime changes.

Tests: approver cannot read invoices, customers or tax IDs; cannot approve own
proposal; general Super Admin and Finance Approver are refused; audit written;
the compliance dashboard endpoint returns counts only and no identifiers;
tenant screens remain reachable only by that tenant's Org Admin / Billing Admin.
Show me any existing test that must change before changing it.
```

---

## Prompt 9 — P0: certification register, flags and G1–G8

```
Implement GAP_MAP P0 "Certification register" and "G1–G8 signatory gates"
(spec: docs/tax-implementation/specs/03_Certification_Release_Playbook.md).

Plan first and wait for approval:
- the scope key (seller entity + registration + jurisdiction + scenario + route +
  FX policy + payment model + document capability + pack/provider version);
- how Doc 03 states INVENTORY, BUILD_READY, TESTED, CERTIFIED, PILOT_LIVE, LIVE,
  BLOCKED, SUSPENDED map onto existing statuses (Doc 03 says do not create a
  second state machine);
- six capability flags PAYMENTS, TAX_NATIVE, TAX_PROVIDER, TENANT_MANAGED,
  E_INVOICE, REPORTING, all default OFF, and where each is enforced;
- gates G1 Legal … G8 CTO + Release, each with signer role, evidence reference,
  signed N/A with rationale, and approval expiry;
- the rule that FAIL, BLOCKED, NOT RUN or expired approval = NO-GO for that scope
  only.

Then implement backend, a register screen in tax-control-center, and tests:
a flag cannot turn on without all gates signed; an expired approval blocks;
one blocked scope does not block another.
```

---

## Prompt 10 — P0: prefix test IDs

```
The handoff spec and Doc 03 both use T01–T20 for different tests. Rename
references in tests, test names, docstrings and evidence so handoff tests use
ARCH-T01…ARCH-T20 and Doc 03 tests use D03-T01…D03-T20. Do not change test
logic. Update GAP_MAP.md to use the prefixed IDs. Run the full tax suite.
```

---

## Review prompt (after each item, in a fresh chat)

```
Review the last commit on feature/global-tax as an independent reviewer who did
not write it. Check it against the GAP_MAP item and spec section it claims to
close. Look for: missing tests, tests that would pass even if the protection
were removed, tenant-isolation gaps, fail-open paths, secrets in code or logs,
and migrations without a working downgrade. List problems by severity with file
and line. Do not change code.
```

## Update format (send this back to me after each item)

```
Item: <prompt number and name>
Commit: <hash>
Tests: <passed / failed / skipped>
Changed files: <list>
Open questions or surprises: <anything>
```
