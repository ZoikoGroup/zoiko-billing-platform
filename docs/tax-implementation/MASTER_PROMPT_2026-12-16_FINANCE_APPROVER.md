# Master prompt: 16 December 2026 — Finance Approver role, end to end

In a NEW chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-16_FINANCE_APPROVER.md,
    MASTER_PROMPT_2026-12-08.md (Rules section), docs/ux/ROLE_PERMISSION_MATRIX.md,
    docs/ux/ROLE_ALIGNMENT_CHANGE_LIST.md, TAX_ROLES_GUIDE.md and PROGRESS.md
    fully, then carry out this prompt from start to finish without stopping
    between parts unless a STOP rule says so.

## Rules

All Rules from MASTER_PROMPT_2026-12-08.md apply: tax/p0-gaps only (NOT
the hotfix/deploy-ready branch), never main, no PR, localhost only, never
read backend/.env, no secrets, targeted tests only (CI is the full run),
PROGRESS.md after each part, STOP rules. Don't touch Stripe internals.
- Production tenants exist. Everything that ADDS a check or refuses
  something is behind its own per-action flag (off | audit | enforce,
  default off), with would-refuse / would-hold counts in the existing
  Super Admin role-alignment report. Things that only ADD access or screens
  need no flag.
- Never let anyone approve their own entry (maker != checker), enforced on
  the server.
- Don't redo work already done: check PROGRESS.md and git log for the
  C1-C4 / capability-list work from 15 Dec first and build on it.

## The model (decided — from Tax Close-out §1.1/§7.2, Engineering
Close-out core rule, INT-003 personas, and decisions of 15 Dec)

Finance Approver (FA) is a TENANT (organisation) role — the tenant's own
"second pair of eyes". Zoiko Super Admins never approve a tenant's own
financial documents.

