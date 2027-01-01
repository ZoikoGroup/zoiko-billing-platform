import { forgetReason } from "../../service/reasonNote";
import SmartReason from "../../components/SmartReason";
import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";

import { Button, ReasonButton } from "../../components/billing-ui";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { DECISION_REASON_MIN, InlineError, MUTED, STRONG, TaxStatusBadge } from "../tax-control-center/shared";
import {
  cancelMigration, decideMigration, getMigrationReadiness, listMigrations, requestMigration, rollBackMigration, runMigrationDryRun,
} from "./governanceService";
import { actionsChanged, sentTo } from "../../service/myActionsService";
import MoveSteps from "../tax-control-center/MoveSteps";
import { dryRunText } from "./dryRun";
import { regimeIs } from "./regime";

// Legacy -> governed tax for one seller (17 Dec 2026). Lives on the Regime screen; hidden until the rollout flag is on for the
// organization (the server answers 403 otherwise). Readiness, a dry run that saves nothing, a request with an effective date,
// the Finance Approver step, Zoiko's confirmation (shown as status), and the rollback window.
const TONE = { ok: "text-emerald-800 dark:text-emerald-200", blocker: "text-red-800 dark:text-red-200", warning: "text-amber-900 dark:text-amber-200", info: "text-slate-700 dark:text-slate-200" };
const MARK = { ok: "Ready", blocker: "Fix first", warning: "Check", info: "For your information" };
const STEP = { REQUESTED: "Waiting for your Finance Approver", APPROVED: "Waiting for Zoiko to confirm", CONFIRMED: "Confirmed; switches on the effective date",
  APPLIED: "Switched to governed tax", REJECTED: "Rejected", ROLLED_BACK: "Rolled back", CANCELLED: "Cancelled" };

