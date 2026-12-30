import useCapabilities from "../../hooks/useCapabilities";
import { useCallback, useEffect, useState } from "react";
import { ActionBar, DECISION_REASON_MIN, InlineError, MUTED, ReasonModal } from "../tax-control-center/shared";
import { fetchAllPages } from "../tax-control-center/taxRegistryService";
import { PROPOSER_REASON, SectionTitle, canDecide, describeError } from "./common";
import {
  decideActivationCheck, decideFinanceApproval, decideRegistrationCheck, listActivations, listFinanceApprovals, listRegistrations,
} from "./governanceService";

/* Items waiting for the organization's Finance Approver (15 Dec 2026): registrations and changes, activation requests
 * (step 1 of 2, before Zoiko's tax approver), debit notes and adjustments, export setup. Everyone who can read tax
 * governance sees the queue; only a Finance Approver other than the requester can decide. An empty queue is normal:
 * nothing waits until the Finance Approver rules are switched on for the organization. */

const KIND_LABEL = {
  debit_note: "Debit note", tax_adjustment: "Tax adjustment", export_setup: "Accounting export setup",
};

export default function ApprovalsQueueScreen({ user }) {
  const { can } = useCapabilities();
  const mayRead = can("tax_evidence.read");
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [deciding, setDeciding] = useState(null);      // { row, approve }

  const load = useCallback(async () => {
    setError(null);
    try {
      const [regs, acts, held] = await Promise.all([
        fetchAllPages(({ cursor }) => listRegistrations({ cursor })).catch(() => []),
        fetchAllPages(({ cursor }) => listActivations({ cursor })).catch(() => []),
        mayRead ? listFinanceApprovals({ state: "pending" }).then((d) => d?.items || []).catch(() => []) : Promise.resolve([]),
      ]);
      const list = [];
      regs.filter((r) => r.check_state === "pending").forEach((r) => list.push({
        key: `reg-${r.id}`, id: r.id, type: "registration", by: r.check_proposed_by,
        title: r.pending_changes && r.status !== "PENDING" ? "Change to a tax registration" : "New tax registration",
        detail: `${r.jurisdiction_code || `#${r.jurisdiction_id}`} ${r.tax_type || ""} ${r.registration_number}`.trim(),
      }));
      acts.filter((a) => a.tenant_check_state === "pending").forEach((a) => list.push({
        key: `act-${a.id}`, id: a.id, type: "activation", by: a.proposed_by, title: "Tax activation request (step 1 of 2)",
        detail: `${a.jurisdiction_code || `#${a.jurisdiction_id}`} ${a.tax_type || ""}, ${a.transaction_class}`.trim(),
      }));
      held.forEach((h) => list.push({
        key: `held-${h.id}`, id: h.id, type: "held", kind: h.kind, by: h.proposed_by, title: KIND_LABEL[h.kind] || h.kind,
        detail: [h.subject_ref, h.reason].filter(Boolean).join(" — "),
      }));
      setRows(list);
    } catch (err) {
      setError(describeError(err, "Could not load the queue."));
    }
  }, [mayRead]);
  useEffect(() => { load(); }, [load]);

  const decide = async (row, approve, reason) => {
    setBusy(row.key);
    setError(null);
    try {
      const body = reason ? { reason } : {};
      if (row.type === "registration") await decideRegistrationCheck(row.id, approve, body);
      else if (row.type === "activation") await decideActivationCheck(row.id, approve, body);
      else await decideFinanceApproval(row.id, approve, body);
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  const mayDecide = canDecide(user?.role);
  return (
    <div className="space-y-3">
      <SectionTitle id="approvals-queue" title="Waiting for the Finance Approver" />
      <p className={`text-sm ${MUTED}`}>
        Nothing here has taken effect yet: no number is issued and no tax is changed until a Finance Approver, other than the
        person who asked, approves it.
      </p>
      <InlineError message={error} />
      {rows === null && !error && <p className={`text-sm ${MUTED}`}>Loading…</p>}
      {rows && rows.length === 0 && <p className={`text-sm ${MUTED}`}>Nothing is waiting.</p>}
      <ul className="space-y-2">
        {(rows || []).map((row) => {
          const own = user?.id != null && user.id === row.by;
          const reason = !mayDecide ? "Only a Finance Approver can approve or reject." : own ? PROPOSER_REASON : null;
          return (
            <li key={row.key} className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900">
              <p className="text-sm font-semibold">{row.title}</p>
              {row.detail && <p className={`text-xs ${MUTED}`}>{row.detail}</p>}
              <div className="mt-2">
                <ActionBar busyKey={busy} actions={[
                  { key: `a-${row.key}`, label: "Approve", variant: "primary", reason, onClick: () => setDeciding({ row, approve: true }) },
                  { key: `r-${row.key}`, label: "Reject", reason, onClick: () => setDeciding({ row, approve: false }) },
                ]} />
              </div>
            </li>
          );
        })}
      </ul>
      <ReasonModal open={Boolean(deciding)} title={deciding?.approve ? "Approve this request" : "Reject this request"}
                   submitLabel={deciding?.approve ? "Approve" : "Reject"} busy={false} error={null} minLength={DECISION_REASON_MIN}
                   help={deciding?.approve ? { action: "approve", type: deciding.row.kind || deciding.row.type, ids: [deciding.row.id] } : null}
                   onCancel={() => setDeciding(null)}
                   onSubmit={(reason) => { const { row, approve } = deciding; setDeciding(null); decide(row, approve, reason); }} />
    </div>
  );
}
