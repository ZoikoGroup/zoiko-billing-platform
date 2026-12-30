import { formatDisplayCurrency } from "../../../utils/billing-helpers";

/* Item 343: before a governed draft is issued, one plain line per item says how much tax is in it and why; a held draft says why it is
 * held and what to do. The figures and the reasons come from the server; nothing is worked out here. */

export function taxSentence(line, currency) {
  const word = line.tax_word || "VAT";
  const money = (v) => formatDisplayCurrency(v, "—", currency);
  if (line.no_tax) return `${money(line.total)}, no ${word} (${line.no_tax.toLowerCase()}).`;
  return line.includes_tax ? `${money(line.total)} includes ${money(line.tax)} ${word} (${line.rate}).`
    : `${money(line.net)} plus ${money(line.tax)} ${word} (${line.rate}) is ${money(line.total)}.`;
}

export default function TaxBeforeIssue({ summary, currency }) {
  if (!summary?.governed || summary.status !== "DRAFT") return null;
  const word = summary.explained?.[0]?.tax_word || summary.tax_word || "VAT";
  const cur = summary.currency || currency;
  if (summary.held) {
    return (
      <div data-testid="tax-before-issue" className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
        <p className="font-medium">{summary.held.message}</p>
        <p className="mt-1"><span className="font-semibold">What to do:</span> {summary.held.fix ? `${summary.held.fix.label}, at the top of this page.` : "Correct the invoice, then check the tax again."}</p>
      </div>
    );
  }
  if (!summary.explained?.length) return null;
  return (
    <div data-testid="tax-before-issue" className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-900">
      <p className="font-semibold">The {word} on this invoice</p>
      <ul className="mt-1 max-h-60 space-y-2 overflow-y-auto" tabIndex={summary.explained.length > 4 ? 0 : undefined} aria-label={`${word} per item`}>
        {summary.explained.map((l) => (
          <li key={l.line_number} className="break-words">
            <span className="font-medium">{l.item}:</span> {taxSentence(l, cur)} <span className="text-slate-700">Why: {l.why}.</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