export default function MigrationPanel({ entity, user, onChanged }) {
  const id = useId();
  const [state, setState] = useState({ loading: true, enabled: true });
  const [ready, setReady] = useState(null);
  const [dry, setDry] = useState(null);
  const [items, setItems] = useState([]);
  const [date, setDate] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [self, setSelf] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const role = user?.role;
  const isAdmin = role === "org_admin";
  const canDecide = role === "org_admin" || role === "finance_approver";

  const load = useCallback(async () => {
    try {
      const [r, l] = await Promise.all([getMigrationReadiness(entity.id, date || undefined), listMigrations(entity.id)]);
      setReady(r); setItems(l.items || []); setState({ loading: false, enabled: true });
    } catch (err) {
      setState({ loading: false, enabled: err?.status !== 403 && err?.response?.status !== 403 });
    }
  }, [entity.id, date]);
  useEffect(() => { setDry(null); load(); }, [load]);

  const act = async (fn, okText) => {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); setNotice(okText); setNote(""); setSelf(false); await load(); actionsChanged(); return true; }
    catch (err) { setError(err?.message || err?.detail || "That could not be done."); }
    finally { setBusy(false); }
  };

  /** Item 227: who may decide this request. The server says so for this person, and refuses the rest whatever is shown here. */
  const mayDecide = (m) => m.status === "REQUESTED" && canDecide && m.can_decide !== false;
  const decide = (m, yes) => act(() => { if (!yes) forgetReason(); return decideMigration(m.id, yes, { reason: note.trim(), ...(m.needs_confirmation ? { confirm_self_approval: self } : {}) }); }, yes ? "Approved. Zoiko confirms next." : "Rejected.")
    .then((ok) => ok && onChanged?.());
  if (state.loading || !state.enabled) return null;
  if (regimeIs(entity.tax_regime, "GOVERNED") && items.length === 0) return null;
  const open = items.some((m) => ["REQUESTED", "APPROVED", "CONFIRMED"].includes(m.status));
  return (
    <section className="mt-6 rounded-xl border border-slate-200 p-4" aria-labelledby={`${id}-t`} data-testid="migration-panel">
      <h3 id={`${id}-t`} className={`text-sm font-bold ${STRONG}`}>Move this seller to governed tax</h3>
      <p className={`mt-1 text-xs ${MUTED}`}>Documents already issued are never changed. Drafts are re-quoted with governed tax when they are finalized. You can undo this until the first governed document is issued.</p>
      <InlineError message={error} />
      {notice && <p role="status" className="mt-2 text-sm font-medium text-emerald-900">{notice}</p>}

      {!regimeIs(entity.tax_regime, "GOVERNED") && ready && (
        <>
          <ul className="mt-3 space-y-2" aria-label="Readiness checklist">
            {ready.items.map((i) => (
              <li key={i.key} className="rounded-lg bg-slate-50 p-2 text-sm dark:bg-slate-800" data-testid={`ready-${i.key}`}>
                <span className={`font-semibold ${TONE[i.status]}`}>{i.mark || MARK[i.status]}</span> <span className={STRONG}>{i.label}</span>
                {i.count > 0 && <span className={MUTED}> ({i.count})</span>}
                <span className={`block text-xs ${MUTED}`}>{i.detail}{i.examples?.length ? ` e.g. ${i.examples.join(", ")}` : ""}</span>
                {i.status !== "ok" && i.fix_link && <Link to={i.fix_link} className="text-xs font-medium text-blue-800 underline dark:text-blue-200">Open to fix</Link>}
              </li>
            ))}
          </ul>
          {isAdmin && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button variant="secondary" size="sm" disabled={busy} onClick={() => act(async () => setDry(await runMigrationDryRun(entity.id)), "Dry run finished. Nothing was saved.")}>Run a dry run</Button>
            </div>
          )}
          {dry && (
            <div className="mt-3 text-sm" data-testid="dry-run">
              <p className={STRONG}>{dryRunText(dry.summary, `${dry.summary.checked} recent invoice(s) checked: ${dry.summary.differ} differ, ${dry.summary.not_determined} not determined.`, !(ready.can_request ?? ready.ready))} {dry.note}</p>
              {dry.invoices.length > 0 && <table className="mt-1 w-full text-xs">
                <caption className="sr-only">Governed tax against what was issued</caption>
                <thead><tr className="text-left"><th>Invoice</th><th>Issued tax</th><th>Governed tax</th><th>Result</th></tr></thead>
                <tbody>{dry.invoices.map((r) => (
                  <tr key={r.invoice_id} className={r.differs ? "bg-amber-50" : ""}>
                    <td>{r.invoice_number}</td><td>{r.legacy_tax} {r.currency}</td><td>{r.governed_tax ?? "Not determined"}</td>
                    <td>{r.not_determined ? r.reason : r.differs ? `Differs by ${r.difference}` : "Same"}</td>
                  </tr>))}</tbody>
              </table>}
              {dry.renewals?.length > 0 && <p className={`mt-1 text-xs ${MUTED}`}>{dry.renewals.length} subscription(s) renew soon. {dry.renewals[0].note}</p>}
            </div>
          )}
          {isAdmin && !open && ready.sale_types_waiting?.length > 0 && (
            <p className="mt-3 text-sm text-slate-700" data-testid="move-with-sale-types">Your sale types are still waiting for Zoiko. You can ask for the move now, and Zoiko decides them together.</p>
          )}
          {isAdmin && !open && (
            <form className="mt-3 grid gap-2 sm:grid-cols-[10rem_1fr]" onSubmit={(e) => { e.preventDefault(); act(() => requestMigration({ seller_entity_id: entity.id, effective_date: date, reason: reason.trim() }), "Request sent. The line below says who decides it.").then((ok) => { if (!ok) return; onChanged?.(); listMigrations(entity.id).then((r) => sentTo(user?.role, `regime_migration:${(r.items || []).find((x) => x.status === "REQUESTED")?.id}`)).then((r) => { if (r?.text) setNotice(`Request sent. ${r.text}.`); }).catch(() => {}); }); }}>
              <div><label htmlFor={`${id}-d`} className="block text-xs font-medium">Effective date</label>
                <DateInput id={`${id}-d`} value={date} onChange={(e) => setDate(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm" /></div>
              <div><label htmlFor={`${id}-r`} className="block text-xs font-medium">Reason</label>
                <input id={`${id}-r`} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm" />
                <SmartReason ask={{ action: "request", type: "regime_migration", ids: [entity.id], dryRun: Boolean(dry) }} value={reason} onPick={setReason} /></div>
              <ReasonButton type="submit" size="sm" loading={busy} reason={!(ready.can_request ?? ready.ready) ? 'Fix the items marked "Fix first" first.' : !date ? "Choose an effective date first." : reason.trim().length < 5 ? "Type a reason of at least 5 characters." : null}>Request the move</ReasonButton>
            </form>
          )}
        </>
      )}

      {items.length > 0 && (
        <ul className="mt-4 space-y-2" aria-label="Moves to governed tax">
          {items.map((m) => (
            <li key={m.id} className="rounded-lg border border-slate-200 p-3 text-sm" data-testid={`migration-${m.id}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className={`font-semibold ${STRONG}`}>From {formatDisplayDate(m.effective_date, entity.jurisdiction || entity.country_code || entity.country)}: {STEP[m.status] || m.status}</span>
                <TaxStatusBadge status={m.status} />
              </div>
              <p className={`text-xs ${MUTED}`}>{m.reason}{m.approval_route === "single_user_self" ? " · approved by the only admin" : ""}{m.decision_reason ? ` · ${m.decision_reason}` : ""}</p>
              {m.steps?.length > 0 && <MoveSteps steps={m.steps} label="Who did each step" />}
              {m.waits_for && !mayDecide(m) && (
                <p className="mt-1 text-sm font-medium text-amber-900" data-testid="move-waits-for">Waiting for: {m.waits_for.text}
                  {m.waits_for.advice ? <span className="block text-xs font-normal text-slate-700">{m.waits_for.advice}</span> : null}</p>
              )}
              {mayDecide(m) && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input aria-label="Reason for this decision" value={note} onChange={(e) => setNote(e.target.value)} placeholder={`Reason (at least ${DECISION_REASON_MIN} characters)`} className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                  <Button size="sm" disabled={busy || note.trim().length < DECISION_REASON_MIN || (m.needs_confirmation && !self)} onClick={() => decide(m, true)}>Approve</Button>
                  <Button size="sm" variant="secondary" disabled={busy || note.trim().length < DECISION_REASON_MIN} onClick={() => decide(m, false)}>Reject</Button>
                  <div className="w-full"><SmartReason label="Suggested reason to approve" ask={{ action: "approve", type: "regime_migration", ids: [m.id] }} value={note} onPick={setNote} /></div>
                  {m.needs_confirmation && (
                    <label className="flex w-full items-center gap-2 text-xs"><input type="checkbox" checked={self} onChange={(e) => setSelf(e.target.checked)} /> I am the only admin and approve my own request.</label>
                  )}
                  {note.trim().length < DECISION_REASON_MIN && <p data-testid="disabled-reason" className="w-full text-xs font-medium text-slate-700">Type a reason of at least {DECISION_REASON_MIN} characters to approve or reject.</p>}
                </div>
              )}
              {isAdmin && ["REQUESTED", "APPROVED", "CONFIRMED"].includes(m.status) && (
                <div className="mt-2 space-y-2">
                {!mayDecide(m) && <>
                  <input aria-label="Why cancel this request (optional)" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why cancel it (optional)" className="w-full rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                  <SmartReason ask={{ action: "cancel", type: "regime_migration", ids: [m.id] }} value={note} onPick={setNote} /></>}
                <Button size="sm" variant="secondary" disabled={busy} onClick={() => act(() => cancelMigration(m.id, note.trim().length >= 5 ? note : "Cancelled by the requester"), "Cancelled.").then((ok) => ok && onChanged?.())}>Cancel the request</Button>
                </div>
              )}
              {m.status === "APPLIED" && m.rollback && (
                m.rollback.can ? (isAdmin && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <input aria-label="Why roll back this move" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (audited)" className="rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                    <Button size="sm" variant="secondary" disabled={busy || note.trim().length < 5} onClick={() => act(() => rollBackMigration(m.id, note), "Rolled back to legacy tax.")}>Roll back</Button>
                    <div className="w-full"><SmartReason ask={{ action: "roll_back", type: "regime_migration", ids: [m.id] }} value={note} onPick={setNote} /></div>
                  </div>)) : <p className="mt-2 text-xs text-amber-900" role="note">{m.rollback.reason}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
