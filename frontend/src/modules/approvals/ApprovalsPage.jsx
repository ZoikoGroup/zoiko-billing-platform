import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, ClipboardCheck, Inbox } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { getStoredUser } from "../../api/client";
import { EmptyState, ErrorState, Spinner, SuccessMessage } from "../../components/billing-shared";
import { approveItem, listApprovals, rejectItem } from "../../service/approvalsService";

/* Approvals: everything the organization's Finance Approver decides, in one place (16 Dec 2026).
 * The Finance Approver approves or rejects; the Org Admin sees the same list read-only. Nothing is approved without a
 * confirmation that says what will happen; a rejection needs a reason. The server decides who may do what and never
 * lets anyone decide their own item: the buttons only reflect that. */

const TAB_ORDER = ["all", "tax", "credit", "debit", "export", "period"];
const TAB_LABELS = {
  all: "All", tax: "Tax registrations & activations", credit: "Credit notes, refunds & write-offs",
  debit: "Debit notes & tax adjustments", export: "Accounting export setup & corrections", period: "Period close & limits",
};

const money = (amount, currency) => {
  if (amount == null) return null;
  const n = Number(amount);
  return `${currency ? `${currency} ` : ""}${Number.isFinite(n) ? n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : amount}`;
};
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

function DecisionDialog({ item, mode, busy, error, onCancel, onSubmit }) {
  const titleId = useId();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState("");
  const [code, setCode] = useState("");
  const firstRef = useRef(null);
  const rejecting = mode === "reject";
  const needsMfa = !rejecting && item.needs_mfa;
  useEffect(() => {
    const before = document.activeElement;
    firstRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape" && !busy) onCancel(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, [busy, onCancel]);
  const valid = rejecting ? reason.trim().length >= 3 : !needsMfa || (override.trim().length >= 20 && code.trim().length >= 6);
  return (
    <div className="fixed inset-0 z-[110] flex items-end justify-center bg-black/40 sm:items-center sm:p-4">
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className="w-full max-w-md rounded-t-2xl bg-white p-5 shadow-lg sm:rounded-xl sm:p-6">
        <h3 id={titleId} className="text-lg font-semibold text-slate-900">{rejecting ? "Reject" : "Approve"}: {item.title}</h3>
        <p className="mt-2 text-sm text-slate-700">
          {rejecting ? "Rejecting turns this request down. The person who asked is told your reason." : item.consequence || "This will be approved."}
        </p>
        {!rejecting && item.needs_confirmation && (
          <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900" data-testid="self-approval-question">
            {item.confirmation_question || "You are the only admin. Approve your own entry?"}
          </p>
        )}
        {rejecting && (
          <div className="mt-4">
            <label htmlFor={`${titleId}-reason`} className="block text-sm font-medium text-slate-800">Reason (required)</label>
            <textarea id={`${titleId}-reason`} ref={firstRef} rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
        )}
        {needsMfa && (
          <div className="mt-4 space-y-3">
            <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
              Unresolved financial discrepancies block this close. To close over them, record why (at least 20 characters)
              and confirm with your authenticator code.
            </p>
            <div>
              <label htmlFor={`${titleId}-override`} className="block text-sm font-medium text-slate-800">Documented override reason</label>
              <textarea id={`${titleId}-override`} ref={firstRef} rows={3} value={override} onChange={(e) => setOverride(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label htmlFor={`${titleId}-code`} className="block text-sm font-medium text-slate-800">Authenticator code</label>
              <input id={`${titleId}-code`} inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)}
                className="mt-1 w-40 rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
          </div>
        )}
        {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
          <button type="button" ref={rejecting || needsMfa ? undefined : firstRef} onClick={onCancel} disabled={busy}
            className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50">Cancel</button>
          <button type="button" disabled={busy || !valid}
            onClick={() => onSubmit({ reason: reason.trim(), override_reason: override.trim(), code: code.trim() })}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 ${rejecting ? "bg-red-700 hover:bg-red-800" : "bg-blue-700 hover:bg-blue-800"}`}>
            {busy ? "Working…" : rejecting ? "Reject" : item.needs_confirmation ? "Yes, approve my own entry" : "Approve"}
          </button>
        </div>
      </div>
    </div>
  );
}

function Diff({ rows }) {
  if (!rows?.length) return null;
  return (
    <table className="mt-3 w-full text-left text-xs">
      <caption className="sr-only">What changes</caption>
      <thead><tr className="text-slate-600"><th scope="col" className="py-1 pr-3 font-semibold">What</th><th scope="col" className="py-1 pr-3 font-semibold">Now</th><th scope="col" className="py-1 font-semibold">Proposed</th></tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={`${r.field}-${i}`} className="border-t border-slate-100 align-top">
            <th scope="row" className="py-1 pr-3 font-medium capitalize text-slate-800">{r.field}</th>
            <td className="py-1 pr-3 text-slate-600">{r.old == null || r.old === "" ? "—" : String(r.old)}</td>
            <td className="py-1 font-medium text-slate-900">{r.new == null ? "—" : String(r.new)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// Who decides, by situation (the server says which one applies).
export function introFor(mode) {
  if (mode === "org_admins") return "Your organization has no Finance Approver, so another Org Admin decides (never the person who asked).";
  if (mode === "sole_admin") return "You're the only admin: you can approve your own requests after confirming. Add a Finance Approver for a second check.";
  return "A Finance Approver decides these.";
}

export default function ApprovalsPage({ onChanged }) {
  let auth = null;
  try { auth = useAuth(); } catch { /* outside an AuthProvider */ }  // eslint-disable-line react-hooks/rules-of-hooks
  const role = auth?.role ?? auth?.user?.role ?? getStoredUser()?.role;
  const [tab, setTab] = useState("all");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [dialog, setDialog] = useState(null);       // { item, mode }
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState(null);
  const [done, setDone] = useState(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await listApprovals({}));
    } catch (err) {
      setData(null);
      setError(err?.message || "Could not load the approvals.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const submit = async ({ reason, override_reason, code }) => {
    const { item, mode } = dialog;
    setBusy(true);
    setDialogError(null);
    try {
      if (mode === "reject") await rejectItem(item.type, item.id, reason, item.version);
      else await approveItem(item.type, item.id, {
        version: item.version,
        ...(item.needs_mfa ? { override_reason, code } : {}),
        ...(item.needs_confirmation ? { confirm_self_approval: true } : {}),
      });
      setDialog(null);
      setDone(`${item.title} ${mode === "reject" ? "rejected" : "approved"}.`);
      await load();
      onChanged?.();
    } catch (err) {
      setDialogError(err?.message || "The action failed.");
      if (err?.status === 409) load();            // changed or already decided: show the current list behind the message
    } finally {
      setBusy(false);
    }
  };

  const items = (data?.items || []).filter((i) => tab === "all" || i.tab === tab);
  const counts = data?.counts || {};
  const isFa = role === "finance_approver";

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
      <header>
        <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900"><ClipboardCheck className="h-6 w-6" aria-hidden="true" /> Approvals</h1>
        <p className="mt-1 text-sm text-slate-700">
          {isFa
            ? "Everything waiting for your decision. Nothing here has taken effect yet. You cannot decide something you requested yourself."
            : introFor(data?.approver_situation?.mode)}
        </p>
      </header>

      <SuccessMessage message={done} onDismiss={() => setDone(null)} />

      {!isFa && data?.approver_situation && !data.approver_situation.has_finance_approver && !data.fallback_banner && (
        <div role="status" data-testid="fallback-banner" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          {data.approver_situation.banner}{" "}
          <Link to={data.approver_situation.link} className="font-medium underline">Add a Finance Approver</Link>
        </div>
      )}
      {data?.fallback_banner && (
        <div role="status" data-testid="fallback-banner" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          {data.fallback_banner.message}{" "}
          <Link to={data.fallback_banner.link} className="font-medium underline">Add a Finance Approver</Link>
        </div>
      )}

      <div role="tablist" aria-label="Kinds of approval" className="flex flex-wrap gap-2">
        {TAB_ORDER.map((key) => {
          const n = key === "all" ? counts.total : counts[key];
          return (
            <button key={key} id={`approvals-tab-${key}`} role="tab" type="button" aria-selected={tab === key} aria-controls="approvals-panel"
              onClick={() => setTab(key)}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium ${tab === key ? "border-blue-700 bg-blue-700 text-white" : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"}`}>
              {TAB_LABELS[key]}{typeof n === "number" ? ` (${n})` : ""}
            </button>
          );
        })}
      </div>

      {data?.other_tax_approvals && (
        <p className="text-sm text-slate-700" data-testid="other-tax-approvals">
          <Link to={data.other_tax_approvals.link} className="font-medium text-blue-800 underline">
            {data.other_tax_approvals.label} &rarr; {data.other_tax_approvals.destination} ({data.other_tax_approvals.count})
          </Link>
          {" "}<span className="text-slate-600">Decided on the Tax governance screens, not in this list.</span>
        </p>
      )}

      <div id="approvals-panel" role="tabpanel" aria-labelledby={`approvals-tab-${tab}`} aria-busy={!data && !error}>
        {!data && !error && <div className="flex items-center gap-2 py-10 text-sm text-slate-700"><Spinner /> Loading approvals…</div>}
        {error && <ErrorState title="Approvals could not be loaded" message={error} onRetry={load} />}
        {data && items.length === 0 && (
          <EmptyState icon={Inbox} title="Nothing is waiting" message="When your organization asks for something to be approved, it appears here." />
        )}
        <ul className="space-y-3">
          {items.map((item) => (
            <li key={item.key} data-testid={`approval-${item.key}`} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">{item.title}</h2>
                  {item.summary && <p className="text-sm text-slate-700">{item.summary}</p>}
                </div>
                {item.amount != null && <p className="text-base font-semibold text-slate-900">{money(item.amount, item.currency)}</p>}
              </div>
              <p className="mt-1 text-xs text-slate-600">
                Requested{item.created_by ? ` by ${item.created_by}` : ""}{item.created_at ? ` on ${when(item.created_at)}` : ""}
              </p>
              {item.tax_impact && <p className="mt-1 text-xs text-slate-700"><span className="font-semibold">Tax impact:</span> {item.tax_impact}</p>}
              <Diff rows={item.diff} />
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Link to={item.link} className="text-sm font-medium text-blue-800 underline">Open the full record</Link>
                <span className="flex-1" />
                <button type="button" disabled={!item.can_decide} onClick={() => { setDialogError(null); setDialog({ item, mode: "reject" }); }}
                  aria-label={`Reject ${item.title}`}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-800 hover:bg-slate-50 disabled:opacity-50">Reject</button>
                <button type="button" disabled={!item.can_decide} onClick={() => { setDialogError(null); setDialog({ item, mode: "approve" }); }}
                  aria-label={`Approve ${item.title}`}
                  className="inline-flex items-center gap-1 rounded-lg bg-blue-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> Approve
                </button>
              </div>
              {!item.can_decide && item.cannot_decide_reason && <p className="mt-2 text-xs text-slate-600">{item.cannot_decide_reason}</p>}
            </li>
          ))}
        </ul>
      </div>

      {dialog && (
        <DecisionDialog item={dialog.item} mode={dialog.mode} busy={busy} error={dialogError}
          onCancel={() => { if (!busy) setDialog(null); }} onSubmit={submit} />
      )}
    </div>
  );
}
