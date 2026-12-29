# Finance Approver: screen audit (29 December 2026)

What a customer's Finance Approver sees, page by page, and what was changed (items 119 to 130).

**How it was checked.** Signed in as a Finance Approver, with made-up UK data on a local PostgreSQL database, at 1440, 1024 and 390 pixels wide. Every page below was opened at all three widths. No page scrolls sideways.

**What did not change.** Who may do what. Every fix is about what is shown and where it leads. The server still checks every request itself.

Screenshots are in [`screenshots/finance-approver`](screenshots/finance-approver). Each name below has a `-1440`, `-1024` and `-390` version, except 50 to 53 (1440 and 390).

## Result

| Area | Result |
| --- | --- |
| 1. Sign-in and landing | Fixed |
| 2. Sidebar | Fixed |
| 3. Approvals inbox | Fixed |
| 4. Governed tax pages | Fixed |
| 5. Read-only pages | Fixed. Tax totals still hidden: needs an access decision (see the end) |
| 6. Notifications | Fixed |
| 7. Errors and edge cases | Fixed |
| 8. Finance Approver who is also Org Admin | Cannot exist: a customer user has exactly one role |

## 1. Sign-in and landing

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Where they land | "/" could show the general workspace page | Fixed (129): opens Approvals | `01-landing` |
| Header: name, role, organization | The organization name was missing | Fixed (119) | `01-landing` |
| Bell and count | The bell showed no live number | Fixed (119) | `03-bell` |
| Bell on a phone | The panel was cut off on the left, and titles hid the credit note number | Fixed (127) | `03-bell` |
| Profile menu, sign out | Work | OK | `02-profile-menu` |
| Workspace welcome card | Showed the raw role name | Fixed (127): "Finance Approver" | `05-notifications` |

## 2. Sidebar

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Every item opens an allowed page, once | Yes. A test now checks every link | OK (130) | `04-sidebar` |
| The current page is highlighted | Highlighted, but could be half hidden under the edge of the menu | Fixed (119): the menu scrolls to it | `24-registrations` |
| Approvals number | It counted requests the person cannot decide, and stayed old for up to a minute after a decision | Fixed (124): same number as "Waiting for me", updated at once | `10-inbox-waiting` |
| Phone menu | Opens, closes, nothing cut | OK | `04-sidebar` at 390 |
| Opening a page they may not use by its address | Sent to Approvals with a plain message | OK | `06-refused-page` |

## 3. Approvals inbox

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Tabs and counts | Match the list and the sidebar | OK | `10-inbox-waiting`, `14-inbox-requested`, `15-inbox-decided` |
| Phone: chosen tab | "Decided" could be chosen but out of sight | Fixed (123) | `15-inbox-decided` at 390 |
| Phone: filters | Four filter boxes pushed the requests off the screen | Fixed (123): search stays, the rest opens with "More filters" | `10-inbox-waiting` at 390 |
| Review panel | "Tax impact" repeated what the document already says; dates did not follow the seller's country; some read 2026-01-01 | Fixed (126) | `11-inbox-review` |
| Approve and reject | Different windows on different pages | Fixed (123): one window, a reason of at least 10 characters both ways, and the button says what is missing | `12-inbox-approve`, `13-inbox-reject` |
| After a decision | The success message and link could be above the visible part of the page | Fixed (123): the page moves to it | [`fa-approved`](screenshots/credit-note-flow/fa-approved-1440-after.jpg) |
| Every request type | Decided for real: credit note, refund, write-off, debit note, product tax code. Opened and read: activation, period close, approval limit | OK | `15-inbox-decided` |
| Rejecting a write-off from its own page | No Reject button there | Fixed (122) | `45-write-off` |

## 4. Governed tax pages

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Product classification, activations, registrations | Clear, with who decides | OK | `22-classification`, `23-activations`, `24-registrations` |
| Registration dates | "2026-01-01 → open" | Fixed (126): "Valid from 1 Jan 2026" | `24-registrations` |
| Setup steps | Told the approver "You" must do steps only the Org Admin can do, with buttons that were refused | Fixed (125): "Your Org Admin", no buttons | `20-tax-overview` |
| "Set up a country" button | Offered to someone who can only look | Fixed (125): "See country setup" | `21-governed-tax`, `27-country-setup` |
| Standard-rate services warning (item 112) | Covered by its own test, which passes | OK | |

