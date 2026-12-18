# Master prompt: 14 December 2026 — full UI / UX gap review and fixes (tax, certification, payments, accounting export)

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-14_UX.md. In a NEW
chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-14_UX.md,
    MASTER_PROMPT_2026-12-08.md (Rules section), TAX_ROLES_GUIDE.md,
    TENANT_TAX_GUIDE.md and SUPER_ADMIN_TAX_GUIDE.md fully, then carry out
    this prompt from start to finish without stopping between parts unless
    a STOP rule says so.

## Rules

All Rules from MASTER_PROMPT_2026-12-08.md apply (tax/p0-gaps only, never
main, no PR, localhost only, never read backend/.env, no secrets, targeted
tests only, PROGRESS.md after each part). Don't touch Stripe internals; UI
labels on payment screens may be reviewed.
- Run the app LOCALLY only (backend + frontend on localhost) with a
  SYNTHETIC seeded organisation — never staging or production, never real
  names, addresses or tax numbers. Screenshots must contain synthetic data
  only.
- Fixes must not change tax results, permissions or API contracts (UI
  wording, layout, inputs, validation messages, navigation, states,
  accessibility). If a UX problem needs a behaviour/API change, write it up
  and ask — don't change behaviour silently.
- Reuse existing components and design tokens; no redesign, no new UI
  library.

Known example of the problem class (found by the user on 14 Dec): "Add a
seller entity" — the "State / Province" field accepts only a ≤6-character
code but is labelled like a name and shows the raw error "Subdivision code:
String should have at most 6 characters"; Country is free text ("In").
Every screen needs checking for this kind of issue.

---

## Part 0: Sync and local test world

1. `git fetch origin`; `git merge origin/main`; `test_alembic_graph.py`.
2. A local seed script (test/dev only, refuses to run unless the DB URL is
   localhost): one synthetic tenant with two seller entities (UK, IN), one
   registration each, customers (UK B2B, UK B2C, IN B2B incl. SEZ answer),
   products, a governed quote, issued invoice, credit note, a held invoice
   (NOT_DETERMINED), an exception, a failed calculation, an accounting
   export run; and users for every role: Org Admin, Billing Admin, Finance
   Approver, a plain tenant user, and Super Admin platform roles
   (tax_reviewer, tax_publisher, tenant_tax_approver, release_signatory,
   reliability_operator, auditor, platform_administrator).
Commit: `chore(dev): synthetic local seed for UX review`.

## Part 1: Screen inventory

docs/ux/SCREEN_INVENTORY.md: every screen/modal/drawer touched by the
tax programme and the related billing flows — route, component file, who
can see it (per role), what it's for, the API it calls, where it sits in the
navigation. Include at least: Tax Governance (overview, seller entities,
registrations, activations, regime, exceptions, India evidence, liability
report, rule history, failed calculations), customer tax evidence /
exemptions, product tax class, quote, invoice create/edit/issue, invoice
PDF preview, credit/debit notes, payments + Stripe Connect onboarding,
accounting export (v1 + v2, ZoikoSuite card), Super Admin: rule packs /
review / publish, certification & release, would-have-blocked,
grandfathering, market capabilities, pilot readiness, evidence bundle,
operations health, tenant tax approvals. Flag duplicates (two screens doing
the same job) and orphans (screens with no navigation entry).

## Part 2: Walk every screen as every role (automated + visual)

