# ZoikoSuite integration status (Billing side)

Date: 14 December 2026. Branch `tax/p0-gaps`. Sources INT-001 to INT-004 are **proposed**, not approved. Billing never writes to ZoikoSuite: the only transport selectable outside tests refuses every call. Everything below was tested against a **SYNTHETIC** double, never against the real ZoikoSuite.

## 1. What exists in Billing

| Part | What | Where |
|---|---|---|
| 3 | Read-only `issued_tax_facts` accessor | `tax/issued_tax_facts.py` |
| 5 | Truthful Accounting Export page: connection card, delivery and reconciliation states from the server, "Nothing to export", no "Matched" without read-back | `AccountingExportPage.jsx`, `accounting_export_service.derived_states` |
| 6 | Versioned CSV + JSON package (ZIP) with manifest and SHA-256 per file | `accounting_export_v2.py`, `POST /accounting-export/v2/download` |
| 7 | Stable `effect_id`, canonical `payload_hash`, envelope, conflict quarantine | `zoikosuite/effects.py` |
| 8 | Outbox (flag OFF), state machine, leased worker, binding model, emergency pause, MFA redrive | `zoikosuite/outbox.py`, `transport.py` |
| 9 | SYNTHETIC double, fixtures F01-F12, reconciliation layer 1 (layers 2-3 as interfaces) | `tests/zs_synthetic_suite.py`, `zoikosuite/reconciliation.py` |

## 2. Migrations (chain from `b6d8f0a2c4e7`, all additive, downgrade drops only their own tables)

1. `c8e0a2b4d6f9`: `zs_effects`, `zs_effect_key_map`, `zs_exceptions`
2. `e6b8d0f2a4c7`: `zs_outbox`, `zs_bindings`, `zs_pauses`
3. `f8a0c2e4b6d9`: `zs_recon_runs` (immutable runs)

Round-trip on PostgreSQL runs in CI; locally only SQLite scratch tests ran.

## 3. Flags

| Flag | Default | Effect |
|---|---|---|
| `ZOIKOSUITE_OUTBOX_RECORDING` | OFF | When on, `enqueue_effect` also writes the outbox row in the caller's transaction. It still sends nothing. |

## 4. Gate checklist (G0-G4)

| Gate | State |
|---|---|
| G0 inventory and gap map | Done: `ZS_INTEGRATION_GAP_MAP.md` |
| G1 contract (B01-B12, OP01-OP08, IAM, mapping, privacy) | **BLOCKED**: Suite team, Security, Finance |
| G2 Billing build | Mostly done and tested on the double. **Done 16 Dec 2026:** `enqueue_effect` wired into invoice issue (three paths), credit note issue, debit note issue and cleared or refunded payments (`zoikosuite/recording.py`, ZS-INT-06), same transaction, off unless the rollout flag is on per tenant; the worker job `zoikosuite_outbox_delivery_job` (does nothing unless recording is on, refusing transport only); a read-only ZoikoSuite section on the Exceptions screen with an MFA redrive for blocked or rejected items. Not done: legacy backfill with dry run (ZS-INT-19), UI for bindings and pause. **OPEN decision:** allocation and unallocation have no effect kind in the frozen projection (`proj/1`: invoice, credit note, debit note, payment cleared, payment refunded), so they record nothing; adding one means a new projection version agreed with the Suite team. **Drafted 16 Dec 2026:** `proj/2` with `RECEIPT_ALLOCATED` and `RECEIPT_UNALLOCATED`, behind its own flag `zoikosuite.allocation_effects` (off, per tenant only, needs recording on as well); `proj/1` stays the default and is unchanged. Still OPEN until the Suite team agrees (questions 19-21 in the gap map); partial reductions of an allocation record nothing yet |
| G3 Finance sign-off of F01-F12, settlement feed owner | **BLOCKED**: Finance |
| G4 pilot | Not started |

## 5. INT-004 test IDs

Mapped where a Billing test exists; everything else is OPEN, not claimed.

| ID | Billing test |
|---|---|
| IV (identity / idempotency) | `test_zoikosuite_effects.py` |
| IV (delivery, retry, unknown, pause) | `test_zoikosuite_outbox.py` |
| IV (golden fixtures, reconciliation) | `test_zoikosuite_synthetic.py` |
| UXT (disconnected states, export) | `AccountingExportPage.test.jsx`, `test_accounting_export_v2.py`, `test_accounting_export_r3.py` |
| CT01-CT14 (contract tests) | **OPEN**: need the real contract (B01) |
| Remaining UXT / IV rows | **OPEN** until the Suite team's endpoints exist |

## 6. Asks

**Suite team** (full list in the gap map, section 5): contract freeze B01; real schemas for OP01-OP08; company reference for each binding; rate limits and Retry-After behaviour; how a lost reply is queried; read-back for reconciliation (OP08); sandbox and credentials process.

**Finance**: sign F01-F12 expected journals (currently SYNTHETIC rules, not policy); approve the mapping profile and chart; decide who owns the settlement feed and fee / payout facts.

**Security / Legal**: IAM grant, consent and workload identity; approve the export privacy allowlist and data residency.

## 7. Decisions for the owner

See the final report of 14 December; every item there is also a register row (ZS-INT-12 to ZS-INT-21).
