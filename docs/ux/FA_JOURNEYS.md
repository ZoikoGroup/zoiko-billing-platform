# Finance Approver journeys J1–J8 (16 Dec 2026)

Run locally on synthetic demo data (fresh SQLite, backend :8011, Vite :5183) with the Finance Approver flags on in the test environment only.
Spec: `frontend/e2e/fa-journeys.e2e.js`. Screenshots at 1440 px and 390 px: `docs/ux/screenshots/fa/`.
Result: **9 of 9 pass** (J1–J8 and an axe accessibility check; no axe violations on Approvals and Finance controls).

| # | Journey | Result | Screenshots |
| --- | --- | --- | --- |
| J1 | Org Admin invites a Finance Approver; the FA sees only their menu and lands on Approvals | Pass | J1-1…J1-3 |
| J2 | Registration: Org Admin proposes, FA rejects with a reason, Org Admin resubmits, FA approves | Pass | J2-1…J2-4 |
| J3 | Credit note: Billing Admin creates, FA approves (the maker sees why it waits) | Pass | J3-1, J3-2 |
| J4 | Refund: Billing Admin requests, FA rejects, Billing Admin is told | Pass | J4-1, J4-2 |
| J5 | Period close: Org Admin asks, FA approves, a document is moved to the next open day and shows the original date, reopen | Pass | J5-1…J5-5 |
| J6 | Approval limit: proposed, approved; small credit note needs no approval, large one does | Pass | J6-1, J6-2 |
| J7 | FA refused outside their role by URL and through the assistant (403) | Pass | J7-1 |
| J8 | The last Org Admin cannot be demoted (403) | Pass | J8-1 |

## Not covered by this spec
- The platform tax approver's step 2 of an activation (needs an authenticator code): covered by `tax-flows.e2e.js` scenario 2.
- Held debit notes and tax adjustments: covered by the rules matrix tests (`backend/tests/test_fa_rules_matrix.py`), not the browser.

## Problems the journeys found (all fixed)
1. A Finance Approver could open create and edit pages by typing the URL. They now go to the no-access notice.
2. The FA landed on the dashboard with "Create Invoice". They now land on Approvals.
3. Demoting the last Org Admin returned 500 on a database without entitlement definitions. The last-admin check now runs first.