## 5. Read-only pages

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Create, edit, send and settings buttons | Shown on invoices, customers, payments, refunds, write-offs, credits and subscriptions, then refused | Fixed (120): hidden | `30-invoices`, `36-customers`, `40-payments`, `47-subscriptions` |
| Shortcuts and alerts on dashboards | Led to refused pages | Fixed (121) | `07-billing-dashboard`, `38-invoice-dashboard` |
| Credits | Raw status words | Fixed (128): the same words as the credit note page | `34-credits` |
| Refund and write-off totals, and a payment's summary | Amounts without a currency | Fixed (128) | `42-refunds`, `44-write-offs`, `41-payment` |
| Tablet: amounts | Cut to "$3,..." on customer, reports and payment pages; status cut on credit lists | Fixed (128) | `37-customer`, `46-reports`, `41-payment`, `32-credit-notes` at 1024 |
| Tax totals | Asked the server for totals it refuses, and showed an error | Fixed (125): not asked for, and a note says who sees them | `20-tax-overview`, `25-tax-reports` |
| Payout reconciliation | Told them to connect Stripe, which they cannot do | Fixed (130) | `49-payout-reconciliation` |
| Accounting export, tax exceptions | Work | OK | `48-accounting-export`, `26-tax-exceptions` |

## 6. Notifications

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| "Needs your approval" | Opened the inbox, not the request | Fixed (127): opens that request | [`fa-review`](screenshots/credit-note-flow/fa-review-1440-after.jpg) |
| A request that is already decided or withdrawn | Nothing explained it | Fixed (127): says so, with a link to what was decided | [`fa-already-decided`](screenshots/credit-note-flow/fa-already-decided-1440-after.jpg) |
| Product tax codes | The approver was never told | Fixed (127): told like every other request | |
| Notifications page | Tiles led to refused pages | Fixed (127) | `05-notifications` |
| Help page | About creating invoices and settings they cannot open | Fixed (127): about approving | `17-help` |

## 7. Errors and edge cases

| What was checked | What was found | Result | Screenshot |
| --- | --- | --- | --- |
| Someone else decided first | "Someone has already decided this", and the list is refreshed | OK | |
| Approving your own request | Refused, and the page explains that another person must decide | OK | |
| Session ended | The page said "sign in again" but offered no way to | Fixed (129): goes to sign-in, says why, and comes back to the same page | `53-session-ended` |
| Slow connection, no connection | Placeholders, then a plain message with Retry | OK | `51-slow`, `52-no-connection` |
| Long names and large amounts in GBP, AUD and INR | Fit at every width | OK | `50-long-names` |

## 8. Finance Approver who is also Org Admin

A customer user has exactly one role, so nobody can hold both. The nearest case is an organization with no Finance Approver: the Org Admin then decides, in the same inbox and with the same rules. Nothing to fix.

## Items

| Item | Fix |
| --- | --- |
| 119 | Header shows the organization and a live bell; the menu keeps the current page in view |
| 120 | Buttons that change something are shown only to people who may change it |
| 121 | Dashboard shortcuts and alerts lead only to pages the person may open |
| 122 | A write-off can be rejected from its own page |
| 123 | One approve/reject window; phone inbox shows requests first; messages stay in view |
| 124 | The sidebar number is the "Waiting for me" number, updated after each decision |
| 125 | Tax setup and totals pages say who acts, with no refused buttons or calls |
| 126 | Plain dates and tax words in the review panel, finance controls and registrations |
| 127 | Notices open their own request; notifications and help fit an approver |
| 128 | Credits use plain words; amounts carry their currency and are never cut |
| 129 | Landing opens Approvals; an ended session goes to sign-in and back |
| 130 | No Stripe setup link for an approver; a test covers every sidebar link |

Buttons are now also hidden for auditors, because the same rule decides it: they were refused before.

## Needs a decision

**May a Finance Approver see the organization's tax totals?** The server refuses `/billing/tax-rates/summary` and its trend to this role, so the totals are hidden with a note. Showing them is an access rule change, so it was not made.
