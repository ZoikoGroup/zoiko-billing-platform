import React, { useEffect, useId, useRef, useState } from "react";

import { Button, Modal } from "../../components/billing-ui";
import { approveRoleChange, rejectRoleChange, withdrawRoleChange } from "../../service/platformRoleService";
import { useStepUp } from "../tax-control-center/shared";
import { REVIEW_REJECT_MIN_REASON, changeSummary, roleLabel, whoCanApprove } from "./roleChangeText";

/* "Review pending change" (24 Dec 2026), on Platform Roles and Zoiko staff. A held grant of a sensitive platform role: a DIFFERENT
 * Platform Administrator approves (fresh MFA code when MFA is on) or rejects with a reason; the proposer can only withdraw; the
 * person who gets the roles can only look. The server enforces every one of these rules; this dialog shows what applies. */
const errText = (err, fallback) => err?.detail || err?.message || fallback;

const when = (iso) => {
  if (!iso) return "";
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
};

export default function RoleChangeReviewDialog({ change, onClose, onDone }) {
  const stepUp = useStepUp("Approving a platform role change needs a fresh authenticator code.");
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const running = useRef(false);
  const id = useId();
  useEffect(() => { setRejecting(false); setReason(""); setError(null); }, [change?.id]);
  if (!change) return null;

  const mine = change.requested_by_you === true;
  const forYou = change.for_you === true;
  const canDecide = change.you_can_decide === true;
  const trimmed = reason.trim();

  const act = async (fn) => {
    if (running.current) return;
    running.current = true;
    setBusy(true); setError(null);
    try {
      const out = await fn();
      if (out) onDone(out.message || "Done.", out);
    } catch (err) {
      setError(errText(err, "That did not work."));
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  const approve = () => act(() => stepUp.run((factor) => approveRoleChange(change.id, { ...factor })));
  const reject = () => act(() => rejectRoleChange(change.id, trimmed));
  const withdraw = () => act(() => withdrawRoleChange(change.id));

  const footer = (
    <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
      <Button variant="secondary" className="min-h-11" onClick={rejecting ? () => setRejecting(false) : onClose} disabled={busy}>
        {rejecting ? "Back" : "Cancel"}
      </Button>
      {mine ? <Button variant="danger" className="min-h-11" loading={busy} onClick={withdraw}>Withdraw change</Button> : null}
      {canDecide && !rejecting ? (
        <>
          <Button variant="secondary" className="min-h-11" disabled={busy} onClick={() => { setError(null); setRejecting(true); }}>Reject</Button>
          <Button variant="primary" className="min-h-11" loading={busy} onClick={approve}>Approve change</Button>
        </>
      ) : null}
      {canDecide && rejecting ? (
        <Button variant="danger" className="min-h-11" loading={busy} disabled={trimmed.length < REVIEW_REJECT_MIN_REASON} onClick={reject}>
          Reject change
        </Button>
      ) : null}
    </div>
  );

  return (
    <>
      <Modal open onClose={busy ? () => {} : onClose} title={`Review pending change for ${change.target_email}`} size="sm" footer={footer}
             description="Platform roles. Nothing changes until this is approved.">
        <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-sm sm:grid-cols-[auto_1fr]" data-testid="role-change-details">
          <dt className="font-medium text-slate-600">Change</dt>
          <dd className="text-slate-900">
            <span className="flex flex-wrap gap-1">
              {(change.grant_roles || []).map((r) => (
                <span key={r} className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-900 ring-1 ring-inset ring-amber-200">+ {roleLabel(r)}</span>
              ))}
            </span>
            <span className="mt-1 block text-xs text-slate-600">{changeSummary(change)}</span>
          </dd>
          <dt className="font-medium text-slate-600">Proposed by</dt>
          <dd className="break-words text-slate-900">{mine ? "You" : change.requested_by_label}{change.requested_at ? `, ${when(change.requested_at)}` : ""}</dd>
          <dt className="font-medium text-slate-600">Reason</dt>
          <dd className="break-words text-slate-900">{change.reason || "No reason given."}</dd>
          <dt className="font-medium text-slate-600">Who can approve</dt>
          <dd className="text-slate-900">{whoCanApprove(change.approvers).replace(/^./, (c) => c.toUpperCase())}.</dd>
        </dl>
        {mine ? (
          <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">You proposed this change, so another Platform Administrator must approve it. You can withdraw it.</p>
        ) : forYou ? (
          <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">This change gives roles to you, so another Platform Administrator must decide it.</p>
        ) : !canDecide ? (
          <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">Only another Platform Administrator can decide this change.</p>
        ) : null}
        {canDecide && !rejecting ? <p className="mt-3 text-xs text-slate-600">Approving applies the change at once. With MFA on you are asked for a fresh code.</p> : null}
        {rejecting ? (
          <div className="mt-3">
            <label htmlFor={`${id}-reason`} className="block text-sm font-medium text-slate-700">Why are you rejecting it? (kept in the audit log)</label>
            <textarea id={`${id}-reason`} rows={3} maxLength={500} value={reason} disabled={busy} aria-describedby={`${id}-help`}
                      onChange={(e) => setReason(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600" />
            <p id={`${id}-help`} className="mt-1 text-xs text-slate-600">
              {trimmed.length < REVIEW_REJECT_MIN_REASON ? `At least ${REVIEW_REJECT_MIN_REASON} characters (${trimmed.length}/${REVIEW_REJECT_MIN_REASON}).` : "Nothing changes; the proposer sees your reason."}
            </p>
          </div>
        ) : null}
        {error ? <p role="alert" className="mt-3 rounded-lg bg-red-50 p-2 text-sm text-red-800">{String(error)}</p> : null}
      </Modal>
      {stepUp.modal}
    </>
  );
}
