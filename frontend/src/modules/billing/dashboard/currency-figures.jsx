import { formatDisplayCurrency } from "../../../utils/billing-helpers";
import { shortDate } from "../../../utils/dateText";

/* Item 267: an organization that bills in several currencies sees one figure per currency, never a silent mix. */

/** The rows of a KPI in their own currencies, or null when there is only one (the card then stays as it was). */
export function perCurrency(kpis, key) {
  const rows = (kpis?.by_currency || []).filter((r) => r.currency);
  if (rows.length < 2) return null;
  const used = rows.filter((r) => Number(r[key]) !== 0);
  return used.length ? used : rows.slice(0, 1);
}
export const exactFigures = (rows, key) => rows.map((r) => formatDisplayCurrency(Number(r[key] || 0), r.currency)).join(" · ");

export function CurrencyFigures({ rows, field }) {
  return rows.map((r) => <span key={r.currency} className="block whitespace-nowrap text-base sm:text-lg" data-testid={`figure-${field}-${r.currency}`}>{formatDisplayCurrency(Number(r[field] || 0), r.currency)}</span>);
}

/** What the other figures on the page do with several currencies: the rate and its date, or that no rate is saved. */
export function ConversionNote({ kpis }) {
  const c = kpis?.conversion;
  if (!perCurrency(kpis, "revenue") || !c) return null;
  const rates = c.rates || [];
  const known = rates.filter((r) => r.rate != null);
  const unknown = rates.filter((r) => r.rate == null).map((r) => r.currency);
  return (
    <p data-testid="conversion-note" className="text-xs text-slate-700">
      Total Revenue and Outstanding are shown in each currency. The other totals and the charts are in {c.base}
      {known.length ? <>, converted at {known.map((r) => `1 ${r.currency} = ${Number(r.rate).toLocaleString("en", { maximumFractionDigits: 4 })} ${c.base}${r.date ? ` (${shortDate(r.date)})` : ""}`).join(", ")}</> : null}.
      {unknown.length ? <strong className="font-semibold text-amber-900"> No exchange rate is saved for {unknown.join(", ")}, so those amounts are counted 1 to 1 there. Add a rate in Billing Settings.</strong> : null}
    </p>
  );
}
