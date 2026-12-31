import { AlertCircle } from "lucide-react";
import { Link } from "react-router-dom";

/** Items 365 to 367: what to look at before an invoice is issued or emailed. The server says it; nothing is blocked here. */
export default function IssueWarnings({ items, only, className = "" }) {
  const shown = (items || []).filter((w) => !only || only.includes(w.key));
  if (!shown.length) return null;
  return (
    <div role="status" aria-label="Before you issue this invoice" data-testid="issue-warnings"
      className={`rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-50 ${className}`}>
      <ul className="space-y-2">{shown.map((w) => (
        <li key={w.key} className="flex items-start gap-2">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          <span className="min-w-0 break-words">{w.text}{" "}
            {w.link && <Link to={w.link} className="inline-flex min-h-6 items-center rounded font-semibold underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">{w.button}</Link>}
          </span>
        </li>
      ))}</ul>
    </div>
  );
}
