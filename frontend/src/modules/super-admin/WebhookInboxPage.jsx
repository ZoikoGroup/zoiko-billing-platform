import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  getWebhookInboxSummary,
  getWebhookInboxEvents,
  replayWebhookInboxEvent,
} from "../../service/commercialService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";
import { formatDateTime } from "./constants";

// Webhook inbox: counts and event metadata only (no payloads, no tenant data).
// Replay is offered for failed, dead-letter and quarantined events, needs a fresh authenticator code, and is audited
// server-side. Quarantined = a connected account that maps to no tenant: it never ran a handler.
const STATES = ["received", "processing", "processed", "failed", "dead_letter", "quarantined"];
const REPLAYABLE = ["failed", "dead_letter", "quarantined"];

export default function WebhookInboxPage() {
  const [summary, setSummary] = useState(null);
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [code, setCode] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, e] = await Promise.all([getWebhookInboxSummary(), getWebhookInboxEvents(status)]);
      setSummary(s?.counts || {});
      setItems(e?.items || []);
    } catch (err) {
      setError(err?.detail || err?.message || "Could not load the webhook inbox.");
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => { load(); }, [load]);

  const replay = async (id) => {
    setBusyId(id);
    try {
      await replayWebhookInboxEvent(id, { code: code.trim() || undefined });
      setCode("");
      await load();
    } catch (err) {
      setError(err?.detail || err?.message || "Replay failed.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Webhook Inbox" subtitle="Received provider events, retries and dead letters (metadata only)" />
      {error ? <ErrorState message={String(error)} onRetry={load} /> : null}
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm text-slate-700">
          <span className="block">Authenticator code (needed to replay an event)</span>
          <input
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={8}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="mt-1 min-h-11 w-40 rounded-lg border border-slate-300 px-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
          />
        </label>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6" role="group" aria-label="Filter events by status">
        {STATES.map((s) => (
          <button
            key={s}
            type="button"
            aria-pressed={status === s}
            onClick={() => setStatus(status === s ? "" : s)}
            className={`min-h-11 rounded-xl border p-3 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${status === s ? "border-2 border-brand-600" : "border-slate-200"}`}
          >
            <div className="text-xs uppercase text-slate-600">{s.replace("_", " ")}</div>
            <div className="text-2xl font-semibold text-slate-900">{summary?.[s] ?? 0}</div>
          </button>
        ))}
      </div>
      {loading ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white" tabIndex={0} role="region" aria-label="Received webhook events (scrollable)">
          <table className="min-w-full text-sm">
            <caption className="sr-only">Received webhook events (metadata only)</caption>
            <thead className="text-left text-xs uppercase text-slate-600">
              <tr>
                <th scope="col" className="p-3">Event</th><th scope="col" className="p-3">Type</th><th scope="col" className="p-3">Env</th>
                <th scope="col" className="p-3">Status</th><th scope="col" className="p-3">Attempts</th><th scope="col" className="p-3">Received</th>
                <th scope="col" className="p-3"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <tr><td colSpan={7} className="p-4 text-slate-500">No events.</td></tr>
              ) : items.map((r) => (
                <tr key={r.id} className="border-t border-slate-100">
                  <td className="p-3 font-mono text-xs">{r.event_id}</td>
                  <td className="p-3">{r.event_type}</td>
                  <td className="p-3">{r.environment}</td>
                  <td className="p-3">{r.status}</td>
                  <td className="p-3">{r.attempts}</td>
                  <td className="p-3">{formatDateTime(r.received_at)}</td>
                  <td className="p-3">
                    {REPLAYABLE.includes(r.status) ? (
                      <Button size="sm" variant="secondary" disabled={busyId === r.id} aria-label={`Replay event ${r.event_id}`} className="min-h-6 min-w-6" onClick={() => replay(r.id)}>
                        <RefreshCw className="mr-1 h-3.5 w-3.5" />Replay
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
