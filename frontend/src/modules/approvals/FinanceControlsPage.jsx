import { reasonReady } from "../../utils/reasonRules";
import FullLabelSelect from "../../components/FullLabelSelect";
import { useCallback, useEffect, useId, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Lock } from "lucide-react";
import useCapabilities from "../../hooks/useCapabilities";
import { EmptyState, ErrorState, Spinner, SuccessMessage } from "../../components/billing-shared";
import {
  listApprovalLimits, listPeriodCloses, previewPeriodClose, proposeApprovalLimit, requestPeriodClose, requestPeriodReopen,
} from "../../service/approvalsService";
import { listLegalEntities } from "../tax-governance/governanceService";
import { formatDisplayDate } from "../../utils/billing-helpers";
import SmartReason from "../../components/SmartReason";

/* Finance controls (16 Dec 2026): tenant period close and approval limits, inside the finance area.
 * The Org Admin asks; the Finance Approver decides in Approvals. Nothing here changes a document by itself. */

const STATUS = {
  close_pending: ["Waiting for approval", "bg-amber-100 text-amber-900"], closed: ["Closed", "bg-slate-200 text-slate-900"],
  closed_override: ["Closed over discrepancies", "bg-orange-100 text-orange-900"], rejected: ["Rejected", "bg-red-100 text-red-900"],
  reopen_pending: ["Reopen waiting", "bg-amber-100 text-amber-900"], reopened: ["Open again", "bg-emerald-100 text-emerald-900"],
};
const when = (iso) => formatDisplayDate(iso);
const lastMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); };

