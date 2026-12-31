import SmartReason from "../../../components/SmartReason";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertCircle, ArrowLeft, Ban, CheckCircle, CheckCircle2, Download, Mail, Printer, Receipt, RefreshCw, Send, Wallet, X, XCircle } from "lucide-react";

import ConfirmDialog from "../../../components/ConfirmDialog";
import MovedDateNote from "../../../components/MovedDateNote";
import { ActivityTimeline, Button, CommunicationHistory, Modal, OverflowMenu, PageHeader, Skeleton } from "../../../components/billing-ui";
import { useAuth } from "../../../context/AuthContext";
import { approveItem, listApprovals, rejectItem } from "../../../service/approvalsService";
import { creditNoteApi, governedTaxApi, invoiceApi } from "../../../service/billingService";
import { deductionSign, formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import DecisionDialog, { approveBody } from "../../approvals/DecisionDialog";
import { useTerminology } from "../utils/TerminologyContext";
import ApplyCreditModal from "./apply-credit-modal";
import { CreditStatusBadge, CreditStepper, FactList, creditFacts, mayWorkOnCredits, wasRejected } from "./credit-note-ui";

const cardClass = "rounded-3xl border border-slate-200 bg-white p-4 card-shadow sm:p-6";
const labelClass = "text-xs font-medium text-slate-600";
const LIST = "/billing/credit-notes";
const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Credit Notes", href: LIST }];

/** One credit note (redesigned 29 Dec 2026, item 139): where it is, one main button for what comes next, and everything else in a
 *  menu. The buttons follow what the server allows; the server checks every action again. */
export default function CreditNoteDetailPage() {
  const { singular } = useTerminology();
  const { role } = useAuth();
  const { id } = useParams();
  const navigate = useNavigate();
  const whyId = useId();

  const [cn, setCn] = useState(null);
  const [timeline, setTimeline] = useState([]);
  const [communications, setCommunications] = useState([]);
  const [creditBalance, setCreditBalance] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [dialog, setDialog] = useState(null);           // approve | reject | issue | apply | void
  const [dialogError, setDialogError] = useState(null);
  const [voidReason, setVoidReason] = useState("");
  const [done, setDone] = useState(null);               // the success message after a step
  const [request, setRequest] = useState(null);         // this note's own item in the Approvals inbox: may I decide it, and why not
  const doneRef = useRef(null);
  const busyRef = useRef(false);

  const load = useCallback(async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const data = await creditNoteApi.get(id);
      setCn(data);
      creditNoteApi.getTimeline(id).then((d) => setTimeline(d?.entries || [])).catch(() => setTimeline([]));
      creditNoteApi.listCommunications(id).then((d) => setCommunications(Array.isArray(d) ? d : [])).catch(() => setCommunications([]));
      if (data?.customer_id) creditNoteApi.getCustomerBalance(data.customer_id).then(setCreditBalance).catch(() => setCreditBalance(null));
      if (data?.status === "draft" && ["finance_approver", "org_admin"].includes(role)) {
        listApprovals({ tab: "credit" }).then((d) => setRequest((d?.items || []).find((i) => i.key === `credit_note:${data.id}`) || null)).catch(() => setRequest(null));
      } else setRequest(null);
      return data;
    } catch (err) {
      setError(err?.detail || err?.message || "The credit note could not be loaded.");
      return null;
    } finally {
      if (!silent) setLoading(false);
    }
  }, [id, role]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (done) doneRef.current?.focus(); }, [done]);

  /** Run one step; a second click while it runs does nothing. Returns the answer, or null when it failed. */
  const run = async (key, fn, { inDialog = false } = {}) => {
    if (busyRef.current) return null;
    busyRef.current = true;
    setBusy(key); setError(null); setDialogError(null); setDone(null);
    try {
      const out = (await fn()) ?? true;
      await load({ silent: true });
      return out;
    } catch (err) {
      const text = err?.detail || err?.message || "That did not work. Nothing was changed.";
      if (inDialog) setDialogError(text); else setError(text);
      if (err?.status === 409) load({ silent: true }).then(() => { if (!inDialog) setError(text); });
      return null;
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <PageHeader crumbs={[...CRUMBS, { label: "Credit Note" }]} title="Credit Note" description="Loading the credit note…" icon={Receipt} />
        <div role="status" aria-label="Loading the credit note" className="space-y-4">
          <Skeleton className="h-20 w-full" /><Skeleton className="h-64 w-full" /><Skeleton className="h-40 w-full" />
        </div>
      </div>
    );
  }
  if (!cn) {
    return (
      <div className="space-y-6">
        <PageHeader crumbs={[...CRUMBS, { label: "Credit Note" }]} title="Credit Note" icon={Receipt}
          actions={<Button variant="secondary" icon={ArrowLeft} onClick={() => navigate(LIST)}>All credit notes</Button>} />
        <div role="alert" className="flex flex-col items-center py-12 text-center">
          <AlertCircle className="mb-3 h-10 w-10 text-red-500" aria-hidden="true" />
          <p className="mb-3 text-sm text-red-700">{error || "This credit note was not found."}</p>
          <Button variant="primary" icon={RefreshCw} onClick={() => load()}>Retry</Button>
        </div>
      </div>
    );
  }

  const currency = cn.currency;
  const money = (v) => formatDisplayCurrency(v, "—", currency);
  const date = (v) => formatDisplayDate(v, cn.seller_country);
  const number = cn.credit_note_number || "Credit note";
  const status = cn.status;
  const worker = mayWorkOnCredits(role);
  const isIssued = ["issued", "partially_applied", "fully_applied"].includes(status);
  const canApply = (status === "issued" || status === "partially_applied") && Number(cn.remaining_amount) > 0;
  // A credit reversed from its invoice is issued and taken off that invoice in one step; typed credits keep both steps (item 94).
  const oneStep = status === "approved" && Boolean(cn.governed_tax && cn.invoice_id);
  const mayDecide = status === "draft" && (request ? request.can_decide : role === "finance_approver");
  const applied = cn.applied_to || [];
  const taxName = cn.tax_name || "Tax";
  const decisionItem = request || { title: `Credit note ${number}`, consequence: "Approving confirms the amounts and tax have been checked. It can then be issued.", type: "credit_note", id: cn.id };

  const decide = async (values) => {
    const mode = dialog;
    const ok = await run(mode, () => (mode === "reject" ? rejectItem("credit_note", cn.id, values.reason, request?.version)
      : request ? approveItem("credit_note", cn.id, approveBody(request, values)) : creditNoteApi.approve(cn.id, values.reason)), { inDialog: true });
    if (!ok) return;
    setDialog(null);
    setDone({ title: mode === "reject" ? `${number} was rejected.` : `${number} is approved.`,
      text: mode === "reject" ? "Nothing was credited. The person who asked is told your reason." : "The billing team can now issue it to the customer." });
  };
  const issue = async () => {
    setDialog(null);
    const out = await run("issue", () => (oneStep ? creditNoteApi.issue(cn.id, { apply: true }) : creditNoteApi.issue(cn.id)));
    if (!out) return;
    const inv = oneStep ? await invoiceApi.get(cn.invoice_id).catch(() => null) : null;
    setDone({
      title: `${number} issued${oneStep ? " and applied" : ""}.`,
      text: [inv ? `${cn.invoice_number} balance is now ${money(inv.balance_due)}.` : null,
        out.email_delivered ? `Email sent to ${out.email_sent_to}.` : out.email_delivered === false ? "The email was not sent. Check the customer's email address, then use Email in the menu." : null].filter(Boolean).join(" "),
      links: true,
    });
  };
  const email = async () => {
    const out = await run("email", () => creditNoteApi.sendEmail(cn.id));
    if (!out) return;
    if (out.email_delivered === false) setError(out.message || "The email could not be delivered. Check the customer's email address.");
    else setDone({ title: `${number} was emailed.`, text: out.email_sent_to ? `Email sent to ${out.email_sent_to}.` : "" });
  };
  // The PDF is the server's, with the seller's and the buyer's full tax numbers (the browser only holds masked values).
  const pdf = async (print) => {
    try {
      await governedTaxApi[print ? "printCreditNotePdf" : "downloadCreditNotePdf"](cn.id, `${number.replace(/[^a-zA-Z0-9-_]/g, "_")}.pdf`);
    } catch (err) { setError(err?.message || "The PDF could not be downloaded."); }
  };

  // One main button per state (item 139.6), with a reason when this person cannot press it.
  const primary = status === "draft"
    ? (mayDecide || request ? { key: "approve", label: "Approve", icon: CheckCircle, onClick: () => setDialog("approve"), reason: mayDecide ? null : request.cannot_decide_reason } : null)
    : status === "approved" ? (worker ? { key: "issue", label: oneStep ? "Issue and apply" : "Issue", icon: Send, onClick: () => setDialog("issue") } : null)
      : canApply && worker ? { key: "apply", label: "Apply to invoice", icon: Wallet, onClick: () => setDialog("apply") } : null;
  const by = cn.approved_by_name ? `Approved by ${cn.approved_by_name}.` : "Approved.";
  const next = {
    draft: mayDecide ? "It waits for your decision. Nothing changes on the invoice until it is approved and issued."
      : "It waits for a Finance Approver. You are told the result, and nothing changes on the invoice until it is approved and issued.",
    approved: worker ? `${by} Next: ${oneStep ? `issue it and apply it to ${cn.invoice_number}` : "issue it to the customer"}.` : `${by} The billing team issues it to the customer.`,
    issued: canApply ? `Issued, but not taken off an invoice yet: ${money(cn.remaining_amount)} is left to apply.` : null,
    partially_applied: canApply ? `${money(cn.remaining_amount)} is left as credit for the customer.` : null,
    voided: wasRejected(cn) ? `Nothing was credited. ${cn.voided_reason}` : `Nothing is credited.${cn.voided_reason ? ` Reason: ${cn.voided_reason}` : ""}`,
  }[status];
  const menu = [
    { key: "download", label: "Download PDF", icon: Download, onClick: () => pdf(false) },
    { key: "print", label: "Print", icon: Printer, onClick: () => pdf(true) },
    ...(worker ? [
      { key: "email", label: "Email to customer", icon: Mail, onClick: email, disabled: !isIssued || Boolean(busy), hint: isIssued ? null : "Issue it first." },
      { key: "void", label: "Void", icon: Ban, danger: true, onClick: () => { setVoidReason(""); setDialog("void"); }, disabled: status === "voided" || status === "fully_applied",
        hint: status === "fully_applied" ? "It is applied to an invoice, so it cannot be voided." : status === "voided" ? "It is already voided." : null },
    ] : []),
  ];
  const facts = creditFacts({ invoiceNumber: cn.invoice_id ? <Link to={`/billing/invoices/${cn.invoice_id}`} className="font-semibold text-brand-700 underline">{cn.invoice_number}</Link> : null,
    net: Number(cn.total_amount) - Number(cn.tax_amount || 0), tax: cn.tax_amount, total: cn.total_amount, taxName, currency, governed: cn.governed_tax,
    reason: cn.reason, customerNote: cn.customer_note, reasonPrinted: cn.reason_is_printed, requester: cn.created_by_name });

  return (
    <>
      <div className="space-y-6">
        <PageHeader
          crumbs={[...CRUMBS, { label: number }]}
          title={number}
          description={[cn.customer_name || singular, money(cn.total_amount), cn.invoice_number ? `against ${cn.invoice_number}` : null, isIssued ? `issued ${date(cn.issued_at || cn.issue_date)}` : `created ${date(cn.created_at || cn.issue_date)}`].filter(Boolean).join(" · ")}
          icon={Receipt}
          meta={<CreditStatusBadge note={cn} />}
          actions={<div className="flex items-center gap-2">
            {primary && <Button variant="primary" icon={primary.icon} loading={busy === primary.key} disabled={Boolean(primary.reason) || Boolean(busy)} title={primary.reason || undefined}
              aria-describedby={primary.reason ? whyId : undefined} onClick={primary.onClick} data-testid="primary-action">{busy === primary.key ? "Working…" : primary.label}</Button>}
            {status === "draft" && mayDecide && <Button variant="secondary" icon={XCircle} disabled={Boolean(busy)} onClick={() => setDialog("reject")}>Reject</Button>}
            <OverflowMenu label="More actions" items={menu} />
          </div>}
        />
        <MovedDateNote type="credit_note" id={cn.id} />
        {primary?.reason ? <p id={whyId} data-testid="disabled-reason" className="text-sm font-medium text-slate-700">{primary.reason}</p> : null}

        {done && (
          <div ref={doneRef} tabIndex={-1} role="status" data-testid="credit-success" className="flex items-start gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950 focus:outline-none">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700" aria-hidden="true" />
            <div className="min-w-0 flex-1 wrap-anywhere">
              <p><strong className="font-semibold">{done.title}</strong> {done.text}</p>
              {done.links ? (
                <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-semibold">
                  <button type="button" onClick={() => pdf(false)} className="min-h-6 underline max-md:min-h-11">Download the PDF</button>
                  {cn.invoice_id ? <Link to={`/billing/invoices/${cn.invoice_id}`} className="inline-flex min-h-6 items-center underline max-md:min-h-11">Open {cn.invoice_number}</Link> : null}
                  <a href="#emails" className="inline-flex min-h-6 items-center underline max-md:min-h-11">See the email log</a>
                </p>
              ) : null}
            </div>
            <button type="button" onClick={() => setDone(null)} aria-label="Dismiss message" className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg hover:bg-emerald-100"><X size={16} /></button>
          </div>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span className="flex-1">{error}</span>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss error" className="shrink-0"><X className="h-4 w-4" /></button>
          </div>
        )}
        {cn.adjustment_note_warning && (
          <div role="status" data-testid="adjustment-note-warning" className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>{cn.adjustment_note_warning}</span>
          </div>
        )}

        <section className={cardClass} aria-label="Progress">
          <CreditStepper note={cn} />
          {next && <p data-testid="next-step" className="mt-4 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-medium text-blue-950">{next}</p>}
          {cn.approval_reason ? <p className="mt-3 text-sm text-slate-700">Approver&apos;s reason: “{cn.approval_reason}”</p> : null}
        </section>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <section className={cardClass} aria-labelledby="cn-summary">
            <h3 id="cn-summary" className="mb-4 text-lg font-semibold text-slate-900">Summary</h3>
            <FactList rows={facts} />
            {cn.governed_tax ? <p className="mt-4 text-xs text-slate-600">The amounts come from {cn.invoice_number} and cannot be edited.</p> : null}
          </section>
          <section className={cardClass} aria-labelledby="cn-amounts">
            <h3 id="cn-amounts" className="mb-4 text-lg font-semibold text-slate-900">Amounts</h3>
            <dl className="space-y-2 text-sm">
              {[[["GB", "AU"].includes(cn.seller_country) && !(Number(cn.discount_amount) > 0) ? `Total excluding ${taxName}` : "Subtotal", money(cn.subtotal || 0)], Number(cn.discount_amount) > 0 ? ["Discount", `${deductionSign(cn.discount_amount)}${money(cn.discount_amount)}`] : null, [taxName, money(cn.tax_amount || 0)]].filter(Boolean)
                .map(([k, v]) => <div key={k} className="flex justify-between gap-4"><dt className="text-slate-600">{k}</dt><dd className="font-medium tabular-nums text-slate-900">{v}</dd></div>)}
              <div className="flex justify-between gap-4 border-t border-slate-200 pt-2 text-base"><dt className="font-semibold text-slate-900">Total credit</dt><dd className="font-bold tabular-nums text-slate-900">{money(cn.total_amount)}</dd></div>
              {applied.map((a, i) => (
                <div key={i} className="flex justify-between gap-4"><dt className="text-slate-600">Applied to <Link to={`/billing/invoices/${a.invoice_id}`} className="font-semibold text-brand-700 underline">{a.invoice_number}</Link></dt><dd className="font-medium tabular-nums text-slate-900">{money(a.amount)}</dd></div>
              ))}
              {["issued", "partially_applied"].includes(status) && Number(cn.remaining_amount) > 0 ? (
                <div className="flex justify-between gap-4 rounded-lg bg-amber-50 px-3 py-2"><dt className="font-medium text-amber-900">Not yet applied</dt><dd className="font-semibold tabular-nums text-amber-900">{money(cn.remaining_amount)}</dd></div>
              ) : null}
            </dl>
          </section>
        </div>

        <section className={cardClass} aria-labelledby="cn-customer">
          <h3 id="cn-customer" className="mb-4 text-lg font-semibold text-slate-900">{singular}</h3>
          <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
            {[["Name", cn.customer_name], ["Email", cn.customer_email], ["Billing address", cn.customer_billing_address],
              ["Credit not used yet", creditBalance ? money(creditBalance.outstanding_credit_balance) : null],
              cn.exchange_rate != null && Number(cn.exchange_rate) !== 1 ? ["Exchange rate", Number(cn.exchange_rate).toFixed(6)] : null].filter(Boolean)
              .map(([k, v]) => <div key={k} className="min-w-0"><dt className={labelClass}>{k}</dt><dd className="mt-0.5 whitespace-pre-line font-medium text-slate-900 wrap-anywhere">{v || "Not given"}</dd></div>)}
          </dl>
        </section>

        <section className={cardClass} aria-labelledby="cn-history">
          <h3 id="cn-history" className="mb-4 text-lg font-semibold text-slate-900">History</h3>
          <ActivityTimeline emptyMessage="Nothing recorded for this credit note yet." entries={timeline.map((e, i) => ({
            id: e.id || `t-${i}`, eventType: e.event_type || "activity", title: e.title || "Activity", description: e.description, timestamp: e.timestamp,
            actor: e.actor_name || "System", status: e.metadata?.to_status || e.event_type, recipient: e.metadata?.recipient }))} />
        </section>

        <section id="emails" className={`${cardClass} scroll-mt-24`} aria-labelledby="cn-emails">
          <h3 id="cn-emails" className="mb-4 text-lg font-semibold text-slate-900">Emails</h3>
          <CommunicationHistory emptyMessage="No email was sent for this credit note yet." entries={communications.map((c, i) => ({
            id: c.id || `c-${i}`, type: (c.event_type || c.type || "Email").replace(/_/g, " ").replace(/^\w/, (x) => x.toUpperCase()), recipient: c.recipient || c.email_to,
            subject: c.subject || number, status: (c.status || (c.event_type?.includes("failed") ? "failed" : c.event_type?.includes("delivered") ? "delivered" : "sent")).toLowerCase(),
            createdAt: c.created_at, sentAt: c.sent_at, deliveredAt: c.delivered_at, openedAt: c.opened_at, failedAt: c.failed_at, attachments: c.attachments,
            providerResponse: c.provider_response || c.error_message, preview: c.body_preview || c.message }))} />
        </section>
      </div>

      {(dialog === "approve" || dialog === "reject") && (
        <DecisionDialog item={decisionItem} mode={dialog} busy={Boolean(busy)} error={dialogError} onCancel={() => { setDialog(null); setDialogError(null); }} onSubmit={decide} />
      )}
      {dialog === "issue" && (
        <ConfirmDialog
          title={oneStep ? `Issue ${number} and apply it to ${cn.invoice_number}?` : `Issue ${number}?`}
          message={oneStep
            ? `The credit note is sent to the customer and taken off ${cn.invoice_number} straight away. An issued credit note cannot be edited, and one that is applied cannot be voided.`
            : "The credit note is sent to the customer. An issued credit note cannot be edited; to undo it you must void it with a reason."}
          confirmLabel={oneStep ? "Issue and apply" : "Issue credit note"} tone="primary" busy={busy === "issue"} onClose={() => setDialog(null)} onConfirm={issue} />
      )}
      {dialog === "apply" && (
        <ApplyCreditModal note={cn} onClose={() => setDialog(null)} onApplied={async (inv, amount) => {
          setDialog(null);
          await load({ silent: true });
          setDone({ title: `${money(amount)} applied to ${inv.invoice_number}.`, text: `${inv.invoice_number} balance is now ${money(Math.max(0, Number(inv.balance_due ?? inv.total_amount) - amount))}.` });
        }} />
      )}
      <Modal open={dialog === "void"} onClose={() => setDialog(null)} title={`Void ${number}`} icon={Ban} tone="danger"
        footer={<><Button variant="secondary" onClick={() => setDialog(null)}>Go back</Button>
          <Button variant="danger" icon={Ban} loading={busy === "void"} onClick={async () => { setDialog(null); if (await run("void", () => creditNoteApi.void(cn.id, voidReason.trim() || undefined))) setDone({ title: `${number} was voided.`, text: "Nothing is credited." }); }}>Void credit note</Button></>}>
        <p className="mb-4 text-sm text-slate-700">Are you sure you want to void <strong>{number}</strong>? This cannot be undone.</p>
        <label htmlFor={`${whyId}-v`} className="block text-sm font-medium text-slate-800">Reason (optional)</label>
        <textarea id={`${whyId}-v`} value={voidReason} onChange={(e) => setVoidReason(e.target.value)} rows={2} className="mt-1 block w-full rounded-xl border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" />
        <SmartReason ask={dialog === "void" ? { action: "void", type: "credit_note", ids: [cn.id] } : null} value={voidReason} onPick={setVoidReason} />
      </Modal>
    </>
  );
}
