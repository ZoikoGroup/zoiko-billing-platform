# Release pack, December 2026 (tax/p0-gaps into main)

Written for: the person who opens, reviews and merges the pull request, and the people who run the staging rehearsal and watch the production deploy.

Status: **prepared in December 2026. Nothing was opened, merged or deployed by writing this.** Facts below come from `git diff origin/main...tax/p0-gaps` (main at `d9b0ad4`, branch head `bae5442` plus the docs commit that carries this text, 91 commits ahead of main, merge base `d9b0ad4`; the 35 commits of 18 December after `ba1390e` are included, see section 10) and from the code and tests on the branch. CI on `bae5442` is green (backend-gate 1/4 to 4/4, backend-tests, backend-checks, ai-assistant-tests, frontend-tests). Where something is a proposal and not a fact, it says so.

This pack replaces ROUND3_RELEASE_PACK.md for the next release. Round 3 was merged and deployed as PR #183 and its 22-item check list is carried forward in section 5; its three migrations and its "what is included" list are already on main and are not repeated.

## 1. What is included compared with main

### Global tax (follow-ups to the engine already on main)
- **Registrations carry country and ISO 3166-2 state** (additive migration with backfill and a review list; the registration form uses country and state dropdowns).
- **Tenant move from legacy to governed tax** for one seller (see "Tenant migration" below). The engine, governed numbering, certification and India fail-closed rules are on main already and are not changed here.
- **Tenant period close and approval limits** (documents dated in a closed tenant period move to the next open period; documents below an approved limit skip approval). Both default off.
- The tax result for an existing tenant is byte-identical with and without these changes (test `d6dc094`, "existing tenants unaffected by the checker rules").

### Finance Approver and roles
- Finance Approver role made usable: Approvals inbox (`/billing/approvals`) over the existing approval records, finance controls, sidebar badge, a menu that shows only what the role can use, read-only access to customers, invoices, credit and debit notes, payments, refunds, write-offs, subscriptions (list and detail) and the tax screens, and plain no-access notices.
- Finance Approver as the tenant checker for registrations, activations, debit notes, tax adjustments and export setup (each behind its own flag, default off).
- Role alignment (`ROLE_ALIGNMENT_MODE`, per action, off, audit, enforce) with a Super Admin report and capability list per role (`GET /api/v1/me/capabilities`) so screens hide what a person cannot do.
- No-Finance-Approver fallback: a tenant without one keeps working; an Org Admin who did not make the request can decide it, and a sole Org Admin can approve their own entry after confirming (audited as `SINGLE_USER_SELF_APPROVED`). Re-routing when the last Finance Approver is removed.
- Credit note and write-off rejection, in-app approval notices, last-Org-Admin guard (own flag), Finance Approver excluded from the custom-roles entitlement.

### Rollout controls
- Database flag registry with per-tenant overrides (`core/rollout.py`), Super Admin screen **Rollout controls** (`/super-admin/rollout-controls`). Order that applies: tenant override, then global mode, then server environment, then code default (off). A move to enforce or on needs a second platform administrator; going back to audit is one click. Capabilities `rollout.read` (release signatory, auditor) and `rollout.manage` (platform administrator).

### UX fixes
- Walkthroughs of tax, billing, money and Finance Approver screens as each tenant role at 1440 and 390 px (screen inventory, gap report UX-001 to UX-025, results in `docs/ux`). Fixes: issue and approve confirmations that state the consequence, "Not determined" instead of 0.00, text contrast, form labels, narrow-screen overflow, plain error wording, grouped Tax governance menu, legacy tax pages shown only on the legacy regime.

### ZoikoSuite, Billing side only
- Transactional outbox recording from invoice, credit note, debit note and payment code (same transaction, flag per tenant), delivery worker job through a **refusing transport** (nothing is ever sent), ZoikoSuite section on the Exceptions screen with an MFA redrive, accounting-export access for the Finance Approver.
- Draft projection `proj/2` with receipt allocation effects behind its own flag; `proj/1` stays the frozen default. Not agreed with the Suite team.
- Legacy export backfill with dry run (`zoikosuite/legacy_backfill.py`): maps old export keys to effect ids and holds earlier receipts as LEGACY_RECEIPT exceptions; run by an engineer, writes no outbox row, needs recording on for a real run.

### Tenant migration (legacy to governed)
- Readiness checklist, dry run that saves nothing, request by the Org Admin, approval by the Finance Approver (or Org Admin fallback), confirmation by Zoiko's tenant tax approver with MFA, effective date, daily apply job, rollback before the first governed document (Org Admin alone, reason required, audited, Finance Approver(s) notified), card on Tenant approvals for Zoiko. Behind `tenant_regime_migration` (off).

### Chatbot (assistant) permission fix
- The assistant needs a billing role to draft or run an action; it never issues an invoice (it creates a draft), never executes credit notes, refunds or allocations; approval decisions are scoped to the organization.

### Customer-delete P0 fix
- Hard delete and bulk delete of customers relied on the database RESTRICT key, which SQLite does not enforce. Both now refuse for any customer with an invoice, quotation, payment, subscription, contract, credit note, debit note or refund and say to archive instead. Bulk delete of invoices was already draft-only; tests pin every issued status.

