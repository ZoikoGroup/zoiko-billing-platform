import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Download, FileDown, Info, Link2, Package, Send } from "lucide-react";
import { downloadExportJson, downloadExportPackage, getExportContext, listExportBatches, listExportDownloads, listExportTargets, runExport } from "../../service/accountingExportService";
import { datePlaceholder, formatOrgDate, formatOrgDateTime, isoToOrgDate, orgDateToIso } from "../../utils/orgDate";
import { PageHeader, Button, DataTable, Field, FORM_CONTROL_CLASS, Select } from "../../components/billing-ui";
import { ErrorState, Spinner, StatusBadge } from "../../components/billing-shared";
import PanelSection from "./PanelSection";

const LABELS = { file_json: "JSON file download", zoikosuite: "ZoikoSuite" };
const NOT_CONNECTED = "Not connected \u2014 available once your ZoikoSuite connection is set up";
const NOTHING = "Nothing to export for this period";
const WHEN_CONNECTED = "Available once ZoikoSuite is connected";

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

const runColumns = (fmt) => [
  { key: "period", label: "Period", mobileRole: "title", render: (b) => `${formatOrgDate(b.period_start, fmt)} to ${formatOrgDate(b.period_end, fmt)}` },
  { key: "target", label: "Target", render: (b) => labelOf(b.target) },
  { key: "records_sent", label: "Sent", numeric: true },
  { key: "records_failed", label: "Failed", numeric: true },
  { key: "delivery", label: "Delivery", render: (b) => badge(deliveryLabel(b), DELIVERY_COLOR[b.delivery_state]) },
  { key: "reconciliation", label: "Reconciliation", render: (b) => badge(reconLabel(b), RECON_COLOR[b.reconciliation_state]) },
];

/** Readable name for a target code; the code itself is never shown. */
const labelOf = (code) => LABELS[code] || "Other target";

const downloadColumns = (fmt, sellerName) => [
  { key: "when", label: "Downloaded", mobileRole: "title", render: (d) => formatOrgDateTime(d.downloaded_at, fmt) },
  { key: "by", label: "Downloaded by", render: (d) => d.downloaded_by },
  { key: "format", label: "Format", render: (d) => d.format },
  { key: "file", label: "File", render: (d) => <span className="wrap-anywhere">{d.file}</span> },
  { key: "seller", label: "Seller", render: (d) => sellerName(d.seller_entity_id) },
  { key: "period", label: "Period", render: (d) => (d.period_start ? `${formatOrgDate(d.period_start, fmt)} to ${formatOrgDate(d.period_end, fmt)}` : "\u2014") },
];

/** A date typed in the organization's style (dd/mm/yyyy for India); the value handed up is always YYYY-MM-DD, or "" while incomplete. */
function OrgDateInput({ id, value, onChange, format, min, max }) {
  const [text, setText] = useState(isoToOrgDate(value, format));
  useEffect(() => { setText((cur) => (orgDateToIso(cur, format) === value ? cur : isoToOrgDate(value, format))); }, [value, format]);
  const iso = orgDateToIso(text, format);
  const outOfRange = !!iso && ((min && iso < min) || (max && iso > max));
  return (
    <>
      <input id={id} type="text" inputMode="numeric" autoComplete="off" className={FORM_CONTROL_CLASS} placeholder={datePlaceholder(format)}
        value={text} aria-invalid={(!!text && !iso) || outOfRange || undefined}
        onChange={(e) => { setText(e.target.value); onChange(orgDateToIso(e.target.value, format)); }} />
      {text && !iso ? <p className="mt-1 text-xs text-red-700">Use {datePlaceholder(format)}.</p> : null}
      {outOfRange ? <p className="mt-1 text-xs text-red-700">The end date is before the start date.</p> : null}
    </>
  );
}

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

