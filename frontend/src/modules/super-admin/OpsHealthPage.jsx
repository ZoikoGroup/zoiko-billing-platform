import { reasonReady } from "../../utils/reasonRules";
import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { acceptOpsThresholds, getOpsBaseline, getOpsHealth } from "../../service/commercialService";
import { useStepUp } from "../tax-control-center/shared";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";
import SmartReason from "../../components/SmartReason";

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

// T4: thresholds proposed from the last 14 days (p95 x a factor). Nothing here applies by itself: a person chooses the
// rows, gives a reason and confirms with an MFA code; the server recomputes the numbers and audits the change.
export function BaselinePanel() {
  const [factor, setFactor] = useState("1.5");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [picked, setPicked] = useState({});
  const [reason, setReason] = useState("");
  const [done, setDone] = useState(null);
  const [busy, setBusy] = useState(false);
  const stepUp = useStepUp();

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await getOpsBaseline(Number(factor) || 1.5));
    } catch (err) {
      setError(err?.detail || err?.message || "Could not load the baseline.");
    }
  }, [factor]);
  useEffect(() => { load(); }, [load]);

  const keyOf = (i) => `${i.scope}|${i.metric}`;
  const chosen = (data?.items || []).filter((i) => picked[keyOf(i)] && i.status === "ready");
  const accept = async () => {
    setBusy(true); setError(null); setDone(null);
    try {
      const body = { items: chosen.map((i) => ({ scope: i.scope, metric: i.metric })), factor: Number(factor), reason: reason.trim() };
      const result = await stepUp.run((code) => acceptOpsThresholds({ ...body, ...code }));
      if (result) {
        setDone(`Accepted ${result.accepted.length} threshold(s).`);
        setPicked({}); setReason("");
        await load();
      }
    } catch (err) {
      setError(err?.detail || err?.message || "Could not accept the thresholds.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Baseline and proposed thresholds" className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-bold text-slate-900">Baseline and proposed thresholds</h2>
      <p className="text-xs text-slate-600">
        {data ? data.method : "Loading..."} {data && !data.flag_on ? "The recorder and the alert emails are OFF (Rollout controls: ops_baseline.alerts), so no baseline is being collected." : ""}
      </p>
      <label className="mt-2 block text-xs text-slate-700">
        Factor
        <input aria-label="Factor" className="ml-2 w-20 rounded border border-slate-300 px-2 py-1 text-sm" value={factor}
          onChange={(e) => setFactor(e.target.value)} />
      </label>
      {error && <p role="alert" className="mt-2 text-sm text-red-700">{String(error)}</p>}
      {done && <p role="status" className="mt-2 text-sm text-green-700">{done}</p>}
      {data && data.items.length === 0 && <p className="mt-2 text-sm text-slate-600">No samples recorded yet.</p>}
      {data && data.items.length > 0 && (
        <table className="mt-3 w-full text-left text-xs">
          <thead><tr><th className="pr-2"><span className="sr-only">Choose</span></th><th>Scope</th><th>Metric</th><th>Days measured</th><th>p95</th><th>Now</th><th>Proposed</th></tr></thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={keyOf(i)} className="border-t border-slate-100">
                <td className="pr-2">
                  <input type="checkbox" aria-label={`Accept ${i.scope} ${i.label}`} disabled={i.status !== "ready"}
                    checked={!!picked[keyOf(i)]} onChange={(e) => setPicked({ ...picked, [keyOf(i)]: e.target.checked })} />
                </td>
                <td>{i.scope}</td><td>{i.label}</td><td>{i.days_measured}</td>
                <td>{i.p95 ?? "-"}</td>
                <td>{String(i.accepted_threshold ?? i.current_threshold)}{i.accepted_threshold != null ? " (accepted)" : ""}</td>
                <td>{i.status === "ready" ? String(i.proposed) : i.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {chosen.length > 0 && (
        <div className="mt-3 space-y-2">
          <label className="block text-xs text-slate-700">
            Reason (kept in the audit log)
            <input aria-label="Reason" className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm" value={reason}
              onChange={(e) => setReason(e.target.value)} />
          </label>
          <SmartReason ask={{ staff: true, action: "request", type: "thresholds", flag: String(chosen.length), mode: String(Number(factor)) }} value={reason} onPick={setReason} />
          <Button disabled={busy || !reasonReady(reason)} onClick={accept}>Accept {chosen.length} threshold(s) with MFA</Button>
        </div>
      )}
      {stepUp.modal}
    </section>
  );
}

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
      <BaselinePanel />
      {data && (
        <>
          <p className="text-xs text-slate-600">Thresholds: {data.threshold_status}. Generated {data.generated_at}.</p>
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
