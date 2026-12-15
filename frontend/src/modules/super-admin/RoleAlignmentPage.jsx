import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { getRoleAlignmentReport } from "../../service/commercialService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";

// Role alignment (15 Dec 2026): for each rule that is switched to "audit", how many requests it would have refused
// (or, for the Finance Approver checks, held). Counts only: tenant, action, role. Nothing here changes a rule: modes
// are set in the server environment (ROLE_ALIGNMENT_MODE, ROLE_ALIGNMENT_MODES).
const MODE_TEXT = {
  off: "Off: today's behaviour, nothing is counted.",
  audit: "Audit: today's behaviour, and what the new rule would refuse or hold is counted.",
  enforce: "Enforce: the new rule decides.",
};

export default function RoleAlignmentPage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getRoleAlignmentReport(days));
    } catch (err) {
      setError(err?.detail || err?.message || "Could not load the role alignment report.");
    } finally {
      setLoading(false);
    }
  }, [days]);
  useEffect(() => { load(); }, [load]);

  const modes = data?.modes_by_action || {};
  return (
    <div className="space-y-5">
      <PageHeader
        title="Role alignment"
        subtitle="What each new role rule would refuse or hold for each organization. Counts only; no names or documents."
      />
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-sm text-slate-700" htmlFor="ra-days">Period</label>
        <select id="ra-days" value={days} onChange={(e) => setDays(Number(e.target.value))}
          className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm">
          {[7, 30, 90].map((d) => <option key={d} value={d}>Last {d} days</option>)}
        </select>
        <Button variant="secondary" onClick={load}><RefreshCw size={14} /> Refresh</Button>
      </div>
      {loading && <Spinner />}
      {error && <ErrorState message={error} onRetry={load} />}
      {data && (
        <>
          <section aria-label="Modes" className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">Mode of each rule</h2>
            <p className="mt-1 text-xs text-slate-600">Default for every rule: {MODE_TEXT[data.mode] || data.mode}</p>
            <table className="mt-2 w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-600"><th className="py-1 pr-3">Rule</th><th className="py-1 pr-3">Mode</th><th className="py-1">Would refuse or hold ({days} days)</th></tr></thead>
              <tbody>
                {Object.entries(data.action_labels || {}).map(([action, label]) => (
                  <tr key={action} className="border-t border-slate-100">
                    <td className="py-1 pr-3">{label}</td>
                    <td className="py-1 pr-3">{modes[action] || data.mode}</td>
                    <td className="py-1">{data.totals_by_action?.[action] ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section aria-label="By organization" className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">By organization</h2>
            {data.items.length === 0 ? (
              <p className="mt-1 text-sm text-slate-600">Nothing counted in this period.</p>
            ) : (
              <table className="mt-2 w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-600">
                  <th className="py-1 pr-3">Organization</th><th className="py-1 pr-3">Rule</th><th className="py-1 pr-3">Role</th>
                  <th className="py-1 pr-3">Would</th><th className="py-1 pr-3">Count</th><th className="py-1">Last seen</th></tr></thead>
                <tbody>
                  {data.items.map((row) => (
                    <tr key={`${row.organization_id}-${row.action}-${row.role}`} className="border-t border-slate-100">
                      <td className="py-1 pr-3">{row.organization || `#${row.organization_id}`}</td>
                      <td className="py-1 pr-3">{row.action_label}</td>
                      <td className="py-1 pr-3">{row.role === "hold" ? "any" : row.role}</td>
                      <td className="py-1 pr-3">{row.kind === "would_hold" ? "hold" : "refuse"}</td>
                      <td className="py-1 pr-3">{row.would_refuse}</td>
                      <td className="py-1">{row.last_seen ? String(row.last_seen).slice(0, 10) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section aria-label="Without a Finance Approver" className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">Organizations without a Finance Approver</h2>
            <p className="mt-1 text-xs text-slate-600">
              The Finance Approver checks do nothing for these: today's flow applies until they add one.
            </p>
            {data.tenants_without_finance_approver.length === 0 ? (
              <p className="mt-1 text-sm text-slate-600">Every organization has a Finance Approver.</p>
            ) : (
              <ul className="mt-2 grid gap-1 text-sm md:grid-cols-2">
                {data.tenants_without_finance_approver.map((t) => (
                  <li key={t.organization_id}>{t.organization} <span className="text-slate-500">({t.organization_code})</span></li>
                ))}
              </ul>
            )}
          </section>
          {data.note && <p className="text-xs text-slate-500">{data.note}</p>}
        </>
      )}
    </div>
  );
}
