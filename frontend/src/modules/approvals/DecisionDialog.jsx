import SmartReason from "../../components/SmartReason";
import { useEffect, useId, useRef, useState } from "react";

import { DECISION_REASON_MIN } from "../../components/DecisionReasonDialog";
import { ReasonTemplates } from "../billing/invoicing/reason-help";
import { Advice, LimitLine } from "./advice";

const OFFERED = ["credit_note", "debit_note"];        // the notes the reason templates are written for (item 250)
const FOCUSABLE = "button:not([disabled]), textarea, input, a[href]";

/** The one dialog for a decision, in the inbox and on the record's own page: it says what happens next, and both Approve and
 *  Reject need a reason. The server checks all of it again. Esc or Cancel closes it; Tab stays inside. */
export default function DecisionDialog({ item, mode, busy, error, onCancel, onSubmit }) {
  const titleId = useId();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [code, setCode] = useState("");
  const firstRef = useRef(null);
  const boxRef = useRef(null);
  const live = useRef({});
  live.current = { busy, onCancel };
  const rejecting = mode === "reject";
  const needsMfa = !rejecting && item.needs_mfa;
  const needsOverride = needsMfa && item.type === "period_close";     // only a close over discrepancies is an override
  useEffect(() => {
    const before = document.activeElement;
    firstRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") { if (!live.current.busy) { e.stopPropagation(); live.current.onCancel(); } return; }
      if (e.key !== "Tab" || !boxRef.current) return;
      const els = [...boxRef.current.querySelectorAll(FOCUSABLE)];
      const first = els[0], last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, []);
  // Every decision says why, both ways (items 75 and 123); the server may ask for more with `reason_min`, never less here.
  const min = Math.max(DECISION_REASON_MIN, item.reason_min || 0);
  const typed = reason.trim().length;
  const missing = typed < min ? (typed === 0 ? `Type a reason first (at least ${min} characters).` : `${min - typed} more character${min - typed === 1 ? "" : "s"} needed.`)
    : needsOverride && override.trim().length < 20 ? "Record why you close over the discrepancies (at least 20 characters)."
      : needsMfa && code.trim().length < 6 ? "Enter your authenticator code." : null;
  return (
    <div className="fixed inset-0 z-[110] flex items-end justify-center bg-black/40 sm:items-center sm:p-4">
      <div ref={boxRef} role="dialog" aria-modal="true" aria-labelledby={titleId}
        className="max-h-dvh w-full max-w-md overflow-y-auto rounded-t-2xl bg-white p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] shadow-lg sm:rounded-xl sm:p-6">
        <h3 id={titleId} className="text-lg font-semibold text-slate-900 wrap-anywhere">{rejecting ? "Reject" : "Approve"}: {item.title}</h3>
        <p className="mt-2 text-sm text-slate-700">
          {rejecting ? "Rejecting turns this request down. The person who asked is told your reason." : item.consequence || "This will be approved."}
        </p>
        {!rejecting && item.advice ? <div className="mt-3 space-y-1.5"><Advice item={item} /><LimitLine item={item} /></div> : null}
        {!rejecting && item.warning && !item.advice && (
          <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{item.warning}</p>
        )}
        {!rejecting && item.needs_confirmation && (
          <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900" data-testid="self-approval-question">
            {item.confirmation_question || "You are the only admin. Approve your own entry?"}
          </p>
        )}
        <div className="mt-4">
          <label htmlFor={`${titleId}-reason`} className="block text-sm font-medium text-slate-800">Reason (required, at least {min} characters)</label>
          <textarea id={`${titleId}-reason`} ref={firstRef} rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} aria-describedby={`${titleId}-why`}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 text-slate-900 placeholder:text-slate-500 py-2 text-sm" />
          {/* Offered, never filled in by itself (items 298 and 328); a rejection is the person's own words. */}
          <SmartReason ask={rejecting ? null : { action: "approve", type: item.type, ids: [item.id], ...(item.chosen ? { lines: item.chosen } : {}) }} value={reason} onPick={(t) => { setReason(t); firstRef.current?.focus(); }} />
          {!rejecting && OFFERED.includes(item.type) && item.document?.invoice_number ? (
            <ReasonTemplates country={item.document.seller_country} number={item.document.invoice_number} debit={item.type === "debit_note"} value={reason}
              onPick={(t) => { setReason(t); firstRef.current?.focus(); }} />
          ) : null}
        </div>
        {needsMfa && (
          <div className="mt-4 space-y-3">
            <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
              {needsOverride ? "Unresolved financial discrepancies block this close. To close over them, record why (at least 20 characters) and confirm with your authenticator code."
                : "This one needs a code from your authenticator app. To use a recovery code, open the full record."}
            </p>
            {needsOverride && <div>
              <label htmlFor={`${titleId}-override`} className="block text-sm font-medium text-slate-800">Documented override reason</label>
              <textarea id={`${titleId}-override`} rows={3} value={override} onChange={(e) => setOverride(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 text-slate-900 placeholder:text-slate-500 py-2 text-sm" />
            </div>}
            <div>
              <label htmlFor={`${titleId}-code`} className="block text-sm font-medium text-slate-800">Authenticator code</label>
              <input id={`${titleId}-code`} inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)}
                className="mt-1 w-40 rounded-lg border border-slate-300 bg-white px-3 text-slate-900 placeholder:text-slate-500 py-2 text-sm" />
            </div>
          </div>
        )}
        {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
        <p id={`${titleId}-why`} data-testid="decision-hint" className="mt-3 min-h-4 text-xs font-medium text-slate-700">{missing}</p>
        <div className="mt-3 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
          <button type="button" onClick={onCancel} disabled={busy}
            className="min-h-11 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-10">Cancel</button>
          <button type="button" disabled={busy || Boolean(missing)} title={missing || undefined}
            onClick={() => onSubmit({ reason: reason.trim(), override_reason: override.trim(), code: code.trim() })}
            className={`min-h-11 rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 sm:min-h-10 ${rejecting ? "bg-red-700 hover:bg-red-800" : "bg-blue-700 hover:bg-blue-800"}`}>
            {busy ? "Working…" : rejecting ? "Reject" : item.needs_confirmation ? "Yes, approve my own entry" : "Approve"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** What the inbox's approve call sends for this item. */
export const approveBody = (item, { reason, override_reason, code }) => ({
  version: item.version, reason,
  ...(item.chosen ? { lines: item.chosen } : {}),
  ...(item.needs_mfa ? { code, ...(item.type === "period_close" ? { override_reason } : {}) } : {}),
  ...(item.needs_confirmation ? { confirm_self_approval: true } : {}),
});
