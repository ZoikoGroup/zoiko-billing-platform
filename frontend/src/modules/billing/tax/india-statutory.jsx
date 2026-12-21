import { useEffect, useState } from "react";
import useCapabilities from "../../../hooks/useCapabilities";
import { FileCheck2, Hourglass } from "lucide-react";

import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";

/* India documents (R2-12): the CGST / SGST (UTGST) / IGST split of a governed document and the IRP (e-invoice)
 * facts. The split only re-groups the components the server committed in the tax snapshot (nothing is computed
 * here); the IRP facts are the authority's answer as stored by the server (IRN, acknowledgement, signed QR). */

export const GST_LABELS = { "IN-CGST": "CGST", "IN-SGST": "SGST", "IN-UTGST": "UTGST", "IN-IGST": "IGST" };
const ORDER = Object.keys(GST_LABELS);

// Exact decimal addition on strings (6 places), so the displayed split adds up the way the server's amounts do.
const SCALE = 6;
function toUnits(value) {
  const [whole, frac = ""] = String(value ?? "0").trim().split(".");
  const sign = whole.startsWith("-") ? -1n : 1n;
  return sign * (BigInt(whole.replace("-", "") || "0") * 10n ** BigInt(SCALE) + BigInt(frac.padEnd(SCALE, "0").slice(0, SCALE)));
}
function fromUnits(units) {
  const neg = units < 0n;
  const abs = neg ? -units : units;
  const s = abs.toString().padStart(SCALE + 1, "0");
  return `${neg ? "-" : ""}${s.slice(0, -SCALE)}.${s.slice(-SCALE)}`;
}

/** [{ component_code, label, rate_percent, tax_amount }] per India GST component and rate, CGST < SGST < UTGST < IGST.
 * `rows` are component rows ({ component_code, rate_percent, tax_amount }); [] when the document has no India GST. */
export function splitGst(rows) {
  const grouped = new Map();
  (rows || []).forEach((r) => {
    if (!GST_LABELS[r.component_code]) return;
    const key = `${r.component_code}|${Number(r.rate_percent)}`;
    const entry = grouped.get(key) || { component_code: r.component_code, label: GST_LABELS[r.component_code], rate_percent: Number(r.rate_percent), units: 0n };
    entry.units += toUnits(r.tax_amount);
    grouped.set(key, entry);
  });
  return [...grouped.values()]
    .sort((a, b) => ORDER.indexOf(a.component_code) - ORDER.indexOf(b.component_code) || a.rate_percent - b.rate_percent)
    .map(({ units, ...e }) => ({ ...e, tax_amount: fromUnits(units).replace(/0{1,4}$/, "") }));
}

/** Components of an invoice tax summary (summary.lines[].components[]). */
export const componentsOfSummary = (summary) => (summary?.lines || []).flatMap((l) => l.components || []);

