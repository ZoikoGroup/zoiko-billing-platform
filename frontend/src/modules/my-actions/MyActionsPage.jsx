import { useLocation, Link, Navigate } from "react-router-dom";
import { AlertTriangle, ArrowRight, CheckCircle2, ClipboardList, Clock, ListChecks, SearchCheck, ShieldCheck } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { EmptyState, PageHeader, Skeleton } from "../../components/billing-ui";
import useMyActions from "../../hooks/useMyActions";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { markNotificationRead } from "../../service/notificationsLive";

/* My actions (item 221): one page for everything the signed-in person can decide or must do next, and what waits on somebody
 * else with who has it. It decides nothing: each button opens the item where it is decided, and the server checks it there. */

const GROUPS = [
  { key: "decide", title: "To decide", hint: "You can approve or reject these.", icon: ShieldCheck },
  { key: "do", title: "To do next", hint: "The next step is yours.", icon: ListChecks },
  { key: "waiting", title: "Waiting on someone else", hint: "Somebody else has the next step. The line says who.", icon: Clock },
  { key: "policy", title: "Approved by policy", hint: "Approved automatically because every condition of the policy held. Open one to look at it or take it back with a reason.", icon: CheckCircle2 },
];

/** A row made of unread notifications marks them read when it is opened, like opening them from the bell. */
const readAlerts = (row) => (row.read || []).forEach((id) => { Promise.resolve(markNotificationRead(id)).catch(() => {}); });

/** Item 374: what sort of row it is, by its own kind and group: red urgent, amber setup, violet an approval, blue a check or next step. */
const MARKS = {
  alert: { icon: AlertTriangle, tone: "bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300" },
  setup: { icon: ClipboardList, tone: "bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-300" },
  approval: { icon: ShieldCheck, tone: "bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300" },
  check: { icon: SearchCheck, tone: "bg-brand-100 text-brand-600 dark:bg-slate-800 dark:text-brand-300" },
};
export const markOf = (row) => (row.kind === "alert" ? "alert" : row.group === "decide" || row.group === "policy" ? "approval" : ["setup", "ready"].includes(row.kind) ? "setup" : "check");

export function ActionRow({ row, primary, onOpen }) {
  const mark = markOf(row);
  const { icon: Mark, tone } = MARKS[mark];
  const asked = [row.who && `Asked by ${row.who}`, row.when && formatDisplayDate(row.when)].filter(Boolean).join(" · ");
  return (
    <li data-testid={`action-${row.key}`} className="flex flex-col gap-3 border-t border-slate-100 px-4 py-3 transition-colors first:rounded-t-2xl first:border-t-0 last:rounded-b-2xl hover:bg-brand-50 sm:flex-row sm:items-center dark:border-slate-700 dark:hover:bg-slate-800">
      <div className="flex min-w-0 flex-1 items-center gap-3">
      <span aria-hidden="true" data-mark={mark} className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${tone}`}><Mark size={17} /></span>
      <div className="min-w-0">
        <p className="break-words text-sm font-semibold text-slate-900 dark:text-slate-50">{row.title}</p>
        {row.preview ? <p className="line-clamp-2 break-words text-sm text-slate-700 dark:text-slate-200">{row.preview}</p> : null}
        {asked ? <p className="mt-0.5 break-words text-xs text-slate-600 dark:text-slate-300">{asked}</p> : null}
        {row.waits_for ? <p className="mt-1 break-words text-xs font-medium text-amber-900">Waiting for: {row.waits_for}</p> : null}
        {row.note ? <p className="break-words text-xs text-slate-600">{row.note}</p> : null}
      </div>
      </div>
      <Link to={row.link} aria-label={`${row.button}: ${row.title}`} onClick={() => { readAlerts(row); onOpen?.(row); }}
        className={`inline-flex min-h-11 shrink-0 items-center justify-center gap-1.5 rounded-lg px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-9 ${
          primary ? "bg-brand-600 text-white hover:bg-brand-700 hover:bg-brand-gradient-strong" : "border border-brand-navy/35 bg-white text-brand-navy hover:border-brand-600 hover:bg-brand-50 hover:text-brand-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-50 dark:hover:bg-slate-700"}`}>
        {row.button} <ArrowRight size={14} aria-hidden="true" />
      </Link>
    </li>
  );
}

export default function MyActionsPage() {
  const { role } = useAuth();
  const { key } = useLocation();
  const { items, mine, ready, error, reload } = useMyActions(role === "finance_approver" ? null : role, key);
  if (role === "finance_approver") return <Navigate to="/billing/my-work" replace />;            // their home has all of it (item 294)
  return (
    <div className="space-y-5" data-testid="my-actions">
      <PageHeader title="My actions" description={ready ? (mine ? `${mine} ${mine === 1 ? "thing needs" : "things need"} you.` : "Nothing needs you right now.") : "Everything you can decide or must do next."} />
      {role === "org_admin" ? (
        <p className="-mt-3 text-sm text-slate-700">Only what is yours to do next, from every area. <Link to="/billing/approvals" className="font-semibold text-blue-800 underline">Approvals</Link> lists every request and what was decided.</p>
      ) : null}
      {error ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          Your actions could not be loaded.
          <button type="button" onClick={reload} className="min-h-9 font-semibold underline">Try again</button>
        </div>
      ) : !ready ? <Skeleton className="h-40 w-full" /> : items.length === 0 ? (
        <EmptyState icon={CheckCircle2} title="You're all caught up" description="Requests to decide and next steps appear here as they come in." />
      ) : GROUPS.map((g) => {
        const rows = items.filter((r) => r.group === g.key);
        if (!rows.length) return null;
        const Icon = g.icon;
        return (
          <section key={g.key} aria-labelledby={`actions-${g.key}`} data-testid={`actions-group-${g.key}`} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
            <div className="border-b border-slate-200 bg-slate-50 px-4 py-3">
              <h2 id={`actions-${g.key}`} className="flex items-center gap-2 text-[15px] font-semibold text-slate-900">
                <Icon size={16} aria-hidden="true" className="text-blue-700" /> {g.title}
                <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-semibold text-slate-800">{rows.length}</span>
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">{g.hint}</p>
            </div>
            <ul>{rows.map((r) => <ActionRow key={r.key} row={r} primary={g.key === "decide" || g.key === "do"} />)}</ul>
          </section>
        );
      })}
    </div>
  );
}
