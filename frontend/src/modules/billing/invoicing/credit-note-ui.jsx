import { Link } from "react-router-dom";
import { Check, Circle, Clock, X, Send } from "lucide-react";

import { getStoredUser } from "../../../api/client";
import { StatusBadge } from "../../../components/billing-shared";
import { formatDisplayCurrency, formatDisplayDate, formatDisplayDateTime } from "../../../utils/billing-helpers";

/* What every credit-note screen shares (29 Dec 2026, items 133, 134, 139 and 140): the same words, chip colours, steps and
 * money format on the invoice list, the invoice, the credit note list, the credit note and the create flow.
 * A stored "draft" is a note that was submitted: it waits for a Finance Approver. Nothing here decides who may do what. */

const STATUSES = {
  draft: { label: "Awaiting approval", color: "bg-amber-100 text-amber-800" },
  approved: { label: "Approved", color: "bg-indigo-100 text-indigo-700" },
  issued: { label: "Issued, not applied", color: "bg-amber-100 text-amber-800" },
  partially_applied: { label: "Partly applied", color: "bg-cyan-100 text-cyan-700" },
  fully_applied: { label: "Issued and applied", color: "bg-emerald-100 text-emerald-700" },
  rejected: { label: "Rejected", color: "bg-red-100 text-red-700" },
  voided: { label: "Voided", color: "bg-slate-200 text-slate-600" },
};
const ICONS = { draft: Clock, approved: Check, issued: Send, partially_applied: Send, fully_applied: Check, rejected: X, voided: X };
const BADGES = Object.entries(STATUSES).map(([value, s]) => ({ value, ...s }));

/** The list's filters: one per state, in the order of the steps. */
export const CREDIT_STATUS_FILTERS = [
  { value: "draft", label: "Awaiting approval" }, { value: "approved", label: "Approved" },
  { value: "issued,partially_applied", label: "Issued, not applied" }, { value: "fully_applied", label: "Issued and applied" },
  { value: "voided", label: "Voided" },
];

/** A draft that was turned down is stored as voided, with the approver's words. */
export const wasRejected = (cn) => cn?.status === "voided" && /^rejected/i.test(cn.voided_reason || "");
export const creditStatusKey = (cn) => (wasRejected(cn) ? "rejected" : String(cn?.status || "").toLowerCase());
export function CreditStatusBadge({ note }) {
  const key = creditStatusKey(note);
  return <span className="whitespace-nowrap"><StatusBadge status={key} options={BADGES} icon={ICONS[key]} /></span>;
}

/** Creating, issuing, applying and emailing need a billing role on the server; these roles are refused there, so they get no button. */
const READ_ONLY_ROLES = ["finance_approver", "auditor", "org_user", "user", "read_only"];
export const mayWorkOnCredits = (role = getStoredUser()?.role) => !READ_ONLY_ROLES.includes(role);

export const CREDITABLE_STATUSES = ["sent", "paid", "overdue", "partially_paid"];
/** Is there something left to credit? The server's figure, or the old answer when it is not in the reply. */
export const canStillCredit = (inv) => CREDITABLE_STATUSES.includes(String(inv?.status || "").toLowerCase())
  && !inv.fully_credited && (inv.creditable_amount == null || Number(inv.creditable_amount) > 0);

const byWhen = (who, when, country) => [who, when ? formatDisplayDateTime(when, { country }) : null].filter(Boolean).join(" · ");