### Tenant disputes view (read only)
- `GET /billing/disputes` and `/billing/disputes/{id}` and the screens `/billing/disputes` and `/billing/disputes/:id`: provider dispute ID, status, amount, linked payment and invoice, evidence due date, outcome; the fee shows "Not recorded" (the webhook does not store it). Org Admin and Finance Approver view; Billing Admin reads; no write route; no Stripe code changed; another tenant's id answers 404. **No new migration and no flag.**

### Documentation and tooling
- Role, Finance Approver, rollout and legacy phase-out guides, close-out register (293 records: 205 TESTED, 86 BLOCKED, 2 OPEN (APP-OVERAGE-RATE-DROPPED, APP-PLATFORM-INVOICE-BALANCES, both open and not blocking the merge), none IN_PROGRESS; counted from the CSV on 18 Dec), development seed scripts (local only; they are not run by any workflow).

## 2. Migrations not on main, in order
Main's only head is `a7d3e9b1c5f2` (support email on billing configuration). The branch adds six migrations in one chain and **one head**:

`a7d3e9b1c5f2` (main) > `a1c3e5b7d9f1` > `b2d4f6a8c0e2` > `c4e6a8b0d2f4` > `d6f8a0c2e4b6` > `a2c4e6f8b0d3` > `b3d5f7a9c1e2` (head)

`alembic heads` on the branch prints `b3d5f7a9c1e2 (head)`. The migration-graph test `tests/test_alembic_graph.py` passes (5 passed). No migration that is already on main was edited. All six are additive and guarded ("create only if missing").

| # | Revision | Creates | Downgrade safety |
| --- | --- | --- | --- |
| 1 | `a1c3e5b7d9f1` role_alignment_events | Table `role_alignment_events` (per-tenant counts of what a role rule would refuse) | Drops the table. Safe: only audit-mode counts are lost |
| 2 | `b2d4f6a8c0e2` tenant_checker_columns | Table `finance_approval_requests`; nullable check-state columns on `entity_tax_registrations` and tenant-check columns on `entity_tax_activations`. Existing rows keep NULL, meaning no check required | Drops the table and columns. Loses any pending tenant checks, so safe only while no registration or activation is waiting for a Finance Approver (the checker flags are off) |
| 3 | `c4e6a8b0d2f4` registration_country_state | Nullable `country_code`, `subdivision_code`, `geo_review` on `entity_tax_registrations`, then a backfill that fills only those columns | Drops the three columns. Loses the derived values and review marks; recomputable. No registration data is lost |
| 4 | `d6f8a0c2e4b6` tenant_period_close_and_approval_limits | Tables `tenant_period_closes`, `period_date_redirects`, `approval_limits` | Drops the tables. Loses closes, redirect records and approved limits; safe only if the two features were never switched on |
| 5 | `a2c4e6f8b0d3` rollout_controls | Tables `rollout_flags`, `rollout_settings`, `rollout_changes` | Drops the tables. Every flag falls back to the environment, then the code default (off): the safe direction. Loses the change history |
| 6 | `b3d5f7a9c1e2` tenant_regime_migrations | Table `tenant_regime_migrations` with a unique "one open request per seller" index | Drops the table. **A seller already switched to governed tax stays governed**; only the request and approval records are lost. Never downgrade after a real migration |

None takes a lock on a large existing table beyond adding nullable columns (2 and 3). Production never runs `alembic downgrade` (section 6).

## 3. Flags, defaults and what applies without one

### Flags (every one defaults to OFF; new tenants and existing tenants alike)
| Flag (Rollout controls key) | Environment setting | Default | What it does when moved |
| --- | --- | --- | --- |
| Role alignment actions: `stripe_connect.manage`, `stripe_webhook.replay`, `provider_credentials.manage`, `accounting_export.use`, `payout_reconciliation.manage`, `tax_registration.write`, `tax_activation.propose`, `legal_basis.propose`, `customer.hard_delete`, `product.bulk_delete`, `invoice.bulk_delete_drafts` | `ROLE_ALIGNMENT_MODE`, `ROLE_ALIGNMENT_MODES` (per action) | off | audit counts what would be refused; enforce applies the aligned role rule |
| `tax_activation.checker`, `debit_note.approval`, `tax_adjustment.approval`, `export_setup.approval` | per action in `ROLE_ALIGNMENT_MODES` | off | item waits for the tenant's Finance Approver |
| `org_users.last_admin_guard` | per action in `ROLE_ALIGNMENT_MODES` | off | last active Org Admin cannot be changed or deactivated |
| `tenant_period_close` | `TENANT_PERIOD_CLOSE` | off | a document dated in a closed tenant period moves to the next open period |
| `approval_threshold.apply` | `APPROVAL_THRESHOLD_MODE` | off | a document below the approved limit skips approval |
| `zoikosuite.outbox_recording` | `ZOIKOSUITE_OUTBOX_RECORDING` (already on main, false) | off | records effects in the outbox; nothing is sent |
| `zoikosuite.allocation_effects` | none (per tenant only) | off | DRAFT receipt allocation effects; needs recording on as well |
| `tenant_regime_migration` | `TENANT_REGIME_MIGRATION` | off | shows and allows the legacy-to-governed move |
| Gunicorn preload (a server variable, not a rollout control) | `GUNICORN_PRELOAD`, read by `backend/gunicorn.conf.py` (not a `config.py` setting) | off | builds the routes once in the gunicorn master before the workers fork; not used in the release; try on staging first (`STARTUP_PERFORMANCE.md` section 8) |

