import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { taxApi } from "../../../service/billingService";

/**
 * Visible warning on the quote / invoice forms when tax would silently be
 * 0: the org has no default tax rate (GET /tax-rates/readiness) and the
 * document's lines carry no tax. Renders nothing when tax is applied.
 *
 * lines: the form's line items ({ tax_percentage }); onReadiness receives
 * the readiness payload so the form can prefill the default rate.
 */
export default function TaxReadinessWarning({ currency, lines = [], onReadiness, className = "" }) {
  const [readiness, setReadiness] = useState(null);

  useEffect(() => {
    let alive = true;
    Promise.resolve()
      .then(() => taxApi.getReadiness(currency))
      .then((r) => { if (alive && r) { setReadiness(r); onReadiness?.(r); } })
      .catch(() => {});
    return () => { alive = false; };
  }, [currency]); // eslint-disable-line react-hooks/exhaustive-deps

  const hasLines = lines.length > 0;
  const anyTax = lines.some((l) => Number(l.tax_percentage) > 0);
  if (!readiness || (hasLines && anyTax) || (readiness.configured && (!hasLines || anyTax))) return null;
  if (readiness.configured && hasLines && !anyTax) {
    return (
      <div role="status" className={`flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 ${className}`}>
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>No tax is applied to any line. Your default rate is {readiness.default_rate}% ({readiness.default_tax_name}); set it on the lines if they are taxable.</span>
      </div>
    );
  }
  return (
    <div role="alert" className={`flex flex-wrap items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 ${className}`}>
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 flex-1"><strong>No tax rate applied</strong> — configure tax settings (add a default tax rate) or set a tax rate on each product.</span>
      <Link to="/billing/tax" className="font-medium underline hover:text-amber-900">Configure tax settings</Link>
    </div>
  );
}
