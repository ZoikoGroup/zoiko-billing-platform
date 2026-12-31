import { useCallback, useEffect, useState } from "react";
import { governedTaxApi } from "../../../service/billingService";

/* Items 85 and 86: the tax a governed company's invoice will get, before it is saved. The server works it out with the approved
 * rules and stores nothing. No tax is worked out here, and an amount that is not known is never shown as 0. */

const WAIT_MS = 400;      // typing in a line does not ask once per key

const SLOW_MS = 5000;     // item 131: after this the screen stops saying "Working it out…" and says what happens instead

/** { status: "off" | "loading" | "estimated" | "held" | "unavailable" | "later", totals, documentTitle, lineAt(index), reason, retry() }.
 *  `request` is the body for POST /tax/invoices/estimate, or null when there is nothing to work out yet; `positions` holds the
 *  form's line index of each line sent. "unavailable" = the call failed or is slow (a late answer is still shown when it comes);
 *  "later" = the server does not estimate this one (a tax provider). Both are worked out on save. */
export function useTaxEstimate(request, positions = []) {
  const key = request ? JSON.stringify(request) : null;
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState({ key: null, data: null });
  const [slowKey, setSlowKey] = useState(null);
  const retry = useCallback(() => { setAnswer({ key: null, data: null }); setSlowKey(null); setAttempt((n) => n + 1); }, []);
  useEffect(() => {
    if (!key) return undefined;
    let alive = true;
    const slow = setTimeout(() => setSlowKey(key), WAIT_MS + SLOW_MS);
    const timer = setTimeout(() => {
      Promise.resolve()
        .then(() => governedTaxApi.estimateInvoice(JSON.parse(key)))
        .then((data) => { if (alive) setAnswer({ key, data: data || null }); })
        .catch(() => { if (alive) setAnswer({ key, data: null }); })
        .finally(() => clearTimeout(slow));
    }, WAIT_MS);
    return () => { alive = false; clearTimeout(timer); clearTimeout(slow); };
  }, [key, attempt]);

  const none = { totals: null, reason: null, nextSteps: null, lineAt: () => null, retry };
  if (!key) return { ...none, status: "off" };
  if (answer.key !== key) return { ...none, status: slowKey === key ? "unavailable" : "loading" };   // an answer for older figures is never shown
  const { data } = answer;
  if (data?.action === "held") return { ...none, status: "held", reason: data.reason, nextSteps: data.next_steps };
  if (data?.action === "provider") return { ...none, status: "later", reason: data.reason };
  if (data?.action !== "estimated" || !data.totals) return { ...none, status: "unavailable" };
  const byLine = new Map((data.lines || []).map((l) => [positions[l.line_number - 1], l]));
  return { ...none, status: "estimated", totals: data.totals, documentTitle: data.document_title || null, lineAt: (index) => byLine.get(index) || null };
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

/** All total rows of a company on automatic tax: the same lines, in the same order, as the PDF (item 394). The figures are the
 *  server's. `entered` = { subtotal, discount } as typed, for exclusive prices while the server has not answered; prices that
 *  include tax have no figure without tax until then. */
export function EstimateTotals({ estimate, taxWord, format, entered = {}, inclusive = false, totalClass = "text-base", rowClass = "text-sm" }) {
  const ready = estimate.status === "estimated";
  const t = estimate.totals || {};
  const discount = Number(ready ? t.discount_amount : entered.discount) || 0;
  const row = (label, value, id, tone = "font-medium") => (
    <div className={`flex justify-between gap-3 ${rowClass}`} data-testid={id}>
      <span className="text-slate-600">{label}</span><span className={`text-right ${tone}`}>{value}</span>
    </div>
  );
  return (
    <>
      {(ready ? discount > 0 : !inclusive) && row("Subtotal", format(ready ? t.subtotal : entered.subtotal), "governed-subtotal")}
      {discount > 0 && row("Discount", `−${format(discount)}`, "governed-discount", "font-medium text-red-600")}
      {(ready || inclusive) && row(`Total excluding ${taxWord}`, ready ? format(t.total_excluding_tax ?? t.subtotal) : estimateMessage(estimate),
        "governed-net", ready ? "font-medium" : "text-slate-600")}
      <div className={`flex justify-between gap-3 ${rowClass}`} data-testid="governed-vat-note">
        <span className="text-slate-600">{taxWord}{ready && ` (${ESTIMATE_LABEL})`}</span>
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
      {inclusive && <p className="text-xs text-slate-600" data-testid="prices-include-tax">Prices include {taxWord}</p>}
    </>
  );
}

/** Why there is no amount yet, with the next step or a Retry, before the invoice is saved. */
export function EstimateHeld({ estimate, taxWord }) {
  if (estimate.status === "unavailable") {
    return (
      <div role="status" data-testid="estimate-unavailable" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
        <span>We couldn&apos;t work out the {taxWord} yet. It will be calculated when you save.</span>
        <button type="button" onClick={estimate.retry}
          className="inline-flex min-h-11 items-center rounded-lg border border-amber-300 bg-white px-3 font-semibold text-amber-950 hover:bg-amber-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-600 md:min-h-8">Retry</button>
      </div>
    );
  }
  if (estimate.status === "later" && estimate.reason) {
    return <p role="status" data-testid="estimate-later" className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">{estimate.reason}</p>;
  }
  if (estimate.status !== "held") return null;
  return (
    <p role="status" data-testid="estimate-held" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
      {taxWord} can&apos;t be worked out yet: {estimate.reason} {estimate.nextSteps}
    </p>
  );
}
