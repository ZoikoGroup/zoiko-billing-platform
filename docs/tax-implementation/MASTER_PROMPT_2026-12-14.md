# Master prompt: 14 December 2026 — finish core global tax, then ZoikoSuite integration (G0 + Billing-side build)

Save as docs/tax-implementation/MASTER_PROMPT_2026-12-14.md.

Before starting, put the four new ZoikoSuite documents in the repo (Word
files are fine; do not commit anything secret):

    docs/tax-implementation/specs/06_ZB-ZS-INT-001_CTO_Integration_Directive.docx
    docs/tax-implementation/specs/07_ZB-ZS-INT-002_API_Binding_Data_Mapping.docx
    docs/tax-implementation/specs/08_ZB-ZS-INT-003_Frontend_Workflow.docx
    docs/tax-implementation/specs/09_ZB-ZS-INT-004_Verification_Release.docx

(The "_2" copies of Doc 02 and the Engineering Close-out are word-for-word
identical to specs 02 and 05 already in the repo — no change needed.)

Then in a NEW chat paste:

    Read docs/tax-implementation/MASTER_PROMPT_2026-12-14.md,
    MASTER_PROMPT_2026-12-08.md (Rules section), NEXT_MAJOR_TASKS.md,
    OPEN_ROWS_TRIAGE.md and PROGRESS.md fully, then carry out today's
    prompt from start to finish without stopping between parts unless a
    STOP rule says so.

---

## Rules

All Rules from MASTER_PROMPT_2026-12-08.md apply unchanged: tax/p0-gaps
only, never main, never open/merge a PR, localhost DB only, never read
backend/.env, no secrets, targeted tests only (CI is the full run),
PROGRESS.md after each part, STOP rules. Don't touch Stripe files or the
P10/P13 rows. Don't touch old stashes.

Extra rules for today:
- Production now runs Rounds 1–3. Every change must be backward compatible;
  new behaviour that affects existing tenants is behind a flag, default OFF.
- ZoikoSuite: **no Suite writes, anywhere, ever, in this work.** The
  refusing transport (`_RefusingTransport`) stays the only transport that
  can be selected outside tests. Any fake Suite used for testing lives under
  tests/ (or a test-only module), is labelled SYNTHETIC, and cannot be
  configured in production (add a test that proves it).
- Do not invent Suite endpoints, field paths, scopes, limits or
  credentials. Anything the Suite team must supply is recorded as OPEN in
  the binding register (INT-002 B01–B10, OP01–OP08).
- Specs 06–09 are "proposed" documents: where they conflict with an
  existing approved spec or with code already in production, do not
  silently change behaviour — write it up as an ADR question and STOP only
  if it blocks the part you are on.
- Money: exact decimals / minor units only, never floats.

---

# PHASE 1 — Core global tax: finish and verify (do this first)

## Part 0: Sync and status of the 9 December prompt

