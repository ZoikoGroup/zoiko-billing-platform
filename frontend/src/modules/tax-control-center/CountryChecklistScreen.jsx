import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Check, Clock } from "lucide-react";

import { Skeleton } from "../../components/billing-ui";
import { getCountryProgress } from "./launchService";
import { CountryFlag, InlineError, MUTED, PANEL, STRONG, formatShortDate, formatShortDateTime } from "./shared";
import { useCountryChoice } from "./guide";

/* Item 242: launching a country on one page, in order. Display only: each button opens the screen where the work is done. */

const STATE = { done: ["Done", "bg-emerald-100 text-emerald-900"], yours: ["Your turn", "bg-blue-100 text-blue-900"],
  waiting: ["Waiting", "bg-amber-100 text-amber-900"], to_do: ["To do", "bg-slate-200 text-slate-800"] };
const when = (at) => (at ? (/T/.test(at) ? formatShortDateTime(at) : formatShortDate(at)) : "");

export default function CountryChecklistScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [country, setCountry] = useCountryChoice();
  useEffect(() => {
    let on = true;
    getCountryProgress().then((d) => on && setData(d)).catch((e) => on && setError(e?.message || "The checklist could not be loaded."));
    return () => { on = false; };
  }, []);
  const items = data?.items || [];
  const c = items.find((i) => i.country === country) || items[0];
  return (
    <section className={PANEL} aria-labelledby="checklist-title">
      <h2 id="checklist-title" className={`text-lg font-bold ${STRONG}`}>Launch a country</h2>
      <p className={`text-sm ${MUTED}`}>{data?.notice || "Every step from the sources to the pilot, in order."}</p>
      <InlineError message={error} />
      {!data && !error && <Skeleton className="mt-4 h-64 w-full" />}
      {items.length > 0 && (
        <div role="group" aria-label="Country" className="mt-4 flex flex-wrap gap-2">
          {items.map((i) => (
            <button key={i.country} type="button" aria-pressed={i.country === c.country} onClick={() => setCountry(i.country)}
              className={`inline-flex min-h-11 items-center gap-2 rounded-full border px-3 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 sm:min-h-9 ${i.country === c.country ? "border-brand-600 bg-brand-50 font-semibold text-slate-900" : "border-slate-300 text-slate-700 hover:bg-slate-50 dark:text-slate-200"}`}>
              <CountryFlag code={i.country} />{i.name} <span className={i.country === c.country ? "text-slate-700" : MUTED}>{i.done} of {i.total}</span>
            </button>
          ))}
        </div>
      )}
      {c && (
        <ol className="mt-5 space-y-3" data-testid="country-checklist">
          {c.steps.map((s, n) => {
            const [word, tone] = STATE[s.state] || STATE.to_do;
            return (
              <li key={s.key} data-testid={`check-${s.key}`} className={`rounded-xl border p-4 ${c.next === s.key ? "border-brand-600 bg-brand-50/40 dark:bg-slate-800" : "border-slate-200 dark:border-slate-700"}`}>
                <div className="flex flex-wrap items-start gap-3">
                  <span aria-hidden="true" className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold ${s.state === "done" ? "bg-emerald-600 text-white" : s.state === "waiting" ? "bg-amber-500 text-white" : "bg-slate-200 text-slate-800"}`}>
                    {s.state === "done" ? <Check size={16} /> : s.state === "waiting" ? <Clock size={16} /> : n + 1}</span>
                  <div className="min-w-0 flex-1 basis-56 text-sm">
                    <h3 className={`flex flex-wrap items-center gap-2 font-semibold ${STRONG}`}>{s.title}<span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{word}</span></h3>
                    <p className={`text-xs ${MUTED}`}>Owner: {s.owner}</p>
                    {s.detail && <p className={`mt-1 break-words ${STRONG}`}>{s.detail}</p>}
                    {s.action?.text && <p className={`mt-1 ${STRONG}`}><span className="font-semibold">Next:</span> {s.action.text}{s.action.waits_for ? ` (waits for ${s.action.waits_for})` : ""}{s.action.more > 0 ? ` and ${s.action.more} more` : ""}</p>}
                    {s.done_by?.length > 0 && (
                      <details className="mt-1 text-xs"><summary className={`cursor-pointer font-semibold ${MUTED}`}>Who did it ({s.done_by.length})</summary>
                        <ul className="mt-1 space-y-1">{s.done_by.map((e, i) => <li key={i} className="break-words">{e.link ? <Link to={e.link} className="font-semibold text-brand-700 underline dark:text-brand-300">{e.text}</Link> : e.text}{e.by || e.at ? ` · ${[e.by, when(e.at)].filter(Boolean).join(", ")}` : ""}</li>)}</ul>
                      </details>
                    )}
                  </div>
                  {s.action?.link && (
                    <Link to={s.action.link} className={`inline-flex min-h-11 items-center gap-1.5 rounded-lg px-3 text-sm font-semibold sm:min-h-9 ${c.next === s.key ? "bg-brand-700 text-white hover:bg-brand-800" : "border border-slate-300 text-slate-800 hover:bg-slate-50 dark:text-slate-100"}`}>
                      {s.action.label}<ArrowRight size={14} aria-hidden="true" /></Link>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {c?.other_checks?.length > 0 && (
        <details className="mt-4 text-sm"><summary className={`cursor-pointer font-semibold ${STRONG}`}>Shared go-live checks ({c.other_checks.filter((o) => o.done).length} of {c.other_checks.length})</summary>
          <ul className="mt-2 space-y-1">{c.other_checks.map((o) => <li key={o.key}><span className="font-semibold">{o.label}:</span> {o.done ? "done" : o.detail || "not done"}</li>)}</ul>
        </details>
      )}
    </section>
  );
}
