import React, { useEffect, useId, useState } from "react";

import { Button, Modal } from "../../components/billing-ui";
import SmartReason from "../../components/SmartReason";
import { REASON_MIN } from "../../utils/reasonRules";

/* Zoiko staff (24 Dec 2026): one confirmation dialog for "Deactivate" and "Reject invitation", replacing window.prompt. The reason
 * is kept in the audit log; the server still applies every rule (last holder, maker != checker) and its refusal is shown here. */
export default function StaffReasonDialog({
  open, title, description, warning, label = "Reason (kept in the audit log)", minLength: asked = REASON_MIN, confirmLabel, tone = "danger",
  busy = false, error = null, help = null, onConfirm, onCancel,
}) {
  const [reason, setReason] = useState("");
  const id = useId();
  useEffect(() => { if (open) setReason(""); }, [open]);
  if (!open) return null;
  const minLength = Math.max(asked, REASON_MIN);
  const trimmed = reason.trim();
  const short = trimmed.length < minLength;
  return (
    <Modal open onClose={busy ? () => {} : onCancel} title={title} description={description} tone={tone} size="sm"
           footer={(
             <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
               <Button variant="secondary" className="min-h-11" onClick={onCancel} disabled={busy}>Cancel</Button>
               <Button variant={tone === "danger" ? "danger" : "primary"} className="min-h-11" disabled={short || busy} loading={busy}
                       onClick={() => onConfirm(trimmed)}>{confirmLabel}</Button>
             </div>
           )}>
      {warning ? <p role="alert" data-testid="reason-dialog-warning" className="mb-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{warning}</p> : null}
      <label htmlFor={`${id}-reason`} className="block text-sm font-medium text-slate-700">{label}</label>
      <textarea id={`${id}-reason`} rows={3} maxLength={500} value={reason} aria-describedby={`${id}-help`}
                onChange={(e) => setReason(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600" />
      <p id={`${id}-help`} className="mt-1 text-xs text-slate-600">
        {short ? `At least ${minLength} characters (${trimmed.length}/${minLength}).` : "Thanks. This is recorded with your name."}
      </p>
      <SmartReason ask={help} value={reason} onPick={setReason} />
      {error ? <p role="alert" className="mt-2 rounded-lg bg-red-50 p-2 text-sm text-red-800">{error}</p> : null}
    </Modal>
  );
}