1. `git fetch origin`; `git merge origin/main` (no rebase; STOP on someone
   else's migration conflicts); `test_alembic_graph.py`.
2. From PROGRESS.md and git log, list which parts of
   MASTER_PROMPT_2026-12-09.md (A decisions 1–6, B evidence bundle, C UK/AU
   pilot readiness, D accessibility) are done, partial or not started.
3. Finish any unfinished part of the 9 December prompt now, exactly as
   written there. Push.

## Part 1: Tax conformance review against Doc 02 and the Close-out (docs)

Walk specs 02 (ZB-TAX-IMP-002, work packages I01–I07 and every page) and
05 (ZB-TAX-CL-001 V2.0, nine decisions, pages 4–11 and the acceptance
suite) section by section against the code on tax/p0-gaps. Write
docs/tax-implementation/TAX_CONFORMANCE_REVIEW.md: for every requirement —
spec ref, CLOSEOUT_REGISTER row (add a row if missing), implementation
evidence (file + test), status, and any place the code differs from the
spec. Pay special attention to: no zero-rate fallback anywhere, immutable
issued snapshot, quote → snapshot lifecycle, statutory FX, India IRP
retrieve-before-retry, credit notes using the original tax basis,
historical replay identical, kill switch keeps corrections/reporting,
"never mark an unpaid invoice as paid".
Commit: `docs(tax): conformance review vs ZB-TAX-IMP-002 and ZB-TAX-CL-001`.

## Part 2: Close the engineering gaps Part 1 found

Implement every gap that engineering can close now (fail-closed,
tenant-scoped, reuse existing modules, flags default OFF where behaviour
changes). Anything needing people/vendors → BLOCKED with the exact input
and owner role. One commit per group. **Push after Part 2.**

## Part 3: Tax data the ZoikoSuite export will need (bridge)

INT-001 §04 and INT-002 §06–07 require the accounting payload to carry the
issued, immutable tax facts — never recalculated. Check that every issued
invoice / credit note / debit note snapshot exposes, per line and per tax
component: stable component id, tax code, jurisdiction, tax treatment
(incl. explicit zero vs not-applicable vs exempt with reason), taxable
base, rate as a fraction, amount, statutory currency and the statutory FX
(rate, direction, date, source), tax point date, service period, original
document reference for credit/debit notes, seller entity, and rounding
rule. Add a read-only internal function `issued_tax_facts(document)` that
returns exactly these from the stored snapshot (no recomputation), with
tests proving it is byte-identical before and after a rule-pack change
(historical replay). Fill gaps in the snapshot only additively; old
documents return the fields they have and mark the rest
NOT_RECORDED (never guessed).
Commit: `feat(tax): issued tax facts accessor for downstream accounting export`.
**Push.** Update CLOSEOUT_REGISTER, ACCEPTANCE_MATRIX, PROGRESS.md.

---

# PHASE 2 — ZoikoSuite integration: G0 and the Billing-side build

Scope today = what INT-001 §07 and INT-004 §02 allow without the Suite
contract: G0 in full, plus the Billing-side pieces of G2 that can be built
and tested against a SYNTHETIC Suite double. The real adapter, real
mapping and any Suite write wait for G1 (Suite team's contract).

## Part 4: Inventory and gap map (docs first — INT-003 §02 "mandatory inventory")

docs/zoikosuite/ZS_INTEGRATION_GAP_MAP.md:
1. UX01–UX10 (INT-003 §02): for each, the current screen/route/component,
   endpoint, permission, and REUSE / EXTEND / CREATE / NOT APPLICABLE with
   reason. No new screen where an existing one can be extended.
2. Source events and identity keys inventory (INT-001 G0): every Billing
   lifecycle event that should produce an accounting effect (invoice
   issued, credit note issued, debit note issued, receipt confirmed,
   allocation/unallocation, refund confirmed, dispute, fee, payout) — where
   it happens in code, what IDs exist, whether it is immutable.
3. The current export vs the directive's "critical refinement" list
   (INT-001 §08): hash-as-identity (today's idempotency key includes the
   content), unconditional revision reposts, per-record response treated as
   reconciliation, unqualified "Matched", TAX_LINE as independent records,
   fixed chunk of 200 — say exactly where each is in the code and how this
   prompt fixes it.
4. Binding register B01–B10 and OP01–OP08 (INT-002): every cell the Suite
   team must supply, marked OPEN, with a numbered questions list for the
   Suite team.
5. New CLOSEOUT_REGISTER rows for the integration (IDs ZS-INT-xxx), each
   mapped to gate G0–G4 and an owner role.
Commit: `docs(zoikosuite): G0 inventory, gap map and binding register`.

## Part 5: G0 — truthful UI and empty-period behaviour (R3-6)

Extend the existing Accounting Export page (no new module):
- Connection card: "ZoikoSuite — Not connected · Connection unavailable"
  while the refusing transport is in place; connect/submit controls
  disabled (not hidden-then-failing); short explanation; file download
  stays available.
- Run and reconciliation states exactly from INT-002 §05: delivery READY /
  QUEUED / SUBMITTED-PENDING / POSTED / DUPLICATE_POSTED / UNKNOWN /
  BLOCKED / REJECTED / CONFLICT; reconciliation NOT_VERIFIED /
  NOTHING_TO_EXPORT / MATCHED_AS_OF / PARTIAL / MISMATCH. An empty period
  shows "Nothing to export" — never "Matched". Destination unreachable =
  "Not verified". "Matched" always shows its as-of time and scope.
- Header context on every view: organization · seller · destination
  (or "none") · environment · data as of.
- Server-derived states only; accessibility per INT-003 §10.
Tests (frontend + API): empty period, refusing transport, no "Matched"
without read-back evidence.
Commit: `feat(zoikosuite): truthful disconnected UI and empty-period states (R3-6)`.

## Part 6: G0 — secure file export v2 (INT-001 decision 10, INT-003 UX10)

- Versioned export: CSV child datasets (documents, lines, tax components,
  allocations) + one JSON + a manifest (schema version, export id, scope,
  seller, period as half-open interval in tenant timezone with UTC
  boundaries, as-of time, row ids, row counts and totals per record type and
  currency, SHA-256 per file, data dictionary reference).
- Tax components embedded under their parent document/line (from Part 3's
  `issued_tax_facts`), not separate independent records.
- Exact decimal strings; UTF-8; spreadsheet formula-injection safe; drafts,
  provisional tax, failed payments and unapproved adjustments excluded.
- Privacy allowlist per field (decision 9): customer reference, and legal
  name / tax ID / address only where the jurisdiction profile requires;
  never card, bank credentials or extra contact data.
- Authenticated, short-lived, audited download; the UI says "Downloaded —
  not posted to ZoikoSuite".
- Keep the old export working (backward compatible) or version it.
Tests: manifest/hash correctness, formula-injection, privacy allowlist,
exclusions, tenant isolation, role refusal.
Commit: `feat(zoikosuite): versioned CSV+JSON export with manifest (decision 10)`.
**Push after Part 6.**

## Part 7: Stable identity, canonical envelope, conflict handling (INT-002 B05–B06)

- `effect_id`: deterministic over source system + tenant + seller + record
  type + immutable economic action id + action role. NO content hash, batch
  id, connection instance or export period in it.
- `payload_hash`: SHA-256 of a frozen canonical projection (decimal
  strings, sorted keys, defined array order, null vs absent rule, schema
  version); transport metadata excluded. Golden canonicalization tests.
- Envelope fields exactly as INT-002 §06 (schemaVersion, eventId,
  eventType, correlationId, causationId, sourceSystem, tenantId,
  sellerEntityId, bindingId, bindingEpoch, sourceType, sourceId, effectId,
  financialRevision, occurredAt, effectiveDate, payloadHash,
  dependencyEffectIds, payload). Tenant/seller never trusted from the body.
- Rules: same effect + same hash → return the original result; same effect
  + different hash → CONFLICT, quarantined to the exceptions queue, never an
  automatic repost; metadata-only changes create no effect; credit/debit
  notes have their own effect ids referencing the original.
- Migration: additive; existing idempotency keys kept for history; a
  mapping from old key → effect_id; safe downgrade.
Commit: `feat(zoikosuite): stable effect identity, canonical envelope, conflict quarantine`.

## Part 8: Transactional outbox, delivery state machine, binding model

- Outbox row written in the SAME database transaction as each eligible
  lifecycle event from Part 4's inventory. Behind flag
  `ZOIKOSUITE_OUTBOX_RECORDING` default OFF (so production is unchanged).
- Worker: leased claims, per-binding rate limit, configurable chunk size
  (no hard-coded 200), persisted attempts with correlation id, bounded
  exponential backoff with jitter + Retry-After, UNKNOWN → status query
  before any retry, no retry for auth/validation/period/conflict, durable
  exception queue (owner, severity, reason), authorized (MFA, audited)
  redrive of eligible items only, dependency ordering (no leapfrog).
  Delivery goes through the transport interface → refusing transport in
  every non-test environment.
- Binding model (INT-002 B02, data only): binding id, environment, tenant,
  seller entity, plane (deny Zoiko commercial plane), suite tenant/company/
  book ids (OPEN until Suite contract), region, grant id/version/status,
  mapping profile id, activation epoch (fences stale jobs), validity,
  approvals. States Not connected / Pending consent / Connected / Degraded /
  Revoked. Activation requires maker-checker AND a non-refusing transport —
  so it is impossible today (test proves it). Revoke/pause freeze new
  submissions and never touch history.
- Emergency pause per binding and globally (audited).
Tests: outbox atomic with the source transaction (rollback = no outbox
row), lease expiry, concurrent workers, crash after send (UNKNOWN path),
429/5xx, CONFLICT, dependency ordering, flag OFF = no rows, cross-tenant.
Commits per sub-part. **Push after Part 8.**

## Part 9: SYNTHETIC Suite double, golden fixtures and independent reconciliation

- Test-only fake implementing logical OP01–OP08 (discover, bind, validate,
  submit, status, evidence read-back, mapping, revoke) with fault
  injection: duplicate, lost response after commit, 429, 5xx, partial batch,
  stale epoch, revoked grant, wrong company. Labelled SYNTHETIC; impossible
  to select outside tests.
- Golden fixtures F01–F12 (INT-004 §04) as tests, marked "Finance
  signature pending": run F01–F07 in order, then duplicates, overlapping
  windows, reconnect to same binding, timeouts and replay — assert one
  effect per economic event, no TAX_LINE journals, source invoices
  unchanged, and the expected closing balances in the fake ledger.
- Reconciliation engine (INT-001 §06, INT-002 B10), layer 1 now: source
  snapshot vs read-back per effect id (missing, unexpected, duplicate,
  wrong company, wrong amount/hash, orphan), exact minor-unit comparison,
  half-open interval + watermark, immutable run records, never an automatic
  balancing plug. Layers 2–3 (journal balance, PSP clearing roll-forward)
  as interfaces + tests on the fake, marked "needs Suite read-back / Stripe
  owner data".
- Show results in the existing exceptions workbench and the run
  history/detail (UX05–UX07): per-item lineage, unknown outcomes, owner,
  severity; no inline editing of financial truth.
Commit: `test(zoikosuite): synthetic Suite double, F01-F12 fixtures, per-effect reconciliation`.

## Part 10: Docs, refresh, push, report

1. docs/zoikosuite/ZS_INTEGRATION_STATUS.md: G0–G4 checklist with evidence
   per item; what is done (Billing side), what waits for the Suite team
   (B01 contract freeze, OP01–OP08 actual schemas, IAM grant, mapping
   ownership, sandbox), Finance (sign F01–F12, mapping approvals,
   settlement feed owner), Security/Legal (privacy allowlist, residency);
   the numbered question list for the Suite team; and the INT-004 test IDs
   (CT/UXT/IV) mapped to our tests or OPEN.
2. Update CLOSEOUT_REGISTER (rows + narrative), ACCEPTANCE_MATRIX,
   NEXT_MAJOR_TASKS (Task 8 status), PROGRESS.md. `npm run build`.
3. Push tax/p0-gaps. Do NOT open a PR.
4. Final report: Phase 1 — 9 Dec leftovers done, conformance review
   totals, gaps closed, register totals before/after; Phase 2 — what each
   part added, migrations in order with downgrade safety, flags and their
   defaults, the Suite-team question list, Finance/Security asks; parts not
   done; numbered decisions for me. Remind me to check CI for the last
   commit.
