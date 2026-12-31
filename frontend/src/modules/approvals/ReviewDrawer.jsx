import { shortDate } from "../../utils/dateText";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Clock, X } from "lucide-react";
import { StatusPill } from "../../components/saas-ui";
import { Advice, LimitLine } from "./advice";
import DocumentLine from "./DocumentLine";
import EvidenceButton from "./EvidenceButton";
import TaxCodeLines from "./TaxCodeLines";
import { ageText, fullDate, money } from "./approvalsUi";

/** A date reads as a date, not as 2026-01-01. */
const plainValue = (v) => (/^\d{4}-\d{2}-\d{2}$/.test(String(v)) && shortDate(v)) || String(v);

export function Diff({ rows }) {
  if (!rows?.length) return null;
  return (
    <table className="mt-3 w-full text-left text-xs">
      <caption className="sr-only">What changes</caption>
      <thead><tr className="text-slate-600"><th scope="col" className="py-1 pr-3 font-semibold">What</th><th scope="col" className="py-1 pr-3 font-semibold">Now</th><th scope="col" className="py-1 font-semibold">Proposed</th></tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={`${r.field}-${i}`} className="border-t border-slate-100 align-top">
            <th scope="row" className="py-1 pr-3 font-medium capitalize text-slate-800">{r.field}</th>
            <td className="py-1 pr-3 text-slate-600">{r.old == null || r.old === "" ? "—" : plainValue(r.old)}</td>
            <td className="py-1 font-medium text-slate-900">{r.new == null ? "—" : plainValue(r.new)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const FOCUSABLE = 'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])';

/** Review panel: summary, key fields, requester, timeline, what changes, Approve / Reject. Esc closes it, Tab stays inside it and
 *  focus goes back to where it came from. The decision itself is made in the existing confirmation dialog (`onDecide`). */
export default function ReviewDrawer({ item, suspended, onClose, onDecide }) {
  const titleId = useId();
  const ref = useRef(null);
  const closeRef = useRef(null);

  useEffect(() => {
    const before = document.activeElement;
    closeRef.current?.focus();
    return () => {
      const row = item ? document.querySelector(`[data-review-key="${CSS.escape(item.key)}"]`) : null;
      (row || before)?.focus?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (suspended) return;                                  // the confirmation dialog on top handles its own keys
      if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const els = [...ref.current.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null || el === document.activeElement);
      if (!els.length) return;
      const first = els[0], last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [suspended, onClose]);

  const [chosen, setChosen] = useState([]);                    // item 389: the ticked products of a tax code request
  const byLine = item.lines?.length > 1;
  const lacksChoice = byLine && !chosen.length;
  const BUTTON_WORD = byLine ? " selected" : "";
  const amount = item.amount != null ? money(item.amount, item.currency) : null;
  return (
    <div className="fixed inset-0 z-[100] flex justify-end bg-slate-900/40" onMouseDown={(e) => { if (e.target === e.currentTarget && !suspended) onClose(); }}>
      <aside ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} data-testid="review-drawer"
        className={`flex h-full w-full ${byLine ? "max-w-2xl" : "max-w-md"} flex-col overflow-y-auto border-l border-slate-200 bg-white`}>
        <header className="flex items-start justify-between gap-3 border-b border-slate-200 p-4">
          <div className="min-w-0">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-600">Review request</p>
            <h2 id={titleId} className="mt-0.5 break-words text-lg font-semibold text-slate-900">{item.title}</h2>
          </div>
          <button ref={closeRef} type="button" onClick={onClose} aria-label="Close review panel"
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
            <X size={20} aria-hidden="true" />
          </button>
        </header>

        <div className="flex-1 space-y-5 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill tone="amber" icon={Clock}>Waiting</StatusPill>
            {amount ? <span className="text-lg font-semibold tabular-nums text-slate-900">{amount}</span> : null}
          </div>
          <DocumentLine item={item} />
          <LimitLine item={item} />
          <Advice item={item} />
          {item.warning && !item.advice ? <p role="note" className="rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{item.warning}</p> : null}
          {item.summary ? <p className="text-sm text-slate-800">{item.document ? `Reason: ${item.summary}` : item.summary}</p> : null}

          <dl className="grid grid-cols-[7.5rem_1fr] gap-x-3 gap-y-2 text-sm">
            <dt className="text-slate-600">Requested by</dt><dd className="font-medium text-slate-900">{item.created_by || "—"}</dd>
            <dt className="text-slate-600">Requested</dt><dd className="text-slate-900" title={fullDate(item.created_at, item.document?.seller_country)}>{item.created_at ? `${fullDate(item.created_at, item.document?.seller_country)} (${ageText(item.created_at)})` : "—"}</dd>
            {item.tax_impact && item.document?.tax == null ? (<><dt className="text-slate-600">Tax impact</dt><dd className="text-slate-900">{item.tax_impact}</dd></>) : null}
            {item.consequence ? (<><dt className="text-slate-600">If approved</dt><dd className="text-slate-900">{item.consequence}</dd></>) : null}
          </dl>

          <section aria-label="Timeline">
            <h3 className="text-sm font-semibold text-slate-900">Timeline</h3>
            <ol className="mt-2 space-y-3 border-l border-slate-200 pl-4 text-sm">
              <li className="relative"><span aria-hidden="true" className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-blue-600" />
                <p className="font-medium text-slate-900">Requested{item.created_by ? ` by ${item.created_by}` : ""}</p>
                <p className="text-xs text-slate-600">{fullDate(item.created_at, item.document?.seller_country)}</p></li>
              <li className="relative"><span aria-hidden="true" className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-slate-400 bg-white" />
                <p className="font-medium text-slate-900">Waiting for a decision</p></li>
            </ol>
          </section>

          {byLine ? <TaxCodeLines lines={item.lines} chosen={chosen} onChange={setChosen} readOnly={!item.can_decide} /> : <Diff rows={item.diff} />}
          {item.evidence_url ? <EvidenceButton url={item.evidence_url} name={item.key.replace(":", "-")} /> : null}
          {item.link ? <Link to={item.link} className="inline-block text-sm font-medium text-blue-800 underline">Open the full record</Link> : null}
          {!item.can_decide && item.cannot_decide_reason ? <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{item.cannot_decide_reason}</p> : null}
        </div>

        <footer className="sticky bottom-0 flex flex-col-reverse gap-2 border-t border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-end">
          {byLine && item.can_decide ? <p role="status" className="text-sm text-slate-700 sm:mr-auto">{chosen.length ? `${chosen.length} of ${item.lines.length} selected` : "Tick the products to decide."}</p> : null}
          <button type="button" disabled={!item.can_decide || lacksChoice} onClick={() => onDecide(item, "reject", byLine ? chosen : undefined)} aria-label={byLine ? undefined : `Reject ${item.title}`}
            className="inline-flex min-h-11 items-center justify-center rounded-lg border border-slate-300 px-4 text-sm font-medium text-slate-800 hover:bg-slate-50 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">Reject{BUTTON_WORD}</button>
          <button type="button" disabled={!item.can_decide || lacksChoice} onClick={() => onDecide(item, "approve", byLine ? chosen : undefined)} aria-label={byLine ? undefined : `Approve ${item.title}`}
            className="inline-flex min-h-11 items-center justify-center gap-1 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">
            <CheckCircle2 size={16} aria-hidden="true" /> Approve{BUTTON_WORD}
          </button>
        </footer>
      </aside>
    </div>
  );
}
