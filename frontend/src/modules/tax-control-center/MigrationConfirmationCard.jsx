import { dryRunText } from "../tax-governance/dryRun";
import { useCallback, useEffect, useState } from "react";

import { ActionBar, DECISION_REASON_MIN, InlineError, MUTED, ReasonModal, STRONG, formatDateTime, useStepUp } from "./shared";
import MoveSteps from "./MoveSteps";
import { useFocused } from "./SetupBundles";
import { actionsChanged } from "../../service/myActionsService";
import { decideRegimeMigration, listRegimeMigrationCards } from "./migrationConfirmService";

/* Tenant approvals: "Move to governed tax". Zoiko's Tenant Tax Approver sees the readiness checklist recorded at the request,
 * the dry-run totals (counts and tax totals, no invoices or customers) and who did each step (item 391: names and emails),
 * then confirms or declines with MFA. Moves the Org Admin rolled back in the last 30 days are listed read-only, with the
 * reason, because a platform user has no notification bell in a tenant. Nothing is shown for a tenant whose switch is off. */

const MARK = { ok: "Ready", info: "Note", warning: "Check", blocker: "Blocked" };

function Card({ item, busy, focused, onConfirm, onDecline }) {
  const ref = useFocused(focused);
  const d = item.dry_run;
  return (
    <li ref={ref} tabIndex={-1} className={`py-3 focus:outline-none ${focused ? "rounded-lg px-3 ring-2 ring-brand-600" : ""}`} aria-label={`Move to governed tax for ${item.organization_name}`}>
      <p className={`font-semibold ${STRONG}`}>Move to governed tax #{item.id}: {item.organization_name}</p>
      <p className={`text-xs ${MUTED}`}>
        {item.seller_entity?.legal_name} ({item.seller_entity?.country_code || "—"}), from {item.effective_date}. Reason given: {item.reason}
      </p>
      <h3 className={`mt-2 text-xs font-semibold ${STRONG}`}>Readiness checklist</h3>
      <ul className={`text-xs ${MUTED}`}>
        {item.readiness.map((r, i) => <li key={i}><span className="font-semibold">{MARK[r.status] || r.status}: </span>{r.label}</li>)}
      </ul>
      <h3 className={`mt-2 text-xs font-semibold ${STRONG}`}>Dry run on recent invoices</h3>
      {d ? (
        <p className={`text-xs ${MUTED}`}>
          {dryRunText(d, `${d.checked} checked, ${d.differ} would differ, ${d.not_determined} not determined. Tax issued: ${d.legacy_tax_total}; governed tax: ${d.governed_tax_total}.`)}
        </p>
      ) : <p className={`text-xs ${MUTED}`}>The dry run could not be run for this request.</p>}
      <h3 className={`mt-2 text-xs font-semibold ${STRONG}`}>Approval chain</h3>
      <MoveSteps steps={item.chain} waiting={item.can_decide === false ? "waiting for another approver" : "waiting for you"} />
      {item.can_decide === false ? <p className={`mt-2 text-sm font-medium ${STRONG}`}>{item.reason_if_not}</p> : <div className="mt-2">
        <ActionBar busyKey={busy} actions={[
          { key: `confirm-${item.id}`, label: "Confirm the move", variant: "primary", onClick: () => onConfirm(item) },
          { key: `decline-${item.id}`, label: "Decline", onClick: () => onDecline(item) },
        ]} />
      </div>}
    </li>
  );
}

/** `skip`: the moves that are already shown with their sale types above (item 231). */
export default function MigrationConfirmationCard({ skip = [], focus }) {
  const [data, setData] = useState({ items: [], recent_rollbacks: [] });
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(null);
  const [declining, setDeclining] = useState(null);
  const [confirming, setConfirming] = useState(null);
  const stepUp = useStepUp();

  const load = useCallback(async () => {
    try { setData(await listRegimeMigrationCards()); setError(null); } catch { /* not switched on, or not allowed: show nothing */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  const decide = async (item, approve, reason) => {
    setBusy(`${approve ? "confirm" : "decline"}-${item.id}`);
    setError(null);
    setNotice(null);
    try {
      const out = await stepUp.run((body) => decideRegimeMigration(item.id, approve, { ...body, ...(reason ? { reason } : {}) }));
      if (out) { setNotice(`${approve ? "Confirmed" : "Declined"} the move for ${item.organization_name}.`); load(); actionsChanged(); }
    } catch (err) {
      setError(err?.message || "The decision failed.");
    } finally {
      setBusy(null);
    }
  };

  const { recent_rollbacks: rolled, recent_confirmed: confirmed } = data;
  const items = (data.items || []).filter((i) => !skip.includes(i.id));
  if (!items?.length && !rolled?.length && !confirmed?.length && !notice) return null;
  return (
    <div className="mb-6" role="region" aria-label="Moves to governed tax">
      <h2 className={`text-base font-bold ${STRONG}`}>Moves to governed tax</h2>
      <InlineError message={error} />
      {notice && <p role="status" className="mb-2 text-sm font-medium text-emerald-800 dark:text-emerald-200">{notice}</p>}
      <ul className="divide-y divide-slate-100 dark:divide-slate-800">
        {items.map((item) => <Card key={item.id} item={item} busy={busy} focused={focus === `regime_migration:${item.id}`} onConfirm={setConfirming} onDecline={setDeclining} />)}
      </ul>
      {confirmed?.length > 0 && (
        <div className="mt-3">
          <h3 className={`text-xs font-semibold ${STRONG}`}>Confirmed in the last 30 days</h3>
          <ul className="mt-1 space-y-2">
            {confirmed.map((r) => (
              <li key={r.id} className={`text-xs ${MUTED}`}>
                <p>{r.organization_name}, {r.seller_entity?.legal_name}, from {r.effective_date}</p>
                <MoveSteps steps={r.chain} label={`Who did each step for ${r.organization_name}`} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {rolled?.length > 0 && (
        <div className="mt-3">
          <h3 className={`text-xs font-semibold ${STRONG}`}>Rolled back by the Org Admin in the last 30 days</h3>
          <ul className={`text-xs ${MUTED}`}>
            {rolled.map((r) => (
              <li key={r.id}>{r.organization_name}, {r.seller_entity?.legal_name}: {r.rolled_back_reason} ({formatDateTime(r.rolled_back_at)})</li>
            ))}
          </ul>
        </div>
      )}
      <ReasonModal open={Boolean(confirming)} title="Confirm this move" submitLabel="Confirm the move" busy={false} error={null} help={confirming ? { staff: true, action: "approve", type: "regime_migration", ids: [confirming.id] } : null}
                   minLength={DECISION_REASON_MIN}
                   description="The company switches to governed tax on the effective date. Issued invoices never change."
                   onCancel={() => setConfirming(null)}
                   onSubmit={(reason) => { const item = confirming; setConfirming(null); decide(item, true, reason); }} />
      <ReasonModal open={Boolean(declining)} title="Decline this move" submitLabel="Decline" busy={false} error={null} minLength={DECISION_REASON_MIN}
                   description="The organization's admins see your reason."
                   onCancel={() => setDeclining(null)}
                   onSubmit={(reason) => { const item = declining; setDeclining(null); decide(item, false, reason); }} />
      {stepUp.modal}
    </div>
  );
}
