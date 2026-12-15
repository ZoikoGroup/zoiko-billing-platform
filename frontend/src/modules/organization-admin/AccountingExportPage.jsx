import React, { useCallback, useEffect, useState } from "react";
import { FileDown } from "lucide-react";
import { downloadExportJson, downloadExportPackage, getExportContext, listExportBatches, listExportTargets, runExport } from "../../service/accountingExportService";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner, EmptyState } from "../../components/billing-shared";

const LABELS = { file_json: "JSON file download", zoikosuite: "ZoikoSuite" };
const NOT_CONNECTED = "Not connected \u2014 available once your ZoikoSuite connection is set up";
const NOTHING = "Nothing to export for this period";

/** INT-002 section 05 wording. The server derives the states; the screen only names them. */
const DELIVERY = {
  READY: "Ready", QUEUED: "Queued", SUBMITTED_PENDING: "Submitted \u2014 awaiting confirmation", POSTED: "Posted",
  DUPLICATE_POSTED: "Already posted", UNKNOWN: "Unknown \u2014 being checked", BLOCKED: "Blocked", REJECTED: "Rejected", CONFLICT: "Conflict",
};
const RECON = {
  NOT_VERIFIED: "Not verified", NOTHING_TO_EXPORT: "Nothing to export", MATCHED_AS_OF: "Matched as of", PARTIAL: "Partly matched", MISMATCH: "Differences",
};
/** Old servers send no states: never infer "Matched" from the old boolean, because that never meant ZoikoSuite confirmed anything. */
const deliveryLabel = (b) => DELIVERY[b.delivery_state] || "Not recorded";
const reconLabel = (b) => RECON[b.reconciliation_state] || "Not verified";

/** Readable name for a target code; the code itself is never shown. */
const labelOf = (code) => LABELS[code] || "Other target";

/** Targets as the screen uses them. Old servers answer with plain codes only: ZoikoSuite is then treated as not connected (fail closed). */
function normaliseTargets(res) {
  if (Array.isArray(res?.targets)) {
    return res.targets.map((t) => ({
      code: t.code, label: t.label || labelOf(t.code), available: t.available === true,
      reason: t.available === true ? "" : (t.reason || (t.code === "zoikosuite" ? NOT_CONNECTED : "Not available")),
    }));
  }
  return (res?.items || []).map((code) => ({
    code, label: labelOf(code), available: code === "file_json", reason: code === "file_json" ? "" : NOT_CONNECTED,
  }));
}

function saveJsonFile(doc) {
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${doc.batch || "accounting-export"}.json`;
  a.click();
  URL.revokeObjectURL(a.href);
}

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
  const [connection, setConnection] = useState(null);
  const [context, setContext] = useState(null);

  const load = useCallback(async () => {
    try {
      const [b, t] = await Promise.all([listExportBatches(), listExportTargets()]);
      getExportContext().then((c) => setContext(c || null)).catch(() => setContext(null));
      setConnection(t?.connection || null);
      const list = normaliseTargets(t);
      setBatches(b.items || []);
      setTargets(list);
      setTarget((cur) => cur || (list.find((x) => x.available) || {}).code || "");
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the export history.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const chosen = targets.find((t) => t.code === target);
  const usable = !!chosen && chosen.available;

  const downloadPackage = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      const res = await downloadExportPackage({ period_start: start, period_end: end });
      const blob = res?.data ?? res;
      if ((blob?.type || "").includes("json")) {
        setNotice(NOTHING);
      } else {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "accounting-export-package.zip";
        a.click();
        URL.revokeObjectURL(a.href);
        setNotice("Downloaded the CSV and JSON package with its manifest. Downloaded \u2014 not posted to ZoikoSuite.");
      }
    } catch (e) {
      setError(e?.message || "The download failed.");
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    if (!usable) return;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      if (target === "file_json") {
        const doc = await downloadExportJson({ period_start: start, period_end: end });
        if (!doc || doc.nothing_to_export || !(doc.records || []).length) {
          setNotice(NOTHING);
        } else {
          saveJsonFile(doc);
          setNotice(`Downloaded ${doc.record_count} records as a JSON file. Downloaded \u2014 not posted to ZoikoSuite.`);
        }
      } else {
        const res = await runExport({ target, period_start: start, period_end: end });
        if (res?.nothing_to_export) {
          setNotice(NOTHING);
        } else {
          await load();
          setNotice("Export finished. The history below is up to date.");
        }
      }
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
      <PageHeader title="Accounting export" description="Send invoices, payments, tax and credit/debit notes to your accounting system, or download them as a JSON file. Re-running a period never duplicates." icon={FileDown} />
      {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
      <dl aria-label="Export context" className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm md:grid-cols-5">
        {[["Organization", context?.organization], ["Seller", context?.seller], ["Destination", context?.destination || "ZoikoSuite"],
          ["Environment", context?.environment], ["Data as of", context?.data_as_of ? new Date(context.data_as_of).toUTCString() : null]].map(([k, v]) => (
          <div key={k}><dt className="text-slate-600">{k}</dt><dd>{v || "Not recorded"}</dd></div>
        ))}
      </dl>
      <section aria-label="ZoikoSuite connection" className="rounded border p-3 text-sm">
        <h2 className="font-medium">ZoikoSuite</h2>
        {connection?.state === "CONNECTED" ? (
          <p>Connected</p>
        ) : (
          <>
            <p>Not connected &middot; {connection?.detail || "Connection unavailable"}</p>
            <div className="mt-2 flex gap-2">
              <Button disabled aria-disabled="true">Send to ZoikoSuite</Button>
              <Button disabled aria-disabled="true">Check connection</Button>
            </div>
          </>
        )}
        <p className="mt-2 text-slate-600">Downloading a file is not the same as posting to ZoikoSuite. Nothing is marked as matched until ZoikoSuite confirms it.</p>
      </section>
      <p role="status" aria-live="polite" className="text-sm text-emerald-800">{notice}</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm">Target
          <select aria-label="Target" className="block rounded border px-2 py-1" value={target} onChange={(e) => setTarget(e.target.value)}>
            {targets.map((t) => (
              <option key={t.code} value={t.code} disabled={!t.available}>
                {t.available ? t.label : `${t.label} (not connected)`}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">From<input aria-label="From" type="date" className="block rounded border px-2 py-1" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="text-sm">To<input aria-label="To" type="date" className="block rounded border px-2 py-1" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        <Button onClick={submit} disabled={busy || !usable || !start || !end}>{target === "file_json" ? "Download JSON file" : "Export period"}</Button>
        <Button onClick={downloadPackage} disabled={busy || !start || !end}>Download CSV + JSON package</Button>
      </div>
      {targets.filter((t) => !t.available).map((t) => (
        <p key={t.code} className="text-sm text-slate-600">{t.label}: {t.reason}</p>
      ))}
      {batches.length === 0 ? (
        <EmptyState title="No exports yet" message="Choose a period and export it." />
      ) : (
        <table className="w-full text-sm">
          <caption className="sr-only">Accounting export history</caption>
          <thead><tr className="text-left"><th scope="col">Period</th><th scope="col">Target</th><th scope="col">Sent</th><th scope="col">Failed</th><th scope="col">Delivery</th><th scope="col">Reconciliation</th></tr></thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.id}>
                <td>{b.period_start} to {b.period_end}</td><td>{labelOf(b.target)}</td><td>{b.records_sent}</td>
                <td>{b.records_failed}</td><td>{deliveryLabel(b)}</td><td>{reconLabel(b)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
