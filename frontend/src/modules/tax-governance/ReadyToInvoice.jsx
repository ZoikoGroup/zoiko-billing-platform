import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, ChevronRight, Circle, CircleDashed } from "lucide-react";

import { StatusPill } from "../../components/saas-ui";
import { useLogoLoads } from "../../utils/logoLoads";
import { getReadyToInvoice } from "./smartHelpService";

/* Item 340: "Can this company send its first invoice?" One list per company, read from the records each time. It only reads and links:
 * nothing is changed or approved here. */

const CARD = "rounded-2xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900";
const LINK = "inline-flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold text-blue-800 underline underline-offset-2 hover:text-blue-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-8 dark:text-blue-200 dark:hover:text-white";
const LOGO_WORDS = { checking: "Checking that the picture loads…", yes: "The picture loads from its public address.", no: "The logo is saved, but the picture can't be shown right now. Tell Zoiko support." };

function Row({ row }) {
  const url = row.logos?.[0]?.url;
  const logo = useLogoLoads(url);
  const done = url ? logo === "yes" : row.done;
  const checking = url && (logo === "checking" || logo === null);
  const Icon = done ? Check : row.required ? Circle : CircleDashed;
  const tone = done ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100"
    : row.required ? "bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100" : "bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100";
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

const small = (label) => (/^[A-Z][a-z]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label);

/** Item 348: the one chip of a company: "Ready", what is left, or who has it. */
export function readyWords(item) {
  const left = item.rows.filter((r) => r.required && !r.done);
  if (item.ready || !left.length) return { tone: "green", text: "Ready", icon: Check };
  if (left.length > 1) return { tone: "amber", text: `${left.length} things left` };
  const [r] = left;
  const missing = r.key !== "details" ? null : /looks like a placeholder/.test(r.detail || "") ? "the company name looks like a placeholder"
    : (r.detail || "").match(/^Missing: (.+)\.$/)?.[1];
  return { tone: "amber", text: `1 thing left: ${missing || small(r.label)}` };
}

export function ReadyPanel({ item, folded = false }) {
  const needed = item.rows.filter((r) => r.required);
  const optional = item.rows.filter((r) => !r.required);
  const done = needed.filter((r) => r.done).length;
  const words = readyWords(item);
  return (
    <details open={!folded} data-testid="ready-to-invoice" data-entity={item.entity_id} className={`group ${CARD}`}>
      <summary className="flex min-h-12 cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl px-4 py-2.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 [&::-webkit-details-marker]:hidden">
        <ChevronRight size={16} aria-hidden="true" className="shrink-0 text-slate-600 transition-transform group-open:rotate-90 motion-reduce:transition-none dark:text-slate-300" />
        <span className="min-w-0 flex-1 break-words text-sm font-semibold text-slate-900 dark:text-slate-50"><span className="sr-only">Ready to invoice: </span>{item.name}</span>
        {item.test ? <StatusPill>TEST</StatusPill> : null}
        <StatusPill tone={words.tone} icon={words.icon}>{words.text}</StatusPill>
        <span role="img" aria-label={`${done} of ${needed.length} needed things done`} className="hidden h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-slate-200 sm:block dark:bg-slate-700">
          <span className={`block h-full rounded-full ${item.ready ? "bg-emerald-600" : "bg-amber-500"}`} style={{ width: `${needed.length ? Math.round((done / needed.length) * 100) : 100}%` }} />
        </span>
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

const HIDDEN_KEY = "zoiko.ready.hidden";
const readHidden = () => { try { return window.localStorage.getItem(HIDDEN_KEY) === "1"; } catch { return false; } };
const keepHidden = (v) => { try { if (v) window.localStorage.setItem(HIDDEN_KEY, "1"); else window.localStorage.removeItem(HIDDEN_KEY); } catch { /* not remembered */ } };
const QUIET = "inline-flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold text-slate-700 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-8 dark:text-slate-200";

/** Org Admin's home (item 348): one row per company, a click shows its list. When every company is ready and has sent an invoice, it
 *  is one line that can be hidden; it comes back by itself when something is missing again. */
export default function ReadyToInvoice() {
  const { items, error } = useReadyToInvoice();
  const [hidden, setHidden] = useState(readHidden);
  const [shown, setShown] = useState(false);
  if (error) return <p role="status" className={`mb-6 p-4 text-sm text-slate-900 dark:text-slate-50 ${CARD}`}>The "Ready to invoice" list could not be loaded. Refresh the page to try again.</p>;
  if (!items?.length) return null;
  const own = items.filter((i) => !i.test);
  const tests = items.filter((i) => i.test);
  const finished = own.length > 0 && own.every((i) => i.ready && i.invoiced);
  const hide = (v) => { keepHidden(v); setHidden(v); setShown(false); };
  if (finished && hidden) return <p className="mb-6"><button type="button" onClick={() => hide(false)} className={QUIET}>Show "Ready to invoice"</button></p>;
  if (finished && !shown) {
    return (
      <section aria-label="Ready to invoice" data-testid="ready-line" className={`mb-6 flex flex-wrap items-center gap-x-3 px-4 py-1.5 ${CARD}`}>
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">Ready to invoice</h2>
        <StatusPill tone="green" icon={Check}>Ready</StatusPill>
        <span className="ml-auto flex">
          <button type="button" onClick={() => setShown(true)} className={QUIET}>Show details</button>
          <button type="button" onClick={() => hide(true)} aria-label="Hide Ready to invoice" className={QUIET}>Hide</button>
        </span>
      </section>
    );
  }
  return (
    <section aria-labelledby="ready-title" className="mb-6">
      <h2 id="ready-title" className="mb-2 text-base font-semibold text-slate-900 dark:text-slate-50">Ready to invoice</h2>
      <div className="space-y-2">{own.map((i) => <ReadyPanel key={i.entity_id} item={i} folded />)}</div>
      {tests.length ? (
        <details data-testid="ready-tests" className="mt-2">
          <summary className={`${QUIET} cursor-pointer`}>Test companies ({tests.length})</summary>
          <div className="mt-1 space-y-2">{tests.map((i) => <ReadyPanel key={i.entity_id} item={i} folded />)}</div>
        </details>
      ) : null}
    </section>
  );
}
