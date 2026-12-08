# Tax and payments operations runbook

Status: written 8 Dec 2026 by engineering. Not reviewed by DevOps or Support. Owners below are **roles**, not named people; nobody has been assigned. All thresholds are **provisional — set from real workload baseline**. None is an SLO.

Where to look: Super Admin > **Operations health** (`/super-admin/ops-health`, reliability operator and auditor, read-only, no customer data). A poller can use `GET /api/v1/super-admin/ops-health/alerts` (same roles). The older tax alerts (outbox, heartbeat, circuits, rule-pack integrity, late activation) are in `backend/docs/TAX_MONITORING_RUNBOOK.md` and appear as Attention items.

Per-scope thresholds: defaults live in `backend/app/modules/tax/ops_health.py` (`DEFAULT_THRESHOLDS`). Override per scope with the setting `TAX_OPS_THRESHOLD_OVERRIDES`, for example `{"IN": {"irp_pending_age_minutes": 120}, "ALL": {"webhook_backlog": 50}}`. A bad value is ignored and the default is used.

## Alerts and actions
| Alert (metric) | Scope | Provisional default | First action | Owner role | Severity |
| --- | --- | --- | --- | --- | --- |
| webhook_backlog | ALL | 25 open | Open Webhook Inbox, look at failed / dead-letter / quarantined counts. Quarantined = connected account maps to no tenant: link the account, then replay. | reliability_operator | MEDIUM |
| webhook_oldest_age_minutes | ALL | 30 min | Same page. A single stuck failed event: replay it (needs a fresh authenticator code, audited). Do not replay twice without reading the result. | reliability_operator | HIGH |
| unmatched_items | ALL | 1 open | Open the reconciliation exceptions; acknowledge to take ownership, resolve with a note. Never edit ledger rows to make a number match. | finance operations | HIGH |
| unmatched_oldest_age_hours | ALL | 24 h | As above; escalate the oldest. | finance operations | HIGH |
| quote_error_rate | market | 20 percent, at least 10 quotes in the window | Check the provider circuit and credentials (Provider operations). Quotes fail closed, nothing is taxed at 0 percent. | tax operations | HIGH |
| missing_rule_quotes | market | 1 | A supply had no effective rate or activation. Tax team publishes a rate or the tenant requests an activation. Do not widen coverage to silence it. | zoiko_tax_team | HIGH |
| fx_stale_policies | market | 1 | Load the missing statutory rate (Statutory FX policy). Documents needing it are held, not guessed. | tax operations | MEDIUM |
| irp_pending_age_minutes | IN | 60 min | An e-invoice has an unknown outcome. Run the status check; do not resubmit with a new document identity. | tax operations | HIGH |
| irp_rejected_count | IN | 1 | Correct the pre-issue facts and resubmit the same document identity. | tax operations | MEDIUM |

## Not measured today (shown as "not recorded", never as healthy)
- Provider latency: response times are not stored. Needs a timing column before an alert is meaningful.
- Verification outage: an UNAVAILABLE authority answer is not stored, so an outage cannot be counted.

## Exceptions
Every governed-tax exception carries an owner role, severity (HIGH or MEDIUM), next action and an evidence code (`TaxExceptionService`). Reconciliation exceptions carry an owner (acknowledge) and a resolution note.

## Closing a reconciliation period
**OPEN decision.** The platform has reconciliation *runs* and exceptions but no "period" that is opened or closed, so a block on closing a period with unresolved discrepancies cannot be implemented without a new model and migration. Needed from the owner: define the period, who may close it, and the maker-checker for a documented override. Until then, finance should not treat a period as closed while `unmatched_items` is above zero.

## Kill switch
Suspending a certification scope stops new quotes and issuing for that scope (refusal `CERT_HELD`). Credit notes, debit notes, voids and refunds on existing documents keep working. Resuming does not renumber or reissue anything. Tests: `tests/privacy/test_scope_suspension_r314.py`, `tests/privacy/test_ops_health_task12.py`.

## Escalation
No on-call rota, paging tool or named responder exists in the repository. **OPEN: assign.** Until then alerts surface only on the Operations health page and as Attention items.
