# Adding a Finance Approver

**What it is.** The Finance Approver is a person in your own organization who checks money-affecting and tax-affecting changes that someone else has asked for. They approve or reject; they do not create invoices, customers, products or tax setup, and cannot change users, roles or organization settings.

**How to add one.** Organization Admin: Users > Invite User (or edit an existing user) > Role: Finance Approver. The role list explains each role. Until you have an active Finance Approver, the Users page shows: "Approvals will go to Zoiko until you add a Finance Approver."

**What they approve.** Open **Approvals** in the left menu (a number shows what is waiting).

| Tab | Items |
| --- | --- |
| Tax registrations & activations | A new or changed tax registration, or switching a jurisdiction on. Zoiko's tax approver still gives the final approval to an activation. |
| Credit notes, refunds & write-offs | Each is approved by someone other than the person who made it. |
| Debit notes & tax adjustments | Held for approval while your organization has a Finance Approver. |
| Accounting export setup & corrections | Binding the export and re-sending a failed export. |
| Period close & limits | Closing a month (Finance controls) and approval limits. Only shown if Zoiko has switched these on for you. |

Approving asks you to confirm and says what will happen. Rejecting needs a reason, and the person who asked is told. **Nobody can approve their own request**: the buttons are off on your own items.

**If you have no Finance Approver.** Nothing changes: today's flow applies, and Zoiko's tax approver decides tax registrations and activations. Adding a Finance Approver moves the first check to your own organization.

**Closing a month** (Finance controls, when switched on): the Org Admin asks, the Finance Approver approves. Afterwards a new credit note or debit note dated in that month is dated the next open day instead. An invoice using the new tax engine cannot be finalised into a closed month; reopen the month (also needs approval) or use a date in an open month. Unresolved financial discrepancies block a close unless the approver records a reason of at least 20 characters and confirms with their authenticator code.

**Approval limits** (optional, when switched on): a Finance Approver can set an amount under which credit notes, refunds, write-offs and debit notes do not need approval.


## What you see

Your menu shows only Approvals, Finance controls and the read-only pages you need. You land on Approvals after sign-in. Typing the address of a page outside your role shows a notice naming the page.

![Approvals list](../ux/screenshots/fa/J2-1-fa-sees-registration-1440.png)

Approve asks you to confirm and says what will happen; Reject needs a reason.

![Reject dialog](../ux/screenshots/fa/J2-2-fa-reject-dialog-1440.png)

If someone else decides first, or the request changed after you opened it, you get a clear message and the list refreshes. Review the new version, then decide.

## What the person who asked sees

While it waits, the credit note, refund or write-off says which role approves it and that they will be told. A rejection shows the reason and the next step: in the refunds list, "Reason: ... Next: create a new refund request if it is still needed." A credit note waiting for approval says "Waiting for approval", not "Draft".

![Maker waiting](../ux/screenshots/fa/J4-2-billing-admin-refunds-1440.png)

## If you have no Finance Approver

Nothing is ever stuck. For credit notes, refunds, write-offs, debit notes, tax adjustments, accounting-export setup changes and held tax registrations:

- **Another Org Admin approves**, one who did not make the entry. The Approvals page shows a banner suggesting you add a Finance Approver.
- **If you are the only Org Admin**, you may approve your own entry. You are asked "You are the only admin. Approve your own entry?" and must confirm; it is recorded in the audit as SINGLE_USER_SELF_APPROVED. Rejecting your own entry needs no confirmation.
- Tax activations still go to Zoiko's tax approver, as before.
- Closing a month and approval limits need a Finance Approver: "Add a Finance Approver first".

**If your last Finance Approver is removed or moved to another role**, what was waiting is not lost and nothing is approved for you. Activations go on to Zoiko's tax approver, everything else follows the rules above, and the Org Admins get the notice "Your last Finance Approver was removed; approvals now go to ...".

## Period close

![Finance controls](../ux/screenshots/fa/J5-1-finance-controls-1440.png)

A document dated in a closed month is moved to the next open day and shows both dates.

![Moved date note](../ux/screenshots/fa/J5-4-moved-date-note-1440.png)

## Approval limits

![Limit waiting](../ux/screenshots/fa/J6-2-fa-sees-limit-1440.png)

Under the limit, no approval is needed. At or above it, a Finance Approver decides.

## FAQ

- **Can I approve my own request?** No, the server refuses it. The one exception: with no Finance Approver and only one Org Admin, that admin may approve their own entry after confirming; it is audited.
- **What if the only Finance Approver leaves?** Another Org Admin decides what was waiting (a sole admin after confirming), and the Org Admins are told. Add a new Finance Approver to restore the second check.
- **Can the assistant approve for me?** No. It can draft, never approve, issue, finalize, post or release money.
- **Can I demote the last Org Admin?** No.
- **Why did my invoice date change?** The month was closed. The document shows your original date.

*Screenshots use synthetic demo data.*
