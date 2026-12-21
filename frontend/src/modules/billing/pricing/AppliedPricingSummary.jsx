import { useEffect, useState } from "react";
import { pricingApi } from "../../../service/billingService";
import { formatDisplayCurrency, deductionSign } from "../../../utils/billing-helpers";

const SOURCE_LABELS = {
  pricing_plan: "Pricing plan",
  customer_price_list: "Customer price list",
  default_price_list: "Default price list",
  catalog: "Catalog price",
  negotiated: "Negotiated (manual)",
  manual: "No product / manual line",
};

/**
 * What pricing actually did on ISSUED invoices in the range (base currency):
 * revenue by price source, discounts given and pricing-rule usage -- from
 * the provenance the pricing engine stores on every line.
 */
export default function AppliedPricingSummary({ dateFrom, dateTo, currency }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    Promise.resolve()
      .then(() => pricingApi.appliedSummary({ date_from: dateFrom || undefined, date_to: dateTo || undefined }))
      .then((r) => { if (alive) setData(r || null); })
      .catch(() => { if (alive) { setData(null); setFailed(true); } });
    return () => { alive = false; };
  }, [dateFrom, dateTo]);

  if (failed) return null;
  if (!data) return null;
  const money = (v) => formatDisplayCurrency(Number(v) || 0, currency);
  return (
    <section aria-labelledby="applied-pricing-title" className="rounded-3xl border border-slate-200 bg-white p-6">
      <h2 id="applied-pricing-title" className="text-base font-semibold text-slate-900">Applied on issued invoices</h2>
      <p className="mt-0.5 text-xs text-slate-500">What pricing actually charged in this period, not configuration counts.</p>
      <div className="mt-4 grid gap-6 md:grid-cols-3">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Revenue by price source</h3>
          {data.revenue_by_price_source.length === 0 ? <p className="mt-2 text-sm text-slate-500">No issued invoices.</p> : (
            <ul className="mt-2 space-y-1 text-sm">
              {data.revenue_by_price_source.map((b) => (
                <li key={b.price_source} className="flex justify-between gap-2">
                  <span className="text-slate-700">{SOURCE_LABELS[b.price_source] || b.price_source} <span className="text-slate-400">({b.lines})</span></span>
                  <span className="font-medium text-slate-900">{money(b.revenue)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Discount given</h3>
          <p className="mt-2 text-2xl font-bold text-slate-900">{money(data.discount_given)}</p>
          <p className="text-xs text-slate-500">Discount engine {money(data.engine_discount)} · manual line discounts {money(data.manual_line_discount)}</p>
          <ul className="mt-2 space-y-1 text-sm">
            {data.discounts.slice(0, 5).map((d) => (
              <li key={d.id} className="flex justify-between gap-2"><span className="text-slate-700">{d.code || d.name}</span><span>{money(d.amount)}</span></li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Pricing rule usage</h3>
          {data.rule_usage.length === 0 ? <p className="mt-2 text-sm text-slate-500">No rule applied.</p> : (
            <ul className="mt-2 space-y-1 text-sm">
              {data.rule_usage.slice(0, 5).map((r) => (
                <li key={r.id} className="flex justify-between gap-2">
                  <span className="text-slate-700">{r.code} <span className="text-slate-400">({r.lines} lines)</span></span>
                  <span>{deductionSign(r.price_reduction)}{money(r.price_reduction)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
