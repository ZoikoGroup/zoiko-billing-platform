import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { Check, CircleDashed, X } from "lucide-react";

import { useLogoLoads } from "../../utils/logoLoads";
import { getReadyToInvoice } from "./smartHelpService";

/* Item 340: "Can this company send its first invoice?" One list per company, read from the records each time. It only reads and links:
 * nothing is changed or approved here. */

const LINK = "inline-flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold text-blue-800 underline underline-offset-2 hover:text-blue-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-8 dark:text-blue-200 dark:hover:text-white";
const LOGO_WORDS = { checking: "Checking that the picture loads…", yes: "The picture loads from its public address.", no: "The logo is saved, but the picture can't be shown right now. Tell Zoiko support." };

function Row({ row }) {
  const url = row.logos?.[0]?.url;
  const logo = useLogoLoads(url);
  const done = url ? logo === "yes" : row.done;
  const checking = url && (logo === "checking" || logo === null);
  const Icon = done ? Check : row.required ? X : CircleDashed;
  const tone = done ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100"
    : row.required ? "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100" : "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100";
  return (
    <li data-testid={`ready-${row.key}`} data-done={String(Boolean(done))} className="flex flex-wrap items-start gap-x-3 py-2 sm:flex-nowrap">
      <span className={`mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${tone}`}><Icon size={14} aria-hidden="true" /></span>
      <span className="min-w-0 flex-1 text-sm">
        <span className="block font-semibold text-slate-900 first-letter:uppercase dark:text-slate-50">{row.label}
          <span className="sr-only">: {done ? "done" : checking ? "checking" : row.required ? "needed before the first invoice" : "optional, not done"}</span></span>
        <span className="block break-words text-slate-700 dark:text-slate-200">{url ? LOGO_WORDS[logo || "checking"] : row.detail}</span>
      </span>
      {!done && !checking && row.link ? <Link to={row.link} className={`${LINK} ml-7 basis-full sm:ml-0 sm:basis-auto`}>{row.button}</Link> : null}
    </li>
  );
}

const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

export function ReadyPanel({ item, folded = false }) {
  const id = useId();
  const needed = item.rows.filter((r) => r.required);
  const optional = item.rows.filter((r) => !r.required);
  const words = item.ready ? "Ready to send its first invoice" : `${count(item.blockers, "thing", "things")} left before the first invoice`;
  return (
    <details open={!folded} data-testid="ready-to-invoice" data-entity={item.entity_id}
      className="group rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
      <summary className="flex min-h-11 cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 rounded-xl px-4 py-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
        <span id={id} className="min-w-0 break-words text-sm font-semibold text-slate-900 dark:text-slate-50">Ready to invoice: {item.name}</span>
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${item.ready ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100"
          : "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100"}`}>{words}</span>
      </summary>
      <div className="grid gap-x-8 border-t border-slate-200 px-4 py-2 md:grid-cols-2 dark:border-slate-700">
        <div>
          <p className="pt-2 text-xs font-semibold text-slate-700 dark:text-slate-200">Needed</p>
          <ul aria-label={`Needed before ${item.name} can invoice`} className="divide-y divide-slate-200 dark:divide-slate-700">{needed.map((r) => <Row key={r.key} row={r} />)}</ul>
        </div>
        <div>
          <p className="pt-2 text-xs font-semibold text-slate-700 dark:text-slate-200">Optional, good to have</p>
          <ul aria-label={`Optional for ${item.name}`} className="divide-y divide-slate-200 dark:divide-slate-700">{optional.map((r) => <Row key={r.key} row={r} />)}</ul>
        </div>
      </div>
    </details>
  );
}

/** {entity id: its list}; null while loading or when it could not be read. */
export function useReadyToInvoice(reload = 0) {
  const [state, setState] = useState({ items: null, error: false });
  useEffect(() => {
    let on = true;
    Promise.resolve().then(() => getReadyToInvoice()).then((r) => { if (on) setState({ items: r?.items || [], error: false }); })
      .catch(() => { if (on) setState({ items: null, error: true }); });
    return () => { on = false; };
  }, [reload]);
  return state;
}

/** Org Admin's home: every company; the first one that still needs something is open, the others are folded. */
export default function ReadyToInvoice() {
  const { items, error } = useReadyToInvoice();
  if (error) return <p role="status" className="mb-7 rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-800">The "Ready to invoice" list could not be loaded. Refresh the page to try again.</p>;
  if (!items?.length) return null;
  const first = items.find((i) => !i.ready);
  return (
    <section aria-label="Ready to invoice" className="mb-7 space-y-3">
      {items.map((i) => <ReadyPanel key={i.entity_id} item={i} folded={i !== first} />)}
    </section>
  );
}
