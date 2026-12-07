import { useEffect, useState } from "react";

import { InlineError, MUTED, PANEL, STRONG } from "./shared";
import { getVerificationStatus } from "./taxComplianceService";

/* Verification services (P1-9, D6). Whether each authority lookup is switched on and how many
 * lookups ended in each outcome over the window. Counts only: no tenant, customer, number or
 * name. Switching a service on is a deployment change (feature flag), not a button here. */

const LABELS = { hmrc_vat: "HMRC VAT number check", abn_lookup: "ABN Lookup", vies: "VIES (EU VAT ID check)" };

export default function VerificationServicesScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let alive = true;
    getVerificationStatus().then((d) => alive && setData(d)).catch((e) => alive && setError(e));
    return () => { alive = false; };
  }, []);
  if (error) return <InlineError message={error?.message || "Could not load verification services."} />;
  if (!data) return <p className={MUTED}>Loading verification services...</p>;
  return (
    <section className={PANEL} aria-labelledby="verification-services">
      <h2 id="verification-services" className={`text-lg font-bold ${STRONG}`}>Verification services</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>Last {data.window_days} days. A service that is off or unreachable never marks a number verified.</p>
      <ul className="space-y-3">
        {data.services.map((s) => (
          <li key={s.service} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className={`font-semibold ${STRONG}`}>{LABELS[s.service] || s.service}</div>
            <div className={`text-sm ${MUTED}`}>
              {s.enabled ? "Switched on" : "Switched off"} · {s.transport_configured ? "Connection configured" : "No connection configured"} · {s.attempts} lookups
            </div>
            {Object.keys(s.by_outcome).length > 0 && (
              <div className={`text-sm ${MUTED}`}>{Object.entries(s.by_outcome).map(([k, n]) => `${k}: ${n}`).join(", ")}</div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