The existing tax flags on main (payments, native tax, provider, tenant managed, reporting in audit; e-invoice enforce) are **not changed by this branch**; `config.py` adds only the settings in section 4.

### Production behaviour with every flag off
With the flags off and the environment unset, tax results, document numbers, approvals required, role gates on the role-alignment actions, period handling, outbox writes and regime switching behave as on main. Evidence: the "existing tenants unaffected" tests (byte-identical tax result with and without a Finance Approver), the role-alignment tests in all three modes, `test_rollout_controls.py`, `test_zoikosuite_recording.py` (flag off writes nothing), `test_tenant_regime_migration.py` (everything refuses while off), and a green CI run on `3a4de5f`. **This is not a claim that nothing changes**: the changes below apply without a flag.

### Changes that apply without a flag, and their user impact
| Change | Who notices | Impact |
| --- | --- | --- |
| **Customer-delete guard (P0)** | Org Admin, Billing Admin | A customer with any invoice, quotation, payment, subscription, contract, credit note, debit note or refund can no longer be hard-deleted or bulk-deleted; the message says to archive. A delete that wrongly succeeded before is now refused |
| **Chatbot permission checks** | Anyone using the assistant | Needs a billing role to draft or run an action. Confirming an invoice request now creates a DRAFT; it never issues. Credit notes, refunds and allocations are never executed by the assistant |
| **Finance Approver read access and menu** | Finance Approver | Menu shows only usable screens; read-only customers, invoices, notes, payments, refunds, write-offs, subscriptions list and detail, tax reports; create and edit pages redirect to the inbox with a notice. Payment settings stay Org Admin only. Write routes are unchanged: the Finance Approver passes no write route outside approvals, export, reconciliation and India evidence (route-table test, all flag modes). Accounting export and payout reconciliation access for the Finance Approver is recorded as granted now in ROLE_ALIGNMENT_CHANGE_LIST.md; confirm it in the rehearsal (section 5, item 29) |
| **No-Finance-Approver fallback** | Tenants **without** a Finance Approver | An Org Admin who did not make the request can now decide credit notes, refunds, write-offs, debit notes, tax adjustments, export setup and registrations (before: only a Finance Approver could). A sole Org Admin can approve their own entry after confirming, audited as `SINGLE_USER_SELF_APPROVED`. Tenants with a Finance Approver are unchanged: the maker still cannot approve their own item |
| **Approvals inbox, rejection of credit notes and write-offs, in-app approval notices** | Org Admin, Billing Admin, Finance Approver | New screen and bell notices when something waits or is decided; new reject routes with a reason |
| **Capability-driven screens; e-invoice and operations answers** | All tenant roles | Buttons the role cannot use are hidden; e-invoice and operations endpoints answer 200 "not applicable" for a tenant's own documents instead of a refusal |
| **UX wording and fixes** (UX-001 to UX-025) | All roles | Confirmation dialogs before issue, approve, withdraw, retire, revoke; "Not determined" instead of 0.00; contrast, labels, narrow-screen layout; Tax governance menu regrouped; legacy tax pages shown only on the legacy regime |
| **Registration form** | Org Admin | Country and state dropdowns; existing registrations get a derived country and state, with a review list for any that could not be derived |
| **Scheduler** | Operations | Two new jobs, `zoikosuite_outbox_delivery_job` (every minute) and `tenant_regime_migration_apply_job`, run but do nothing while their flags are off |
| **Rollout controls read at runtime** | Operations | Flags are read from the database with a 10 second cache; if the tables or a row are missing the environment and code default (off) apply |
| **Disputes screen** | Org Admin, Finance Approver, Billing Admin | New read-only menu entry Payments > Disputes (hidden from the auditor); no data is changed |
| **Super Admin screens** | Platform staff | Rollout controls and the role alignment report are new; the Zoiko migration card appears on Tenant approvals only when a migration exists |
| **Exchange-rate failure no longer stops a document (18 Dec)** | Billing Admin, Org Admin | Creating a credit note, refund, write-off or invoice line in a currency other than the base currency uses the live rate; if the rate service is down or slower than 5 seconds it uses the last saved rate for that pair (any age) and records its source and date in the audit entry; with no saved rate it answers a clear error (code FX_RATE_UNAVAILABLE, "Exchange rate for X->Y is unavailable. Try again later or add a rate in Settings.") instead of a server error. Tax amounts of governed documents are unchanged (they come from the original invoice snapshot). Decided 18 Dec 2026 |
| **Finalize twice / two tabs (18 Dec)** | Billing Admin, Org Admin | Finalizing an invoice that another request just finalized no longer issues a second document: the second request waits for the first and gets the first result back (same Idempotency-Key) or a clear 409 (ALREADY_FINALIZED). The screen reloads and says "This invoice was just finalized."; the Finalize button is disabled while a request runs. Finalize and commit also accept an optional quote_id (409 QUOTE_CONFLICT if it differs) and the 200 carries operation_id. No tax amount or number format changes. |
| **Void, edit and balances under concurrency (18 Dec)** | Billing Admin, Org Admin | Voiding or editing an invoice that another request finalized, voided or changed meanwhile answers 409 INVOICE_STATE_CHANGED and writes nothing (before: a stale read could overwrite an issued invoice). Payments, credit-note applications, refunds and write-offs change the balance with one atomic update, so two at once can no longer drive it negative or lose one (the loser gets a clear message). Same result as before when nothing collides. |
| **Amounts with too many decimals refused (18 Dec)** | Everyone entering money | Payment amount, gateway fee, allocation amount and the flat penalty with more decimals than the currency allows (JPY 0, KWD 3) are refused with a clear 422 message; the screens already stop it before the call. Amount fields in contracts, quotations, subscriptions, customers, settings and payment forms follow the currency step. Existing stored amounts are not changed. |
| **Overage fields hidden (18 Dec)** | Billing Admin, Org Admin | The Overage Rate and Included Hours inputs are gone from contract create, quotation create and the invoice wizard, because the API never saved them. Nothing that was saved is lost. Open question for Product (APP-OVERAGE-RATE-DROPPED). |
| **Debit note email (18 Dec)** | Org Admin, Billing Admin | New action to email an ISSUED debit note with the PDF attached, on the credit-note rules (own organization, valid customer email, audit entry). With SMTP off it answers 200 with email_delivery false, like credit notes. Nothing is sent unless someone presses it. |
| **Tax Lead review in the app (18 Dec)** | tax_reviewer, tax_publisher (platform staff on the Rule packs screen) | A review panel on Rule packs: comments per rule and fixture sign / reject. Viewing is read-only; commenting needs tax_reviewer and signing needs tax_publisher with MFA, never the pack drafter. Records go to the platform audit log; no tax rule or result changes. Not visible to tenants. |
| **Server start-up variable GUNICORN_PRELOAD (18 Dec)** | Operations | Off by default (behaviour as before). Only if set does the server build the routes before the workers fork. Not used in the release. |
| **Refund after a write-off or credit note (21 Dec, money fix)** | Billing Admin, Org Admin, Finance Approver | A refund (Stripe refund webhook or the refund approval flow) reopens the invoice balance by the refunded amount only. Before, it recomputed the balance as total minus paid, which brought back an amount that had been written off or credited. An invoice with no write-off or credit note behaves exactly as before. |
| **Internal refactors and tests (18 Dec)** | Nobody | datetime.utcnow() replaced by an equal helper (same value, 318 uses); tests block live exchange-rate calls. No behaviour change. |

