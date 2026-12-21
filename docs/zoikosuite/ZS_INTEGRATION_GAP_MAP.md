# ZoikoSuite integration: G0 inventory, gap map and binding register

Date: 14 December 2026. Branch `tax/p0-gaps`. Sources: ZB-ZS-INT-001 (CTO directive), INT-002 (API binding and data mapping), INT-003 (frontend workflow), INT-004 (verification and release). These four documents are **proposed**; nothing here is approved or signed, and no Suite endpoint, field path, scope, limit or credential is invented. Every cell that only the Suite team can fill is OPEN.

Hard rule for this whole work: **no ZoikoSuite write, anywhere, ever.** `_RefusingTransport` (`accounting_export_contract.py`) stays the only transport that can be selected outside tests.

## 1. UX01–UX10 inventory (INT-003 §02)

Current surface in Billing: one page, `frontend/src/modules/organization-admin/AccountingExportPage.jsx`, route `/organization-admin/accounting-export` (sidebar "Accounting Export"), backend `backend/app/modules/billing/routers/accounting_export_router.py` (prefix `/accounting-export`, permission `get_current_billing_admin`, caller's own organization only). No screen, screenshot or Figma node was available to this review; the repository is the evidence.

| ID | Surface | Current screen / route / component | Endpoint | Permission | Decision | Reason |
|---|---|---|---|---|---|---|
| UX01 | Billing Accounting Export | AccountingExportPage.jsx, `/organization-admin/accounting-export` | `GET /accounting-export/targets`, `POST /batches`, `GET /batches` | billing admin | **EXTEND** (Part 5) | Page exists. It shows target availability and a per-batch "Matched / Differences" text; it needs the connection card, the INT-002 §05 states, scope header and "Nothing to export" |
| UX02 | Billing connect wizard | none | none | none | **CREATE later (pilot)**, nothing built today | Cannot work until Suite grant flow exists (G1). Today the card says Not connected and the control is disabled. Extend this page, not a new module |
| UX03 | Suite approval and mapping | Suite console (not in this repository) | none in Billing | Suite finance maker / checker | **NOT APPLICABLE to Billing** | Suite owns the chart and mapping; Billing only stores a binding's mapping profile id and shows status |
| UX04 | Billing run composer | The period form on AccountingExportPage | `POST /batches` | billing admin | **EXTEND** (Parts 5–6) | Add preview counts, pinned scope, capability validation; period limit stays 366 days |
| UX05 | Run history / detail | Batch table on AccountingExportPage; `GET /batches/{id}` | batches | billing admin | **EXTEND** (Parts 5, 9) | Add independent delivery state per record, per-item lineage, unknown outcomes |
| UX06 | Shared reconciliation view | Reconciliation block of batch detail | `GET /batches/{id}` | billing admin | **EXTEND** (Parts 5, 9) | States NOT_VERIFIED / NOTHING_TO_EXPORT / MATCHED_AS_OF / PARTIAL / MISMATCH; "Matched" always with as-of time and scope |
| UX07 | Exception queue | Tax Exceptions screen (`TaxExceptionService`) and Super Admin exception workbench exist; no accounting-export exceptions | `/api/v1/tax/exceptions` | billing admin | **EXTEND** (Part 9) | Reuse the queue; add integration exception kinds with owner and severity |
| UX08 | Connection lifecycle | none | none | none | **CREATE later (pilot)**; data model only today (Part 8) | Pause / revoke / history need a binding; emergency pause is built as an audited control |
| UX09 | Automation settings | none | none | none | **CREATE later** | Capability-gated; the outbox is behind `ZOIKOSUITE_OUTBOX_RECORDING` (default OFF) |
| UX10 | File download | "Download JSON" button, `POST /accounting-export/download` (JSON only, no manifest, no CSV) | download | billing admin | **EXTEND** (Part 6) | Versioned CSV + JSON + manifest, "Downloaded — not posted to ZoikoSuite" |

## 2. Source events and identity keys (INT-001 G0)

Which Billing lifecycle events should produce an accounting effect, where each happens in code, and what ID exists.

| Event | Where it happens | Stable immutable ID today | Immutable once issued? | Note |
|---|---|---|---|---|
| Invoice issued | `billing/routers/invoice_router.py::commit_invoice` → `InvoiceService.finalize_invoice`; governed path `tax/issuance_gate.py` | `invoices.id`, `invoice_number`, governed numbering (`numbering_series_code`, `numbering_period_key`, `numbering_sequence`) | Yes for governed (tax snapshot frozen; see CONF-IMMUTABLE). Header fields on legacy invoices are not guarded | effect action id = invoice id, role `ISSUE` |
| Credit note issued | `tax/governed_credit_service.py::create`; legacy `CreditNoteService` | `credit_notes.id`, `credit_note_number` | Governed: yes (tax lines frozen) | effect id is its own, references the original invoice |
| Debit note issued | `tax/governed_debit_service.py::create` | `debit_notes.id`, `debit_note_number` | Governed: yes | own effect id, references original |
| Receipt confirmed | `stripe_service._handle_checkout_session_completed`, `_handle_payment_intent_succeeded`, `_handle_invoice_paid`; manual `PaymentService.record_payment` | `payments.id`, `payment_number`, `stripe_payment_intent_id` | Payment rows can change status | only a CLEARED payment is eligible; authorization is not a receipt |
| Allocation / unallocation | `PaymentService.allocate_payment`, `deallocate_payment` | `payment_allocations.id` | allocation rows are append / reversed | needs its own effect; depends on receipt and invoice effects |
| Refund confirmed | `RefundService.complete_refund`; `stripe_service._handle_refund_created/_updated`, `_handle_charge_refunded` | `refunds.id`, Stripe refund id | status moves | cash movement, distinct from a credit note |
| Dispute | `stripe_service._handle_dispute_event`; `billing/models.py::Dispute` | `disputes.id`, Stripe dispute id | status moves | post financial movements only (open, win, loss), not every status change |
| Processor fee | `Payment.gateway_fee`, `net_amount`; Stripe balance transactions | no separate fee id today | no | **gap**: no fee row with the provider balance-transaction id. Owner: Stripe owner / Payments |
| Payout | `stripe_service._handle_payout_paid/_failed`; `StripePayoutRecon` (`stripe_reconciliation_models.py`) | Stripe payout id | recon row | constituent balance transactions are not stored; owner: Stripe owner |

Identity today: the export idempotency key is `SHA-256(organization | target | record type | record id | content)`; batch key is `SHA-256(org | target | start | end)`.

## 3. Current export against the directive's "critical refinement" list (INT-001 §08)

| # | Refinement | Where it is today | Fixed by |
|---|---|---|---|
| 1 | Hash is not identity | `accounting_export_service.idempotency_key()` hashes the content into the key | Part 7: `effect_id` over source system, tenant, seller, type, economic action id and role; `payload_hash` separate. Old keys kept for history and mapped to the new effect id |
| 2 | No unconditional revision reposts | `run()` sends a changed record as a new revision naming `supersedes_key` | Part 7: same effect + same hash returns the original result; same effect + different hash is CONFLICT, quarantined, never an automatic repost; metadata-only changes create no effect |
| 3 | A per-record sink reply is not reconciliation | `_reconcile()` compares Billing candidates with `AccountingExportRecord` rows marked SENT, i.e. with what the sink answered | Part 9: reconciliation compares the source snapshot with independent read-back per effect id (OP06). Until a read-back exists the state is NOT_VERIFIED |
| 4 | No unqualified "Matched" | `batch.reconciled` is shown as "Matched" on the page (line 128 of AccountingExportPage.jsx) and an empty local run reads as success | Part 5: MATCHED_AS_OF with as-of time and scope, only with read-back evidence; empty period is NOTHING_TO_EXPORT; unreachable target is NOT_VERIFIED |
| 5 | Tax lines are components, not independent records | `_candidates()` emits `tax_component`, `credit_note_tax_line` and `debit_note_tax_line` as separate records (maps to TAX_LINE) | Part 6: components embedded under their parent document and line (from `issued_tax_facts`). Old record types kept for the old export |
| 6 | No fixed chunk of 200 | `CHUNK = 200` in `accounting_export_service.py` | Part 8: configurable per binding (`ZOIKOSUITE_BATCH_SIZE`), agreed limit is OPEN (B04) |

## 4. Binding register (INT-002). All cells OPEN unless stated

| Ref | What | Owner | Status | Evidence needed |
|---|---|---|---|---|
| B01 | Contract freeze: Suite repository commit, OpenAPI, event schemas, sandbox, capability matrix, SHA-256 digests | Suite API lead + Integration | **OPEN** | signed contract package |
| B02 | Binding model (tenant + seller + environment → one company/book; region; grant id/version; mapping profile; activation epoch; approvals) | Suite + Product + Finance | Billing side **built as data only** (Part 8); Suite ids OPEN | company/book ids from the Suite directory |
| B03 | Logical operations OP01–OP08 | Suite API lead | **OPEN** (each cell below) | method, path, operationId, scope, schemas, limits, errors |
| B04 | Errors and per-item response (RFC 9457), item and byte limits, concurrency | Suite API lead | **OPEN** | real codes and limits |
| B05 | Stable identity (`effect_id`, `payload_hash`) | Billing + Integration | **Built** (Part 7); the Suite must adopt it | destination uniqueness on `effectId` |
| B06 | Canonical envelope | Billing + Integration | **Built** (Part 7) as a proposed model; serialization into the Suite's contract waits for G1 | actual Suite schema paths |
| B07 | Document and tax mapping (seven record types into atomic documents) | Billing + Finance | Billing side **built** (Parts 3, 6, 7); Suite paths OPEN | target paths per worksheet row |
| B08 | Payments, allocations, settlements; one authoritative feed per provider/account | Finance + Payments | **OPEN** (fee and payout facts not fully stored, see §2) | Finance designates Billing or ZoikoPay |
| B09 | Ledger mapping, FX and periods | Finance + Suite kernel | **OPEN** | approved account rules, supported markets and currencies |
| B10 | Independent reconciliation (OP06 read-back) | Finance + Suite kernel | Billing engine **built against the SYNTHETIC double** (Part 9); real read-back OPEN | ledger-backed read-back |
| B11 | Contract certification CT01–CT14 | QA | partly mapped to our tests (see ZS_INTEGRATION_STATUS.md) | sandbox results |
| B12 | Sign-offs | Founder/CTO, Finance, Security, Legal, QA, SRE | **OPEN** | named approvers (none invented) |

Operations (INT-002 §04), logical only. Every cell is OPEN until the Suite attaches the real contract:

| Op | Meaning | Method / path / operationId | Scope | Request / response schema | Idempotency scope | Limits | Errors | Fixture |
|---|---|---|---|---|---|---|---|---|
| OP01 | Discover companies, books, capabilities | OPEN | OPEN | OPEN | n/a | OPEN | OPEN | OPEN |
| OP02 | Bind seller to company/book (dual authorization) | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN |
| OP03 | Validate / dry run | OPEN | OPEN | OPEN | n/a | OPEN | OPEN | OPEN |
| OP04 | Submit financial events | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN |
| OP05 | Status by effect id | OPEN | OPEN | OPEN | n/a | OPEN | OPEN | OPEN |
| OP06 | Evidence / read-back with watermark | OPEN | OPEN | OPEN | n/a | OPEN | OPEN | OPEN |
| OP07 | Mapping read / authorized command | OPEN | OPEN | OPEN | n/a | OPEN | OPEN | OPEN |
| OP08 | Revoke / fence | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN | OPEN |

## 5. Numbered questions for the Suite team

1. B01: which repository commit and OpenAPI / event-schema versions are the contract? Please attach their SHA-256 digests and a sandbox URL.
2. Do the existing ZS-API-001 / ZS-EVENT-001 / ZS-SVC-T-001 controls already define OP01–OP08? If so, give the exact operation ids, methods and paths. If not, which operations will you build?
3. What are the real IAM scope names for company discovery, import, status read, evidence read, mapping read / manage and grant revoke?
4. Which grant flow do you use (delegated tenant grant, OAuth with PKCE, workload identity, mTLS)? What are token lifetime and audience?
5. How does one Billing tenant plus seller entity map to a Suite company and book? How are multiple sellers per tenant and company remap handled? Please give the identifiers (company id, book id) and their format.
6. Does the destination enforce uniqueness on `effectId`, and what does it return for a duplicate of a pending effect, of a posted effect, and for the same effect with a different `payloadHash`?
7. What are the item and byte limits per request, the per-company rate limits, and the `Retry-After` behaviour? (Billing no longer assumes 200 per chunk.)
8. What is the status model and the callback story: signed callbacks (algorithm, replay protection) or polling only?
9. What does OP06 read-back return (journal ids, posting date, policy and mapping version, amounts per effect, paging and watermark semantics)? Can it return entries Billing did not send (unexpected postings)?
10. How are closed periods handled: block, or post to an open period with the original date kept? What is the error code?
11. How does the Suite avoid side effects on externally issued documents (no invoice email, no tax recalculation, no payment capture, no e-invoice submission, no renumbering)?
12. Who owns the chart of accounts mapping profile, the party (customer) mapping and its approval, and where does Billing read the status?
13. Which currencies, exponents (0 / 2 / 3 decimals), FX direction and rate sources does the kernel support?
14. Which payment lifecycle families will you post from Billing, and which from ZoikoPay or the bank feed (single feed owner per provider account)?
15. Data residency and processing: which regions are approved for which tenants?
16. Revocation: what is the fence semantics for in-flight submissions, and how is the status of committed journals preserved?
17. Which sandbox fixtures and expected journals will Finance sign (F01–F12)?
18. Do you accept the proposed canonical envelope and effect-id rules (INT-002 §05–06), or what changes?
19. B08 allocation (draft, 16 Dec 2026): Billing has drafted projection `proj/2` with two new effects, `RECEIPT_ALLOCATED` (event `billing.receipt.allocated.v1`) and `RECEIPT_UNALLOCATED` (`billing.receipt.unallocated.v1`), each with fields currency, allocation_date, amount, payment_id, invoice_id, seller_entity_id. They are recorded only when the tenant flag `zoikosuite.allocation_effects` is on (off by default; `proj/1` stays the frozen default). Do you accept these two effects and fields, or what changes?
20. Do you want allocation as its own effect at all, or as a field of the receipt effect? Does an allocation depend on the receipt effect and the invoice effect being posted first (`dependencyEffectIds`)?
21. A refund can reduce an allocation without removing it. Billing records nothing for a partial reduction yet. Should each reduction be its own `RECEIPT_UNALLOCATED` effect (needs a unique source id per reduction), or a new financial revision of the allocation effect?

## 6. New register rows (IDs ZS-INT-xxx), added to CLOSEOUT_REGISTER

| ID | Gate | Requirement | Owner role | Status |
|---|---|---|---|---|
| ZS-INT-01 | G0 | Truthful disconnected UI (UX01) | Engineering lead | TESTED (Part 5) |
| ZS-INT-02 | G0 | Empty period shows Nothing to export; no Matched without read-back | Engineering lead | TESTED (Part 5) |
| ZS-INT-03 | G0 | Secure versioned CSV + JSON export with manifest (decision 10, UX10) | Engineering lead | TESTED (Part 6) |
| ZS-INT-04 | G0 | `issued_tax_facts` accessor; tax components embedded under their document | Engineering lead | TESTED |
| ZS-INT-05 | G2 | Stable `effect_id`, canonical `payload_hash`, envelope, CONFLICT quarantine (B05–B06) | Engineering lead | TESTED (Part 7) |
| ZS-INT-06 | G2 | Transactional outbox behind `ZOIKOSUITE_OUTBOX_RECORDING` (default OFF). The recording function and flag exist; it is not yet called from the issuing code paths | Engineering lead | IN_PROGRESS (Part 8) |
| ZS-INT-07 | G2 | Delivery state machine, leased worker, backoff, exception queue, redrive | Engineering lead | TESTED (Part 8) |
| ZS-INT-08 | G2 | Binding model and emergency pause (B02), activation impossible while the transport refuses | Engineering lead | TESTED (Part 8) |
| ZS-INT-09 | G2 | SYNTHETIC Suite double, F01–F12 fixtures ("Finance signature pending") | QA lead | TESTED (Part 9) |
| ZS-INT-10 | G2 | Per-effect reconciliation, layer 1 (B10) | Engineering lead | TESTED against the double |
| ZS-INT-11 | G2 | Reconciliation layers 2–3 as interfaces and tests on the double | Engineering lead | TESTED on the double; real data BLOCKED |
| ZS-INT-12 | G1 | B01 contract freeze | Suite API lead + Integration | BLOCKED |
| ZS-INT-13 | G1 | OP01–OP08 real schemas | Suite API lead | BLOCKED |
| ZS-INT-14 | G1 | IAM grant, consent, workload identity | Security / IAM | BLOCKED |
| ZS-INT-15 | G1 | Mapping profile ownership, chart, party mapping approval | Finance + Suite kernel | BLOCKED |
| ZS-INT-16 | G3 | Finance signature on F01–F12 expected journals | Finance | BLOCKED |
| ZS-INT-17 | G3 | Settlement feed owner (Billing or ZoikoPay) and fee / payout fact storage | Finance + Payments (Stripe owner) | BLOCKED |
| ZS-INT-18 | G1 | Privacy allowlist and residency approval | Security / Legal | BLOCKED |
| ZS-INT-19 | G2 | Legacy export migration: old-key map table and registry exist; backfill job, dry run and quarantine of earlier receipts are not built | Engineering lead | IN_PROGRESS (Part 7) |
| ZS-INT-20 | G4 | Pilot allowlist, per-binding flags, SLO baseline, rollback drill | CTO + Release | BLOCKED |
| ZS-INT-21 | G1 | Connect wizard and Suite mapping console (UX02, UX03, UX08) | Product + Suite frontend | BLOCKED |
