import { ROLE_LABELS } from "../../../config/roles";
import ConfirmDialog from "../../../components/ConfirmDialog";
import DecisionReasonDialog from "../../../components/DecisionReasonDialog";
import { useState, useEffect, useCallback } from "react";
import { useParams, useNavigate } from "react-router-dom";
import {
  ArrowLeft, RefreshCw, AlertCircle, Loader2, Send, CheckCircle,
  Ban, Printer, Download, Mail, X, Receipt, Wallet,
} from "lucide-react";
import { creditNoteApi, governedTaxApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate, deductionSign } from "../../../utils/billing-helpers";
import { useTerminology } from "../utils/TerminologyContext";
import { useAuth } from "../../../context/AuthContext";
import { StatusBadge } from "../../../components/billing-shared";
import { PageHeader, Button, Modal, ActivityTimeline, CommunicationHistory } from "../../../components/billing-ui";

import { amountInputProps, amountDecimalsError } from "../../../utils/currency";
import MovedDateNote from "../../../components/MovedDateNote";
const STATUS_OPTIONS = [
  { value: "draft", label: "Waiting for approval", color: "bg-amber-100 text-amber-800" },
  { value: "approved", label: "Approved", color: "bg-indigo-100 text-indigo-700" },
  { value: "issued", label: "Issued", color: "bg-blue-100 text-blue-700" },
  { value: "partially_applied", label: "Partially Applied", color: "bg-amber-100 text-amber-700" },
  { value: "fully_applied", label: "Fully Applied", color: "bg-emerald-100 text-emerald-700" },
  { value: "voided", label: "Voided", color: "bg-red-100 text-red-700" },
];

const inputClass = "block w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30";
const cardClass = "rounded-3xl border border-slate-200 bg-white p-6 card-shadow";
const labelClass = "text-xs font-medium uppercase tracking-wider text-slate-600";

// Approval is restricted to Finance Approver only (P0-9: Super Admins no longer approve tenant finance actions) by design --
// maker-checker separation of duties, enforced by the backend's
// get_current_finance_approver dependency (same roles as refund approval).
// This only decides between the button and an explanation; it is never the
// authorization decision itself.
const CAN_APPROVE_CREDIT_NOTE_ROLES = ["finance_approver"];

