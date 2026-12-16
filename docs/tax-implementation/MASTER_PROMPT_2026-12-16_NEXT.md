# Master prompt: 16–17 December 2026 — rollout controls, ZoikoSuite wiring, tenant migration to governed tax

(Condensed from the prompt pasted on 16 Dec 2026. Rules: all Rules from MASTER_PROMPT_2026-12-08.md and, for ZoikoSuite,
MASTER_PROMPT_2026-12-14.md: tax/p0-gaps only, never main, no PR, localhost + synthetic data, never read backend/.env, no
secrets, targeted tests only, PROGRESS.md after each part, no Suite writes, refusing transport only, flags default OFF,
nothing about deploy/hotfix. Everything new that changes behaviour for existing tenants is OFF by default; no tax result
may change for existing tenants. STOP on someone else's migration conflict.)

## Part 0: Sync and leftovers
git fetch/merge origin/main; test_alembic_graph.py. Check UX decisions 1-9 of 15 Dec (Billing Admin Stripe menu, legacy tax
label, 200 not-applicable for e-invoice/operations, capability list, Tax governance tab groups, registration country+state
with backfill, seller entity dropdowns, extra seed + contrast re-check, re-walk) and finish anything not done. Push.

## Part 1: Rollout control console
1. Database flag registry: every role/approval/period/threshold/certification/ZoikoSuite flag with allowed modes and default
   (code default still OFF; environment value still works as the global fallback).
2. Per-tenant overrides: global mode + optional per-tenant mode.
3. Super Admin "Rollout controls": platform_administrator changes; release_signatory and auditor read-only; mode per flag and
   per tenant with would-refuse/would-hold counts; change with a reason, MFA, audited; a second person confirms a move to
   enforce (maker-checker); one-click "back to audit" for emergencies (no second person to loosen).
4. Effective without restart (short TTL cache).
Tests: resolution order (tenant override > global DB > env > code default), maker-checker on enforce, emergency rollback,
audit, role refusals, no behaviour change when nothing is set.
Commit: feat(rollout): database flag registry, per-tenant overrides, Super Admin rollout console. Push.

## Part 2: ZoikoSuite outbox wiring (still no Suite writes)
1. Check the four ZoikoSuite specs are committed (specs 06-09).
2. ZS-INT-06: call enqueue_effect from invoice issued, credit note issued, debit note issued, receipt confirmed,
   allocation/unallocation, same transaction, only when ZOIKOSUITE_OUTBOX_RECORDING is on (per tenant via Part 1). Tests: off =
   zero rows; on = exactly one effect per economic event; rollback = no row; drafts/failed payments/metadata edits = no effect;
   notes reference the original.
3. Scheduler job for the delivery worker, disabled unless the flag is on; refusing transport only.
4. Exceptions screen: ZoikoSuite quarantine items (read-only; owner, severity, reason, links; MFA redrive for eligible only).
5. Update ZS_INTEGRATION_STATUS.md and the register. Commit per sub-part. Push.

## Part 3: Legacy -> Governed tax migration for a tenant (pilot enabler)
Using LEGACY_TAX_PHASE_OUT.md and the existing regime screen (no new module): readiness checklist with fix links; dry run
(last N invoices and upcoming renewals, governed vs legacy, nothing saved, differences and NOT_DETERMINED listed); switch with
an effective date (Org Admin requests, Finance Approver or fallback approves, platform tenant_tax_approver confirms; earlier
documents untouched; earlier drafts re-quoted on finalize; renewals after it governed); rollback before any governed document
is issued, documented manual process after; behind flag TENANT_REGIME_MIGRATION (default off). Tests: readiness, dry run
changes nothing, effective-date boundary, drafts re-quoted, renewals, rollback window, permissions, cross-tenant.
Commit: feat(tax): tenant legacy-to-governed migration with readiness and dry run.

## Part 4: Payments, refunds and subscriptions UX walk
Extend the synthetic seed (payments, refunds, disputes, subscriptions, renewals); walk as every tenant role at 1440 and 390px;
fix P0/P1 that need no behaviour change (no Stripe internals). Add rows to UX_GAP_REPORT.md.

## Part 5: Refresh and report
Guides (FA_FLAGS_SUPER_ADMIN.md becomes "how to use the Rollout controls screen"; LEGACY_TAX_PHASE_OUT.md with the new
steps), register, PROGRESS.md, npm run build, push tax/p0-gaps, no PR. Final report: leftovers finished, rollout console (who
can do what), outbox wiring result, migration flow result, payments UX issues found vs fixed, migrations in order with
downgrade safety, flags added (all OFF), decisions for me. Remind me to check CI.