function PeriodClose({ canRequest }) {
  const [state, setState] = useState({ loading: true });
  const [entities, setEntities] = useState([]);
  const [month, setMonth] = useState(lastMonth());
  const [entityId, setEntityId] = useState("");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [formError, setFormError] = useState(null);
  const [reopening, setReopening] = useState(null);
  const [reopenReason, setReopenReason] = useState("");
  const id = useId();

  const load = useCallback(async () => {
    try { setState({ loading: false, data: await listPeriodCloses() }); }
    catch (err) { setState({ loading: false, error: err, off: err?.status === 404 || /not found/i.test(err?.message || "") }); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!canRequest) return;
    Promise.resolve().then(() => listLegalEntities({})).then((r) => setEntities(r?.items || [])).catch(() => setEntities([]));
  }, [canRequest]);
  useEffect(() => {
    if (!canRequest || !/^\d{4}-\d{2}$/.test(month)) { setPreview(null); return undefined; }
    let live = true;
    Promise.resolve().then(() => previewPeriodClose(month)).then((p) => live && setPreview(p)).catch(() => live && setPreview(null));
    return () => { live = false; };
  }, [month, canRequest]);

  const ask = async (e) => {
    e.preventDefault();
    setBusy(true); setFormError(null);
    try {
      await requestPeriodClose({ period: month, seller_entity_id: entityId ? Number(entityId) : null, note: note.trim() || null });
      setMessage(`Close of ${month} requested. Your Finance Approver will decide it.`); setNote("");
      await load();
    } catch (err) { setFormError(err?.message || "The request failed."); } finally { setBusy(false); }
  };
  const askReopen = async () => {
    setBusy(true); setFormError(null);
    try {
      await requestPeriodReopen(reopening.id, reopenReason.trim());
      setMessage(`Reopen of ${reopening.period} requested.`); setReopening(null); setReopenReason("");
      await load();
    } catch (err) { setFormError(err?.message || "The request failed."); } finally { setBusy(false); }
  };

  if (state.loading) return <div className="flex items-center gap-2 py-8 text-sm text-slate-700"><Spinner /> Loading periods…</div>;
  if (state.off) return <EmptyState icon={Lock} title="Period close is not switched on" message="Zoiko turns this on for your organization when it is ready. Nothing is closed until then." />;
  if (state.error) return <ErrorState title="Periods could not be loaded" message={state.error.message || "Try again."} onRetry={load} />;
  const { items, mode } = state.data;
  const entityName = (eid) => (eid == null ? "All seller entities" : (entities.find((e) => e.id === eid)?.legal_name || entities.find((e) => e.id === eid)?.name || `Entity #${eid}`));
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-700">
        A closed month takes no new invoices, credit notes or debit notes: they move to the next open month and keep their original date.
        {mode === "audit" && " Right now closing is recorded but not yet applied to documents."}
      </p>
      <SuccessMessage message={message} onDismiss={() => setMessage(null)} />
      {canRequest && (
        <form onSubmit={ask} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4" aria-label="Ask to close a month">
          <h2 className="text-base font-semibold text-slate-900">Ask to close a month</h2>
          <div className="flex flex-wrap gap-3">
            <div>
              <label htmlFor={`${id}-month`} className="block text-sm font-medium text-slate-800">Month</label>
              <input id={`${id}-month`} type="month" value={month} onChange={(e) => setMonth(e.target.value)} required className="mt-1 rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" />
            </div>
            <div>
              <label htmlFor={`${id}-entity`} className="block text-sm font-medium text-slate-800">Seller entity</label>
              <FullLabelSelect id={`${id}-entity`} value={entityId} onChange={(e) => setEntityId(e.target.value)} className="mt-1 rounded-lg border border-slate-300 px-3 py-2 text-sm">
                <option value="">All seller entities</option>
                {entities.map((e) => <option key={e.id} value={e.id}>{e.legal_name || e.name || `Entity #${e.id}`}</option>)}
              </FullLabelSelect>
            </div>
            <div className="min-w-[14rem] flex-1">
              <label htmlFor={`${id}-note`} className="block text-sm font-medium text-slate-800">Note (optional)</label>
              <input id={`${id}-note`} value={note} onChange={(e) => setNote(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" />
            </div>
          </div>
          {preview?.blocked && (
            <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
              {preview.unresolved_count} unresolved financial discrepancies in {preview.period}. Your Finance Approver can close the month only by
              recording a documented override and confirming with an authenticator code. Resolving them first is better.
            </p>
          )}
          {formError && <p role="alert" className="text-sm text-red-700">{formError}</p>}
          <button type="submit" disabled={busy} className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">Request close</button>
        </form>
      )}
      {items.length === 0 ? <EmptyState title="No periods yet" message="A month your Org Admin asks to close appears here, with its history." /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="stack-table w-full text-left text-sm">
            <caption className="sr-only">Periods and their status</caption>
            <thead className="bg-slate-50 text-slate-700"><tr>
              {["Month", "Seller entity", "Status", "Blockers", "Decided", "History", ""].map((h) => <th key={h} scope="col" className="px-3 py-2 font-semibold">{h}</th>)}
            </tr></thead>
            <tbody>
              {items.map((p) => {
                const [label, tone] = STATUS[p.status] || [p.status, "bg-slate-100 text-slate-800"];
                return (
                  <tr key={p.id} className="border-t border-slate-100 align-top">
                    <th scope="row" className="px-3 py-2 font-medium">{p.period}</th>
                    <td data-label="Seller entity" className="px-3 py-2">{entityName(p.seller_entity_id)}</td>
                    <td data-label="Status" className="px-3 py-2"><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{label}</span></td>
                    <td data-label="Blockers" className="px-3 py-2">{p.unresolved_count ? `${p.unresolved_count} (${Object.entries(p.unresolved_summary).map(([k, v]) => `${k}: ${v}`).join(", ")})` : "None"}
                      {p.override_reason && <p className="mt-1 text-xs text-slate-600">Override: {p.override_reason}</p>}</td>
                    <td data-label="Decided" className="px-3 py-2">{p.decided_by_name ? `${p.decided_by_name}, ${when(p.decided_at)}` : "Not yet"}</td>
                    <td data-label="History" className="px-3 py-2"><details><summary className="cursor-pointer text-blue-800 underline">{p.history.length} event{p.history.length === 1 ? "" : "s"}</summary>
                      <ol className="mt-1 space-y-1 text-xs text-slate-700">{p.history.map((h, i) => <li key={i}>{when(h.at)}: {h.event}{h.note ? `. ${h.note}` : ""}</li>)}</ol></details></td>
                    <td className="px-3 py-2">{!canRequest && /_pending$/.test(p.status) && <Link to="/billing/approvals" className="text-sm font-medium text-blue-800 underline">Decide in Approvals</Link>}
                      {canRequest && (p.status === "closed" || p.status === "closed_override") &&
                      <button type="button" onClick={() => { setReopening(p); setFormError(null); }} className="text-sm font-medium text-blue-800 underline">Ask to reopen</button>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {reopening && (
        <div role="dialog" aria-modal="true" aria-label={`Reopen ${reopening.period}`} className="fixed inset-0 z-[110] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-lg">
            <h3 className="text-lg font-semibold text-slate-900">Ask to reopen {reopening.period}</h3>
            <p className="mt-1 text-sm text-slate-700">The month stays closed until your Finance Approver approves.</p>
            <label htmlFor={`${id}-why`} className="mt-3 block text-sm font-medium text-slate-800">Why (required)</label>
            <textarea id={`${id}-why`} rows={3} value={reopenReason} onChange={(e) => setReopenReason(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" />
            <SmartReason ask={{ action: "request", type: "period_reopen", ids: [reopening.id] }} value={reopenReason} onPick={setReopenReason} />
            {formError && <p role="alert" className="mt-2 text-sm text-red-700">{formError}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => setReopening(null)} className="rounded-lg border border-slate-300 px-4 py-2 text-sm">Cancel</button>
              <button type="button" disabled={busy || !reasonReady(reopenReason)} onClick={askReopen} className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Ask to reopen</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ApprovalLimits({ canPropose }) {
  const [state, setState] = useState({ loading: true });
  const [currency, setCurrency] = useState("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [formError, setFormError] = useState(null);
  const id = useId();
  const load = useCallback(async () => {
    try { setState({ loading: false, data: await listApprovalLimits() }); } catch (err) { setState({ loading: false, error: err }); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const propose = async (e) => {
    e.preventDefault();
    setBusy(true); setFormError(null);
    try {
      await proposeApprovalLimit({ currency: currency.trim().toUpperCase(), amount: amount.trim(), reason: reason.trim() || null });
      setMessage("Limit proposed. Your Finance Approver will decide it."); setCurrency(""); setAmount(""); setReason("");
      await load();
    } catch (err) { setFormError(err?.message || "The request failed."); } finally { setBusy(false); }
  };
  if (state.loading) return <div className="flex items-center gap-2 py-8 text-sm text-slate-700"><Spinner /> Loading limits…</div>;
  if (state.error) return <ErrorState title="Approval limits could not be loaded" message={state.error.message || "Try again."} onRetry={load} />;
  const { limits, mode } = state.data;
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-700">
        By default every credit note, refund, write-off and debit note needs approval. A limit lets small ones go ahead without it: anything
        <strong> below</strong> the amount, in that currency. Your Finance Approver approves every change to a limit.
        {mode === "off" && " Limits are not switched on yet: nothing is skipped."}
        {mode === "audit" && " Limits are being observed: nothing is skipped yet."}
      </p>
      <SuccessMessage message={message} onDismiss={() => setMessage(null)} />
      {canPropose && (
        <form onSubmit={propose} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4" aria-label="Propose an approval limit">
          <h2 className="text-base font-semibold text-slate-900">Propose a limit</h2>
          <div className="flex flex-wrap gap-3">
            <div><label htmlFor={`${id}-cur`} className="block text-sm font-medium text-slate-800">Currency</label>
              <input id={`${id}-cur`} value={currency} maxLength={3} onChange={(e) => setCurrency(e.target.value)} placeholder="GBP" required className="mt-1 w-24 rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm uppercase" /></div>
            <div><label htmlFor={`${id}-amt`} className="block text-sm font-medium text-slate-800">Amount (0 removes the limit)</label>
              <input id={`${id}-amt`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required className="mt-1 w-40 rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" /></div>
            <div className="min-w-[14rem] flex-1"><label htmlFor={`${id}-why`} className="block text-sm font-medium text-slate-800">Why (optional)</label>
              <input id={`${id}-why`} value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-sm" />
              <SmartReason ask={/^[a-z]{3}$/i.test(currency.trim()) && /^\d+(\.\d+)?$/.test(amount.trim()) ? { action: "request", type: "approval_limit", flag: currency.trim().toUpperCase(), mode: amount.trim() } : null} value={reason} onPick={setReason} /></div>
          </div>
          {formError && <p role="alert" className="text-sm text-red-700">{formError}</p>}
          <button type="submit" disabled={busy} className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">Propose limit</button>
        </form>
      )}
      {limits.length === 0 ? <EmptyState title="No limits" message="Every credit note, refund, write-off and debit note needs approval. A limit your Org Admin proposes appears here." /> : (
        <table className="stack-table w-full rounded-xl border border-slate-200 bg-white text-left text-sm">
          <caption className="sr-only">Approval limits</caption>
          <thead className="bg-slate-50 text-slate-700"><tr>{["Currency", "Below", "Status", "Decided"].map((h) => <th key={h} scope="col" className="px-3 py-2 font-semibold">{h}</th>)}</tr></thead>
          <tbody>{limits.map((l) => (
            <tr key={l.id} className="border-t border-slate-100"><th scope="row" className="px-3 py-2">{l.currency}</th>
              <td data-label="Below" className="px-3 py-2">{Number(l.amount) === 0 ? "No limit" : Number(l.amount).toLocaleString()}</td>
              <td data-label="Status" className="px-3 py-2 capitalize">{l.state === "proposed" ? "Waiting for approval" : l.state}</td>
              <td data-label="Decided" className="px-3 py-2">{l.decided_at ? when(l.decided_at) : "Not yet"}{l.decision_reason ? `: ${l.decision_reason}` : ""}</td></tr>))}</tbody>
        </table>
      )}
    </div>
  );
}

export default function FinanceControlsPage() {
  const { can } = useCapabilities();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const tab = /approval-limits\/?$/.test(pathname) ? "limits" : "period";      // each has its own page and menu entry (item 295)
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
      <header>
        <h1 className="text-2xl font-bold text-slate-900">Finance controls</h1>
        <p className="mt-1 text-sm text-slate-700">
          {can("approvals.decide") ? "Your Org Admin asks here. You decide in " : "Period close and approval limits. Requests made here are decided by your Finance Approver in "}<Link to="/billing/approvals" className="font-medium text-blue-800 underline">Approvals</Link>.
        </p>
      </header>
      <div role="tablist" aria-label="Finance controls" className="flex gap-2">
        {[["period", "Period close"], ["limits", "Approval limits"]].map(([key, label]) => (
          <button key={key} role="tab" type="button" id={`fc-tab-${key}`} aria-selected={tab === key} aria-controls="fc-panel" onClick={() => navigate(key === "limits" ? "/billing/finance/approval-limits" : "/billing/finance/period-close")}
            className={`min-h-11 rounded-full md:min-h-0 border px-3 py-1.5 text-sm font-medium ${tab === key ? "border-blue-700 bg-blue-700 text-white" : "border-slate-300 bg-white text-slate-800"}`}>{label}</button>
        ))}
      </div>
      <div id="fc-panel" role="tabpanel" aria-labelledby={`fc-tab-${tab}`}>
        {tab === "period" ? <PeriodClose canRequest={can("period_close.request")} /> : <ApprovalLimits canPropose={can("approval_threshold.propose")} />}
      </div>
    </div>
  );
}
