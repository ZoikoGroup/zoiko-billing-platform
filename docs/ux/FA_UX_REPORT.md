# Finance Approver UI/UX report (16 Dec 2026)

Reviewed from the J1–J8 screenshots (1440 px and 390 px) and axe. No horizontal overflow at 390 px; no axe violations.

| # | Sev | Finding | Status |
| --- | --- | --- | --- |
| 1 | P1 | FA landed on the dashboard with "Create Invoice" | Fixed: lands on Approvals |
| 2 | P1 | FA could open create/edit/products/settings pages by URL | Fixed: route guard + no-access notice |
| 3 | P1 | Notice said `You don't have access to "Create"` | Fixed: names the page ("New invoice") |
| 4 | P1 | Maker notice on credit note/refund/write-off showed raw role `billing_admin` | Fixed: shows the role label |
| 5 | P1 | Activation items showed raw codes (`NATIVE_RULEPACK_APPROVED`, `B2B_SERVICES`) | Fixed: plain English |
| 6 | P1 | Credit note/refund/write-off items showed no customer | Fixed: customer name leads the summary |
| 7 | P1 | Approving an item someone else had already decided gave a generic error | Fixed: clear 409 and the list refreshes |
| 8 | P2 | Maker's refund list shows "Rejected" without the reason or next step | Fixed: the list shows the reason and "Next: create a new refund request if it is still needed." |
| 9 | P2 | A credit note stays "Draft" while waiting (the notice explains) | Fixed: shows "Waiting for approval" |

Fixed: 7 of 7 P1 and 2 of 2 P2. Open: none. No P0. No rule changed.
