import { Modal } from "../../components/billing-ui";

/* Item 304: five lines, in the app. What this says must match the server's rules (backend app/core/role_alignment.py). */
const LINES = [
  ["You approve or reject", "credit notes, refunds, write-offs, debit notes, tax changes, month close and approval limits."],
  ["You can only read", "customers, invoices, payments and reports. You can also void an issued debit note, and run the accounting export and the payout reconciliation."],
  ["The Billing Admin makes changes", "to customers, invoices and notes. The Org Admin sets up tax, users and settings."],
  ["You can't approve your own request", "because two different people must agree. Another Finance Approver decides it."],
  ["Nothing is approved by itself", "You always give the decision and the reason. “Looks routine” is only a hint."],
];

export default function WhatCanIDo({ open, onClose }) {
  return (
    <Modal open={open} onClose={onClose} title="What can I do here?" size="md">
      <ul className="space-y-3 text-sm text-slate-800" data-testid="what-can-i-do">
        {LINES.map(([lead, rest]) => <li key={lead}><strong className="font-semibold text-slate-900">{lead}</strong>{/^[A-Z]/.test(rest) ? ". " : " "}{rest}</li>)}
      </ul>
    </Modal>
  );
}
