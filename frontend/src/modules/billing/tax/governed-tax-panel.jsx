import DateInput from "../../../components/DateInput";
import { useCallback, useEffect, useRef, useState } from "react";
import { Download, RefreshCw, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { getStoredUser } from "../../../api/client";
import { Button } from "../../../components/billing-ui";
import EInvoicePanel, { GstSplit, componentsOfSummary } from "./india-statutory";
import { governedTaxApi, invoiceApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import { confirmFirstPdf, getFirstInvoice } from "../../tax-governance/smartHelpService";
import { actionsChanged } from "../../../service/myActionsService";
import { TaxStatusBadge, ownerLabel } from "./governed-tax-status";
import TaxPointSuggestion from "./tax-point-suggestion";

const titleize = (value) => String(value || "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());

/** Item 257: "AU-GST-DOMESTIC-SERVICES v3 · tax code DIG-STD". */
const sourceOf = (summary, line) => [summary.rule_pack?.code && `${summary.rule_pack.code} v${String(summary.rule_pack.version).replace(/^v/i, "")}`,
  line.tax_code && `tax code ${line.tax_code}`].filter(Boolean).join(" · ");

/** Item 251: "I checked the PDF" for the first invoice of a company that has just moved to automatic tax. The person who looked says
 *  so; it ticks the step in Next step and changes nothing on the invoice. */
export function FirstPdfCheck({ invoiceId }) {
  const [state, setState] = useState(null);               // null | "ask" | "done"
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    let on = true;
    getFirstInvoice().then((r) => {
      const mine = (r?.items || []).find((c) => c.invoice_id === Number(invoiceId));
      if (on && mine?.steps.some((s) => s.key === "pdf" && !s.done)) setState("ask");
    }).catch(() => {});
    return () => { on = false; };
  }, [invoiceId]);
  if (!state) return null;
  const confirm = async () => {
    setBusy(true); setError(null);
    try { await confirmFirstPdf(invoiceId); setState("done"); actionsChanged(); } catch (e) { setError(e?.message || "Couldn't save it. Try again."); } finally { setBusy(false); }
  };
  return state === "done" ? <p role="status" className="text-sm font-medium text-emerald-900">Thank you. The PDF check is recorded.</p> : (
    <div data-testid="first-pdf-check" className="flex flex-wrap items-center gap-3 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-950">
      <span className="min-w-0 flex-1">This is this company's first invoice with automatic tax. Download the PDF, check the names, numbers and tax, then confirm.</span>
      <Button size="sm" loading={busy} onClick={confirm}>I checked the PDF</Button>
      {error && <span role="alert" className="text-red-800">{error}</span>}
    </div>
  );
}

// Governed tax for one invoice (ZB-TAX-ARCH-001 §11, invoice editor/approval):
// net, tax per component, gross, tax date, legal treatment, engine and source
// labels, quote freshness and the reasons issuing is blocked. It shows only
// what the server decided; nothing here computes tax. Renders nothing for
// invoices of a LEGACY_MANUAL seller entity.
/** UK Part D, D1: the tax date of a governed DRAFT. Always visible and editable; when it is missing a person must
 *  choose it (the invoice date is offered, never filled in automatically). Saving works the tax out again. */
export function TaxDateEditor({ invoiceId, taxDate, issueDate, onSaved, taxWord = "VAT" }) {
  const [value, setValue] = useState(taxDate || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  // Follow a saved date that changes on the server. Done while rendering, not in an effect: an effect also runs just after
  // the field first appears, and put the old date back over one that was typed in that moment.
  const [shownFor, setShownFor] = useState(taxDate);
  if (shownFor !== taxDate) { setShownFor(taxDate); setValue(taxDate || ""); }
  const save = async (date) => {
    setBusy(true);
    setError(null);
    try {
      await invoiceApi.update(invoiceId, { tax_date: date });
      await governedTaxApi.ensureQuote(invoiceId);
      await onSaved?.();
    } catch (err) {
      setError(err?.detail || err?.message || "Couldn't save the tax date.");
    } finally {
      setBusy(false);
    }
  };
  const inputId = `tax-date-${invoiceId}`;
  return (
    <div className="space-y-1" data-testid="tax-date-editor">
      {!taxDate && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">This invoice needs a tax date</p>
          <p className="text-xs mt-1">Without it, {taxWord} can't be worked out and the invoice can't be issued.</p>
          {issueDate && (
            <button type="button" disabled={busy} onClick={() => save(issueDate)}
              className="mt-2 inline-flex items-center rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50">
              Use the invoice date ({formatDisplayDate(issueDate)})
            </button>
          )}
        </div>
      )}
      <label htmlFor={inputId} className="block text-xs text-slate-500">Tax date (tax point)</label>
      <div className="flex flex-wrap items-center gap-2">
        <DateInput id={inputId} value={value} disabled={busy} onChange={(e) => setValue(e.target.value)}
          aria-describedby={`${inputId}-help`}
          className="rounded-lg border border-slate-200 px-2 py-1.5 text-sm focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        <button type="button" disabled={busy || !value || value === (taxDate || "")} onClick={() => save(value)}
          className="inline-flex items-center rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          Save tax date
        </button>
      </div>
      <p id={`${inputId}-help`} className="text-xs text-slate-500">
        The date that decides which {taxWord} rate applies. For most services it is the invoice date. Ask your accountant if you are unsure.
      </p>
      {error && <p role="alert" className="text-xs text-red-800">{error}</p>}
    </div>
  );
}

export default function GovernedTaxPanel({ invoiceId, currency, onQuoted, onSummary, issueDate, reload = 0 }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState(null);
  const [quoting, setQuoting] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const load = useCallback(async () => {
    try {
      setError(null);
      setSummary(await governedTaxApi.invoiceSummary(invoiceId));
    } catch (err) {
      setError(err?.message || "Could not load the governed tax summary.");
    }
  }, [invoiceId]);

  useEffect(() => { load(); }, [load, reload]);
  // D2: a governed draft whose result is missing or out of date is worked out when it is opened, the same way as
  // after a save (the server returns the current result if nothing changed; provider tax is never requested).
  const autoTried = useRef(false);
  useEffect(() => {
    const st = summary?.freshness?.status;
    if (!summary?.governed || summary.status !== "DRAFT" || !summary.tax_date || autoTried.current) return;
    if (!["NONE", "STALE", "EXPIRED"].includes(st)) return;
    autoTried.current = true;
    Promise.resolve().then(() => governedTaxApi.ensureQuote(invoiceId))
      .then((res) => { if (res?.action === "created") { load(); onQuoted?.(); } })
      .catch(() => {});
  }, [summary, invoiceId, load, onQuoted]);
  useEffect(() => { onSummary?.(summary); }, [summary, onSummary]);

  const downloadPdf = async () => {
    setDownloading(true);
    try {
      await governedTaxApi.downloadInvoicePdf(invoiceId, `${summary?.status === "DRAFT" ? "draft-" : ""}invoice-${summary?.invoice_number || invoiceId}.pdf`);
    } catch (err) {
      setError(err?.message || "The PDF could not be downloaded.");
    } finally {
      setDownloading(false);
    }
  };

  const requote = async () => {
    setQuoting(true);
    try {
      await governedTaxApi.requestQuote(invoiceId);
      await load();
      onQuoted?.();
    } catch (err) {
      setError(err?.message || "The tax quote request failed.");
    } finally {
      setQuoting(false);
    }
  };

  if (error && !summary) {
    return (
      <section aria-label="Governed tax" className="bg-white rounded-3xl border border-slate-200 p-6">
        <p role="alert" className="text-sm text-red-800">{error}</p>
      </section>
    );
  }
  if (!summary || !summary.governed) return null;

  const status = summary.freshness?.status || "NONE";
  const cur = summary.currency || currency;
  const totals = summary.totals;
  const blocking = summary.blocking_reasons || [];
  const review = (summary.warnings || []).filter((w) => w.code === "PLACE_OF_SUPPLY_REVIEW");      // India: shown openly
  const warnings = (summary.warnings || []).filter((w) => w.code !== "PLACE_OF_SUPPLY_REVIEW");
  const canRequote = summary.status === "DRAFT" && status !== "FRESH";
  // Credit and debit notes start from the invoice's Quick actions (items 91 to 93); this section only explains the tax.
  const role = getStoredUser()?.role;
  const canCredit = status === "COMMITTED" && !["DRAFT", "CANCELLED"].includes(summary.status)
    && ["org_admin", "billing_admin"].includes(role);

  return (
    <section aria-labelledby="governed-tax-heading" className="bg-white rounded-3xl border border-slate-200 p-6 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h4 id="governed-tax-heading" className="text-sm font-semibold text-slate-900">Governed tax</h4>
          <div className="flex flex-wrap items-center gap-2">
            <TaxStatusBadge status={status} />
            {summary.engine_label && <span className="text-xs text-slate-600">{summary.engine_label}</span>}
          </div>
        </div>
        {canRequote && (
          <Button variant="secondary" size="sm" icon={RefreshCw} loading={quoting} onClick={requote}>
            {status === "NONE" ? "Request tax quote" : "Re-quote"}
          </Button>
        )}
        {canCredit && (
          <Button variant="secondary" size="sm" icon={Download} loading={downloading} onClick={downloadPdf}>
            Download tax invoice PDF
          </Button>
        )}
      </div>

      {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      {canCredit && <FirstPdfCheck invoiceId={invoiceId} />}

      {summary.tax_point && (
        <TaxPointSuggestion invoiceId={invoiceId} point={summary.tax_point} onConfirmed={async () => { await load(); onQuoted?.(); }} />
      )}

      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
        {summary.status === "DRAFT" ? (
          <div className="col-span-2 sm:col-span-4">
            <TaxDateEditor taxWord={summary.tax_word || "VAT"} invoiceId={invoiceId} taxDate={summary.tax_date} issueDate={issueDate}
              onSaved={async () => { await load(); onQuoted?.(); }} />
          </div>
        ) : (
          <div>
            <dt className="text-xs text-slate-500">Tax date</dt>
            <dd className="font-medium text-slate-900">{summary.tax_date ? formatDisplayDate(summary.tax_date) : "Not set"}</dd>
          </div>
        )}
        <div>
          <dt className="text-xs text-slate-500">Net</dt>
          <dd className="font-medium text-slate-900">
            {totals ? formatDisplayCurrency(Number(totals.subtotal) - Number(totals.discount_amount || 0), "—", cur) : "Not known yet"}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Tax</dt>
          <dd className="font-medium text-slate-900">
            {totals ? formatDisplayCurrency(totals.tax_amount, "—", cur) : "Not determined"}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Gross</dt>
          <dd className="font-medium text-slate-900">{totals ? formatDisplayCurrency(totals.total_amount, "—", cur) : "Not known yet"}</dd>
        </div>
      </dl>

      {summary.lines?.length > 0 && (
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <caption className="sr-only">Tax by line and component</caption>
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th scope="col" className="py-1 pr-3 font-medium">Line</th>
                <th scope="col" className="py-1 pr-3 font-medium">Legal treatment</th>
                <th scope="col" className="py-1 pr-3 font-medium">Component</th>
                <th scope="col" className="py-1 pr-3 font-medium">Rate</th>
                <th scope="col" className="py-1 pr-3 font-medium text-right">Tax</th>
                <th scope="col" className="py-1 font-medium">Source</th>
              </tr>
            </thead>
            <tbody>
              {summary.lines.flatMap((line) => (line.components?.length ? line.components : [null]).map((comp, i) => (
                <tr key={`${line.line_number}-${comp?.component_code || "none"}-${i}`} className="border-t border-slate-100 align-top">
                  <td className="py-1.5 pr-3">{line.line_number}</td>
                  <td className="py-1.5 pr-3">
                    <span className="font-medium">{titleize(line.outcome)}</span>
                    {line.legal_reason && <span className="block text-xs text-slate-500">{line.legal_reason}</span>}
                  </td>
                  <td className="py-1.5 pr-3">{comp ? comp.label || comp.component_code : "None"}</td>
                  <td className="py-1.5 pr-3">{comp ? `${Number(comp.rate_percent)}%` : "—"}</td>
                  <td className="py-1.5 pr-3 text-right">{formatDisplayCurrency(comp ? comp.tax_amount : 0, "—", cur)}</td>
                  <td className="py-1.5 text-xs text-slate-600">
                    <span className="block font-medium text-slate-800">{sourceOf(summary, line)}</span>
                    {!comp ? null : comp.source
                      ? `${comp.source.source_ref ? `[${comp.source.source_ref}] ` : ""}${comp.source.source_title || ""} · rate version ${comp.source.rate_version_id}`
                      : titleize(comp.rate_source)}
                  </td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
      )}

      <GstSplit components={componentsOfSummary(summary)} currency={cur} title="CGST / SGST / IGST split" />
      <EInvoicePanel documentId={invoiceId} refreshKey={summary.status} />
      {canCredit && (
        <p className="text-xs text-slate-600">
          <Link to="/billing/debit-notes" className="underline text-brand-700">Debit notes</Link>
        </p>
      )}

      {blocking.length > 0 && (
        <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-red-900">
            <ShieldAlert size={16} aria-hidden="true" /> Issuing is blocked
          </p>
          <ul className="mt-2 space-y-2 text-sm text-red-900">
            {blocking.map((b, i) => (
              <li key={`${b.code}-${i}`}>
                <span>{b.reason}</span>
                {b.next_step && <span className="block text-sm font-medium" data-testid="blocking-next-step">{b.next_step}</span>}
                <span className="block text-xs">
                  Who resolves it: {ownerLabel(b.owner)}. {b.resolution}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {review.map((w) => (
        <div key={w.message} role="note" className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="flex items-center gap-2 font-semibold"><ShieldAlert size={16} aria-hidden="true" /> Review before issuing</p>
          <p className="mt-1">{w.message}</p>
        </div>
      ))}

      {warnings.length > 0 && (
        <details className="text-sm text-slate-700">
          <summary className="cursor-pointer">Context notes ({warnings.length})</summary>
          <ul className="mt-2 list-disc pl-5 space-y-1">
            {warnings.map((w, i) => <li key={`${w.code}-${i}`}>{w.message || w.code}</li>)}
          </ul>
        </details>
      )}
    </section>
  );
}
