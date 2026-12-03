import { useEffect, useState } from "react";

import { InlineError, MUTED, PANEL, STRONG, TaxTable } from "./shared";
import { getComplianceDashboard } from "./taxComplianceService";

/* Compliance Dashboard (P0-9): counts only, per organization: pending tax
 * approvals, registrations expiring within 30 days, invoices blocked by tax.
 * No tax IDs, registration numbers, customer names or amounts. */

const COLUMNS = [
  { key: "organization_name", label: "Organization" },
  { key: "pending_approvals", label: "Pending approvals" },
  { key: "registrations_expiring", label: "Registrations expiring" },
  { key: "invoices_blocked", label: "Invoices blocked by tax" },
];

export default function ComplianceDashboardScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true;
    getComplianceDashboard().then((d) => live && setData(d)).catch((e) => live && setError(e?.message || "Could not load the dashboard."));
    return () => { live = false; };
  }, []);
  const totals = data?.totals;
  return (
    <section className={PANEL} aria-labelledby="compliance-title">
      <h2 id="compliance-title" className={`text-lg font-bold ${STRONG}`}>Compliance dashboard</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>
        Counts per organization only. Registrations expiring means within {data?.expiry_window_days ?? 30} days.
      </p>
      <InlineError message={error} />
      {totals && (
        <dl className="mb-4 grid gap-3 sm:grid-cols-3">
          {COLUMNS.slice(1).map((c) => (
            <div key={c.key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
              <dt className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{c.label}</dt>
              <dd className={`text-2xl font-bold ${STRONG}`}>{totals[c.key]}</dd>
            </div>
          ))}
        </dl>
      )}
      {data?.grandfathered && (
        <p className={`mb-4 text-sm ${MUTED}`} data-testid="grandfathered-counts">
          Grandfathered scopes (signed exceptions): {data.grandfathered.active} active, {data.grandfathered.expiring_30_days} expiring
          within 30 days, {data.grandfathered.awaiting_signature} awaiting a signature, {data.grandfathered.expired} expired.
        </p>
      )}
      <TaxTable caption="Tax compliance counts per organization" columns={COLUMNS}
                rows={(data?.items || []).map((r) => ({ ...r, id: r.organization_id }))}
                empty="No organization has anything pending." />
    </section>
  );
}
