import { useEffect, useState } from "react";
import { governedTaxApi } from "../../../service/billingService";

/* Items 85 and 86: the tax a governed company's invoice will get, before it is saved. The server works it out with the approved
 * rules and stores nothing. No tax is worked out here, and an amount that is not known is never shown as 0. */

const WAIT_MS = 400;      // typing in a line does not ask once per key

/** { status: "off" | "loading" | "estimated" | "held" | "later", totals, lineAt(index), reason }.
 *  `request` is the body for POST /tax/invoices/estimate, or null when there is nothing to work out yet; `positions` holds the
 *  form's line index of each line sent. "later" = no estimate (no permission, offline, a provider): it is worked out on save. */
export function useTaxEstimate(request, positions = []) {
  const key = request ? JSON.stringify(request) : null;
  const [answer, setAnswer] = useState({ key: null, data: null });
  useEffect(() => {
    if (!key) return undefined;
    let alive = true;
    const timer = setTimeout(() => {
      Promise.resolve()
        .then(() => governedTaxApi.estimateInvoice(JSON.parse(key)))
        .then((data) => { if (alive) setAnswer({ key, data: data || null }); })
        .catch(() => { if (alive) setAnswer({ key, data: null }); });
    }, WAIT_MS);
    return () => { alive = false; clearTimeout(timer); };
  }, [key]);

  const none = { totals: null, reason: null, nextSteps: null, lineAt: () => null };
  if (!key) return { status: "off", ...none };
  if (answer.key !== key) return { status: "loading", ...none };        // an answer for older figures is never shown
  const { data } = answer;
  if (data?.action === "held") return { ...none, status: "held", reason: data.reason, nextSteps: data.next_steps };
  if (data?.action !== "estimated" || !data.totals) return { status: "later", ...none };
  const byLine = new Map((data.lines || []).map((l) => [positions[l.line_number - 1], l]));
  return { ...none, status: "estimated", totals: data.totals, lineAt: (index) => byLine.get(index) || null };
}

export const ESTIMATE_LABEL = "estimate, confirmed when you save";

/** "20%" from "20.000000". */
export const rateText = (rate) => `${Number(rate)}%`;

/** What to say in place of an amount that is not known yet. */
export function estimateMessage(estimate) {
  if (estimate?.status === "loading") return "Working it out…";
  if (estimate?.status === "held") return "Can't be worked out yet";
  return "Worked out when you save";
}

/** The tax row and the total row under Subtotal / Discount. */
export function EstimateTotals({ estimate, taxWord, format, totalClass = "text-base", rowClass = "text-sm" }) {
  const ready = estimate.status === "estimated";
  return (
    <>
      <div className={`flex justify-between gap-3 ${rowClass}`} data-testid="governed-vat-note">
        <span className="text-slate-500">{taxWord}{ready && ` (${ESTIMATE_LABEL})`}</span>
        <span className={`text-right ${ready ? "font-medium" : "text-slate-600"}`}>
          {ready ? format(estimate.totals.tax_amount) : estimateMessage(estimate)}
        </span>
      </div>
      <div className={`flex justify-between gap-3 border-t border-slate-300 pt-2 font-bold ${totalClass}`} data-testid="governed-total">
        <span className="text-slate-800">{ready ? "Total (estimate)" : "Total"}</span>
        <span className={`text-right ${ready ? "text-brand-600" : "text-sm font-normal text-slate-600"}`}>
          {ready ? format(estimate.totals.total_amount) : `Known once ${taxWord} is worked out`}
        </span>
      </div>
    </>
  );
}

/** Why the tax can't be worked out, with the next step, before the invoice is saved. */
export function EstimateHeld({ estimate, taxWord }) {
  if (estimate.status !== "held") return null;
  return (
    <p role="status" data-testid="estimate-held" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
      {taxWord} can&apos;t be worked out yet: {estimate.reason} {estimate.nextSteps}
    </p>
  );
}
