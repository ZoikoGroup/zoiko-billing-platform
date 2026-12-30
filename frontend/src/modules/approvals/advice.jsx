import { CheckCircle2, TriangleAlert } from "lucide-react";
import { money } from "./approvalsUi";

/* Item 298 and 305: what the server noticed about a request, and the organization's approval limit. Advice only: it never
 * approves, refuses or fills in anything. */

export function Advice({ item }) {
  if (!item.advice) return null;
  const { routine, flags } = item.advice;
  if (routine) {
    return (
      <p data-testid="advice" className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm font-semibold text-emerald-900">
        <CheckCircle2 size={16} aria-hidden="true" className="shrink-0" /> Looks routine
      </p>
    );
  }
  return (
    <div data-testid="advice" className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
      <TriangleAlert size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
      <div className="min-w-0">
        <span className="font-semibold">Check this: </span>
        {flags.length === 1 ? flags[0].text : <ul className="mt-0.5 list-disc space-y-0.5 pl-4">{flags.map((f) => <li key={f.key} className="wrap-anywhere">{f.text}</li>)}</ul>}
      </div>
    </div>
  );
}

/** The organization's limit is the amount below which nothing needs approval. It is not a ceiling: at or above it, any amount is
 *  for the Finance Approver, so this never says that somebody "higher" must decide. */
export function limitText(item) {
  const l = item.limit;
  if (!l || item.amount == null) return null;
  const you = item.can_decide ? "you" : "a Finance Approver";
  const amount = money(item.amount, item.currency);
  const who = item.can_decide ? "" : ` Waiting for ${item.waits_for?.text || you}.`;
  if (!l.set) return `No approval limit is set, so every amount needs ${you}. This is ${amount}.${who}`;
  const limit = money(l.amount, l.currency);
  if (!l.applies) return `Approval limit: ${limit}, not switched on yet, so every amount needs ${you}. This is ${amount}.${who}`;
  return Number(item.amount) >= Number(l.amount)
    ? `Approval limit: ${limit}. This is ${amount}, so it needs ${you}.${who}`
    : `Approval limit: ${limit}. This is ${amount}, but it was sent before the limit applied, so it still needs ${you}.${who}`;
}

export function LimitLine({ item }) {
  const text = limitText(item);
  return text ? <p data-testid="limit-line" className="text-xs text-slate-700">{text}</p> : null;
}
