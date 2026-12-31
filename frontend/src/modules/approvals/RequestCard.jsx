import { Link } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { Advice, LimitLine } from "./advice";
import { ageText, fullDate, money } from "./approvalsUi";
import DocumentLine from "./DocumentLine";
import { Diff } from "./ReviewDrawer";

const TICKABLE = ["credit_note", "refund", "write_off", "debit_note", "tax_adjustment"];
/** May this request be approved together with others (item 299)? The server checks it again for each one. */
export const tickable = (item) => Boolean(item.can_decide && item.advice?.routine && TICKABLE.includes(item.type));

const BUTTON = "inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 md:min-h-10";

/** One request on one card (item 298): what it is, how much, why, who asked, the limit, what to check, and the decision. */
export default function RequestCard({ item, now, onReview, onDecide, tick }) {
  const country = item.document?.seller_country;
  return (
    <li data-testid={`approval-${item.key}`} className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex items-start gap-3">
        {tick ? (
          <label className="-m-2 flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center" title={tick.why || undefined}>
            <input type="checkbox" checked={tick.checked} disabled={Boolean(tick.why)} onChange={tick.onChange}
              aria-label={tick.why ? `${item.title}: ${tick.why}` : `Choose ${item.title}`} className="h-5 w-5 accent-blue-700 disabled:opacity-40" />
          </label>
        ) : null}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
            <h3 className="min-w-0 wrap-anywhere text-base font-semibold text-slate-900">
              {item.link ? <Link to={item.link} className="hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">{item.title}</Link> : item.title}
            </h3>
            {item.amount != null ? <p className="text-lg font-semibold tabular-nums text-slate-900">{money(item.amount, item.currency)}</p> : null}
          </div>
          {item.customer?.name ? <p className="wrap-anywhere text-sm font-medium text-slate-800">{item.customer.name}</p> : null}
          <DocumentLine item={item} />
        </div>
      </div>
      {item.summary ? <p className="wrap-anywhere text-sm text-slate-800">{item.document || item.amount != null ? <><span className="font-medium">Reason:</span> {item.summary}</> : item.summary}</p> : null}
      {!item.document && !(item.lines?.length > 1) ? <Diff rows={item.diff?.slice(0, 4)} /> : null}
      {item.tax_impact && item.document?.tax == null ? <p className="wrap-anywhere text-xs text-slate-700">{item.tax_impact}</p> : null}
      <div className="space-y-0.5">
        <p className="text-xs text-slate-700">
          {item.created_by ? `Asked by ${item.created_by}` : "Asked"}{item.created_at ? <> · <span title={fullDate(item.created_at, country)}>{ageText(item.created_at, now)}</span></> : null}
        </p>
        <LimitLine item={item} />
      </div>
      <Advice item={item} />
      <div className="flex flex-col gap-2 sm:flex-row sm:justify-end">
        <button type="button" data-review-key={item.key} onClick={() => onReview(item)} aria-label={`${item.lines?.length > 1 ? "Choose products:" : "Review"} ${item.title}`}
          className={`${BUTTON} order-3 text-blue-800 underline hover:bg-slate-50 sm:order-1`}>{item.lines?.length > 1 ? "Choose products" : "Details"}</button>
        <button type="button" onClick={() => onDecide(item, "reject")} aria-label={`Reject ${item.title}`}
          className={`${BUTTON} order-2 border border-slate-300 bg-white text-slate-900 hover:bg-slate-50`}>Reject</button>
        <button type="button" onClick={() => onDecide(item, "approve")} aria-label={`Approve ${item.title}`}
          className={`${BUTTON} order-1 bg-blue-700 text-white hover:bg-blue-800 sm:order-3`}><CheckCircle2 size={16} aria-hidden="true" /> Approve</button>
      </div>
    </li>
  );
}
