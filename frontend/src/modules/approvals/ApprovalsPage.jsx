import FullLabelSelect from "../../components/FullLabelSelect";
import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { CheckCircle2, ChevronDown, ChevronRight, ClipboardCheck, Clock, FileText, Info, RotateCw, Search, X, XCircle } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { getStoredUser } from "../../api/client";
import { SuccessMessage } from "../../components/billing-shared";
import { EmptyState, Skeleton, StatusPill } from "../../components/billing-ui";
import { ScrollRow } from "../../components/scroll-row";
import { approveItem, listApprovalHistory, listApprovals, rejectItem } from "../../service/approvalsService";
import DocumentLine from "./DocumentLine";
import ReviewDrawer from "./ReviewDrawer";
import { ageText, firstSentence, fullDate, money } from "./approvalsUi";

/* Approvals inbox (16 Dec 2026, redesigned 23 Dec 2026). Everything the organization's Finance Approver decides, in one place.
 * The Finance Approver approves or rejects; the Org Admin sees the same list read-only. Nothing is approved without a
 * confirmation that says what will happen; a rejection needs a reason. The server decides who may do what and never
 * lets anyone decide their own item: the buttons only reflect that. This page only presents the existing API response. */

export const TYPE_LABELS = {
  credit: "Credit notes, refunds & write-offs", debit: "Debit notes & tax adjustments", tax: "Tax registrations, activations & product tax codes",
  period: "Period close & limits", export: "Accounting export setup & corrections",
};
const TYPE_ORDER = ["credit", "debit", "tax", "period", "export"];
const SETUP_KEY = "zoiko_approvals_setup_collapsed";
const readCollapsed = () => { try { return window.localStorage.getItem(SETUP_KEY) === "1"; } catch { return false; } };
const writeCollapsed = (v) => { try { window.localStorage.setItem(SETUP_KEY, v ? "1" : "0"); } catch { /* not remembered */ } };

function useIsDesktop() {
  const q = "(min-width: 768px)";
  const [yes, setYes] = useState(() => (typeof window.matchMedia === "function" ? window.matchMedia(q).matches : true));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const m = window.matchMedia(q);
    const on = () => setYes(m.matches);
    on();
    m.addEventListener?.("change", on);
    return () => m.removeEventListener?.("change", on);
  }, []);
  return yes;
}

