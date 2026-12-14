import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { getOpsHealth } from "../../service/commercialService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";

// Operations health: aggregate metrics per scope (platform-wide "ALL" plus one block per market). Read-only, no
// customer data. Thresholds are provisional until set from a real workload baseline; a metric we cannot measure is
// listed as "not recorded", never shown as healthy.
const LABELS = {
  webhook_backlog: "Open webhooks",
  webhook_oldest_age_minutes: "Oldest open webhook (min)",
  unmatched_items: "Unresolved reconciliation items",
  unmatched_oldest_age_hours: "Oldest unresolved item (h)",
  quote_error_rate: "Quote error rate",
  missing_rule_quotes: "Quotes with no effective rule",
  fx_stale_policies: "Stale FX policies",
  irp_pending_age_minutes: "Oldest IRP pending (min)",
  irp_rejected_count: "IRP rejected",
  provider_latency_p95_ms: "Slowest provider p95 latency (ms)",
  verification_unavailable_rate: "Authority lookups unavailable",
};

export default function OpsHealthPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getOpsHealth());
    } catch (err) {
      setError(err?.detail || err?.message || "Could not load operations health.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Operations health"
        subtitle="Per-scope counts and ages. No customer data. Alert thresholds are provisional until they are set from a real workload baseline."
      />
      <Button variant="secondary" onClick={load}><RefreshCw size={14} /> Refresh</Button>
      {loading && <Spinner />}
      {error && <ErrorState message={error} onRetry={load} />}
      {data && (
        <>
          <p className="text-xs text-slate-500">Thresholds: {data.threshold_status}. Generated {data.generated_at}.</p>
          {data.scopes.map((s) => (
            <section key={s.scope} aria-label={`Scope ${s.scope}`} className="rounded-lg border border-slate-200 bg-white p-4">
              <h2 className="text-sm font-bold text-slate-900">{s.scope === "ALL" ? "Platform-wide" : `Market ${s.scope}`}</h2>
              <p className="text-xs text-slate-500">
                {s.firing.length ? `${s.firing.length} alert(s) firing` : "Nothing firing"}
              </p>
              <ul className="mt-2 grid gap-1 text-sm md:grid-cols-2">
                {s.alerts.map((a) => (
                  <li key={a.metric} className={a.firing ? "font-semibold text-red-700" : "text-slate-700"}>
                    {LABELS[a.metric] || a.metric}: {a.value === null || a.value === undefined ? "no data" : String(a.value)}
                    {" "}(alert at {String(a.threshold)}{a.firing ? ", firing" : ""})
                  </li>
                ))}
              </ul>
              {s.metrics.not_recorded && (
                <ul className="mt-2 text-xs text-amber-800" aria-label="Not recorded">
                  {Object.entries(s.metrics.not_recorded).map(([k, why]) => <li key={k}>Not recorded: {k.replace(/_/g, " ")} ({why})</li>)}
                </ul>
              )}
            </section>
          ))}
        </>
      )}
    </div>
  );
}
