import React, { useCallback, useEffect, useState } from "react";
import { FileDown } from "lucide-react";
import { listExportBatches, listExportTargets, runExport } from "../../service/accountingExportService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner, EmptyState } from "../../components/billing-shared";

/** Accounting export history: counts per batch and whether Billing and the target agree. */
export default function AccountingExportPage() {
  const [batches, setBatches] = useState(null);
  const [targets, setTargets] = useState([]);
  const [target, setTarget] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [b, t] = await Promise.all([listExportBatches(), listExportTargets()]);
      setBatches(b.items || []);
      setTargets(t.items || []);
      setTarget((cur) => cur || (t.items || [])[0] || "");
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the export history.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const submit = async () => {
    setBusy(true);
    setNotice("");
    try {
      await runExport({ target, period_start: start, period_end: end });
      await load();
      setNotice("Export finished. The history below is up to date.");
    } catch (e) {
      setError(e?.message || "The export failed.");
    } finally {
      setBusy(false);
    }
  };

  if (error && batches === null) return <ErrorState message={error} onRetry={load} />;
  if (batches === null) return <Spinner />;
  return (
    <div className="space-y-6">
      <PageHeader title="Accounting export" description="Send invoices, payments, tax and credit/debit notes to your accounting system. Re-running a period never duplicates." icon={FileDown} />
      {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
      <p role="status" className="text-sm text-emerald-800">{notice}</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">Target
          <select aria-label="Target" className="block rounded border px-2 py-1" value={target} onChange={(e) => setTarget(e.target.value)}>
            {targets.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label className="text-sm">From<input aria-label="From" type="date" className="block rounded border px-2 py-1" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="text-sm">To<input aria-label="To" type="date" className="block rounded border px-2 py-1" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        <Button onClick={submit} disabled={busy || !target || !start || !end}>Export period</Button>
      </div>
      {batches.length === 0 ? (
        <EmptyState title="No exports yet" message="Choose a period and export it." />
      ) : (
        <table className="w-full text-sm">
          <caption className="sr-only">Accounting export history</caption>
          <thead><tr className="text-left"><th scope="col">Period</th><th scope="col">Target</th><th scope="col">Sent</th><th scope="col">Failed</th><th scope="col">Reconciled</th><th scope="col">Status</th></tr></thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.id}>
                <td>{b.period_start} to {b.period_end}</td><td>{b.target}</td><td>{b.records_sent}</td>
                <td>{b.records_failed}</td><td>{b.reconciled ? "Matched" : "Differences"}</td><td>{b.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
