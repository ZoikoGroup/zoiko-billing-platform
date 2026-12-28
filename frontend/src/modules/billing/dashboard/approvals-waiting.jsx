import { Link } from "react-router-dom";
import { ChevronRight, ClipboardCheck } from "lucide-react";

import { shortDate } from "../../../utils/dateText";
import { KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";

/* What the billing dashboard says about approvals (28 Dec 2026, items 59, 61 and 62). It reads the same answer as the
 * Approvals page (GET /api/v1/approvals), so the two never show different counts. */

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** The first card of someone who decides. Everyone else who may see approvals gets it only when something is waiting. */
export function ApprovalsWaiting({ data, ready, decides }) {
  if (!ready) return decides ? <div className="mb-8 max-w-sm"><KpiCardSkeleton /></div> : null;
  if (!data) {
    return decides ? <p role="note" className="mb-8 text-sm text-slate-700">What is waiting for you could not be loaded. <Link to="/billing/approvals" className="font-semibold text-blue-800 underline">Open Approvals</Link></p> : null;
  }
  const mine = (data.items || []).filter((i) => i.can_decide).length;
  const zoiko = data.waiting_for_zoiko;
  if (!decides && !mine && !zoiko?.count) return null;
  return (
    <section aria-label="Approvals" data-testid="approvals-waiting" className="mb-8 flex flex-col gap-3 sm:flex-row sm:items-center">
      <div className="w-full sm:max-w-sm">
        <KpiCard label="Waiting for you" value={mine} icon={ClipboardCheck} tone={mine ? "indigo" : "slate"} to="/billing/approvals"
          ariaLabel={`Waiting for you: ${mine}. Open Approvals`} testId="waiting-for-you"
          hint={mine ? `${plural(mine, "request needs", "requests need")} your decision` : "Nothing needs your decision"} />
      </div>
      {zoiko ? (
        <p data-testid="waiting-for-zoiko-line" className="text-sm text-slate-700">
          Waiting for Zoiko: {plural(zoiko.count, "tax setup request", "tax setup requests")}
          {zoiko.count ? (
            <Link to="/billing/approvals#waiting-for-zoiko" className="ml-2 inline-flex items-center font-semibold text-blue-800 underline">
              See them <ChevronRight size={14} aria-hidden="true" />
            </Link>
          ) : null}
        </p>
      ) : null}
    </section>
  );
}

const DECIDED = { approved: "approved", rejected: "rejected", expired: "expired" };

/** Recent activity for someone who may not read the audit log: what was asked for and what was decided, newest first. */
export function approvalActivity(inbox, history) {
  const rows = [];
  for (const i of inbox?.items || []) rows.push({ id: `ask-${i.key}`, text: `${i.title}: waiting for a decision`, changed_by: i.created_by, created_at: i.created_at });
  for (const i of inbox?.waiting_for_zoiko?.items || []) rows.push({ id: `zoiko-${i.key}`, text: `${i.title}: waiting for Zoiko`, changed_by: i.created_by, created_at: i.created_at });
  for (const i of history?.items || []) rows.push({ id: `done-${i.key}`, text: `${i.title}: ${DECIDED[i.status] || "decided"}`, changed_by: i.decided_by, created_at: i.decided_at || i.created_at });
  return rows.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
}

const RANGE_WORDS = {
  all: "All time", today: "Today", yesterday: "Yesterday", last_7_days: "Last 7 days", last_30_days: "Last 30 days", this_month: "This month",
  last_month: "Last month", this_quarter: "This quarter", financial_year: "This financial year", last_financial_year: "Last financial year",
};
/** The period a figure covers, in words, from the dashboard's own date filter. */
export function rangeWords(range, dates = {}) {
  if (range === "custom") return dates.date_from && dates.date_to ? `${shortDate(dates.date_from)} to ${shortDate(dates.date_to)}` : "Selected dates";
  return RANGE_WORDS[range] || "Selected dates";
}