/** Accounting export: download a period for one seller (CSV + JSON package), or, once connected, send it to ZoikoSuite. */
export default function AccountingExportPage() {
  const [batches, setBatches] = useState(null);
  const [downloads, setDownloads] = useState([]);
  const [targets, setTargets] = useState([]);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [sellerId, setSellerId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [connection, setConnection] = useState(null);
  const [context, setContext] = useState(null);

  const load = useCallback(async () => {
    try {
      const [b, t] = await Promise.all([listExportBatches(), listExportTargets()]);
      getExportContext().then((c) => {
        setContext(c || null);
        setSellerId((cur) => cur || (c?.default_seller_id ? String(c.default_seller_id) : ""));
      }).catch(() => setContext(null));
      listExportDownloads().then((d) => setDownloads(d?.items || [])).catch(() => setDownloads([]));
      setConnection(t?.connection || null);
      setBatches(b.items || []);
      setTargets(normaliseTargets(t));
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the export history.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const fmt = context?.date_format || "DD-MM-YYYY";
  const sellers = context?.sellers || [];
  const sellerName = (id) => {
    const s = sellers.find((x) => String(x.id) === String(id));
    return s ? `${s.legal_name}${s.country_code ? ` (${s.country_code})` : ""}` : "All sellers";
  };
  const zoikosuite = targets.find((t) => t.code === "zoikosuite");
  const connected = !!zoikosuite && zoikosuite.available;
  const body = (extra = {}) => ({ period_start: start, period_end: end, ...(sellerId ? { seller_entity_id: Number(sellerId) } : {}), ...extra });
  const ready = !!start && !!end && end >= start;

  const downloadPackage = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      const res = await downloadExportPackage(body());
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
        listExportDownloads().then((d) => setDownloads(d?.items || [])).catch(() => {});
      }
    } catch (e) {
      setError(e?.message || "The download failed.");
    } finally {
      setBusy(false);
    }
  };

  const downloadLegacy = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      const doc = await downloadExportJson(body());
      if (!doc || doc.nothing_to_export || !(doc.records || []).length) {
        setNotice(NOTHING);
      } else {
        saveJsonFile(doc);
        setNotice(`Downloaded ${doc.record_count} records as a JSON file. Downloaded \u2014 not posted to ZoikoSuite.`);
        listExportDownloads().then((d) => setDownloads(d?.items || [])).catch(() => {});
      }
    } catch (e) {
      setError(e?.message || "The download failed.");
    } finally {
      setBusy(false);
    }
  };

  const sendToZoikoSuite = async () => {
    if (!connected) return;
    setBusy(true); setNotice(""); setError("");
    try {
      const res = await runExport({ target: "zoikosuite", period_start: start, period_end: end });
      if (res?.nothing_to_export) {
        setNotice(NOTHING);
      } else {
        await load();
        setNotice("Export finished. The history below is up to date.");
      }
    } catch (e) {
      setError(e?.message || "The export failed.");
    } finally {
      setBusy(false);
    }
  };

  if (error && batches === null) return <ErrorState message={error} onRetry={load} />;
  if (batches === null) return <Spinner />;
  const chosenSeller = sellers.find((s) => String(s.id) === String(sellerId));
  return (
    <div className="space-y-6">
      <PageHeader title="Accounting export" description="Download your invoices, payments, tax and credit/debit notes for a period, one seller at a time. Re-running a period never duplicates." icon={FileDown} />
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
          {[["Organization", context?.organization], ["Seller", chosenSeller ? sellerName(chosenSeller.id) : context?.seller],
            ["Destination", context?.destination || "File download"], ["Environment", context?.environment || "Production"],
            ["Data as of", context?.data_as_of ? formatOrgDateTime(context.data_as_of, fmt) : null]].map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="text-xs font-semibold uppercase tracking-wider text-slate-500">{k}</dt>
              <dd className="mt-1 text-sm font-medium text-slate-800 wrap-anywhere">{v || "\u2014"}</dd>
            </div>
          ))}
        </dl>
      </PanelSection>

      <PanelSection title="Export a period" icon={FileDown} aria-label="Export a period" description="Choose the seller and the dates to include.">
        <div className="mt-5 grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Seller" htmlFor="export-seller" className="sm:col-span-2 lg:col-span-1">
            <Select id="export-seller" value={sellerId} onChange={setSellerId} placeholder="All sellers"
              options={sellers.map((s) => ({ value: String(s.id), label: `${s.legal_name}${s.country_code ? ` (${s.country_code})` : ""}${s.is_default ? " \u2014 primary" : ""}` }))} />
          </Field>
          <Field label="From" htmlFor="export-from">
            <OrgDateInput id="export-from" value={start} onChange={setStart} format={fmt} max={end || undefined} />
          </Field>
          <Field label="To" htmlFor="export-to">
            <OrgDateInput id="export-to" value={end} onChange={setEnd} format={fmt} min={start || undefined} />
          </Field>
        </div>
        <div className="mt-5 flex flex-col gap-2 border-t border-slate-100 pt-4 sm:flex-row sm:flex-wrap sm:justify-end">
          <Button variant="primary" icon={Package} onClick={downloadPackage} disabled={busy || !ready}>Download CSV + JSON package</Button>
        </div>
        <details className="mt-4 rounded-xl border border-slate-200 p-3" data-testid="legacy-format">
          <summary className="cursor-pointer text-sm font-semibold text-slate-700">Legacy format</summary>
          <p className="mt-2 text-xs leading-5 text-slate-600">
            The older single JSON file. Kept for systems that already read it; it has no manifest or CSV files. New work should use the CSV + JSON package above.
          </p>
          <div className="mt-3"><Button icon={Download} onClick={downloadLegacy} disabled={busy || !ready}>Download JSON file (legacy)</Button></div>
        </details>
      </PanelSection>

      <PanelSection title="ZoikoSuite" icon={Link2} aria-label="ZoikoSuite connection"
        description={connection?.state === "CONNECTED" ? "Connected" : <>Not connected &middot; {connection?.detail || "Connection unavailable"}</>}
        action={(
          <div className="flex flex-wrap gap-2" title={connected ? undefined : WHEN_CONNECTED}>
            <Button icon={Send} onClick={sendToZoikoSuite} disabled={!connected || busy || !ready} aria-disabled={!connected || undefined}
              title={connected ? undefined : WHEN_CONNECTED}>Send to ZoikoSuite</Button>
            <Button disabled={!connected} aria-disabled={!connected || undefined} title={connected ? undefined : WHEN_CONNECTED}>Check connection</Button>
          </div>
        )}>
        <p className="mt-4 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-600">Downloading a file is not the same as posting to ZoikoSuite. Nothing is marked as matched until ZoikoSuite confirms it.</p>
      </PanelSection>

      <DataTable caption="Downloads" columns={downloadColumns(fmt, sellerName)} data={downloads} rowKey={(d) => d.id}
        emptyTitle="No downloads yet" emptyMessage="Choose a period and download it." emptyIcon={FileDown} />

      {batches.length ? (
        <DataTable caption="ZoikoSuite runs" columns={runColumns(fmt)} data={batches} rowKey={(b) => b.id}
          emptyTitle="No ZoikoSuite runs" emptyMessage="" emptyIcon={FileDown} />
      ) : null}
    </div>
  );
}