## 4. New environment variables and secrets (names only)
- New settings in `backend/app/config.py`, all with safe defaults and none a secret: `ROLE_ALIGNMENT_MODE`, `ROLE_ALIGNMENT_MODES` (JSON), `TENANT_PERIOD_CLOSE`, `APPROVAL_THRESHOLD_MODE`, `TENANT_REGIME_MIGRATION`.
- No new secret. No new `os.getenv` or `os.environ` name was added in application code. `ZOIKOSUITE_OUTBOX_RECORDING` is already on main. No new GitHub secret or workflow change (`.github` is not in the diff). The ZoikoSuite transport has no destination or credential, by design.
- `PLATFORM_OWNER_EMAIL` (22 Dec, not a secret; a company email, server environment only): names the owner who may bootstrap staff approvals while the sole Platform Administrator (decision D-2026-12-22-5). Default empty = feature off. Set it only if the product owner wants the bootstrap; empty it once a second administrator exists.
- Nothing needs to be set for the release; leave all five tax settings unset.

### 4a. New staff sign-in (22 Dec 2026): tell staff BEFORE deploy
- New login URL for Zoiko staff: **/super-admin/login** (and `/api/auth/staff/login`). The customer sign-in no longer opens staff accounts; staff who use /login see "Invalid email or password".
- Staff sessions that started before the deploy keep working until they expire (they carry no account side, and the role in the token still ties them to the staff account); after that, and after any sign-out, staff sign in on the new page. New tokens carry `account_type`.
- Migration `e7b3d9f1a4c8` runs first. It REFUSES if two accounts of the same kind share an email once case is ignored: check `SELECT lower(email), count(*) FROM users GROUP BY 1, (role = 'SUPER_ADMIN') HAVING count(*) > 1` on staging and production before the deploy.
- No new setting. Customers are unaffected.

## 5. Staging rehearsal checklist
Run before any production step, on staging only, with staging's own tax identifier keys (ROUND3_RELEASE_PACK.md section 4a still applies) and the seeded rehearsal tenant and users (STAGING_REHEARSAL.md has the workflow steps and the result table). Record each item as pass or fail with a screenshot path. A person runs it; Claude does not.

Deploy and smoke
- Deploy Staging of `tax/p0-gaps`; the smoke line reports revision `b3d5f7a9c1e2`; `/ready` 200; unauthenticated login returns 4xx.