export function GstSplit({ components, currency, title = "GST split" }) {
  const rows = splitGst(components);
  if (!rows.length) return null;
  return (
    <div aria-label={title}>
      <h5 className="text-xs font-semibold text-slate-700">{title}</h5>
      <table className="mt-1 min-w-full text-sm">
        <caption className="sr-only">India GST by component</caption>
        <thead>
          <tr className="text-left text-xs text-slate-500">
            <th scope="col" className="py-1 pr-3 font-medium">Component</th>
            <th scope="col" className="py-1 pr-3 font-medium">Rate</th>
            <th scope="col" className="py-1 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.component_code}-${r.rate_percent}`} className="border-t border-slate-100">
              <td className="py-1 pr-3 font-medium">{r.label}</td>
              <td className="py-1 pr-3">{r.rate_percent}%</td>
              <td className="py-1 text-right">{formatDisplayCurrency(r.tax_amount, "—", currency)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const STATE_TEXT = {
  PENDING: "Registration pending",
  REGISTERED: "Registered with the IRP",
  REJECTED: "Rejected by the IRP",
  REVIEW_REQUIRED: "Needs review",
  CANCELLED: "IRN cancelled",
};

/** The IRP facts of a document: STATUTORY_PENDING, IRN, acknowledgement, signed QR. `einvoice` is the record view
 * (null = not an IRN document) and `operation` the finalize operation (for the STATUTORY_PENDING state). */
export function EInvoiceFacts({ einvoice, operation }) {
  const pending = operation?.state === "STATUTORY_PENDING";
  if (!einvoice && !pending) return null;
  const state = einvoice?.state;
  const registered = state === "REGISTERED" && einvoice?.irn;
  return (
    <section aria-label="e-Invoice (IRP)" className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <FileCheck2 size={16} aria-hidden="true" />
        <h5 className="text-sm font-semibold text-slate-900">e-Invoice (IRP)</h5>
        <span className="text-xs font-medium text-slate-800">{STATE_TEXT[state] || (pending ? "Registration pending" : state)}</span>
      </div>
      {pending && !registered && (
        <p role="status" className="flex items-start gap-2 text-sm text-amber-900">
          <Hourglass size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>
            STATUTORY_PENDING: the invoice is not issued until the invoice registration portal answers.
            {operation?.next_action ? ` ${operation.next_action}` : ""}
          </span>
        </p>
      )}
      {state === "REJECTED" && (
        <p role="alert" className="text-sm text-red-800">
          The authority refused this invoice{einvoice.last_error_code ? ` (${einvoice.last_error_code})` : ""}. Correct the facts and finalize again; the document number is kept.
        </p>
      )}
      {state === "REVIEW_REQUIRED" && (
        <p role="alert" className="text-sm text-red-800">The authority's answer did not match what was sent, so the invoice is held for review.</p>
      )}
      {state === "CANCELLED" && <p className="text-sm text-slate-700">The IRN was cancelled inside the authority's 24-hour window. This document number is not reused.</p>}
      {einvoice && (
        <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-slate-500">Seller GSTIN</dt><dd className="font-medium">{einvoice.seller_gstin_last4 ? `ending ${einvoice.seller_gstin_last4}` : "—"}</dd></div>
          <div><dt className="text-xs text-slate-500">Document number</dt><dd className="font-medium">{einvoice.doc_number} ({einvoice.financial_year})</dd></div>
          {einvoice.irn && <div className="sm:col-span-2"><dt className="text-xs text-slate-500">IRN</dt><dd className="break-all font-mono text-xs">{einvoice.irn}</dd></div>}
          {einvoice.ack_no && <div><dt className="text-xs text-slate-500">Acknowledgement number</dt><dd className="font-medium">{einvoice.ack_no}</dd></div>}
          {einvoice.ack_date && <div><dt className="text-xs text-slate-500">Acknowledgement date</dt><dd className="font-medium">{formatDisplayDate(einvoice.ack_date)}</dd></div>}
        </dl>
      )}
      {registered && einvoice.signed_qr && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium text-slate-800">Signed QR code (authority payload)</summary>
          <p className="mt-1 text-xs text-slate-600">The PDF prints this payload as a QR code.</p>
          <pre className="mt-1 max-h-32 overflow-auto break-all whitespace-pre-wrap rounded-lg bg-white p-2 font-mono text-xs" aria-label="Signed QR payload">{einvoice.signed_qr}</pre>
        </details>
      )}
    </section>
  );
}

/** Loads the IRP record and the finalize operation of a document. A 404 (or a refused role) means "not an IRN
 * document": nothing is shown. */
export default function EInvoicePanel({ documentId, documentType = "invoice", refreshKey }) {
  const [einvoice, setEinvoice] = useState(null);
  const [operation, setOperation] = useState(null);

  const { can } = useCapabilities();
  const allowed = can("einvoice.read");

  useEffect(() => {
    if (!allowed) return undefined;          // a role that cannot read them does not ask
    let live = true;
    // The server answers {applicable: false} (200) for an own document with no IRN record: nothing to show.
    const quiet = (fn) => Promise.resolve().then(fn).then((body) => (body && body.applicable === false ? null : body)).catch(() => null);
    (async () => {
      const [record, op] = await Promise.all([
        quiet(() => governedTaxApi.einvoice(documentId, documentType)),
        quiet(() => governedTaxApi.latestOperation(documentId, documentType)),
      ]);
      if (live) { setEinvoice(record || null); setOperation(op || null); }
    })();
    return () => { live = false; };
  }, [allowed, documentId, documentType, refreshKey]);

  return <EInvoiceFacts einvoice={einvoice} operation={operation} />;
}