/** Below 1100px. A max-width query, so without matchMedia (tests) the desktop table is used. */
function useIsNarrow() {
  const q = "(max-width: 1099.98px)";
  const [yes, setYes] = useState(() => (typeof window.matchMedia === "function" ? window.matchMedia(q).matches : false));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const m = window.matchMedia(q);
    const on = () => setYes(m.matches);
    on();
    m.addEventListener?.("change", on);
    return () => m.removeEventListener?.("change", on);
  }, []);
  return yes;
}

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
  // Every tax decision says why, both ways (item 75); the server says which ones with `reason_min`.
  const min = item.reason_min || (rejecting ? 3 : 0);
  const asksReason = rejecting || min > 0;
  const valid = reason.trim().length >= min && (!needsMfa || (override.trim().length >= 20 && code.trim().length >= 6));
  return (
    <div className="fixed inset-0 z-[110] flex items-end justify-center bg-black/40 sm:items-center sm:p-4">
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className="w-full max-w-md rounded-t-2xl bg-white p-5 shadow-lg sm:rounded-xl sm:p-6">
        <h3 id={titleId} className="text-lg font-semibold text-slate-900">{rejecting ? "Reject" : "Approve"}: {item.title}</h3>
        <p className="mt-2 text-sm text-slate-700">
          {rejecting ? "Rejecting turns this request down. The person who asked is told your reason." : item.consequence || "This will be approved."}
        </p>
        {!rejecting && item.warning && (
          <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900">{item.warning}</p>
        )}
        {!rejecting && item.needs_confirmation && (
          <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm font-medium text-amber-900" data-testid="self-approval-question">
            {item.confirmation_question || "You are the only admin. Approve your own entry?"}
          </p>
        )}
        {asksReason && (
          <div className="mt-4">
            <label htmlFor={`${titleId}-reason`} className="block text-sm font-medium text-slate-800">Reason (required{min > 3 ? `, at least ${min} characters` : ""})</label>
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
          <button type="button" ref={asksReason || needsMfa ? undefined : firstRef} onClick={onCancel} disabled={busy}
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

// Who decides, by situation (the server says which one applies).
export function introFor(mode) {
  if (mode === "org_admins" || mode === "sole_admin") return "Requests waiting for a decision.";
  return "A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.";  // the other situations are explained once, in the message below (from the server)
}

function SetupCard({ data, isFa, open, onToggle, forceOpen }) {
  const [learn, setLearn] = useState(false);
  const sit = data?.approver_situation;
  const full = sit?.message || sit?.banner || null;
  const line = isFa
    ? "Everything waiting for your decision. Nothing here has taken effect yet. You cannot decide something you requested yourself."
    : (firstSentence(full) || introFor(sit?.mode));
  const expanded = open || forceOpen;
  const needsApprover = !isFa && sit && !sit.has_finance_approver;
  return (
    <section id="approval-setup" aria-labelledby="approval-setup-title" data-testid="approval-setup"
      className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <h2 id="approval-setup-title" className="flex items-center gap-2 text-[15px] font-semibold text-slate-900"><Info size={16} aria-hidden="true" className="text-blue-700" /> How approvals work here</h2>
        <button type="button" onClick={onToggle} aria-expanded={expanded} aria-controls="approval-setup-body" aria-label={expanded ? "Collapse how approvals work" : "Expand how approvals work"}
          className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-slate-700 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:h-9 md:w-9">
          <ChevronDown size={18} aria-hidden="true" className={expanded ? "rotate-180 transition" : "transition"} />
        </button>
      </div>
      {expanded ? (
        <div id="approval-setup-body" className="mt-1">
          <p className="text-sm text-slate-800" data-testid="approval-setup-line">{line}</p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {needsApprover && sit.link ? (
              <Link to={sit.link} data-testid="fallback-banner-link" className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9">Add a Finance Approver</Link>
            ) : null}
            {full && full !== line ? (
              <button type="button" onClick={() => setLearn((v) => !v)} aria-expanded={learn} className="inline-flex min-h-11 items-center gap-1 rounded text-sm font-medium text-blue-800 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9">
                Learn more
              </button>
            ) : null}
          </div>
          {learn && full ? <p data-testid="fallback-banner" className="mt-3 rounded-xl bg-slate-50 p-3 text-sm text-slate-800">{full}</p> : null}
        </div>
      ) : null}
    </section>
  );
}

const DECIDED = {
  approved: { tone: "green", icon: CheckCircle2, label: "Approved" },
  rejected: { tone: "red", icon: XCircle, label: "Rejected" },
  expired: { tone: "neutral", icon: Clock, label: "Expired" },
};

function DecidedPill({ status }) {
  const d = DECIDED[status] || DECIDED.expired;
  return <StatusPill tone={d.tone} icon={d.icon}>{d.label}</StatusPill>;
}

const customerOf = (item) => item.customer?.name || null;

/** A decided item (read-only): who decided, when and why. */
function DecidedRow({ item, now }) {
  return (
    <tr data-testid={`decided-${item.key}`} className="border-t border-slate-100 align-middle">
      <td className="max-w-xs py-3 pl-4 pr-3">
        <p className="break-words text-sm font-semibold text-slate-900">{item.link ? <Link to={item.link} className="hover:underline">{item.title}</Link> : item.title}</p>
        {item.summary ? <p className="line-clamp-2 break-words text-xs text-slate-600">{item.summary}</p> : null}
      </td>
      <td className="px-3 py-3 text-sm text-slate-800">{customerOf(item) || "—"}</td>
      <td className="px-3 py-3 text-right text-sm font-medium tabular-nums text-slate-900">{item.amount != null ? money(item.amount, item.currency) : "—"}</td>
      <td className="px-3 py-3 text-sm text-slate-800">{item.created_by || "—"}</td>
      <td className="px-3 py-3"><DecidedPill status={item.status} /></td>
      <td className="py-3 pl-3 pr-4 text-sm text-slate-800">
        <span className="block">{item.decided_by || "—"}</span>
        <span className="block text-xs text-slate-600" title={fullDate(item.decided_at)}>{ageText(item.decided_at, now)}</span>
        {item.decision_reason ? <span className="mt-0.5 block text-xs text-slate-700" data-testid="decision-reason">“{item.decision_reason}”</span> : null}
      </td>
    </tr>
  );
}

function DecidedCard({ item, now }) {
  return (
    <li data-testid={`decided-${item.key}`} className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 break-words text-sm font-semibold text-slate-900">{item.title}</p>
        <DecidedPill status={item.status} />
      </div>
      {customerOf(item) ? <p className="mt-1 text-xs font-medium text-slate-800">Customer: {customerOf(item)}</p> : null}
      {item.summary ? <p className="mt-1 line-clamp-2 break-words text-xs text-slate-600">{item.summary}</p> : null}
      <p className="mt-2 text-xs text-slate-700">
        {DECIDED[item.status]?.label || "Decided"} by {item.decided_by || "—"} · <span title={fullDate(item.decided_at)}>{ageText(item.decided_at, now)}</span>
        {item.created_by ? ` · requested by ${item.created_by}` : ""}
      </p>
      {item.decision_reason ? <p className="mt-1 text-xs text-slate-700" data-testid="decision-reason">“{item.decision_reason}”</p> : null}
    </li>
  );
}

function Row({ item, onReview, now }) {
  return (
    <tr data-testid={`approval-${item.key}`} onClick={() => onReview(item)} className="cursor-pointer border-t border-slate-100 align-middle hover:bg-slate-50">
      <td className="max-w-xs py-3 pl-4 pr-3">
        <div className="flex items-start gap-3">
          <span aria-hidden="true" className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-700"><FileText size={16} /></span>
          <div className="min-w-0">
            <p className="break-words text-sm font-semibold text-slate-900">{item.title}</p>
            <DocumentLine item={item} />
            {item.summary ? <p className="line-clamp-2 break-words text-xs text-slate-600">{item.document ? `Reason: ${item.summary}` : item.summary}</p> : null}
          </div>
        </div>
      </td>
      <td className="px-3 py-3 text-sm text-slate-800">{customerOf(item) || "—"}</td>
      <td className="px-3 py-3 text-right text-sm font-medium tabular-nums text-slate-900">{item.amount != null ? money(item.amount, item.currency) : "—"}</td>
      <td className="px-3 py-3 text-sm text-slate-800">{item.created_by || "—"}</td>
      <td className="px-3 py-3 text-sm text-slate-700" title={fullDate(item.created_at)}>{ageText(item.created_at, now)}</td>
      <td className="px-3 py-3"><StatusPill tone="amber" icon={Clock}>Waiting</StatusPill></td>
      <td className="py-3 pl-3 pr-4 text-right">
        <button type="button" data-review-key={item.key} onClick={(e) => { e.stopPropagation(); onReview(item); }} aria-label={`Review ${item.title}`}
          className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9">
          Review <ChevronRight size={14} aria-hidden="true" />
        </button>
      </td>
    </tr>
  );
}

function Card({ item, onReview, now }) {
  return (
    <li data-testid={`approval-${item.key}`} className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 break-words text-sm font-semibold text-slate-900">{item.title}</p>
        <StatusPill tone="amber" icon={Clock}>Waiting</StatusPill>
      </div>
      {customerOf(item) ? <p className="mt-1 text-xs font-medium text-slate-800">Customer: {customerOf(item)}</p> : null}
      <DocumentLine item={item} className="mt-1" />
      {item.summary ? <p className="mt-1 line-clamp-2 break-words text-xs text-slate-600">{item.document ? `Reason: ${item.summary}` : item.summary}</p> : null}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-700">
        <span>{item.created_by ? `By ${item.created_by} · ` : ""}<span title={fullDate(item.created_at)}>{ageText(item.created_at, now)}</span></span>
        {item.amount != null ? <span className="text-sm font-semibold tabular-nums text-slate-900">{money(item.amount, item.currency)}</span> : null}
      </div>
      <button type="button" data-review-key={item.key} onClick={() => onReview(item)} aria-label={`Review ${item.title}`}
        className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-1 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
        Review <ChevronRight size={14} aria-hidden="true" />
      </button>
    </li>
  );
}

/** Tax setup requests of this organization that Zoiko decides (28 Dec 2026, item 57): the real count and the requests themselves,
 * including the ones that went straight to Zoiko because there was no Finance Approver. */
function WaitingForZoiko({ data, now }) {
  const zoiko = data.waiting_for_zoiko;
  const other = data.other_tax_approvals;
  const items = zoiko?.items || [];
  const link = zoiko?.link || other?.link;
  if (!link) return null;
  return (
    <section id="waiting-for-zoiko" aria-labelledby="waiting-for-zoiko-title" data-testid="other-tax-approvals"
      className="scroll-mt-24 space-y-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h2 id="waiting-for-zoiko-title" className="font-semibold text-slate-900">
          {zoiko ? `Waiting for Zoiko: ${zoiko.count} tax setup request${zoiko.count === 1 ? "" : "s"}` : "Tax setup requests"}
        </h2>
        <span>Tax setup requests (activations, regime changes) are decided by Zoiko.</span>
        <Link to={link} className="inline-flex min-h-11 items-center gap-1 font-semibold text-blue-800 underline md:min-h-0">
          View status <ChevronRight size={14} aria-hidden="true" />
        </Link>
      </div>
      {items.length ? (
        <ul className="divide-y divide-slate-100 border-t border-slate-100" aria-label="Requests waiting for Zoiko">
          {items.map((i) => (
            <li key={i.key} className="py-2.5" data-testid={`zoiko-${i.key}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link to={i.link || link} className="min-w-0 wrap-anywhere font-semibold text-slate-900 hover:underline">{i.title}</Link>
                <StatusPill tone="amber" icon={Clock}>Waiting for Zoiko</StatusPill>
              </div>
              <p className="wrap-anywhere text-xs text-slate-600">
                {[i.summary, i.created_by ? `requested by ${i.created_by}` : null].filter(Boolean).join(" · ")}
                {i.created_at ? <> · <span title={fullDate(i.created_at)}>{ageText(i.created_at, now)}</span></> : null}
              </p>
              {i.note ? <p className="mt-0.5 text-xs font-medium text-slate-800" data-testid="routing-note">{i.note}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {other?.count > 0 && other.link ? (
        <p className="border-t border-slate-100 pt-2">
          {other.count} other tax approval{other.count === 1 ? "" : "s"} for your organization to decide.{" "}
          <Link to={other.link} className="font-semibold text-blue-800 underline">Open {other.destination || "Tax governance"}</Link>
        </p>
      ) : null}
    </section>
  );
}

const dayOf = (iso) => (iso ? String(iso).slice(0, 10) : "");

export default function ApprovalsPage({ onChanged }) {
  let auth = null;
  try { auth = useAuth(); } catch { /* outside an AuthProvider */ }  // eslint-disable-line react-hooks/rules-of-hooks
  const role = auth?.role ?? auth?.user?.role ?? getStoredUser()?.role;
  const myId = auth?.user?.id ?? getStoredUser()?.id ?? null;
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [review, setReview] = useState(null);       // the item shown in the drawer
  const [dialog, setDialog] = useState(null);       // { item, mode }
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState(null);
  const [done, setDone] = useState(null);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [mineData, setMineData] = useState(null);   // "Requested by me": filtered on the server
  const [decided, setDecided] = useState(null);     // the history of decided items
  const [decidedMine, setDecidedMine] = useState(false);
  const [sideError, setSideError] = useState(null);
  const desktop = useIsDesktop();
  const narrow = useIsNarrow();                     // below 1100px a table would hide "Review" behind a sideways scroll (item 81)
  const now = useMemo(() => Date.now(), [data]);    // eslint-disable-line react-hooks/exhaustive-deps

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
        ...(item.reason_min ? { reason } : {}),
        ...(item.needs_mfa ? { override_reason, code } : {}),
        ...(item.needs_confirmation ? { confirm_self_approval: true } : {}),
      });
      setDialog(null);
      setReview(null);
      setDone(<>{item.title} {mode === "reject" ? "rejected" : "approved"}.{item.link ? <> <Link to={item.link} className="font-semibold underline">Open {item.title.charAt(0).toLowerCase() + item.title.slice(1)}</Link></> : null}</>);
      await load();
      onChanged?.();
    } catch (err) {
      setDialogError(err?.message || "The action failed.");
      if (err?.status === 409) load();            // changed or already decided: show the current list behind the message
    } finally {
      setBusy(false);
    }
  };

  const all = data?.items || [];
  const waiting = all.filter((i) => i.can_decide);
  const mine = mineData?.items || [];
  const requested = params.get("tab");
  // With nothing for this person to decide, open on "All" so a waiting request is never hidden behind an empty tab.
  const tab = ["waiting", "mine", "all", "decided"].includes(requested) ? requested : (data && waiting.length === 0 && all.length > 0 ? "all" : "waiting");
  const mineCount = data?.counts?.mine ?? (myId == null ? 0 : all.filter((i) => i.created_by_id === myId).length);

  // "Requested by me" and "Decided" ask the server (its own filter), and again after every decision.
  useEffect(() => {
    let live = true;
    setSideError(null);
    if (tab === "mine") {
      listApprovals({ mine: true }).then((d) => { if (live) setMineData(d); }, (e) => { if (live) setSideError(e?.message || "Could not load your requests."); });
    } else if (tab === "decided") {
      setDecided(null);
      listApprovalHistory({ mine: decidedMine }).then((d) => { if (live) setDecided(d); }, (e) => { if (live) setSideError(e?.message || "Could not load decided approvals."); });
    }
    return () => { live = false; };
  }, [tab, decidedMine, data]);
  const type = TYPE_ORDER.includes(params.get("type")) ? params.get("type") : "";
  const q = params.get("q") || "";
  const from = params.get("from") || "";
  const to = params.get("to") || "";
  const setParam = (k, v) => setParams((prev) => { const n = new URLSearchParams(prev); if (v) n.set(k, v); else n.delete(k); return n; }, { replace: true });
  const filtered = !!(type || q || from || to);

  const isDecided = tab === "decided";
  const base = tab === "waiting" ? waiting : tab === "mine" ? mine : isDecided ? (decided?.items || []) : all;
  const needle = q.trim().toLowerCase();
  const items = base.filter((i) => (!type || i.tab === type)
    && (!needle || [i.title, i.summary, customerOf(i), i.created_by, i.decided_by, i.id].some((x) => String(x ?? "").toLowerCase().includes(needle)))
    && (!from || dayOf(isDecided ? i.decided_at : i.created_at) >= from) && (!to || dayOf(isDecided ? i.decided_at : i.created_at) <= to));
  const listReady = isDecided ? Boolean(decided) : tab === "mine" ? Boolean(mineData) : Boolean(data);
  const isFa = role === "finance_approver";
  const hashOpen = location.hash === "#approval-setup";
  const tabs = [["waiting", "Waiting for me", waiting.length], ["mine", "Requested by me", mineCount], ["all", "All", all.length],
    ["decided", "Decided", null]];

  useEffect(() => { if (hashOpen) document.getElementById("approval-setup")?.scrollIntoView?.(); }, [hashOpen, data]);

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4 sm:p-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900"><ClipboardCheck className="h-6 w-6" aria-hidden="true" /> Approvals</h1>
          <p className="mt-1 text-sm text-slate-700">Requests from your team waiting for a decision.</p>
        </div>
        {data ? (
          <span data-testid="waiting-badge" className="inline-flex items-center gap-2 rounded-full bg-slate-100 px-3 py-1.5 text-sm font-semibold text-slate-900">
            <span className={`inline-flex h-6 min-w-6 items-center justify-center rounded-full px-1.5 text-xs font-bold ${waiting.length ? "bg-blue-700 text-white" : "bg-slate-300 text-slate-900"}`}>{waiting.length}</span>{" "}
            waiting for you
          </span>
        ) : null}
      </header>

      <SuccessMessage message={done} onDismiss={() => setDone(null)} />

      {data ? <SetupCard data={data} isFa={isFa} open={!collapsed} forceOpen={hashOpen} onToggle={() => { const next = !collapsed; setCollapsed(next); writeCollapsed(next); }} /> : null}

      <ScrollRow className="border-b border-slate-200">
        <div role="tablist" aria-label="Approval lists" className="flex min-w-max gap-1">
          {tabs.map(([key, label, n]) => (
            <button key={key} id={`approvals-tab-${key}`} role="tab" type="button" aria-selected={tab === key} aria-controls="approvals-panel" data-testid={`tab-${key}`}
              onClick={() => setParam("tab", key === "waiting" ? "" : key)}
              className={`inline-flex min-h-11 items-center gap-2 whitespace-nowrap border-b-2 px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${tab === key ? "border-blue-700 text-blue-900" : "border-transparent text-slate-700 hover:text-slate-950"}`}>
              {label}{data && n != null ? <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-800">{n}</span> : null}
            </button>
          ))}
        </div>
      </ScrollRow>

      <div role="search" aria-label="Filter approvals" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_9rem_9rem_auto] xl:items-end">
        <div>
          <label htmlFor="ap-q" className="block text-xs font-medium text-slate-700">Search</label>
          <div className="relative">
            <Search size={15} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input id="ap-q" type="search" value={q} onChange={(e) => setParam("q", e.target.value)} placeholder="Number, customer or requester"
              className="min-h-11 w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm md:min-h-10" />
          </div>
        </div>
        <div>
          <label htmlFor="ap-type" className="block text-xs font-medium text-slate-700">Type</label>
          <FullLabelSelect id="ap-type" value={type} onChange={(e) => setParam("type", e.target.value)} className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm md:min-h-10">
            <option value="">All types</option>
            {TYPE_ORDER.map((k) => <option key={k} value={k}>{TYPE_LABELS[k]}</option>)}
          </FullLabelSelect>
        </div>
        <div>
          <label htmlFor="ap-from" className="block text-xs font-medium text-slate-700">From</label>
          <DateInput compact placeholder="Any date" id="ap-from" value={from} onChange={(e) => setParam("from", e.target.value)} className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm md:min-h-10" />
        </div>
        <div>
          <label htmlFor="ap-to" className="block text-xs font-medium text-slate-700">To</label>
          <DateInput compact placeholder="Any date" id="ap-to" value={to} onChange={(e) => setParam("to", e.target.value)} className="min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm md:min-h-10" />
        </div>
        <button type="button" onClick={() => setParams((p) => { const n = new URLSearchParams(); if (p.get("tab")) n.set("tab", p.get("tab")); return n; }, { replace: true })} disabled={!filtered}
          className="inline-flex min-h-11 items-center gap-1 rounded-lg px-3 text-sm font-semibold text-blue-800 underline disabled:text-slate-500 disabled:no-underline md:min-h-10">
          <X size={14} aria-hidden="true" /> Clear filters
        </button>
      </div>

      {isDecided ? (
        <label className="inline-flex min-h-11 items-center gap-2 text-sm text-slate-800 md:min-h-9">
          <input type="checkbox" checked={decidedMine} onChange={(e) => setDecidedMine(e.target.checked)} className="h-4 w-4" />
          Only my requests
        </label>
      ) : null}

      <div id="approvals-panel" role="tabpanel" aria-labelledby={`approvals-tab-${tab}`} aria-busy={!listReady && !error}>
        {sideError ? <p role="alert" className="mb-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{sideError}</p> : null}
        {!listReady && !error && !sideError ? (
          <div role="status" aria-label="Loading approvals" className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4" data-testid="approvals-skeleton">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
          </div>
        ) : null}
        {error ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
            <span><strong>Approvals could not be loaded.</strong> {error}</span>
            <button type="button" onClick={load} className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-red-300 bg-white px-3 font-semibold text-red-900 md:min-h-9"><RotateCw size={14} aria-hidden="true" /> Retry</button>
          </div>
        ) : null}
        {listReady && items.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white">
            {filtered ? (
              <EmptyState icon={Search} title="No requests match these filters"
                action={<button type="button" onClick={() => setParams({}, { replace: true })} className="mt-2 inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-semibold text-blue-800 underline">Clear filters</button>}>
                Try a different search or date range.
              </EmptyState>
            ) : tab === "waiting" ? (
              <EmptyState icon={CheckCircle2} title="You're all caught up">New requests from your team will appear here.</EmptyState>
            ) : isDecided ? (
              <EmptyState icon={Search} title="Nothing decided yet">Approved and rejected requests appear here, with who decided and why.</EmptyState>
            ) : (
              <EmptyState icon={Search} title="Nothing here">When your organization asks for something to be approved, it appears here.</EmptyState>
            )}
          </div>
        ) : null}
        {listReady && items.length > 0 && isDecided ? (desktop && !narrow ? (
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
            <table className="w-full text-left" data-testid="decided-table">
              <caption className="sr-only">Decided approval requests</caption>
              <thead className="bg-slate-50 text-xs text-slate-700">
                <tr>
                  <th scope="col" className="py-2.5 pl-4 pr-3 font-semibold">Request</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Customer</th>
                  <th scope="col" className="px-3 py-2.5 text-right font-semibold">Amount</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Requested by</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Status</th>
                  <th scope="col" className="py-2.5 pl-3 pr-4 font-semibold">Decided by · when · reason</th>
                </tr>
              </thead>
              <tbody>{items.map((i) => <DecidedRow key={i.key} item={i} now={now} />)}</tbody>
            </table>
          </div>
        ) : (
          <ul className="space-y-3" data-testid="decided-cards">{items.map((i) => <DecidedCard key={i.key} item={i} now={now} />)}</ul>
        )) : null}
        {listReady && items.length > 0 && !isDecided ? (desktop && !narrow ? (
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
            <table className="w-full text-left" data-testid="approvals-table">
              <caption className="sr-only">Approval requests</caption>
              <thead className="bg-slate-50 text-xs text-slate-700">
                <tr>
                  <th scope="col" className="py-2.5 pl-4 pr-3 font-semibold">Request</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Customer</th>
                  <th scope="col" className="px-3 py-2.5 text-right font-semibold">Amount</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Requested by</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Age</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Status</th>
                  <th scope="col" className="py-2.5 pl-3 pr-4 text-right font-semibold"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>{items.map((i) => <Row key={i.key} item={i} onReview={setReview} now={now} />)}</tbody>
            </table>
          </div>
        ) : (
          <ul className="space-y-3" data-testid="approvals-cards">{items.map((i) => <Card key={i.key} item={i} onReview={setReview} now={now} />)}</ul>
        )) : null}
      </div>

      {data ? <WaitingForZoiko data={data} now={now} /> : null}

      {review ? <ReviewDrawer item={review} suspended={Boolean(dialog)} onClose={() => setReview(null)} onDecide={(item, mode) => { setDialogError(null); setDialog({ item, mode }); }} /> : null}
      {dialog && (
        <DecisionDialog item={dialog.item} mode={dialog.mode} busy={busy} error={dialogError}
          onCancel={() => { if (!busy) setDialog(null); }} onSubmit={submit} />
      )}
    </div>
  );
}