The 22 items (from Round 3, still the regression set)
1. Org Admin signs in with MFA; the dashboard loads.
2. Tax Governance opens; Overview, Legal entities and Registrations load without errors.
3. Tax liabilities shows the period table, "liability owed to the authority, not revenue" and the evidence seal; Export CSV downloads and an audit entry appears.
4. Rule history lists the rate versions used, with valid dates.
5. Failed calculations shows reasons with owner, severity and next action (or the empty state).
6. A Billing Admin does not see the three tax report menu items.
7. A UK invoice under governed tax finalizes with tax lines and the seller's full registration number.
8. Its PDF shows full tax numbers, correct totals and no "tax unavailable" text.
9. A credit note on it reverses the tax lines; the liability report drops by the credited tax once issued.
10. An India invoice to a buyer outside India is refused with INDIA_EXPORT_RULES_NOT_APPROVED and listed on Taxes > Exceptions.
11. Payments loads; no live key or secret is visible.
12. A Pay-now link renders; an unconnected tenant sees "not configured", not an error.
13. Taxes > Exceptions lists exceptions with owner, severity and next action.
14. Certification & Release loads; every flag mode is audit except E_INVOICE (enforce); nothing changes.
15. Would-have-blocked opens for release signatory, tax publisher and auditor; a finance read-only user cannot open it.
16. Market capabilities shows every country as Catalogued.
17. Operations health loads for the reliability operator and auditor with provisional thresholds labelled.
18. The grandfathering dry-run (platform administrator, MFA) returns a preview and creates nothing.
19. Webhook inbox: replaying a quarantined row asks for an authenticator code.
20. India evidence opens for an Org Admin; a LUT/bond can be recorded and listed; a Billing Admin does not see it.
21. An Indian customer shows "Buyer is an SEZ unit"; Yes holds the quote with INDIA_SEZ_RULES_NOT_APPROVED; No clears it.
22. A second tenant sees none of the first tenant's liabilities, rule history, failed calculations or India evidence.

New for this release
23. **Approvals inbox:** a Billing Admin creates a credit note, a refund and a write-off; a Finance Approver sees all three in `/billing/approvals`, approves one and rejects one with a reason; the maker gets a bell notice with the reason; the maker cannot approve their own.
24. **Inviting a Finance Approver:** an Org Admin invites a user with the Finance Approver role in Organization users; the role description is shown; the no-approver warning disappears; the Finance Approver's menu shows no create or edit entries and a create URL redirects to the inbox with a notice.
25. **Rollout controls (view only):** a release signatory and an auditor open `/super-admin/rollout-controls`, see every flag off and no change buttons; a Billing Admin cannot open it. **Do not change any flag during the rehearsal.**
26. **Regime migration panel, flag off:** on the Regime screen of a legacy seller the migration panel is hidden and `/api/v1/tax/regime-migrations` answers that it is not switched on.
27. **ZoikoSuite export page:** Accounting export opens for the Org Admin and the Finance Approver; an empty period says "Nothing to export"; an export carries a manifest; no row says Matched without a read-back.
28. **Exceptions page:** lists tax exceptions as in item 13; the ZoikoSuite section is read-only and empty while recording is off.
29. The Finance Approver can open Accounting export and Payout reconciliation and cannot connect Stripe or edit payment settings; a Finance Approver opening Subscriptions sees list and detail with no create, edit, pause or cancel.
30. With no flag set, an existing tenant issues an invoice, credit note and payment exactly as before (same number format, same tax lines); no row appears in `zs_outbox`.
31. Deleting a customer that has an invoice is refused with the archive message.
32. The assistant, asked to issue an invoice and confirmed, creates a DRAFT.
33. Registrations show a country and state; one that could not be derived appears on the review list.
34. **Disputes:** an Org Admin, a Finance Approver and a Billing Admin open Payments > Disputes (list and detail, read only, fee "Not recorded"); an auditor does not see the entry; another tenant's dispute id opens as not found.
35. **Finalize twice, two tabs:** open the same DRAFT invoice in two tabs, press Finalize in both at once. One document is issued (one number, one history entry); the other tab reloads and shows "This invoice was just finalized." or Finalizing then the finished invoice. No 5xx in the backend log.
36. **Void while editing:** with the invoice open for edit in tab A, void or finalize it in tab B, then save in tab A. Tab A is refused with INVOICE_STATE_CHANGED and nothing changed; an issued invoice is never turned into a cancelled one by the stale tab.
37. **Too many decimals:** record a payment of 10.5 in a JPY invoice and 10.1234 in a KWD invoice (API or screen). Both are refused with a clear message naming the currency's decimals; 10 JPY and 10.123 KWD are accepted.
38. **FX failure:** with the rate service unreachable (staging: block it), create a credit note in a non-base currency that has a saved rate: it succeeds and the audit entry names the saved rate and its date. For a pair with no saved rate the answer is a clear 4xx FX_RATE_UNAVAILABLE, not a 500.
39. **Debit note email:** as Org Admin, email an ISSUED debit note: the customer address gets the PDF (SMTP on staging) or the answer is 200 with email_delivery false (SMTP off); a user without the role gets 403; another organization's debit note gets 404.
40. **Overage fields hidden:** contract create, quotation create and the invoice wizard show no Overage Rate or Included Hours inputs.
41. **Tax Lead in-app review (view only for everyone else):** on Rule packs a tax_reviewer can comment, a tax_publisher (with MFA) can sign or reject a fixture, any other role cannot; the audit log shows the entries; no tax rule or result changed.
42. **Refund after a write-off:** on a SENT invoice of 100, record and allocate a payment of 30, write off 20 (balance 50), then complete a refund of 30. The invoice shows paid 0 and balance 80 (not 100), status Refunded; the write-off audit entry still stands. Repeat with a partial refund of 10: paid 20, balance 60.

