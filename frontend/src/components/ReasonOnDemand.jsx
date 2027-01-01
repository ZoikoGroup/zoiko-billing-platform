import { useEffect, useId, useRef, useState } from "react";

import { REASON_MIN, optionalReasonReady, reasonReady } from "../utils/reasonRules";
import { Button } from "./billing-ui";
import SmartReason from "./SmartReason";

/** Item 390: the reason of a secondary action (cancel, withdraw, reject, roll back) is asked only after the person clicks that action.
 *  `action`: the first button. `confirm` and `keep`: the two buttons beside the box. `ask`: what to suggest a reason for; leave it out
 *  for a rejection. `onConfirm(reason)` returns false when it failed: the box then stays open with the words in it. */
export default function ReasonOnDemand({ action, confirm, keep, label, ask = null, optional = false, disabled = false, onConfirm }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef(null);
  const start = useRef(null);
  const was = useRef(false);
  useEffect(() => {                                                        // the keyboard follows: into the box, and back to the button
    if (open) box.current?.focus(); else if (was.current) start.current?.querySelector("button")?.focus();
    was.current = open;
  }, [open]);
  if (!open) return <span ref={start} className="inline-flex"><Button size="sm" variant="secondary" className="min-h-11 sm:min-h-8" disabled={disabled} aria-expanded="false" onClick={() => setOpen(true)}>{action}</Button></span>;
  const close = () => { setReason(""); setOpen(false); };
  const ready = optional ? optionalReasonReady(reason) : reasonReady(reason);
  const go = async () => {
    setBusy(true);
    try { if (await onConfirm(reason.trim()) !== false) close(); } finally { setBusy(false); }
  };
  return (
    <div role="group" aria-label={action} className="w-full space-y-2 rounded-lg border border-slate-300 bg-white p-3 text-slate-900 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100"
      onKeyDown={(e) => { if (e.key === "Escape" && !busy) { e.stopPropagation(); close(); } }}>
      <label htmlFor={id} className="block text-sm font-medium">{label} <span className="font-normal text-slate-700 dark:text-slate-300">({optional ? `optional; at least ${REASON_MIN} characters if you give one` : `at least ${REASON_MIN} characters`})</span></label>
      <textarea id={id} ref={box} rows={2} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-500 dark:border-slate-500 dark:bg-slate-800 dark:text-slate-100 dark:placeholder:text-slate-300" />
      <SmartReason ask={ask} value={reason} onPick={setReason} />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="danger" className="min-h-11 sm:min-h-8" loading={busy} disabled={disabled || busy || !ready} onClick={go}>{confirm}</Button>
        <Button size="sm" variant="secondary" className="min-h-11 sm:min-h-8" disabled={busy} onClick={close}>{keep}</Button>
      </div>
    </div>
  );
}
