import { useEffect, useState } from "react";

import { InlineError, MUTED, PANEL, STRONG } from "./shared";
import { getSourceLicences } from "./taxComplianceService";

/* Source licences (P2-1 / P2-2, D6). One record per official source: licensor, terms, attribution,
 * expiry and status. A suspended, revoked or expired licence freezes the packs and markets that rely
 * on it (new quotes are not determined); quotes already issued are unchanged. Metadata and counts
 * only: no tenant data. Changing a status is done through the API by tax reviewers and publishers. */

export default function SourceLicencesScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let alive = true;
    getSourceLicences().then((d) => alive && setData(d)).catch((e) => alive && setError(e));
    return () => { alive = false; };
  }, []);
  if (error) return <InlineError message={error?.message || "Could not load source licences."} />;
  if (!data) return <p className={MUTED}>Loading source licences...</p>;
  const impact = data.impact || { frozen_markets: [], frozen_packs: [] };
  return (
    <section className={PANEL} aria-labelledby="source-licences">
      <h2 id="source-licences" className={`text-lg font-bold ${STRONG}`}>Source licences</h2>
      <p className={`mb-3 text-sm ${MUTED}`}>
        {Object.keys(data.counts).length === 0 ? "No source licences are recorded yet." : Object.entries(data.counts).map(([k, n]) => `${k}: ${n}`).join(", ")}
      </p>
      {impact.frozen_markets.length > 0 && (
        <p role="alert" className="mb-3 text-sm font-semibold text-red-700 dark:text-red-400">
          Frozen markets: {impact.frozen_markets.map((m) => `${m.jurisdiction_code} ${m.tax_type}`).join(", ")}. New quotes are not determined until the licence is reinstated.
        </p>
      )}
      <ul className="space-y-3">
        {data.items.map((l) => (
          <li key={l.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className={`font-semibold ${STRONG}`}>{l.handoff_ref}: {l.licensor} <span className="text-sm">({l.effective_status})</span></div>
            <div className={`text-sm ${MUTED}`}>{l.terms_url}</div>
            <div className={`text-sm ${MUTED}`}>Attribution: {l.attribution_text}</div>
            <div className={`text-sm ${MUTED}`}>Expires: {l.expires_at ? String(l.expires_at).slice(0, 10) : "no expiry"}{l.status_reason ? ` · ${l.status_reason}` : ""}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
