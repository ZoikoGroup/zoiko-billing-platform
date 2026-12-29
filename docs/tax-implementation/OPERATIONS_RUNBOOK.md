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
| provider_latency_p95_ms | ALL | 5000 ms, at least 10 calls | Slowest provider p95 over the window. Check the provider's status page and the circuit; quotes fail closed when it errors. | tax operations | MEDIUM |
| verification_unavailable_rate | GB, AU, EU | 50 percent, at least 5 lookups | An authority lookup service (HMRC, ABN Lookup, VIES) is failing. Nothing is verified or erased during an outage; buyers stay unverified. | tax operations | MEDIUM |
| fx_stale_policies | market | 1 | Load the missing statutory rate (Statutory FX policy). Documents needing it are held, not guessed. | tax operations | MEDIUM |
| irp_pending_age_minutes | IN | 60 min | An e-invoice has an unknown outcome. Run the status check; do not resubmit with a new document identity. | tax operations | HIGH |
| irp_rejected_count | IN | 1 | Correct the pre-issue facts and resubmit the same document identity. | tax operations | MEDIUM |

## Not measured today
Nothing. Provider latency is stored per call (`tax_provider_call_samples`, 14 days) and verification outage is counted from the stored UNAVAILABLE attempts. An earlier version of this runbook said verification outages were not stored; that was wrong (UNAVAILABLE attempts are recorded). `not_recorded` in the payload lists any metric that cannot be measured and is empty today.

## Exceptions
Every governed-tax exception carries an owner role, severity (HIGH or MEDIUM), next action and an evidence code (`TaxExceptionService`). Reconciliation exceptions carry an owner (acknowledge) and a resolution note.

## Closing a reconciliation period
Built (Task 12, spec 05). `POST /api/super-admin/reconciliation-periods/{org_id}/close` with a period start and end. A period whose organization has unresolved reconciliation exceptions (from runs started inside the period) stays **blocked**: nothing closes by default. Resolve the items and ask again, or a **second authorised user** (platform administrator, not the person who asked) records an override at `.../{period_id}/override` with a documented reason (at least 20 characters) and a current authenticator code. The override is audited (`recon_period_override`) and the row keeps who asked, who overrode, why, and how many items were open. A closed period cannot be closed or overridden again.
**Still OPEN, for Finance:** the business policy: which items may ever be overridden, who the second approver should be, and whether a period can be reopened. The mechanism is in place; the policy is not decided.

## Kill switch
Suspending a certification scope stops new quotes and issuing for that scope (refusal `CERT_HELD`). Credit notes, debit notes, voids and refunds on existing documents keep working. Resuming does not renumber or reissue anything. Tests: `tests/privacy/test_scope_suspension_r314.py`, `tests/privacy/test_ops_health_task12.py`.

## Stored India e-invoice data (migration `f4c8e2b6a0d3`)

`einvoice_records.payload_json`, `signed_invoice` and `signed_qr` are encrypted at rest with the tax identifier key.

- **Deploy:** `alembic upgrade head` encrypts existing rows. In production it stops with an error, and changes nothing, if a tax identifier key is missing or if any value would be left unencrypted. The app still reads plain rows during the switch.
- **Check:** `SELECT count(*) FROM einvoice_records WHERE payload_json NOT LIKE 'enc:v1:%'` returns 0.
- **Going back:** the previous version of the app cannot read these values. With the same keys in place, stop the backend and the worker, run `alembic downgrade e3b7d1a9f4c6`, then put the old code back and start them. A wrong key stops the downgrade before anything is written.
- **`EINVOICE_PAYLOAD_UNREADABLE`:** the stored form cannot be decrypted, so nothing is sent. Check that the current or previous key is the one that encrypted it. Do not edit the row.
- **`EINVOICE_QR_UNREADABLE`:** the signed QR code cannot be read, so the PDF is held and the document is not emailed. The backend log names the record ("PDF held"). Same key check as above.

### Changing the tax identifier encryption key

This key also protects GSTINs, ABNs, VAT numbers and customer tax numbers. Rehearse on staging and take a database backup first.

1. Create the new key on a trusted machine and store it in the vault with a second backup. Keep the old one there too. Never put a key in chat, logs or documents.
2. Replace the GitHub secret `TAX_IDENTIFIER_ENCRYPTION_KEY` and deploy. The production deploy keeps the old key as `TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS`. New values use the new key; old values are read with the old one.
3. Run `python -m scripts.find_undecryptable_tax_identifiers --database-url <url>`. It must report no unreadable rows.
4. **Do not remove the previous key.** Nothing re-encrypts old rows yet, and stored e-invoice forms are never rewritten, so without it they cannot be read. For the same reason a second change is refused by the deploy until a re-encryption job exists (GAP_MAP.md, IN-GAP-12).

The lookup hash key is separate: see "R2-7 / R3-10: identifier key rotation" in FINAL_REPORT.md.

## Before switching on `india_einvoice_inv01_v12`

The flag is OFF by default. Do these steps in order, before it is switched on for any organization (Tax Lead, 29 Dec 2026).

1. **The official test portal must accept a version 1.2 form,** using sample data only. No connection to it exists yet, so this step cannot be done today.
   - It accepts only 1.1: set `INDIA_EINVOICE_SCHEMA_VERSION=1.1` and test again. The code does not change.
   - Also send a form without the customer's PIN code. If it is rejected, tell engineering: the recommendation becomes a block.
2. **Record the result** (date, version, who tested, the portal's answer) under IN-GAP-09 in `GAP_MAP.md`. The Tax Lead confirms it.
3. **Switch it on** for one organization in Super Admin, Rollout controls. A second platform administrator confirms.

This does not send anything. `IRP_LIVE_ENABLED` is a separate switch and stays off until NIC or GSTN confirms the version in writing.

## Escalation
No on-call rota, paging tool or named responder exists in the repository. **OPEN: assign.** Until then alerts surface only on the Operations health page and as Attention items.
