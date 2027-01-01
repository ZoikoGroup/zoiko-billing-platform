import { reasonReady } from "../../utils/reasonRules";
import React, { useState } from "react";

import { Button, Modal } from "../../components/billing-ui";
import SmartReason from "../../components/SmartReason";

/* Owner bootstrap (22 Dec 2026): shown only to the platform owner while they are the only Platform Administrator. The server decides
 * (owner_bootstrap.py); this is the explicit confirmation it asks for. MFA is asked right after, by the caller. */
export const OWNER_QUESTION = "You are the only Platform Administrator. Approve this yourself?";

export default function OwnerSelfApprovalDialog({ open, what, busy, onConfirm, onCancel }) {
  const [reason, setReason] = useState("");
  if (!open) return null;
  const ok = reasonReady(reason);
  return (
    <Modal open onClose={busy ? () => {} : onCancel} title="Approve it yourself?" tone="warning" size="sm"
           description={what}
           footer={(
             <div className="flex justify-end gap-2">
               <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
               <Button variant="primary" disabled={!ok || busy} onClick={() => onConfirm(reason.trim())}>Yes, approve it myself</Button>
             </div>
           )}>
      <p data-testid="owner-self-approval-question" className="rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{OWNER_QUESTION}</p>
      <label htmlFor="owner-reason" className="mt-3 block text-sm font-medium text-slate-700">Reason (kept in the audit log)</label>
      <input id="owner-reason" className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm" maxLength={500} value={reason}
             onChange={(e) => setReason(e.target.value)} />
      <SmartReason ask={{ staff: true, action: "request", type: "owner_approval" }} value={reason} onPick={setReason} />
      <p className="mt-2 text-xs text-slate-600">You will be asked for an authenticator code next. The approval is recorded as an owner self-approval.</p>
    </Modal>
  );
}
