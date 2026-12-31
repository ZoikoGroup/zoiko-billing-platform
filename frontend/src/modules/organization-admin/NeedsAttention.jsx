import { Link, useLocation } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";

import { Skeleton } from "../../components/saas-ui";
import useMyActions from "../../hooks/useMyActions";
import { myActionsPath } from "../../service/myActionsService";
import { ActionRow } from "../my-actions/MyActionsPage";

/* Item 347: the one list of what needs this person. It is the same list, the same count and the same order as My actions and its badge:
 * approvals to decide, next steps, what a company still needs, and urgent notifications. It only links. */

const MOST = 5;
const CARD = "rounded-2xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900";
const urgentFirst = (rows) => [...rows.filter((r) => r.kind === "alert"), ...rows.filter((r) => r.kind !== "alert")];

export default function NeedsAttention({ role }) {
  const { key } = useLocation();
  const { items, ready, error, reload } = useMyActions(role, key);
  const mine = urgentFirst(items.filter((r) => r.group === "decide" || r.group === "do"));
  return (
    <section aria-labelledby="attention-title" data-testid="needs-attention" className="mb-6">
      <div className="mb-2 flex min-h-8 items-center justify-between gap-3">
        <h2 id="attention-title" className="text-base font-semibold text-slate-900 dark:text-slate-50">
          Needs your attention{mine.length ? <span className="ml-2 font-normal text-slate-600 dark:text-slate-300">{mine.length}</span> : null}
        </h2>
        {mine.length > MOST ? (
          <Link to={myActionsPath(role)} className="inline-flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold text-blue-800 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-8 dark:text-blue-200">
            See all {mine.length}
          </Link>
        ) : null}
      </div>
      {error ? (
        <div role="alert" className={`${CARD} flex flex-wrap items-center gap-3 p-4 text-sm text-slate-900 dark:text-slate-50`}>
          This list could not be loaded.
          <button type="button" onClick={reload} className="min-h-11 font-semibold text-blue-800 underline sm:min-h-8 dark:text-blue-200">Try again</button>
        </div>
      ) : !ready ? (
        <div role="status" aria-label="Loading what needs your attention" className={`${CARD} space-y-4 p-4`}>
          {[0, 1, 2].map((i) => <div key={i} className="space-y-2"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-3 w-1/2" /></div>)}
        </div>
      ) : mine.length ? (
        <ul className={CARD}>{mine.slice(0, MOST).map((r) => <ActionRow key={r.key} row={r} />)}</ul>
      ) : (
        <p className={`${CARD} flex items-center gap-2 p-4 text-sm text-slate-900 dark:text-slate-50`}>
          <CheckCircle2 size={18} aria-hidden="true" className="shrink-0 text-emerald-700 dark:text-emerald-300" /> All caught up. Nothing needs you right now.
        </p>
      )}
    </section>
  );
}