### Pass and fail criteria
- **Pass:** deploy and smoke succeed; items 1 to 42 pass; no 5xx in the backend log during the checks; no flag mode changed; `alembic current` is `b3d5f7a9c1e2`; on a staging copy, downgrading the six new migrations and upgrading back succeeds (staging only); the migration-graph test and CI are green.
- **Fail (stop, do not merge):** any item fails; any new 5xx; a secret or full tax ID in a log or screenshot; a flag mode other than section 3; a cross-tenant leak (item 22); a document number, tax line or approval requirement different from main for a tenant with no flags set (item 30).

## 6. Production plan
Before the window
1. Read production's `alembic_version` and confirm it is a revision on the main chain (expected `a7d3e9b1c5f2` or earlier); write it in the release log.
2. Take a fresh database backup (snapshot or dump), confirm it completed, note its name and time. Make sure whoever is on call knows the restore steps in RESTORE_DRILL.md.
3. Confirm CI is green on the PR head and the branch protection requirements are met (repo admin settings, RELEASE_RUNBOOK.md).
4. Pick a quiet window. The six migrations create tables or nullable columns; the registration backfill touches only the new columns.
5. Name the people (the owner fills in the names; none are invented here): one **watches the deploy log**, one **runs the first-hour checks**, one **decides on rollback**.
6. Tell support: new Approvals inbox and Finance Approver menu; the customer-delete refusal; the assistant creates drafts only; no flag has been switched on.

Merge and deploy
7. A human opens the PR from the draft in section 8, a different person reviews, and a human merges. The push to main runs preflight, deploy and the smoke test. Watch the log end with "Deploy complete." and the smoke line with revision `b3d5f7a9c1e2`.

First-hour checks
1. `/ready` returns 200 with revision `b3d5f7a9c1e2`.
2. Sign in as an Org Admin and a Super Admin; open Tax Governance and Rollout controls (view only); every flag shows off.
3. Existing flags unchanged (audit; e-invoice enforce); vendor switches off.
4. Backend and worker units active; no 5xx burst; the two new scheduler jobs run and log "nothing to do".
5. One real invoice still finalizes with the usual number format and tax lines; no `zs_outbox` rows are created.
6. A Finance Approver (if the tenant has one) opens the Approvals inbox; an Org Admin sees the sidebar unchanged except the new Approvals entry.
7. Record the result and the time in the release log.

Rollback is **code only, never migrations**
- If the deploy fails before the migration commits, the workflow restores the previous files and the old process keeps serving. After the migration commits, revert the merge commit through a new PR or redeploy the previous release; the old code ignores the new tables and columns (all additive and nullable).
- Do not run `alembic downgrade` in production. Do not restore the backup unless data was damaged: it loses everything written since.
- If something goes wrong with a flag later, use **Back to audit now** on Rollout controls (one person, MFA, immediate). That is the first response for any flag problem, before any code rollback.

## 7. Flag switch-on plan after release
The method is in FA_FLAGS_SUPER_ADMIN.md: off, then audit (nothing blocked, read the would-refuse count for a full cycle), then enforce or on, with a reason, MFA and a second platform administrator's confirmation; enforce per tenant only after that tenant has a Finance Approver; loosening is immediate. The guide gives the method, not the sequence. **The sequence below is an engineering proposal; the release owner confirms or changes it.** Do none of this on the day of the release.

1. **Day 0, verify.** Open Rollout controls and confirm every flag is off. Nothing else.
2. **Role alignment to audit, all tenants, all actions.** Read the per-tenant counts and the "tenants without a Finance Approver" report for one full cycle. No behaviour changes.
3. **`zoikosuite.outbox_recording` on for one pilot tenant.** Nothing is sent. Watch the Exceptions ZoikoSuite section and the outbox counts for a cycle.
4. **Invite a Finance Approver in the pilot tenant** (Org Admin does this); check the Approvals inbox journeys.
5. **Approval flags for the pilot tenant, audit then enforce:** `org_users.last_admin_guard`, `debit_note.approval`, `tax_adjustment.approval`, `export_setup.approval`, `tax_activation.checker`. (Registrations need no flag since 30 Dec 2026: they always wait for the Finance Approver when the tenant has one.)
6. **Role alignment enforce per action for the pilot tenant,** in this order: permanent deletes (`customer.hard_delete`, `product.bulk_delete`, `invoice.bulk_delete_drafts`), then `stripe_connect.manage`, `stripe_webhook.replay`, `provider_credentials.manage`, then `accounting_export.use`, `payout_reconciliation.manage`, then `tax_registration.write`, `tax_activation.propose`, `legal_basis.propose`.
7. **`tenant_period_close` audit then enforce** for the pilot tenant; **`approval_threshold.apply` audit then enforce** only after the tenant's Finance Approver has approved a limit.
8. **`tenant_regime_migration` for the pilot tenant,** following the pilot steps in LEGACY_TAX_PHASE_OUT.md (readiness, dry run, request, approval, Zoiko confirmation, effective date). One seller at a time.
9. Widen tenant by tenant, repeating steps 4 to 8, only for tenants with a Finance Approver.
10. **`zoikosuite.allocation_effects` stays off** until the Suite team agrees projection `proj/2` (questions 19 to 21 in ZS_INTEGRATION_GAP_MAP.md). Real delivery to the Suite stays blocked on the Suite team's contract (B01); the transport refuses.

