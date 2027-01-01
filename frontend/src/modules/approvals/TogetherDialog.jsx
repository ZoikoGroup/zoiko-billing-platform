import SmartReason from "../../components/SmartReason";
import { useEffect, useId, useRef, useState } from "react";
import { DECISION_REASON_MIN } from "../../components/DecisionReasonDialog";
import { Modal } from "../../components/billing-ui";
import { money } from "./approvalsUi";

/** Item 299: one reason for the ticked requests. It lists each of them, because each is approved and recorded on its own. */
export default function TogetherDialog({ items, busy, error, onCancel, onSubmit }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const ref = useRef(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const left = DECISION_REASON_MIN - reason.trim().length;
  return (
    <Modal open onClose={() => { if (!busy) onCancel(); }} title={`Approve ${items.length} requests`} size="md">
      <div className="space-y-4 text-sm text-slate-800">
        <ul className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 px-3" aria-label="Requests to approve">
          {items.map((i) => (
            <li key={i.key} className="flex flex-wrap justify-between gap-x-3 py-2">
              <span className="min-w-0 wrap-anywhere font-medium">{i.title}{i.customer?.name ? <span className="font-normal text-slate-600"> · {i.customer.name}</span> : null}</span>
              {i.amount != null ? <span className="tabular-nums">{money(i.amount, i.currency)}</span> : null}
            </li>
          ))}
        </ul>
        <p>Each one is approved and recorded separately, with this reason.</p>
        <div>
          <label htmlFor={id} className="block font-medium">Reason (required, at least {DECISION_REASON_MIN} characters)</label>
          <textarea id={id} ref={ref} rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} aria-describedby={`${id}-why`}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 text-slate-900 placeholder:text-slate-500 py-2" />
          <p id={`${id}-why`} className="mt-1 min-h-4 text-xs font-medium text-slate-700">{left > 0 ? (reason.trim() ? `${left} more character${left === 1 ? "" : "s"} needed.` : "Type a reason first.") : ""}</p>
          <SmartReason ask={{ action: "approve", type: items[0]?.type, ids: items.map((i) => i.id) }} value={reason} onPick={(t) => { setReason(t); ref.current?.focus(); }} />
        </div>
        {error ? <p role="alert" className="text-red-700">{error}</p> : null}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button type="button" onClick={onCancel} disabled={busy} className="min-h-11 rounded-lg border border-slate-300 px-4 font-medium hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">Cancel</button>
          <button type="button" onClick={() => onSubmit(reason.trim())} disabled={busy || left > 0}
            className="min-h-11 rounded-lg bg-blue-700 px-4 font-semibold text-white hover:bg-blue-800 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">{busy ? "Working…" : `Approve ${items.length}`}</button>
        </div>
      </div>
    </Modal>
  );
}
