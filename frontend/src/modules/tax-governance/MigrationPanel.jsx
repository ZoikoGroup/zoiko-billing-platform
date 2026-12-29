import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";

import { Button, ReasonButton } from "../../components/billing-ui";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { DECISION_REASON_MIN, InlineError, MUTED, STRONG, TaxStatusBadge } from "../tax-control-center/shared";
import {
  cancelMigration, decideMigration, getMigrationReadiness, listMigrations, requestMigration, rollBackMigration, runMigrationDryRun,
} from "./governanceService";
import { regimeIs } from "./regime";

// Legacy -> governed tax for one seller (17 Dec 2026). Lives on the Regime screen; hidden until the rollout flag is on for the
// organization (the server answers 403 otherwise). Readiness, a dry run that saves nothing, a request with an effective date,
// the Finance Approver step, Zoiko's confirmation (shown as status), and the rollback window.
const TONE = { ok: "text-emerald-800", blocker: "text-red-800", warning: "text-amber-900", info: "text-slate-700" };
const MARK = { ok: "Ready", blocker: "Fix first", warning: "Check", info: "For your information" };
const STEP = { REQUESTED: "Waiting for your Finance Approver", APPROVED: "Waiting for Zoiko to confirm", CONFIRMED: "Confirmed; switches on the effective date",
  APPLIED: "Switched to governed tax", REJECTED: "Rejected", ROLLED_BACK: "Rolled back", CANCELLED: "Cancelled" };

export default function MigrationPanel({ entity, user }) {
  const id = useId();
  const [state, setState] = useState({ loading: true, enabled: true });
  const [ready, setReady] = useState(null);
  const [dry, setDry] = useState(null);
  const [items, setItems] = useState([]);
  const [date, setDate] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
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
    try { await fn(); setNotice(okText); setNote(""); await load(); }
    catch (err) { setError(err?.message || err?.detail || "That could not be done."); }
    finally { setBusy(false); }
  };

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
              <li key={i.key} className="rounded-lg bg-slate-50 p-2 text-sm" data-testid={`ready-${i.key}`}>
                <span className={`font-semibold ${TONE[i.status]}`}>{MARK[i.status]}</span> <span className={STRONG}>{i.label}</span>
                {i.count > 0 && <span className={MUTED}> ({i.count})</span>}
                <span className={`block text-xs ${MUTED}`}>{i.detail}{i.examples?.length ? ` e.g. ${i.examples.join(", ")}` : ""}</span>
                {i.status !== "ok" && i.fix_link && <Link to={i.fix_link} className="text-xs font-medium text-blue-800 underline">Open to fix</Link>}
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
              <p className={STRONG}>{dry.summary.checked} recent invoice(s) checked: {dry.summary.differ} differ, {dry.summary.not_determined} not determined. {dry.note}</p>
              <table className="mt-1 w-full text-xs">
                <caption className="sr-only">Governed tax against what was issued</caption>
                <thead><tr className="text-left"><th>Invoice</th><th>Issued tax</th><th>Governed tax</th><th>Result</th></tr></thead>
                <tbody>{dry.invoices.map((r) => (
                  <tr key={r.invoice_id} className={r.differs ? "bg-amber-50" : ""}>
                    <td>{r.invoice_number}</td><td>{r.legacy_tax} {r.currency}</td><td>{r.governed_tax ?? "Not determined"}</td>
                    <td>{r.not_determined ? r.reason : r.differs ? `Differs by ${r.difference}` : "Same"}</td>
                  </tr>))}</tbody>
              </table>
              {dry.renewals?.length > 0 && <p className={`mt-1 text-xs ${MUTED}`}>{dry.renewals.length} subscription(s) renew soon. {dry.renewals[0].note}</p>}
            </div>
          )}
          {isAdmin && !open && (
            <form className="mt-3 grid gap-2 sm:grid-cols-[10rem_1fr]" onSubmit={(e) => { e.preventDefault(); act(() => requestMigration({ seller_entity_id: entity.id, effective_date: date, reason: reason.trim() }), "Request sent to your Finance Approver."); }}>
              <div><label htmlFor={`${id}-d`} className="block text-xs font-medium">Effective date</label>
                <DateInput id={`${id}-d`} value={date} onChange={(e) => setDate(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm" /></div>
              <div><label htmlFor={`${id}-r`} className="block text-xs font-medium">Reason</label>
                <input id={`${id}-r`} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm" /></div>
              <ReasonButton type="submit" size="sm" loading={busy} reason={!ready.ready ? 'Fix the items marked "Fix first" first.' : !date ? "Choose an effective date first." : reason.trim().length < 5 ? "Type a reason of at least 5 characters." : null}>Request the move</ReasonButton>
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
              {m.status === "REQUESTED" && canDecide && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input aria-label="Reason for this decision" value={note} onChange={(e) => setNote(e.target.value)} placeholder={`Reason (at least ${DECISION_REASON_MIN} characters)`} className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                  <Button size="sm" disabled={busy || note.trim().length < DECISION_REASON_MIN} onClick={() => act(() => decideMigration(m.id, true, { reason: note.trim() }), "Approved. Zoiko confirms next.")}>Approve</Button>
                  <Button size="sm" variant="secondary" disabled={busy || note.trim().length < DECISION_REASON_MIN} onClick={() => act(() => decideMigration(m.id, false, { reason: note.trim() }), "Rejected.")}>Reject</Button>
                  {note.trim().length < DECISION_REASON_MIN && <p data-testid="disabled-reason" className="w-full text-xs font-medium text-slate-700">Type a reason of at least {DECISION_REASON_MIN} characters to approve or reject.</p>}
                </div>
              )}
              {isAdmin && ["REQUESTED", "APPROVED", "CONFIRMED"].includes(m.status) && (
                <Button size="sm" variant="secondary" className="mt-2" disabled={busy} onClick={() => act(() => cancelMigration(m.id, note.trim().length >= 5 ? note : "Cancelled by the requester"), "Cancelled.")}>Cancel the request</Button>
              )}
              {m.status === "APPLIED" && m.rollback && (
                m.rollback.can ? (isAdmin && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <input aria-label="Why roll back this move" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (audited)" className="rounded-lg border border-slate-300 px-2 py-1 text-xs" />
                    <Button size="sm" variant="secondary" disabled={busy || note.trim().length < 5} onClick={() => act(() => rollBackMigration(m.id, note), "Rolled back to legacy tax.")}>Roll back</Button>
                  </div>)) : <p className="mt-2 text-xs text-amber-900" role="note">{m.rollback.reason}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