/** Draft, Awaiting approval, Approved, Issued & applied: each with who and when. */
export function creditSteps(cn) {
  const at = cn.seller_country;
  const status = creditStatusKey(cn);
  const reached = { draft: 1, rejected: 1, approved: 2, issued: 3, partially_applied: 3, fully_applied: 4 }[status]
    ?? (cn.issued_at ? 3 : cn.approved_at ? 2 : 1);
  const stopped = status === "rejected" || status === "voided";
  const state = (n) => (n < reached ? "done" : n === reached ? (stopped ? "stopped" : "current") : "todo");
  const created = byWhen(cn.created_by_name, cn.created_at, at);
  const decided = byWhen(cn.approved_by_name, cn.approved_at, at);
  const issued = byWhen(cn.issued_by_name, cn.issued_at, at);
  const ended = byWhen(null, cn.voided_at, at);
  const steps = [
    { label: "Draft", state: "done", detail: created && `Created by ${created}` },
    { label: "Awaiting approval", state: state(1), detail: status === "rejected" ? `Rejected${ended ? ` · ${ended}` : ""}`
      : reached > 1 ? "Submitted for approval" : stopped ? `Voided${ended ? ` · ${ended}` : ""}` : "A Finance Approver decides it" },
    { label: "Approved", state: state(2), detail: reached >= 2 && decided ? `Approved by ${decided}` : null },
    { label: "Issued & applied", state: reached === 4 ? "done" : state(3),
      detail: reached === 4 ? `Issued by ${issued || "—"}` : reached === 3 ? `Issued by ${issued || "—"}. ${status === "partially_applied" ? "Partly applied." : "Not applied yet."}` : null },
  ];
  if (status === "approved") steps[2].state = "done";
  if (status === "approved") steps[3].state = "current";
  return steps;
}

const DOTS = {
  done: "border-emerald-600 bg-emerald-600 text-white", current: "border-blue-700 bg-blue-700 text-white",
  stopped: "border-red-700 bg-red-700 text-white", todo: "border-slate-300 bg-white text-slate-500",
};
const STATE_WORD = { done: "Done", current: "Now", stopped: "Stopped", todo: "Not yet" };

