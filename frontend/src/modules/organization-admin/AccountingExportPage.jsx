import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Download, FileDown, Info, Link2, Package, Send } from "lucide-react";
import { downloadExportJson, downloadExportPackage, getExportContext, listExportBatches, listExportTargets, runExport } from "../../service/accountingExportService";
import { PageHeader, Button, DataTable, Field, FORM_CONTROL_CLASS, Select } from "../../components/billing-ui";
import { ErrorState, Spinner, StatusBadge } from "../../components/billing-shared";
import { formatDisplayDate, formatDisplayDateTime } from "../../utils/billing-helpers";
import PanelSection from "./PanelSection";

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

const GREEN = "bg-emerald-100 text-emerald-700";
const AMBER = "bg-amber-100 text-amber-700";
const RED = "bg-red-100 text-red-700";
const DELIVERY_COLOR = { POSTED: GREEN, DUPLICATE_POSTED: GREEN, QUEUED: AMBER, SUBMITTED_PENDING: AMBER, UNKNOWN: AMBER, BLOCKED: RED, REJECTED: RED, CONFLICT: RED };
const RECON_COLOR = { MATCHED_AS_OF: GREEN, PARTIAL: AMBER, MISMATCH: RED };
const NEUTRAL = "bg-slate-100 text-slate-600";
const badge = (label, color) => <StatusBadge status={label} options={[{ value: label, label, color: color || NEUTRAL }]} />;

const COLUMNS = [
  { key: "period", label: "Period", mobileRole: "title", render: (b) => `${formatDisplayDate(b.period_start)} to ${formatDisplayDate(b.period_end)}` },
  { key: "target", label: "Target", render: (b) => labelOf(b.target) },
  { key: "records_sent", label: "Sent", numeric: true },
  { key: "records_failed", label: "Failed", numeric: true },
  { key: "delivery", label: "Delivery", render: (b) => badge(deliveryLabel(b), DELIVERY_COLOR[b.delivery_state]) },
  { key: "reconciliation", label: "Reconciliation", render: (b) => badge(reconLabel(b), RECON_COLOR[b.reconciliation_state]) },
];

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
      {error ? (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" /><span>{error}</span>
        </div>
      ) : null}
      {/* Always in the page, so a new message is announced by screen readers. */}
      <div role="status" aria-live="polite" className={notice ? "flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800" : "sr-only"}>
        {notice ? <><CheckCircle2 size={16} aria-hidden="true" className="mt-0.5 shrink-0" /><span>{notice}</span></> : null}
      </div>

      <PanelSection title="Export details" icon={Info} aria-label="Export details">
        <dl aria-label="Export context" className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {[["Organization", context?.organization], ["Seller", context?.seller], ["Destination", context?.destination || "ZoikoSuite"],
            ["Environment", context?.environment], ["Data as of", context?.data_as_of ? formatDisplayDateTime(context.data_as_of, { zone: true }) : null]].map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="text-xs font-semibold uppercase tracking-wider text-slate-500">{k}</dt>
              <dd className="mt-1 text-sm font-medium text-slate-800 wrap-anywhere">{v || "Not recorded"}</dd>
            </div>
          ))}
        </dl>
      </PanelSection>

      <PanelSection title="ZoikoSuite" icon={Link2} aria-label="ZoikoSuite connection"
        description={connection?.state === "CONNECTED" ? "Connected" : <>Not connected &middot; {connection?.detail || "Connection unavailable"}</>}
        action={connection?.state === "CONNECTED" ? null : (
          <div className="flex flex-wrap gap-2">
            <Button icon={Send} disabled aria-disabled="true">Send to ZoikoSuite</Button>
            <Button disabled aria-disabled="true">Check connection</Button>
          </div>
        )}>
        <p className="mt-4 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-600">Downloading a file is not the same as posting to ZoikoSuite. Nothing is marked as matched until ZoikoSuite confirms it.</p>
      </PanelSection>

      <PanelSection title="Export a period" icon={FileDown} aria-label="Export a period" description="Choose where to send the records and which dates to include.">
        <div className="mt-5 grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Target" htmlFor="export-target" className="sm:col-span-2 lg:col-span-1">
            <Select id="export-target" value={target} onChange={setTarget} placeholder=""
              options={targets.map((t) => ({ value: t.code, label: t.available ? t.label : `${t.label} (not connected)`, disabled: !t.available }))} />
          </Field>
          <Field label="From" htmlFor="export-from">
            <input id="export-from" type="date" className={FORM_CONTROL_CLASS} value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} />
          </Field>
          <Field label="To" htmlFor="export-to">
            <input id="export-to" type="date" className={FORM_CONTROL_CLASS} value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} />
          </Field>
        </div>
        {targets.filter((t) => !t.available).map((t) => (
          <p key={t.code} className="mt-3 text-xs text-slate-600">{t.label}: {t.reason}</p>
        ))}
        <div className="mt-5 flex flex-col gap-2 border-t border-slate-100 pt-4 sm:flex-row sm:flex-wrap sm:justify-end">
          <Button icon={Package} onClick={downloadPackage} disabled={busy || !start || !end}>Download CSV + JSON package</Button>
          <Button variant="primary" icon={target === "file_json" ? Download : Send} onClick={submit} disabled={busy || !usable || !start || !end}>{target === "file_json" ? "Download JSON file" : "Export period"}</Button>
        </div>
      </PanelSection>

      <DataTable caption="Accounting export history" columns={COLUMNS} data={batches} rowKey={(b) => b.id}
        emptyTitle="No exports yet" emptyMessage="Choose a period and export it." emptyIcon={FileDown} />
    </div>
  );
}