| Area | Maker | Checker |
|---|---|---|
| New/changed tax registrations, legal bases | Org Admin | FA; if the tenant has no FA -> Super Admin tenant_tax_approver (today's flow) |
| Tax activation requests | Org Admin | FA first, THEN platform activation by tenant_tax_approver; no FA -> tenant_tax_approver only |
| Credit notes, refunds, write-offs | Org Admin / Billing Admin | FA (existing maker-checker — keep) |
| Debit notes, tax adjustments | Org Admin / Billing Admin | FA when the tenant has one; no FA -> today's behaviour |
| Accounting export SETUP (binding, mapping, schedule), manual corrections, redrive | Org Admin | FA |
| Accounting export runs/downloads | Org Admin, FA | none (audited; automated runs need no person) |
| Tenant period close | Org Admin | FA (new — Part 5) |
| Reports: tax liability, rule history, failed calculations, payout reconciliation, India evidence | Org Admin, FA (view/export) | — |

FA cannot: change organisation settings, users or roles; create/edit
customers, products, quotes or invoices; issue invoices; connect payments;
change tax setup. FA can view invoices and customers read-only.

---

## Part 0: Sync and status

`git fetch origin`; `git merge origin/main` (STOP on someone else's
migration conflicts); `test_alembic_graph.py`. List what of C1-C4,
capability list and UX decisions 1-9 is done / partial / not started
(from PROGRESS.md + git log). Push.

## Part 1: Assigning the role

- Org Admin can invite a user as Finance Approver and change an existing
  user's role to/from FA (existing Org users screen; no new module).
  Audited. Show a one-line description of each role in the picker.
- A tenant may have several FAs. Warn (not block) when a tenant has only
  one admin and no FA: "Approvals will go to Zoiko until you add a Finance
  Approver."
- Separation of duties: one user = one tenant role; the server refuses a
  user approving anything they created or last edited.
Tests: invite, change role, audit entry, self-approval refused, cross-tenant.

## Part 2: What FA can and can't do (permissions)

Implement the table above in the backend (using the role-alignment
framework and capability list from 15 Dec) and UI:
- Grant (no flag): FA read-only invoices/customers; reports; export runs
  and downloads; payout reconciliation; India evidence view/approve.
- Refuse (per-action flag): FA creating/editing/issuing billing documents,
  tax setup, org settings, payments connect.
- Capability list returns the FA capabilities; menu shows only FA items.
Tests for every allowed and refused action, in each flag mode.

## Part 3: Approvals inbox (one place for everything FA approves)

A single "Approvals" screen for FA (and Org Admin, view-only):
- Tabs/filters: Tax registrations & activations · Credit notes / refunds /
  write-offs · Debit notes & tax adjustments · Accounting export setup &
  corrections · Period close.
- Each item: what, who created it, when, amount/currency or tax impact, a
  link to the full record, the diff for changes (old -> new), and Approve /
  Reject (reject needs a reason). Confirmation dialog stating the
  consequence; MFA where the existing approval flows already use it.
- Reuse existing approval records/endpoints (credit notes, refunds,
  write-offs, tenant tax proposals); don't build a second approval engine —
  add a thin aggregating endpoint.
- Counts badge in the sidebar; in-app notification to FAs when something
  needs approval and to the maker when it is approved/rejected (reuse the
  existing in-app notifications from PR #176; no email unless already
  built).
- Empty, loading, error states; accessible.
Tests: each item type appears, approve/reject works, self-approval refused,
another tenant's items never visible, notification created.

## Part 4: The new checker steps (behind per-action flags)

- C2 registrations / legal bases: "record" becomes "propose -> FA approve"
  for tenants WITH an FA; existing registrations stay effective; tax engine
  uses a registration only once approved (prove existing ones are
  unaffected; tax results byte-identical for current tenants).
- C3 activation: FA approval first, then platform tenant_tax_approver;
  no FA -> current flow.
- C4 debit notes & tax adjustments: held as "Pending approval" until FA
  approves when the tenant has an FA; no FA -> today's behaviour. A pending
  document is not issued/numbered until approved (check numbering rules).
- Export setup & corrections: binding/mapping/schedule changes and manual
  redrive/corrections need FA approval.
Each with its own flag (off | audit | enforce) and would-hold counts.
Tests: per flag mode, with and without an FA in the tenant.

## Part 5: Tenant period close (new feature)

- Org Admin requests closing a period (month) per seller entity; FA
  approves. Closed period: no new issue/credit/debit dated in it (use the
  next open period with the original date recorded, per spec); reopening
  needs Org Admin request + FA approval, audited.
- Unresolved financial discrepancies (existing reconciliation exceptions)
  block close unless FA records a documented override (maker-checker,
  MFA) — reuse the platform period-close logic built earlier.
- Behind flag TENANT_PERIOD_CLOSE (default off).
- Screen inside the existing finance/reports area; shows open/closed
  periods, blockers, history.
Tests: close, blocked by discrepancy, override by FA (not by maker),
documents refused/redirected in a closed period, reopen, cross-tenant.

## Part 6: Optional approval threshold

Per tenant setting (Org Admin proposes, FA approves the setting change):
credit notes / refunds / write-offs / debit notes below an amount (per
currency) don't need approval. Default: everything needs approval (as
today). Audited. Tests.

## Part 7: Guides, register, report

- TAX_ROLES_GUIDE.md, TENANT_TAX_GUIDE.md: a clear "Finance Approver"
  section — what it is, how to add one, what they approve, what happens if
  a tenant has none, with screenshots from the local synthetic run.
- A one-page tenant-facing help note: "Adding a Finance Approver"
  (docs/help/FINANCE_APPROVER.md).
- Register rows for each part; PROGRESS.md; npm run build; push
  tax/p0-gaps; no PR.
Final report: what FA can do now (table), each new flag and its default,
migrations in order with downgrade safety, would-hold/would-refuse report
location, impact on existing tenants (with and without an FA), tests
added, anything needing my decision. Remind me to check CI.