export function CreditStepper({ note }) {
  const steps = creditSteps(note);
  return (
    <ol aria-label="Progress of this credit note" data-testid="credit-stepper" className="grid gap-3 md:grid-cols-4 md:gap-4">
      {steps.map((s, i) => {
        const Icon = { done: Check, current: Clock, stopped: X, todo: Circle }[s.state];
        return (
          <li key={s.label} data-state={s.state} aria-current={s.state === "current" ? "step" : undefined} className="flex min-w-0 gap-3 md:flex-col md:gap-2">
            <span className="flex flex-col items-center md:w-full md:flex-row">
              <span aria-hidden="true" className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border ${DOTS[s.state]}`}><Icon size={14} /></span>
              {i < steps.length - 1 ? <span aria-hidden="true" className={`mt-1 min-h-3 w-px flex-1 md:ml-2 md:mt-0 md:h-px md:min-h-0 md:w-full ${s.state === "done" ? "bg-emerald-400" : "bg-slate-200"}`} /> : null}
            </span>
            <span className="min-w-0 pb-1">
              <span className={`block text-sm font-semibold ${s.state === "todo" ? "text-slate-600" : "text-slate-900"}`}>{s.label}<span className="sr-only">: {STATE_WORD[s.state]}</span></span>
              {s.detail ? <span className="block text-xs text-slate-600 wrap-anywhere">{s.detail}</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** "Already credited by CN/2026/00002 (£120.00) – View" (item 133). */
export function AlreadyCredited({ notes = [], currency, className = "" }) {
  const live = notes.filter((n) => String(n.status || "").toLowerCase() !== "voided");
  if (!live.length) return null;
  return (
    <ul data-testid="already-credited" aria-label="Credit notes for this invoice" className={`space-y-1 text-sm text-slate-800 ${className}`}>
      {live.map((n) => (
        <li key={n.id}>
          Already credited by <strong className="font-semibold">{n.credit_note_number}</strong> ({formatDisplayCurrency(n.total_amount, "—", currency)}) –{" "}
          <Link to={`/billing/credit-notes/${n.id}`} aria-label={`View ${n.credit_note_number}`} className="font-semibold text-brand-700 underline">View</Link>
        </li>
      ))}
    </ul>
  );
}

/** An invoice's credit notes and what is left, for a row of the list: the number opens the note, "Create credit note" creates one (item 134). */
export function InvoiceCreditCell({ invoice, onCreate }) {
  const notes = invoice.credit_notes || [];
  const money = (v) => formatDisplayCurrency(v, "—", invoice.currency);
  const left = Number(invoice.creditable_amount || 0);
  const sumOf = (list) => list.reduce((sum, n) => sum + Number(n.total_amount || 0), 0);
  const isIssued = (n) => !["draft", "approved"].includes(String(n.status || "").toLowerCase());
  const credited = sumOf(notes.filter(isIssued));
  const waiting = sumOf(notes.filter((n) => !isIssued(n)));                    // asked for, not issued: the invoice is unchanged so far
  const words = [credited > 0 ? `${money(credited)} credited` : null, waiting > 0 ? `${money(waiting)} not issued yet` : null, left > 0 ? `${money(left)} left` : null].filter(Boolean).join(" · ");
  const facts = notes.length ? `${words}${left > 0 ? " to credit" : ""}` : null;
  const create = mayWorkOnCredits() && canStillCredit(invoice);
  if (!notes.length && !create) return null;
  const link = "inline-flex min-h-6 items-center whitespace-nowrap rounded text-xs font-medium text-brand-700 underline hover:text-brand-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 max-md:min-h-11";
  return (
    <span className="flex flex-col items-start" title={facts || undefined}>
      {notes.map((n) => (
        <Link key={n.id} to={`/billing/credit-notes/${n.id}`} onClick={(e) => e.stopPropagation()} className={link}>{n.credit_note_number}</Link>
      ))}
      {facts ? <span className="text-xs text-slate-600">{words}</span> : null}
      {create ? (
        <button type="button" onClick={(e) => { e.stopPropagation(); onCreate(); }} aria-label={`Create credit note for ${invoice.invoice_number || invoice.id}`} className={link}>Create credit note</button>
      ) : null}
    </span>
  );
}

export const AU_REASON_HINT = "This will be printed on the adjustment note as the explanation.";
/** Who reads the reason. `printed`: this company's credit note is an Australian adjustment note (the server says so); the law asks
 *  for a brief explanation on it, so the note to the customer is printed there, or else the reason. Elsewhere it stays internal. */
export const reasonHint = (printed, customerNote) => (!printed ? "Your approver sees it; the customer never does."
  : customerNote?.trim() ? "Your approver sees it. The note to customer is printed on the adjustment note instead." : AU_REASON_HINT);
export const noteHint = (printed) => (printed ? "Printed on the adjustment note and in its email. Leave it empty to print the reason instead."
  : "Printed on the credit note and in its email. Leave it empty to print nothing.");
/** The two rows of a summary: what stays inside and what the customer reads. */
export const reasonRows = (printed, reason, customerNote) => [
  [printed && !customerNote ? "Reason" : "Reason (internal)", reason || "—"],
  ["Note to customer", customerNote || (printed ? "None: the reason is printed" : "None: nothing is printed")]];

const TAX_FROM = { true: "Taken back from the invoice, exactly as it was charged", false: "Typed by the person who asked" };

/** Invoice, net + VAT = total, where the tax comes from, reason, requester: the same facts in the inbox and on the page. */
export function creditFacts({ invoiceNumber, net, tax, total, taxName = "tax", currency, governed, reason, customerNote, reasonPrinted, requester }) {
  const m = (v) => formatDisplayCurrency(v, "—", currency);
  return [
    ["Invoice", invoiceNumber || "None"],
    ["Amount", Number(tax) ? `${m(net)} + ${taxName} ${m(tax)} = ${m(total)}` : `${m(total)} (no tax)`],
    ["Tax", Number(tax) ? TAX_FROM[Boolean(governed)] : null],
    ...reasonRows(reasonPrinted, reason, customerNote),
    ["Requested by", requester || null],
  ].filter(([, v]) => v != null);
}

export function FactList({ rows, className = "" }) {
  return (
    <dl className={`grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[9rem_1fr] ${className}`}>
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-600">{k}</dt><dd className="font-medium text-slate-900 wrap-anywhere max-sm:mb-1">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export const issuedDate = (cn) => (cn.issued_at ? formatDisplayDate(cn.issued_at, cn.seller_country) : "—");
