# Finance Approver journeys J1–J8 (16 Dec 2026)

Run locally on synthetic demo data (fresh SQLite, backend :8011, Vite :5183) with the Finance Approver flags on in the test environment only.
Spec: `frontend/e2e/fa-journeys.e2e.js`. Screenshots at 1440 px and 390 px: `docs/ux/screenshots/fa/`.
Result: **9 of 9 pass** for J1–J8 plus axe, and **5 of 5 pass** for the no-Finance-Approver journeys F1–F4 plus axe (`frontend/e2e/fa-fallback.e2e.js`, 14 tests in all; see the table and results below). No axe violations.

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

## No-Finance-Approver journeys (decisions of 16 Dec 2026)

Three synthetic organizations from `frontend/e2e/fa_fallback_fixture.py` (run by `reset-backend.sh`): fb2 two Org Admins, fb1 a sole Org Admin, fb3 an Org Admin plus one Finance Approver.

| # | Journey | Result | Screenshots |
| --- | --- | --- | --- |
| F1 | Two Org Admins, no FA: one creates a credit note (banner shown, their own Approve is off, the server answers 403); the other approves with no self-approval question; the audit has no self-approval mark | Pass | F1-1, F1-2 |
| F2 | Sole Org Admin: the API refuses without confirmation (409 "You are the only admin. Approve your own entry?"); in the UI the confirmation dialog appears, they confirm, and the audit shows SINGLE_USER_SELF_APPROVED | Pass | F2-1, F2-2 |
| F3 | Last FA demoted (through the Users screen) with a credit note pending: the Org Admin gets "Your last Finance Approver was removed", the banner appears, and they approve it | Pass | F3-1, F3-2 |
| F4 | Zoiko's tenant tax approver opens the activation review and sees each registration with "Approved by: ..." (Finance Approver, Another Org Admin, SINGLE_USER_SELF_APPROVED, or no tenant check) | Pass | F4-1 |
| axe | The sole admin's Approvals screen with the banner | Pass, no violations | n/a |

F3 changes a role, so `fa_fallback_fixture.py` restores the roles each time it runs; run it before re-running the spec.

## Not covered by this spec
- The platform tax approver's step 2 of an activation (needs an authenticator code): covered by `tax-flows.e2e.js` scenario 2.
- Held debit notes and tax adjustments: covered by the rules matrix tests (`backend/tests/test_fa_rules_matrix.py`), not the browser.

## Problems the journeys found (all fixed)
1. A Finance Approver could open create and edit pages by typing the URL. They now go to the no-access notice.
2. The FA landed on the dashboard with "Create Invoice". They now land on Approvals.
3. Demoting the last Org Admin returned 500 on a database without entitlement definitions. The last-admin check now runs first.
