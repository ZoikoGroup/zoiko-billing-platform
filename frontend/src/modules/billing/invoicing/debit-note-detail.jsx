import SmartReason from "../../../components/SmartReason";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Ban, Download, FilePlus2, ShieldCheck } from "lucide-react";

import { governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import { ErrorState, PageSkeleton, StatusBadge } from "../../../components/billing-shared";
import { Button, Modal, PageHeader } from "../../../components/billing-ui";
import { useAuth } from "../../../context/AuthContext";
import { EInvoiceFacts, GstSplit } from "../tax/india-statutory";
import { DEBIT_READER_ROLES, DEBIT_STATUS } from "./debit-notes";
import { DECISION_REASON_MIN } from "../../../components/DecisionReasonDialog";
import MovedDateNote from "../../../components/MovedDateNote";

/* One debit note: its amounts, the tax by component (CGST / SGST / IGST for India), the IRP facts when it has an
 * e-invoice record, the PDF, and void: a control of the Finance Approver, not an edit
 * (their role only, with a reason, never for a note they asked for themselves; a voided note keeps its number). */

export default function DebitNoteDetailPage() {
  const { id } = useParams();
  const { role, user } = useAuth();
  const [note, setNote] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [voiding, setVoiding] = useState(false);
  const [reason, setReason] = useState("");
  const [actionError, setActionError] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try { setNote(await governedTaxApi.getDebitNote(id)); } catch (err) { setError(err?.message || "Couldn't load the debit note."); }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  if (role && !DEBIT_READER_ROLES.includes(role)) {
    return <div role="alert" className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-700">Debit notes are available to org admins, billing admins and finance approvers.</div>;
  }
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!note) return <PageSkeleton />;

  const money = (v) => formatDisplayCurrency(v, "—", note.currency);
  const canVoid = role === "finance_approver" && note.status === "ISSUED";
  const own = canVoid && user?.id != null && note.created_by === user.id;
  const missing = DECISION_REASON_MIN - reason.trim().length;
  const download = async () => {
    setBusy("pdf"); setActionError(null);
    try { await governedTaxApi.downloadDebitNotePdf(note.id, `debit-note-${note.debit_note_number.replace(/\//g, "-")}.pdf`); }
    catch (err) { setActionError(err?.message || "The PDF could not be downloaded."); }
    finally { setBusy(null); }
  };
  const doVoid = async () => {
    setBusy("void"); setActionError(null);
    try { await governedTaxApi.voidDebit(note.id, reason.trim()); setVoiding(false); setReason(""); await load(); }
    catch (err) { setActionError(err?.message || "Couldn't void the debit note."); }
    finally { setBusy(null); }
  };

  return (
    <div className="space-y-5">
      <PageHeader title={`Debit note ${note.debit_note_number}`} icon={FilePlus2}
                  crumbs={[{ label: "Invoicing", href: "/billing/invoices" }, { label: "Debit notes", href: "/billing/debit-notes" }, { label: note.debit_note_number }]}
                  actions={(
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" icon={Download} loading={busy === "pdf"} onClick={download}>Download PDF</Button>
                    </div>
                  )} />
      <MovedDateNote type="debit_note" id={note.id} />
      {actionError && !voiding && <p role="alert" className="text-sm text-red-800">{actionError}</p>}

      <section aria-label="Debit note summary" className="space-y-3 rounded-3xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge status={note.status} options={DEBIT_STATUS} />
          <span className="text-sm text-slate-700">Issued {formatDisplayDate(note.issue_date)}</span>
        </div>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div><dt className="text-xs text-slate-500">Invoice</dt><dd className="font-medium"><Link className="underline text-brand-700" to={`/billing/invoices/${note.invoice_id}`}>{note.invoice_number || `#${note.invoice_id}`}</Link></dd></div>
          <div><dt className="text-xs text-slate-500">Customer</dt><dd className="font-medium">{note.customer_name || "Not given"}</dd></div>
          <div><dt className="text-xs text-slate-500">{note.tax_name ? `Total excluding ${note.tax_name}` : "Net"}</dt><dd className="font-medium">{money(note.subtotal)}</dd></div>
          <div><dt className="text-xs text-slate-500">{note.tax_name || "Tax"}</dt><dd className="font-medium">{money(note.tax_amount)}</dd></div>
          <div><dt className="text-xs text-slate-500">Total</dt><dd className="font-semibold">{money(note.total_amount)}</dd></div>
          <div className="col-span-2 sm:col-span-3"><dt className="text-xs text-slate-500">Reason</dt><dd className="font-medium">{note.reason}</dd></div>
        </dl>
        {note.status === "VOIDED" && (
          <p role="status" className="text-sm text-red-800">Voided{note.voided_reason ? `: ${note.voided_reason}` : ""}. The number {note.debit_note_number} is never reused.</p>
        )}
      </section>

      <section aria-label="Tax by component" className="space-y-3 rounded-3xl border border-slate-200 bg-white p-6">
        <h2 className="text-sm font-semibold text-slate-900">Tax from the original invoice's snapshot</h2>
        <table className="min-w-full text-sm">
          <caption className="sr-only">Tax lines</caption>
          <thead><tr className="text-left text-xs text-slate-500">
            <th scope="col" className="py-1 pr-3 font-medium">Component</th><th scope="col" className="py-1 pr-3 font-medium">Rate</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Taxable base</th><th scope="col" className="py-1 text-right font-medium">Tax</th>
          </tr></thead>
          <tbody>
            {(note.tax_lines || []).map((l, i) => (
              <tr key={`${l.component_code}-${i}`} className="border-t border-slate-100">
                <td className="py-1.5 pr-3">{l.component_code}</td><td className="py-1.5 pr-3">{Number(l.rate_percent)}%</td>
                <td className="py-1.5 pr-3 text-right">{money(l.taxable_base)}</td><td className="py-1.5 text-right">{money(l.tax_amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <GstSplit components={note.tax_split} currency={note.currency} title="CGST / SGST / IGST split" />
        <EInvoiceFacts einvoice={note.einvoice} />
      </section>

      {canVoid && (
        <section aria-label="Finance control" className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-slate-200 bg-slate-50 p-6">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900"><ShieldCheck size={16} aria-hidden="true" /> Finance control</h2>
            <p className="mt-1 text-sm text-slate-700">{own ? "You asked for this debit note; a different Finance Approver must void it."
              : "Only a Finance Approver can void an issued debit note. It keeps its number, and your reason goes in the audit log."}</p>
          </div>
          <Button variant="secondary" icon={Ban} disabled={own} onClick={() => { setActionError(null); setVoiding(true); }}>Void, as Finance Approver</Button>
        </section>
      )}

      <Modal open={voiding} onClose={busy ? undefined : () => setVoiding(false)} title="Void debit note" icon={Ban}
             description="A voided debit note keeps its number; the number is never reused.">
        <div className="space-y-3">
          {actionError && <p role="alert" className="text-sm text-red-800">{actionError}</p>}
          <label className="block text-sm font-medium text-slate-800" htmlFor="debit-void-reason">Reason (required, at least {DECISION_REASON_MIN} characters)</label>
          <input id="debit-void-reason" className="block w-full rounded-xl border border-slate-200 bg-white text-slate-900 px-3 py-2.5 text-sm" value={reason} onChange={(e) => setReason(e.target.value)} />
          <SmartReason ask={voiding ? { action: "void", type: "debit_note", ids: [note.id] } : null} value={reason} onPick={setReason} />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setVoiding(false)} disabled={busy === "void"}>Cancel</Button>
            <Button variant="primary" loading={busy === "void"} disabled={missing > 0} onClick={doVoid}>Void debit note</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
