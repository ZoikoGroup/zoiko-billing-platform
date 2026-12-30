import { Eye } from "lucide-react";

// The pages a Finance Approver reads and does not change (item 296): the lists under "Look up" and "Money controls", and their records.
const READS = /^\/billing\/(customers|invoices|credit-notes|debit-notes|payments|refunds|write-offs|credits|disputes|subscriptions)(\/\d+)?\/?$/;

/** One line where the buttons that change something would be. What is shown only: the server refuses these changes on its own. */
export default function ReadOnlyNote({ role, path }) {
  if (role !== "finance_approver" || !READS.test(path)) return null;
  return (
    <p role="note" data-testid="read-only-note" className="mb-4 flex items-center gap-2 text-sm text-slate-700">
      <Eye size={16} aria-hidden="true" className="shrink-0 text-slate-500" /> The Billing Admin makes changes. You review and approve.
    </p>
  );
}
