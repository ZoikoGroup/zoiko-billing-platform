import { Link } from "react-router-dom";
import { CheckCircle2, ClipboardCheck, ShieldAlert, Undo2 } from "lucide-react";
import useMyWork from "../../../hooks/useMyWork";
import { money } from "../../approvals/approvalsUi";
import { waitText } from "../../my-work/waitText";
import { KpiCard, KpiCardSkeleton, KpiGrid } from "../utils/KpiGrid";

const WORDS = { credit_note: "Credits", refund: "Refunds", write_off: "Write-offs" };
const sum = (amounts) => amounts.map((a) => money(a.amount, a.currency)).join(" + ");

/** The top row of the dashboard for a Finance Approver (item 302): the same live answer as My work, so the counts always agree. */
export default function ApproverRow() {
  const { data, error, reload } = useMyWork();
  if (error) {
    return (
      <p role="alert" className="mb-8 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
        Your approvals could not be loaded. <button type="button" onClick={reload} className="min-h-9 font-semibold underline">Retry</button>
        {" "}or <Link to="/billing/my-work" className="font-semibold underline">open My work</Link>.
      </p>
    );
  }
  if (!data) return <KpiGrid count={4} className="mb-8" label="Your approvals">{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>;
  const f = data.figures;
  const value = (f.value_this_month || []).filter((v) => v.amounts.length);
  // One currency in all: one total. More than one: never added together.
  const totals = Object.entries(value.flatMap((v) => v.amounts).reduce((acc, a) => ({ ...acc, [a.currency]: (acc[a.currency] || 0) + Number(a.amount) }), {}))
    .map(([currency, amount]) => ({ currency, amount }));
  return (
    <div data-testid="approver-row" className="mb-8">
      <KpiGrid count={4} label="Your approvals">
        <KpiCard label="Waiting for you" value={f.waiting} icon={ClipboardCheck} tone={f.waiting ? "indigo" : "slate"} to="/billing/my-work" testId="waiting-for-you"
          ariaLabel={`Waiting for you: ${f.waiting}. Open My work`} hint={f.waiting ? `The oldest has waited ${waitText(f.oldest)}` : "Nothing needs your decision"} />
        <KpiCard label="Approved this month" value={f.approved_this_month} icon={CheckCircle2} tone="emerald" to="/billing/approvals?tab=decided" testId="approved-this-month" hint="By your Finance Approvers" />
        <KpiCard label="Credits, refunds and write-offs" value={totals.length ? sum(totals) : "None yet"} icon={Undo2} tone="amber" period="This month" testId="value-this-month"
          to="/billing/approvals?tab=decided" hint={value.length ? value.map((v) => `${WORDS[v.type]} ${sum(v.amounts)}`).join(" · ") : "Approved ones count here"} />
        <KpiCard label="Open tax exceptions" value={f.open_exceptions ?? "Not available"} icon={ShieldAlert} tone={f.open_exceptions ? "amber" : "slate"} to="/billing/tax/exceptions" testId="open-exceptions"
          hint={f.open_exceptions ? "Tax that could not be worked out" : f.open_exceptions === 0 ? "Nothing needs fixing" : "Could not be counted"} />
      </KpiGrid>
    </div>
  );
}
