import SmartReason from "./SmartReason";
import { useEffect, useId, useRef, useState } from "react";

export const DECISION_REASON_MIN = 10;

/** `help`: what to suggest a reason for (item 328); never for a rejection.
 *  Approve or reject something about money, saying why (28 Dec 2026, item 97). The server asks for the same 10 characters;
 *  the reason is kept in the history. Mount it to open it; Esc or Cancel closes it. */
export default function DecisionReasonDialog({ title, message, confirmLabel, tone = "primary", min = DECISION_REASON_MIN, help = null, onConfirm, onClose }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const fieldRef = useRef(null);
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);
  useEffect(() => {
    const before = document.activeElement;
    fieldRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); closeRef.current?.(); } };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, []);
  const text = reason.trim();
  return (
    <div className="fixed inset-0 z-[110] flex items-end justify-center bg-black/40 sm:items-center sm:p-4">
      <div role="dialog" aria-modal="true" aria-labelledby={`${id}-t`} aria-describedby={message ? `${id}-m` : undefined}
        className="max-h-dvh w-full max-w-md overflow-y-auto rounded-t-2xl bg-white p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] shadow-lg sm:rounded-xl sm:p-6">
        <h3 id={`${id}-t`} className="text-lg font-semibold text-slate-900">{title}</h3>
        {message ? <p id={`${id}-m`} className="mt-2 text-sm text-slate-700">{message}</p> : null}
        <label htmlFor={`${id}-r`} className="mt-4 block text-sm font-medium text-slate-800">Reason (required, at least {min} characters)</label>
        <textarea id={`${id}-r`} ref={fieldRef} rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900" />
        <SmartReason ask={help} value={reason} onPick={(t) => { setReason(t); fieldRef.current?.focus(); }} />
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
          <button type="button" onClick={onClose} className="min-h-11 rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200 sm:min-h-0">Cancel</button>
          <button type="button" disabled={text.length < min} onClick={() => onConfirm(text)}
            className={`min-h-11 rounded-lg px-4 py-2 text-sm font-medium text-white disabled:opacity-50 sm:min-h-0 ${tone === "danger" ? "bg-red-600 hover:bg-red-700" : "bg-brand-600 hover:bg-brand-700"}`}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