export default function CreditNoteDetailPage() {
  const { singular, getLabel } = useTerminology();
  const { role } = useAuth();
  const canApprove = CAN_APPROVE_CREDIT_NOTE_ROLES.includes(role);
  const { id } = useParams();
  const navigate = useNavigate();

  const [cn, setCn] = useState(null);
  const [applications, setApplications] = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [communications, setCommunications] = useState([]);
  const [creditBalance, setCreditBalance] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionLoading, setActionLoading] = useState(null);
  const [confirmAction, setConfirmAction] = useState(null);

  const [showApplyModal, setShowApplyModal] = useState(false);
  const [applyForm, setApplyForm] = useState({ invoice_id: "", amount: "" });
  const [showVoidModal, setShowVoidModal] = useState(false);
  const [voidReason, setVoidReason] = useState("");
  const [sendResult, setSendResult] = useState(null);
  const [formError, setFormError] = useState(null);

  const fetchCreditNote = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const data = await creditNoteApi.get(id);
      setCn(data);
      creditNoteApi.listApplications(id).then((d) => setApplications(Array.isArray(d) ? d : [])).catch(() => setApplications([]));
      creditNoteApi.getTimeline(id).then((d) => setTimeline(d?.entries || [])).catch(() => setTimeline([]));
      creditNoteApi.listCommunications(id).then((d) => setCommunications(Array.isArray(d) ? d : [])).catch(() => setCommunications([]));
      if (data?.customer_id) {
        creditNoteApi.getCustomerBalance(data.customer_id).then(setCreditBalance).catch(() => setCreditBalance(null));
      }
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load credit note");
    } finally {
      if (!silent) setLoading(false);
    }
  }, [id]);

  useEffect(() => { fetchCreditNote(); }, [fetchCreditNote]);

  const handleAction = async (action, actionFn) => {
    setActionLoading(action);
    setError(null);
    try {
      await actionFn();
      await fetchCreditNote({ silent: true });
    } catch (err) {
      setError(err?.detail || err?.message || `Failed to ${action} credit note`);
    } finally {
      setActionLoading(null);
    }
  };

  const handleSendEmail = async () => {
    setActionLoading("send-email");
    setSendResult(null);
    try {
      const result = await creditNoteApi.sendEmail(id);
      if (result?.email_delivered === false) {
        setSendResult({ error: result.message || "Could not deliver the email." });
      } else {
        setSendResult(result);
      }
      await fetchCreditNote({ silent: true });
    } catch (err) {
      setSendResult({ error: err?.detail || err?.message || "Failed to send credit note email" });
    } finally {
      setActionLoading(null);
    }
  };

  const handleApply = async () => {
    if (!cn) return;
    const amount = Number(applyForm.amount);
    if (!amount || amount <= 0) { setFormError("Amount must be greater than 0"); return; }
    const decimalsError = amountDecimalsError(applyForm.amount, cn.currency, "Amount");
    if (decimalsError) { setFormError(decimalsError); return; }
    if (amount > Number(cn.remaining_amount || 0)) {
      setFormError(`Amount cannot exceed the remaining credit balance of ${formatDisplayCurrency(cn.remaining_amount, "—", currency)}`);
      return;
    }
    try {
      setActionLoading("apply");
      setFormError(null);
      await creditNoteApi.applyToInvoice(cn.id, {
        invoice_id: Number(applyForm.invoice_id),
        amount: Number(applyForm.amount),
      });
      setShowApplyModal(false);
      await fetchCreditNote({ silent: true });
    } catch (err) {
      setFormError(err?.detail || err?.message || "Failed to apply credit note");
    } finally {
      setActionLoading(null);
    }
  };

  // The PDF is made by the server, which prints the seller's and the buyer's FULL tax numbers (the browser only
  // ever holds masked values, so a document built here would carry masked numbers).
  const handlePdf = async (print) => {
    if (!cn) return;
    try {
      await governedTaxApi[print ? "printCreditNotePdf" : "downloadCreditNotePdf"](cn.id, `${(cn.credit_note_number || `credit-note-${cn.id}`).replace(/[^a-zA-Z0-9-_]/g, "_")}.pdf`);
    } catch (err) {
      setFormError(err?.message || "The PDF could not be downloaded.");
    }
  };
  const handleDownloadPdf = () => handlePdf(false);

  if (loading) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes", href: "/billing/credit-notes" }, { label: "Credit Note" }]}
          title="Credit Note"
          description="Loading credit note details…"
          icon={Receipt}
        />
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-brand-500" />
        </div>
      </div>
    );
  }

  if (error && !cn) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes", href: "/billing/credit-notes" }, { label: "Credit Note" }]}
          title="Credit Note"
          description="Error loading credit note"
          icon={Receipt}
          actions={<Button variant="secondary" icon={ArrowLeft} onClick={() => navigate("/billing/credit-notes")}>Back</Button>}
        />
        <div className="flex flex-col items-center justify-center py-12 text-center">
          <AlertCircle className="h-10 w-10 text-red-400 mb-3" />
          <p className="text-sm text-red-600 mb-3">{error}</p>
          <Button variant="primary" icon={RefreshCw} onClick={fetchCreditNote}>Retry</Button>
        </div>
      </div>
    );
  }

  if (!cn) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes", href: "/billing/credit-notes" }, { label: "Credit Note" }]}
          title="Credit Note"
          description="Credit note not found"
          icon={Receipt}
          actions={<Button variant="secondary" icon={ArrowLeft} onClick={() => navigate("/billing/credit-notes")}>Back</Button>}
        />
        <div className="flex flex-col items-center justify-center py-12 text-center">
          <Receipt className="h-10 w-10 text-slate-300 mb-3" />
          <p className="text-sm font-medium text-slate-500">Credit note not found</p>
        </div>
      </div>
    );
  }

  const currency = cn.currency;
  const isDraft = cn.status === "draft";
  const isApproved = cn.status === "approved";
  const canApply = cn.status === "issued" || cn.status === "partially_applied";
  // A credit reversed from its invoice is issued and taken off that invoice in one step; typed credits keep both steps (item 94).
  const oneStep = isApproved && Boolean(cn.governed_tax && cn.invoice_id);
  const isIssued = canApply || cn.status === "fully_applied";
  const dated = isIssued ? `issued ${formatDisplayDate(cn.issue_date)}` : `created ${formatDisplayDate(cn.created_at || cn.issue_date)}`;
  const amount = (v) => formatDisplayCurrency(v, "—", currency);
  const approvedBy = cn.approved_by_name ? `Approved by ${cn.approved_by_name}.` : "Approved.";
  const nextStep = isApproved ? `${approvedBy} Next: ${oneStep ? `issue it and apply it to ${cn.invoice_number}` : "issue it to the customer"}.`
    : canApply && Number(cn.remaining_amount) > 0
      ? (cn.governed_tax && cn.status === "partially_applied"
        ? `${amount(cn.remaining_amount)} is left as credit for the customer.` : "Next: apply it to an invoice.")
      : null;
  const canEmail = cn.status === "issued" || cn.status === "partially_applied" || cn.status === "fully_applied";
  const canVoid = cn.status !== "voided" && cn.status !== "fully_applied";

  const timelineEntries = timeline.map((entry, i) => ({
    id: entry.id || `timeline-${i}`,
    eventType: entry.event_type || "activity",
    title: entry.title || (entry.event_type || "Activity").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
    description: entry.description,
    timestamp: entry.timestamp,
    actor: entry.actor_name || entry.user_name || entry.created_by_name || "System",
    status: entry.metadata?.to_status || entry.event_type,
    recipient: entry.metadata?.recipient,
    amount: entry.metadata?.amount ? formatDisplayCurrency(entry.metadata.amount, "—", currency) : undefined,
  }));

  const communicationEntries = communications.map((comm, i) => ({
    id: comm.id || `comm-${i}`,
    type: (comm.event_type || comm.type || "Communication").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
    recipient: comm.recipient || comm.email_to,
    subject: comm.subject || (cn.credit_note_number ? `Credit Note ${cn.credit_note_number}` : "Credit note communication"),
    status: (comm.status || (comm.event_type?.includes("failed") ? "failed" : comm.event_type?.includes("delivered") ? "delivered" : "sent") || "recorded").toLowerCase(),
    createdAt: comm.created_at,
    sentAt: comm.sent_at,
    deliveredAt: comm.delivered_at,
    openedAt: comm.opened_at,
    failedAt: comm.failed_at,
    reminderNumber: comm.reminder_number,
    attachments: comm.attachments,
    providerResponse: comm.provider_response || comm.error_message,
    preview: comm.body_preview || comm.message,
  }));

  return (
    <>
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes", href: "/billing/credit-notes" }, { label: cn.credit_note_number || `#${id}` }]}
          title={cn.credit_note_number || `#${id}`}
          description={`${cn.customer_name || `${singular} #${cn.customer_id || "—"}`} · ${currency} · ${(cn.credit_note_type || "").replace(/_/g, " ")} · ${dated}`}
          icon={Receipt}
          meta={<StatusBadge status={cn.status} options={STATUS_OPTIONS} />}
          actions={
            <>
              <Button variant="secondary" icon={Download} onClick={handleDownloadPdf}>Download</Button>
              <Button variant="secondary" icon={ArrowLeft} onClick={() => navigate("/billing/credit-notes")}>Back</Button>
            </>
          }
        />
        <MovedDateNote type="credit_note" id={cn.id} />

        {cn.adjustment_note_warning && (
          <div role="status" data-testid="adjustment-note-warning"
            className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{cn.adjustment_note_warning}</span>
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{error}</span>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss error" className="shrink-0 opacity-70 hover:opacity-100"><X className="h-4 w-4" /></button>
          </div>
        )}

        {/* ── HEADER: Summary + Quick Actions ── */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_320px]">
          <div className={cardClass}>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <p className={labelClass}>Credit Note Summary</p>
                <h2 className="mt-1 text-xl font-bold text-slate-900">{cn.customer_name || `${singular} #${cn.customer_id || "—"}`}</h2>
                <p className="mt-1 text-sm text-slate-500">
                  {cn.credit_note_number || `#${id}`} &middot; {currency} &middot; {(cn.credit_note_type || "").replace(/_/g, " ")} &middot; {dated}
                </p>
                {cn.invoice_id && (
                  <button onClick={() => navigate(`/billing/invoices/${cn.invoice_id}`)} className="mt-0.5 text-xs text-brand-600 hover:underline">
                    Against Invoice {cn.invoice_number}
                  </button>
                )}
              </div>
            </div>
            {nextStep && <p data-testid="next-step" className="mt-4 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-medium text-blue-900">{nextStep}</p>}
            {cn.governed_tax && <p className="mt-3 text-xs text-slate-600">The tax was taken back from {cn.invoice_number} exactly as it was charged. The amounts can&apos;t be edited.</p>}
            <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg bg-slate-50 p-4">
                <p className="text-xs font-medium text-slate-500">Subtotal</p>
                <p className="mt-1 text-lg font-bold text-slate-900 whitespace-nowrap">{formatDisplayCurrency(cn.subtotal || 0, "—", currency)}</p>
              </div>
              <div className="rounded-lg bg-slate-50 p-4">
                <p className="text-xs font-medium text-slate-500">Discount</p>
                <p className={`mt-1 text-lg font-bold ${Number(cn.discount_amount || 0) > 0 ? "text-red-600" : "text-slate-800"} whitespace-nowrap`}>{deductionSign(cn.discount_amount || 0)}{formatDisplayCurrency(cn.discount_amount || 0, "—", currency)}</p>
              </div>
              <div className="rounded-lg bg-slate-50 p-4">
                <p className="text-xs font-medium text-slate-500">Tax</p>
                <p className="mt-1 text-lg font-bold text-slate-900 whitespace-nowrap">{formatDisplayCurrency(cn.tax_amount || 0, "—", currency)}</p>
              </div>
              <div className="rounded-lg bg-slate-50 p-4">
                <p className="text-xs font-medium text-slate-500">Total</p>
                <p className="mt-1 text-lg font-bold text-brand-600 whitespace-nowrap">{formatDisplayCurrency(cn.total_amount, "—", currency)}</p>
              </div>
            </div>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-lg bg-amber-50 p-4">
                {applications.map((app) => (
                  <p key={app.id} className="text-sm font-semibold text-slate-900">Applied to {app.invoice_number || "an invoice"}: {amount(app.amount)}</p>
                ))}
                {cn.status === "voided" ? <p className="text-sm font-semibold text-slate-700">Voided: nothing is credited</p>
                  : (Number(cn.remaining_amount) > 0 || applications.length === 0) && <p className="text-sm font-semibold text-amber-800">Not yet applied: {amount(cn.remaining_amount)}</p>}
              </div>
              <div className="rounded-lg bg-slate-50 p-4">
                <p className="text-xs font-medium text-slate-500">Reason</p>
                <p className="mt-1 text-sm font-medium text-slate-900">{cn.reason || "—"}</p>
              </div>
            </div>
          </div>
          <div className="rounded-3xl border border-slate-200 bg-white p-5 card-shadow">
            <p className={labelClass}>Quick Actions</p>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button size="sm" variant="secondary" icon={Printer} onClick={() => handlePdf(true)} className="w-full">Print</Button>
              <Button size="sm" variant="secondary" icon={Download} onClick={handleDownloadPdf} className="w-full">Download</Button>
              {isDraft && (canApprove ? (
                <Button size="sm" variant="secondary" icon={CheckCircle} loading={actionLoading === "approve"} onClick={() => setConfirmAction("approve")} className="col-span-2 w-full">Approve</Button>
              ) : (
                <div className="col-span-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800" title="Only a Finance Approver can approve this credit note. This separation of duties cannot be bypassed from your role.">
                  <span className="font-medium">Approval requires a Finance Approver.</span> Ask your Finance Approver to review this credit note — your role ({ROLE_LABELS[role] || role || "unknown"}) cannot approve it. They decide it in Approvals and you will be told the result.
                </div>
              ))}
              {isApproved && (
                <Button size="sm" variant="primary" icon={Send} loading={actionLoading === "issue"} onClick={() => setConfirmAction("issue")} className="col-span-2 w-full">{oneStep ? `Issue and apply to ${cn.invoice_number}` : "Issue"}</Button>
              )}
              {canApply && (
                <Button size="sm" variant="primary" icon={Wallet} onClick={() => { setApplyForm({ invoice_id: cn.invoice_id ? String(cn.invoice_id) : "", amount: String(cn.remaining_amount || "") }); setFormError(null); setShowApplyModal(true); }} className="col-span-2 w-full">Apply to Invoice</Button>
              )}
              {canEmail && (
                <Button size="sm" variant="secondary" icon={Mail} loading={actionLoading === "send-email"} onClick={handleSendEmail} className="col-span-2 w-full">Email</Button>
              )}
              {canVoid && (
                <Button size="sm" variant="danger" icon={Ban} loading={actionLoading === "void"} onClick={() => { setVoidReason(""); setShowVoidModal(true); }} className="col-span-2 w-full">Void</Button>
              )}
            </div>
          </div>
        </div>

        {/* ── CUSTOMER INFORMATION ── */}
        <div className={cardClass}>
          <h3 className="text-lg font-semibold text-slate-900 mb-4">{singular} Information</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="space-y-3">
              <div>
                <p className={labelClass}>Name</p>
                <p className="text-sm font-semibold text-slate-900 mt-0.5">{cn.customer_name || "—"}</p>
              </div>
              <div>
                <p className={labelClass}>Email</p>
                <p className="text-sm text-slate-900 mt-0.5">{cn.customer_email || "—"}</p>
              </div>
              <div>
                <p className={labelClass}>Phone</p>
                <p className="text-sm text-slate-900 mt-0.5">{cn.customer_phone || "—"}</p>
              </div>
            </div>
            <div className="space-y-3">
              <div>
                <p className={labelClass}>Billing Address</p>
                <p className="text-sm text-slate-900 mt-0.5 whitespace-pre-line">{cn.customer_billing_address || "—"}</p>
              </div>
              <div>
                <p className={labelClass}>Outstanding Credit Balance</p>
                <p className="text-sm font-semibold text-emerald-700 mt-0.5">
                  {creditBalance ? formatDisplayCurrency(creditBalance.outstanding_credit_balance, "—", currency) : "—"}
                </p>
                {creditBalance && <p className="text-xs text-slate-500">{creditBalance.credit_note_count} credit note(s) total</p>}
              </div>
              {!(cn.exchange_rate == null || Number(cn.exchange_rate) === 1) && (
                <div>
                  <p className={labelClass}>Exchange Rate</p>
                  <p className="text-sm text-slate-900 mt-0.5 font-mono">{Number(cn.exchange_rate).toFixed(6)}</p>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* ── APPLICATIONS ── */}
        <div className={cardClass}>
          <h3 className="text-lg font-semibold text-slate-900 mb-4">Invoice Applications</h3>
          {applications.length === 0 ? (
            <p className="text-sm text-slate-500">No applications yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100 text-xs font-medium text-slate-500 uppercase tracking-wider">
                  <th className="text-left py-2">Invoice</th>
                  <th className="text-right py-2">Amount</th>
                  <th className="text-right py-2">Date</th>
                </tr>
              </thead>
              <tbody>
                {applications.map((app) => (
                  <tr key={app.id} className="border-b border-slate-50 last:border-0">
                    <td className="py-2">
                      <button onClick={() => navigate(`/billing/invoices/${app.invoice_id}`)} className="text-brand-600 hover:underline">
                        {app.invoice_number || "View invoice"}
                      </button>
                    </td>
                    <td className="py-2 text-right font-medium">{formatDisplayCurrency(app.amount, "—", currency)}</td>
                    <td className="py-2 text-right text-slate-500">{formatDisplayDate(app.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          )}
        </div>

        {(cn.voided_at || cn.approved_at) && (
          <div className={cardClass}>
            <h4 className="text-sm font-semibold text-slate-900 mb-3">Audit History</h4>
            <div className="space-y-2 text-sm">
              {cn.approved_at && (
                <div className="flex justify-between"><span className="text-slate-500">Approved</span><span className="font-medium">{formatDisplayDate(cn.approved_at)}</span></div>
              )}
              {cn.voided_at && (
                <>
                  <div className="flex justify-between"><span className="text-slate-500">Voided</span><span className="font-medium text-red-600">{formatDisplayDate(cn.voided_at)}</span></div>
                  {cn.voided_reason && <p className="text-xs text-slate-500">Reason: {cn.voided_reason}</p>}
                </>
              )}
            </div>
          </div>
        )}

        {/* -- ACTIVITY TIMELINE -- */}
        <div className={cardClass}>
          <h3 className="text-lg font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <RefreshCw className="h-4 w-4 text-brand-500" /> Activity Timeline
          </h3>
          <ActivityTimeline entries={timelineEntries} emptyMessage="No activity recorded for this credit note yet." />
        </div>

        {/* -- COMMUNICATIONS -- */}
        <div className={cardClass}>
          <h3 className="text-lg font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <Mail className="h-4 w-4 text-brand-500" /> Communication History
          </h3>
          <CommunicationHistory entries={communicationEntries} emptyMessage="No communications sent for this credit note yet." />
        </div>
      </div>

      {sendResult && !sendResult.error && (
        <div className="fixed bottom-6 right-6 z-50 max-w-sm bg-white rounded-2xl shadow-2xl border border-emerald-200 p-5">
          <div className="flex items-start gap-3">
            <div className="h-10 w-10 rounded-full bg-emerald-100 flex items-center justify-center shrink-0">
              <CheckCircle className="h-5 w-5 text-emerald-700" />
            </div>
            <div className="flex-1">
              <p className="text-sm font-semibold text-slate-900">Credit Note Sent</p>
              <p className="text-xs text-slate-500 mt-1">{sendResult.message || `Emailed to ${sendResult.email_sent_to || getLabel("singularLower")}`}</p>
            </div>
            <button onClick={() => setSendResult(null)} className="text-slate-500 hover:text-slate-600 text-xs">✕</button>
          </div>
        </div>
      )}

      {sendResult && sendResult.error && (
        <div className="fixed bottom-6 right-6 z-50 max-w-sm bg-white rounded-2xl shadow-2xl border border-red-200 p-5">
          <div className="flex items-start gap-3">
            <div className="h-10 w-10 rounded-full bg-red-100 flex items-center justify-center shrink-0">
              <AlertCircle className="h-5 w-5 text-red-600" />
            </div>
            <div className="flex-1">
              <p className="text-sm font-semibold text-slate-900">Failed to Send</p>
              <p className="text-xs text-slate-500 mt-1">{sendResult.error}</p>
            </div>
            <button onClick={() => setSendResult(null)} className="text-slate-500 hover:text-slate-600 text-xs">✕</button>
          </div>
        </div>
      )}

      {confirmAction === "approve" && (
        <DecisionReasonDialog title="Approve this credit note?" confirmLabel="Approve"
          message="Approving confirms the amounts and tax have been checked. It can then be issued."
          onClose={() => setConfirmAction(null)}
          onConfirm={(reason) => { setConfirmAction(null); handleAction("approve", () => creditNoteApi.approve(cn.id, reason)); }} />
      )}
      {confirmAction === "issue" && (
        <ConfirmDialog
          title={oneStep ? `Issue and apply to ${cn.invoice_number}?` : "Issue this credit note?"}
          message={oneStep
            ? `The credit note is sent to the customer and taken off ${cn.invoice_number} straight away. An issued credit note cannot be edited, and one that is applied cannot be voided.`
            : "Issuing reduces what the customer owes and reverses the tax on the original invoice. An issued credit note cannot be edited; to undo it you must void it with a reason."}
          confirmLabel={oneStep ? "Issue and apply" : "Issue credit note"}
          tone="primary"
          busy={actionLoading === "issue"}
          onClose={() => setConfirmAction(null)}
          onConfirm={async () => {
            setConfirmAction(null);
            await handleAction("issue", () => (oneStep ? creditNoteApi.issue(cn.id, { apply: true }) : creditNoteApi.issue(cn.id)));
          }}
        />
      )}
      <Modal
        open={showApplyModal}
        onClose={() => setShowApplyModal(false)}
        title="Apply to Invoice"
        icon={Wallet}
        footer={
          <>
            <Button variant="secondary" onClick={() => setShowApplyModal(false)}>Cancel</Button>
            <Button variant="primary" icon={CheckCircle} loading={actionLoading === "apply"} disabled={!applyForm.invoice_id || !applyForm.amount} onClick={handleApply}>Apply</Button>
          </>
        }
      >
        {formError && (
          <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
            <AlertCircle size={16} />{formError}
          </div>
        )}
        <p className="text-sm text-slate-600 mb-4">Remaining amount: <strong>{formatDisplayCurrency(cn.remaining_amount, "—", currency)}</strong></p>
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Invoice ID *</label>
            <input type="number" value={applyForm.invoice_id} onChange={(e) => setApplyForm((p) => ({ ...p, invoice_id: e.target.value }))} className={inputClass} />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Amount *</label>
            <input type="number" max={cn.remaining_amount || undefined} {...amountInputProps(cn.currency)} value={applyForm.amount} onChange={(e) => setApplyForm((p) => ({ ...p, amount: e.target.value }))} className={inputClass} />
          </div>
        </div>
      </Modal>

      <Modal
        open={showVoidModal}
        onClose={() => setShowVoidModal(false)}
        title="Void Credit Note"
        icon={Ban}
        footer={
          <>
            <Button variant="secondary" onClick={() => setShowVoidModal(false)}>Go Back</Button>
            <Button
              variant="danger"
              icon={Ban}
              loading={actionLoading === "void"}
              onClick={async () => { setShowVoidModal(false); await handleAction("void", () => creditNoteApi.void(cn.id, voidReason || undefined)); }}
            >
              Void Credit Note
            </Button>
          </>
        }
      >
        <p className="text-sm text-slate-600 mb-4">
          Are you sure you want to void <strong>{cn.credit_note_number || `#${id}`}</strong>? This action is <span className="font-semibold text-red-600">irreversible</span>.
        </p>
        <textarea value={voidReason} onChange={(e) => setVoidReason(e.target.value)} rows={2} placeholder="Reason (optional)" className={inputClass} />
      </Modal>
    </>
  );
}