Using Playwright (or the repo's existing e2e tool) against the local app,
for each screen × each role that can open it:
1. Screenshot at desktop (1440px) and narrow (390px) widths into
   docs/ux/screenshots/<screen>/<role>-<width>.png (synthetic data only;
   keep images small, PNG without optimisation is fine).
2. Record: console errors, failed network calls, 4xx/5xx, layout overflow,
   blank/loading-forever states.
3. Exercise each form: empty submit, invalid values, very long text, wrong
   country/state combos, back/refresh, double-click submit — and capture the
   exact error text shown.
4. Check empty, loading and error states exist for every list/report.
5. Roles that must NOT see a screen: verify the menu item is hidden and a
   direct URL shows a proper "no access" page (not a crash/blank).
6. Automated accessibility (axe) per screen; keyboard-only walk of the main
   forms (tab order, focus visible, Esc closes modals).
Save results as docs/ux/WALKTHROUGH_RESULTS.md (table per screen).

## Part 3: Journey review (does a real tenant manage end to end?)

Walk these journeys as the persona, and write where a non-expert would get
stuck, confused, or could make a costly mistake:
J1 New tenant Org Admin, first time: find tax setup → add seller entity →
   add registration → request activation → choose regime → understand what
   is "pending approval" and who approves it.
J2 Billing Admin: create customer (with tax ID / exemption / SEZ) → product
   with tax class → quote → invoice → see why an invoice is HELD
   (NOT_DETERMINED) and what to do → credit note.
J3 Finance Approver: approvals, liability report, CSV export, failed
   calculations queue.
J4 Super Admin tax_reviewer/tax_publisher: review a draft pack → approve →
   publish with effective date; tenant_tax_approver approving a tenant
   activation; release_signatory using certification screens.
J5 Org Admin: accounting export — download v2 file, understand "not
   connected / not posted / nothing to export".
For each step: clarity of labels, raw codes or internal jargon shown to
users (e.g. NOT_DETERMINED, OUTSIDE_PACK_COVERAGE, enum names, ids),
missing help text, missing "what happens next", irreversible actions
without confirmation, dead ends, inconsistent terms across screens
(e.g. "seller entity" vs "legal entity" vs "company"), date/currency/number
formats, and whether the guides (TENANT_TAX_GUIDE etc.) match what the
screens actually say.

## Part 4: UX gap report

docs/ux/UX_GAP_REPORT.md — one row per issue: ID (UX-001…), screen/route,
role, journey step, what happens, why it's a problem, severity
(P0 = blocks a task or risks a wrong legal/financial action, P1 = confuses
or slows most users, P2 = polish), proposed fix, behaviour change needed
(yes/no), screenshot link. Summary at the top: counts by severity and by
screen, top 10 issues, duplicate/orphan screens, and the list of questions
that need my decision.
Commit Parts 1–4 docs: `docs(ux): screen inventory, walkthrough and UX gap report`.
**Push.**

## Part 5: Fix all P0 and P1 issues that need no behaviour change

Including the seller-entity form:
- Country: searchable dropdown (name shown, ISO-2 stored).
- State/Province: dropdown of that country's subdivisions (name shown,
  correct current ISO 3166-2 code stored — take codes from a maintained
  list/library already in the repo or add a well-known one; never guess);
  free text only where no list exists, with a hint.
- Timezone: dropdown defaulted from the country.
- Same pattern everywhere an address / country / state / timezone is
  entered (registrations, customers, sellers).
General patterns to apply everywhere:
- Friendly field-level error messages (map API validation errors to plain
  text; never show raw pydantic/enum messages).
- Human labels for status/reason codes with a short "what to do" line
  (keep the code visible in a details/tooltip for support).
- Confirmation dialogs for irreversible or legally significant actions
  (issue, publish, approve, revoke, activate) stating the consequence.
- Consistent terminology from TAX_ROLES_GUIDE.md; fix guides where they
  disagree with screens.
- Empty / loading / error states where missing; no-access page for direct
  URLs.
- Accessibility issues found by axe (labels, contrast, focus).
Group commits by screen area; frontend tests for each fix (rendering,
validation message, role visibility). Re-run Part 2 checks for fixed
screens and update the report rows to FIXED with the commit.
**Push after Part 5.**

## Part 6: Refresh and report

Update UX_GAP_REPORT.md statuses, the guides, PROGRESS.md, and add
register rows for any P0/P1 left open. `npm run build`. Push tax/p0-gaps.
No PR.
Final report: screens inventoried (count), duplicates/orphans, issues by
severity found vs fixed, the remaining issues needing a behaviour change
or my decision (numbered), and the top 5 before/after improvements
(screenshot paths). Remind me to check CI.
