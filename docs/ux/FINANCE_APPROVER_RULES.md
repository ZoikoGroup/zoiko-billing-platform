# Finance Approver rules matrix (16 Dec 2026)

Proved by `backend/tests/test_fa_rules_matrix.py` (165 cases, 149 run and 16 skipped where the row has no Finance Approver to act). Each row runs in three tenant set-ups: **(a)** no Finance Approver, **(b)** one, **(c)** two; and, where the row has a flag, in **off / audit / enforce**. Flags are switched on inside the tests only; defaults in code stay off. "Held" means the write waits for the Finance Approver and has no effect yet.

Reading the result column: PASS = the rule holds in all three set-ups and every mode. FIXED = failed on first run or was missing, now fixed (and what changed). DECISION = holds as built, but the outcome needs your decision (listed in the report).

| # | Row | (a) no FA | (b) one FA | (c) two FAs | Report counts (would-hold / would-refuse) | Notification | Audit | Result |
| - | --- | --- | --- | --- | --- | --- | --- | --- |
| R1 | Registrations and legal bases | Today's flow: effective at once, nothing held, nothing counted | Enforce: held (PENDING, not effective); audit: effective + would-hold counted; off: today | Same; both FAs told, never the maker | `tax_registration.checker` hold (audit, only when an FA exists) | Each active FA except the maker on request; the maker on decision, with the reason | Create and approve/reject entries | PASS |
| R2 | Activations (FA, then platform) | Straight to Zoiko's tenant tax approver | Enforce: FA step first; after approval it still waits for Zoiko | Same | `tax_activation.checker` hold | As R1 | Create, FA decision | PASS |
| R3 | Credit notes | Items wait; nobody in the tenant can decide (see R9) | FA approves or rejects (reason required); maker refused | Either FA; the other gets "already decided" | n/a (existing maker-checker, no flag) | As R1 | Existing service entries | PASS (a: DECISION) |
| R4 | Refunds | as R3 | as R3 | as R3 | n/a | As R1 | Existing | PASS |
| R5 | Write-offs | as R3 | as R3 | as R3 | n/a | As R1 | Existing | PASS |
| R6 | Debit notes and tax adjustments | Issued as today in every mode | Enforce: held with no number, issued on approval; audit counts; off: today | Same | `debit_note.approval`, `tax_adjustment.approval` hold | As R1 | Held request + decision | PASS |
| R7 | Export binding and redrive | Done as today | Enforce: both held; audit counts; off: today | Same | `export_setup.approval` hold | As R1 | Held request + decision | PASS |
| R8 | Period close, reopen, discrepancy override | **FIXED**: refused with "Add a Finance Approver first" (it used to wait for nobody) | Org Admin asks, FA approves; maker refused; reopen needs approval; a discrepancy blocks the close until a 20+ character reason and MFA | Same | `tenant_period_close` would-redirect | As R1 | Every step | FIXED |
| R9 | Approval limits (setting change, below-limit items) | Cannot be proposed (needs an FA); nothing skips approval | Org Admin proposes, FA approves, maker refused; below the limit skips approval only in enforce; audit counts would-skip; other currencies unaffected | Same | `approval_threshold.apply` skip | As R1 | Propose and decide | PASS |
| R10 | Role changes | Warning shown to the Org Admin (one admin, no FA) | No warning; picker lists only assignable roles | Same | `org_users.last_admin_guard` (audit counts, enforce refuses demoting the last Org Admin) | n/a | Role change audited | PASS |
| R11 | Self-approval, every type (7 types) | Maker refused | Maker refused | Maker refused | n/a | n/a | n/a | PASS |
| R12 | Creator edits after submission | A pending registration cannot be edited until decided (reject, then propose again); a credit note changed after the FA opened it is refused with "This request changed after you opened it" | same | same | n/a | n/a | n/a | **FIXED**: approvals now carry the version the approver reviewed |
| R13 | Approver leaves while items are pending | Items stay pending, none auto-approved; the Org Admin sees the warning | Remaining FA decides all of them | Same | n/a | n/a | n/a | PASS (a: DECISION) |
| R14 | Approve and reject at the same time | n/a | The second decision is refused: "Someone has already decided this, or it was withdrawn. Refresh the list." (409) | Same | n/a | n/a | n/a | **FIXED**: was a different message per type |
| R15 | Another tenant's items | Never listed; deciding is a 404 | Same | Same | n/a | n/a | n/a | PASS |

## Fixes made while running the matrix

1. Period close and reopen need an active Finance Approver (they waited for nobody).
2. Every approval now carries a `version`; a decision that names a version the request no longer has is refused with 409 `APPROVAL_CHANGED`, and a decided or withdrawn item gives 409 `APPROVAL_NOT_WAITING` with one clear message (other organizations' records stay 404). The Approvals screen sends the version it showed and reloads on a conflict.

## Still open (not a failing rule: needs your decision)

- **No Finance Approver, credit notes / refunds / write-offs:** these maker-checker approvals have always required a Finance Approver, so a tenant without one cannot approve them at all. Registrations and activations keep today's flow. Option: let the Org Admin approve these when the tenant has no Finance Approver and the Org Admin was not the maker.
- **Finance Approver removed while a registration, debit note, adjustment or export change is pending and none remain:** it waits (never auto-approved) until a Finance Approver is added; the Users page warns. Option: let Zoiko's tenant tax approver release them.