## 8. Pull request draft (do not open from this file; a human opens it)

**Title:** Finance Approver, rollout controls, tenant tax migration and ZoikoSuite Billing side (all new behaviour off by default)

**Body:**

## Summary
- Finance Approver: Approvals inbox, read-only money and tax screens, a menu that shows only usable screens, tenant checker for registrations, activations, debit notes, tax adjustments and export setup (per-action flags), a fallback for tenants with no Finance Approver, credit note and write-off rejection, in-app approval notices.
- Rollout controls: database flag registry with per-tenant overrides and a Super Admin screen (second administrator to enforce, one-click back to audit).
- Role alignment: per-action off, audit, enforce modes with a report; capability list so screens hide what a role cannot do.
- Tax: registrations carry country and state; tenant period close and approval limits (off); tenant move from legacy to governed tax with readiness, dry run, three-step approval, rollback window and a card for Zoiko's confirmation (off).
- ZoikoSuite, Billing side only: outbox recording from issuing code, worker job through a refusing transport, Exceptions section with MFA redrive; draft `proj/2` allocation effects behind its own flag. Nothing is sent.
- P0 fix: permanent deletion of a customer with billing documents is refused. Assistant: needs a billing role, never issues an invoice, never executes credit notes, refunds or allocations.
- UX: walkthrough findings UX-001 to UX-025 fixed (confirmations, "Not determined", contrast, labels, layout).
- 18 December additions (no migration, no flag): finalize issues once under concurrency (quote_id, Idempotency-Key, operation id); void, edit and balance writes are conditional and atomic (409 INVOICE_STATE_CHANGED); money with too many decimals refused; exchange-rate failure falls back to the saved rate or FX_RATE_UNAVAILABLE; debit note email; overage inputs hidden; Tax Lead review panel on Rule packs; a refund no longer restores a written-off or credited amount (21 Dec); `GUNICORN_PRELOAD` switch (off).

## Migrations (additive; no downgrade in production)
`a1c3e5b7d9f1`, `b2d4f6a8c0e2`, `c4e6a8b0d2f4`, `d6f8a0c2e4b6`, `a2c4e6f8b0d3`, `b3d5f7a9c1e2` (head). One Alembic head, chained on main's `a7d3e9b1c5f2`.

## Flags
All off by default; the five new environment settings stay unset. No new secret. One server variable is added and also stays unset: `GUNICORN_PRELOAD` (see the flags table).

## Changes without a flag
Customer-delete guard; assistant permission checks; Finance Approver read access and menu; Org Admin fallback for tenants without a Finance Approver; approvals inbox and notices; UX wording and fixes; country and state on registrations; two scheduler jobs that do nothing while their flags are off. **Added on 18 December (all included in this PR, no migration):** finalize twice / two tabs answered once; void and edit refused with 409 when the invoice changed meanwhile; balance updates made atomic; money with too many decimals for the currency refused (422); exchange-rate failure uses the saved rate or a clear 4xx; debit note email; overage fields hidden; Tax Lead in-app review on Rule packs. Details and user impact: RELEASE_PACK_2026-12.md sections 3 and 10.

## Test plan
- [ ] CI green (backend-gate 1/4 to 4/4, backend-tests, backend-checks, ai-assistant-tests, frontend-tests)
- [ ] Deploy Staging of this branch with seed_rehearsal; smoke test reports `b3d5f7a9c1e2`
- [ ] Items 35 to 42 (finalize twice, void while editing, JPY/KWD decimals, FX fallback, debit note email, overage fields hidden, Tax Lead review, refund after a write-off) pass on staging
- [ ] The 42-item rehearsal list in RELEASE_PACK_2026-12.md section 5 passes (items 35 to 42 are the 18 and 21 December changes)
- [ ] Staging used its own tax identifier keys
- [ ] No flag mode changed during the rehearsal
- [ ] Production: backup taken, named watcher, first-hour checks recorded; rollback is code only

## Not in this PR
No flag switched on, no real ZoikoSuite delivery (refusing transport), no agreed allocation projection, no certification sign-off, no India tax rules.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

## 9. Open confirmations (people, not engineering)
- Release owner: the switch-on sequence in section 7; the maintenance window; the names for the three roles in section 6.
- Product and CTO: the unflagged fallback for tenants without a Finance Approver (an Org Admin can now decide what only a Finance Approver could).
- Finance Approver export and payout reconciliation access: confirmed in the rehearsal (item 29).
- Suite team: allocation projection `proj/2` is drafted behind its own flag (off) and is BLOCKED on the Suite team (ZS-INT-ALLOCATION-PROJ2 is BLOCKED in the register, not OPEN).
- Release owner: PR #194 (tax/p0-gaps into main) is open, clean and CI green; it is not merged. The last five main deploys failed at the SSH deploy step and staging has never run (STATUS_2026-12-18.md).

## 10. Changes of 18 December 2026 (included in PR #194)

Work done on 18 December after the scope above was written. **It is on tax/p0-gaps, and the pull request merges the whole branch, so all of it is included in PR #194.** It adds no migration (the six migrations in section 2 are unchanged and `b3d5f7a9c1e2` is still the single head). None of it sits behind a rollout flag except the Gunicorn preload variable (default off); the user impact of each item is in the table below and in section 3. Each item is a separate commit.

| Item | What | Migration | Flag / default | Register row |
|---|---|---|---|---|
| Tax Lead review in the app (Part 1) | Per-rule comments and fixture sign/reject by existing roles (tax_reviewer / tax_publisher; sign needs tax_publisher + MFA, never the pack drafter); gate-04 evidence in the platform audit log. API and a panel on the Rule packs screen (Part 1b) | None. Two new values (COMMENT, SIGN) on the audit action enum; the column is VARCHAR, so no schema change | Reachable only by the two tax roles; changes no tax result and never publishes a pack | APP-TAXLEAD-REVIEW-IN-APP |
| Money inputs from the currency (Part 2) | Contract, quotation, subscription, retainer, customer credit limit, settings late fee / penalty and payment-wizard amounts take the currency's step and refuse too many decimals before any API call (frontend only) Server side: payment amount, gateway fee, allocation amount and the flat penalty now answer 422 for too many decimals (other fields are rounded by the models, unit rates keep 4 decimals). | None | Applies to every tenant's screens; the server already validates, so nothing stored changes | APP-MONEY-INPUTS-CURRENCY |
| Finalize details (Part 3) | POST finalize and commit take quote_id (409 QUOTE_CONFLICT) and an Idempotency-Key header (same key and request: the first result again; another request: 409 IDEMPOTENCY_KEY_REUSED), the 200 carries operation_id (governed invoices), invoice edit routes take an optional expected_revision query parameter (409 REVISION_CONFLICT, counted and logged), and an atomic DRAFT to SENT claim makes two concurrent finalizes issue one document. Tests: `tests/privacy/test_finalize_p3.py` (12, incl. 3 two-thread races). Option for later: a unique key store (own column or table) needs an additive, downgrade-safe migration, planned first. | None (the key record is a billing audit row scoped to the invoice) | Additive: every new field is optional, no flag | APP-FINALIZE-DETAILS |
| Debit note email (Part 4) | POST /api/v1/tax/debit-notes/{id}/send-email emails an ISSUED debit note with the PDF attached, on the credit-note rules: org admin or billing admin only, own organization only, valid customer email needed, SMTP off answers 200 with email_delivered false, one audit entry. Template ZB-INV-019 is now ACTIVE. Tests: `tests/privacy/test_debit_note_email.py` (7). Note: no communications row (that table is credit-note only; a new table would need a migration). | None | Additive: a new route and template, nothing sends by itself | APP-DEBIT-NOTE-EMAIL |
| UTC time helper (Part 5) | All 318 uses of the deprecated datetime.utcnow() in backend/app are replaced by app.core.time_utils.utc_now_naive(), which returns the same naive UTC value. No stored value or comparison changes. Migrations are not touched. Tests: `tests/test_no_utcnow.py`. | None | No behaviour change | APP-UTCNOW-REPLACED |
| Invoice writes conditional at write time (Part 6) | Cancel/void change status with a conditional UPDATE (409 INVOICE_STATE_CHANGED, nothing written, so a stale DRAFT read can never overwrite an issued invoice); edit, add item, bulk items and recalculate take the invoice row FOR UPDATE first (finalize too, same order, no deadlock) and need DRAFT at write time; payment, credit-note settlement, refund, write-off and its reversal change paid_amount/balance_due with one atomic UPDATE (balance cannot go negative); applying a credit note locks the note row. Risk: low to medium (touches every money write on an invoice; behaviour is the same unless two requests collide, then the loser gets a clear 409 instead of a wrong or doubled write). Tests: 13 SQLite and 4 PostgreSQL races (PASSED in CI on 182ec31). Platform (commercial) billing services are NOT changed. | None | None; always on (additive, no schema change) | APP-CONCURRENT-INVOICE-WRITES (TESTED), APP-PLATFORM-INVOICE-BALANCES (OPEN) |
| Exchange-rate failure no longer stops a document (FX fallback) | For a credit note, refund, write-off or invoice line in a non-base currency: if the live rate is down or slower than 5 seconds, the last saved rate for that pair is used (any age) and its source and date go in the audit entry; with no saved rate the answer is a clear error FX_RATE_UNAVAILABLE instead of a server error. Governed tax amounts are unchanged. Risk: low to medium (an old saved rate can be used, which is visible in the audit entry). | None | None; always on (decided 18 Dec 2026; see section 3) | none (decision recorded in section 3) |
| Gunicorn preload switch | GUNICORN_PRELOAD (read by backend/gunicorn.conf.py) builds the routes once in the master before the workers fork, to cut start-up time. Tests: tests/test_gunicorn_preload_switch.py, 20 PASSED in CI including a real os.fork test. Risk: none while off; when on, it needs a staging try first (STARTUP_PERFORMANCE.md section 8). | None | GUNICORN_PRELOAD, default OFF; not used in the release | none (operations item) |
