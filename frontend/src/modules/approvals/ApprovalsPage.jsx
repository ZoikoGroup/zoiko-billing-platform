import FullLabelSelect from "../../components/FullLabelSelect";
import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { CheckCircle2, ChevronRight, ClipboardCheck, Clock, FileText, Info, RotateCw, Search, SlidersHorizontal, X, XCircle } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { getStoredUser } from "../../api/client";
import { SuccessMessage } from "../../components/billing-shared";
import { EmptyState, Skeleton, StatusPill } from "../../components/billing-ui";
import { ScrollRow } from "../../components/scroll-row";
import { approveItem, listApprovalHistory, listApprovals, rejectItem } from "../../service/approvalsService";
import DecisionDialog, { approveBody } from "./DecisionDialog";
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
const HELD_TYPES = ["debit_note", "tax_adjustment", "export_setup"];
const TYPE_ORDER = ["credit", "debit", "tax", "period", "export"];
const SETUP_KEY = "zoiko_approvals_setup_collapsed";
const readCollapsed = () => { try { return window.localStorage.getItem(SETUP_KEY) === "1"; } catch { return false; } };
// The tab a person had open last, on this device (item 277).
const TAB_KEY = "zoiko_approvals_tab";
const TABS = ["waiting", "mine", "all", "decided"];
const readTab = (who) => { try { const t = window.localStorage.getItem(`${TAB_KEY}:${who}`); return TABS.includes(t) ? t : null; } catch { return null; } };
const writeTab = (who, t) => { try { window.localStorage.setItem(`${TAB_KEY}:${who}`, t); } catch { /* not remembered */ } };
const DECIDED_LIMIT = 200;                         // the server's list of decided items is at most this long
const writeCollapsed = (v) => { try { window.localStorage.setItem(SETUP_KEY, v ? "1" : "0"); } catch { /* not remembered */ } };

const FILTER_LABEL = "mb-1 block text-xs font-medium leading-4 text-slate-700";
const FILTER_BOX = "block h-11 w-full rounded-lg border border-slate-300 bg-white text-sm md:h-10";
const CLEAR_BUTTON = "inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9";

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

// Who decides, by situation (the server says which one applies).
export function introFor(mode) {
  if (mode === "org_admins" || mode === "sole_admin") return "Requests waiting for a decision.";
  return "A Finance Approver decides credit notes, refunds, write-offs, debit notes and tax adjustments.";  // the other situations are explained once, in the message below (from the server)
}

/** Who does what, for the person reading, with the names of the Finance Approvers when the server gives them (item 277). */
export function helpFor({ isFa, situation: sit, waiting, myName }) {
  const all = sit?.approvers || [];
  const list = (names) => (names.length > 3 ? `${names.slice(0, 2).join(", ")} and ${names.length - 2} more` : names.join(" and "));
  if (isFa) {
    const others = all.filter((n) => n !== myName);
    return `${waiting ? "These are waiting for your decision." : "Requests from your team come here for your decision."} You can't decide something you requested yourself${others.length ? `: ${list(others)} (Finance Approver) decides that` : ""}.`;
  }
  if (sit?.has_finance_approver && all.length) {
    return `You send requests; ${list(all)} (${all.length === 1 ? "Finance Approver) decides" : "Finance Approvers) decide"} them; tax setup goes to Zoiko.`;
  }
  return firstSentence(sit?.message || sit?.banner) || introFor(sit?.mode);
}

function SetupCard({ data, line, isFa, onHide }) {
  const [learn, setLearn] = useState(false);
  const sit = data?.approver_situation;
  const full = sit?.message || sit?.banner || null;
  const needsApprover = !isFa && sit && !sit.has_finance_approver;
  return (
    <section id="approval-setup" aria-labelledby="approval-setup-title" data-testid="approval-setup"
      className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <h2 id="approval-setup-title" className="flex items-center gap-2 text-[15px] font-semibold text-slate-900"><Info size={16} aria-hidden="true" className="text-blue-700" /> How approvals work here</h2>
        <button type="button" onClick={onHide}
          className="inline-flex min-h-11 shrink-0 items-center rounded-lg px-2 text-sm font-semibold text-blue-800 underline hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-8">Hide help</button>
      </div>
      <p className="mt-1 text-sm text-slate-800" data-testid="approval-setup-line">{line}</p>
      {(needsApprover && sit.link) || (!isFa && full && full !== line) ? (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {needsApprover && sit.link ? (
            <Link to={sit.link} data-testid="fallback-banner-link" className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9">Add a Finance Approver</Link>
          ) : null}
          {!isFa && full && full !== line ? (
            <button type="button" onClick={() => setLearn((v) => !v)} aria-expanded={learn} className="inline-flex min-h-11 items-center gap-1 rounded text-sm font-medium text-blue-800 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-9">
              Learn more
            </button>
          ) : null}
        </div>
      ) : null}
      {learn && full ? <p data-testid="fallback-banner" className="mt-3 rounded-xl bg-slate-50 p-3 text-sm text-slate-800">{full}</p> : null}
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

/** Tax setup requests of this organization that Zoiko decides (28 Dec 2026, item 57): the requests themselves, including the ones
 * that went straight to Zoiko because there was no Finance Approver. Opened from the summary line (item 277). */
function WaitingForZoiko({ zoiko, now }) {
  return (
    <section id="waiting-for-zoiko" aria-labelledby="waiting-for-zoiko-title" data-testid="other-tax-approvals"
      className="scroll-mt-24 space-y-2 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">
      <h2 id="waiting-for-zoiko-title" className="font-semibold text-slate-900">With Zoiko</h2>
      <p>Tax setup requests (activations, regime changes) are decided by Zoiko. <Link to={zoiko.link} className="font-semibold text-blue-800 underline">Open tax activations</Link></p>
      <ul className="divide-y divide-slate-100 border-t border-slate-100" aria-label="Requests waiting for Zoiko">
        {zoiko.items.map((i) => (
          <li key={i.key} className="py-2.5" data-testid={`zoiko-${i.key}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Link to={i.link || zoiko.link} className="min-w-0 wrap-anywhere font-semibold text-slate-900 hover:underline">{i.title}</Link>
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
    </section>
  );
}

const ZOIKO_LINK = "font-semibold text-blue-800 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
/** The one line that says what waits and where (item 277). */
function SummaryLine({ data, waiting, others, open, onToggle }) {
  const zoiko = data.waiting_for_zoiko;
  return (
    <p data-testid="waiting-badge" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate-800">
      <span className={waiting ? "rounded-full bg-blue-700 px-3 py-1 font-semibold text-white" : "font-semibold text-slate-900"}>{waiting ? `${waiting} waiting for you` : "Nothing waiting for you"}</span>
      {others ? <><span aria-hidden="true">·</span><span>{others}</span></> : null}
      {zoiko?.link ? (
        <>
          <span aria-hidden="true">·</span><span>{zoiko.count} with Zoiko</span><span aria-hidden="true">·</span>
          {zoiko.items?.length ? <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={open ? "waiting-for-zoiko" : undefined} className={`inline-flex min-h-11 items-center md:min-h-8 ${ZOIKO_LINK}`}>{open ? "Hide status" : "View status"}</button>
            : <Link to={zoiko.link} className={`inline-flex min-h-11 items-center md:min-h-8 ${ZOIKO_LINK}`}>View status</Link>}
        </>
      ) : null}
    </p>
  );
}

// What happens after an approval, for the message on top of the list (item 123).
const NEXT_STEP = {
  credit_note: "The billing team can now issue it to the customer.", refund: "The billing team can now process it.",
  write_off: "The billing team can now carry it out.", debit_note: "It was issued with its number and tax.",
  activation: "Zoiko decides it next.", approval_threshold: "The new limit is in use from now on.",
  provider_connection: "The company can use the provider for tax now.", provider_mode_change: "The new mode is in use from now on.",
  provider_resume: "Tax quotes go to the provider again.", shadow_run: "New invoices are compared from now on.",
  remediation_batch: "The correction was carried out.", manual_resolution: "These districts are used for this address from now on.",
};

const dayOf = (iso) => (iso ? String(iso).slice(0, 10) : "");

export default function ApprovalsPage({ onChanged }) {
  let auth = null;
  try { auth = useAuth(); } catch { /* outside an AuthProvider */ }  // eslint-disable-line react-hooks/rules-of-hooks
  const role = auth?.role ?? auth?.user?.role ?? getStoredUser()?.role;
  const myId = auth?.user?.id ?? getStoredUser()?.id ?? null;
  const me = auth?.user ?? getStoredUser();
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
  const [lastTab, setLastTab] = useState(() => readTab(myId ?? "me"));
  const [moreFilters, setMoreFilters] = useState(false);
  const phoneOnly = moreFilters ? "" : "max-sm:hidden";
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
      else await approveItem(item.type, item.id, approveBody(item, { reason, override_reason, code }));
      setDialog(null);
      setReview(null);
      setDone(<>{item.title} {mode === "reject" ? "rejected. The person who asked is told your reason." : `approved.${NEXT_STEP[item.type] ? ` ${NEXT_STEP[item.type]}` : ""}`}{item.link ? <> <Link to={item.link} className="font-semibold underline">Open {item.title.charAt(0).toLowerCase() + item.title.slice(1)}</Link></> : null}</>);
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
  const isFa = role === "finance_approver";
  const situation = data?.approver_situation;
  // Someone who never decides has no "Waiting for me" tab: an Org Admin while there is a Finance Approver (item 277).
  const neverDecides = !isFa && Boolean(situation?.has_finance_approver) && waiting.length === 0;
  const may = (t) => TABS.includes(t) && !(t === "waiting" && neverDecides);
  const requested = params.get("tab");
  // The tab in the link, else the one open last, else "All" when nothing is for this person, so a waiting request is never hidden.
  const tab = may(requested) ? requested : may(lastTab) ? lastTab : neverDecides || (data && waiting.length === 0 && all.length > 0) ? "all" : "waiting";
  const openTab = (key) => {
    setLastTab(key); writeTab(myId ?? "me", key);
    setParams((prev) => { const n = new URLSearchParams(prev); if (key === "waiting") n.delete("tab"); else n.set("tab", key); return n; }, { replace: true });
  };
  const mineCount = data?.counts?.mine ?? (myId == null ? 0 : all.filter((i) => i.created_by_id === myId).length);

  // A notice opens its own request (item 127): ?open=credit_note:9. One that is no longer waiting says so, once.
  const wanted = params.get("open");
  const [gone, setGone] = useState(false);
  useEffect(() => {
    if (!data || !wanted) return;
    const [kind, wantedId] = wanted.split(":");
    const found = (data.items || []).find((i) => String(i.id) === wantedId && (kind === "held" ? HELD_TYPES.includes(i.type) : i.type === kind));
    setReview(found || null);
    setGone(!found);
    setDone(null);
    setParams((prev) => { const n = new URLSearchParams(prev); n.delete("open"); return n; }, { replace: true });
  }, [data, wanted, setParams]);

  // The answer is at the top; someone deciding from the bottom of the list still sees it.
  const noticeRef = useRef(null);
  useEffect(() => { if (done || gone) noticeRef.current?.scrollIntoView?.({ block: "center" }); }, [done, gone]);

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
  const used = [q.trim(), type, from, to].filter(Boolean).length;
  const filtered = used > 0;
  const badRange = Boolean(from && to && from > to);          // the field says so; the dates don't filter until they make sense
  const clearFilters = () => {                                // the open tab stays, and the list is read again
    setParams((p) => { const n = new URLSearchParams(); if (p.get("tab")) n.set("tab", p.get("tab")); return n; }, { replace: true });
    load();
  };
  const clearLabel = `Clear ${used} ${used === 1 ? "filter" : "filters"}`;

  const isDecided = tab === "decided";
  const base = tab === "waiting" ? waiting : tab === "mine" ? mine : isDecided ? (decided?.items || []) : all;
  const needle = q.trim().toLowerCase();
  const items = base.filter((i) => (!type || i.tab === type)
    && (!needle || [i.title, i.summary, customerOf(i), i.created_by, i.decided_by, i.id].some((x) => String(x ?? "").toLowerCase().includes(needle)))
    && (badRange || ((!from || dayOf(isDecided ? i.decided_at : i.created_at) >= from) && (!to || dayOf(isDecided ? i.decided_at : i.created_at) <= to))));
  const listReady = isDecided ? Boolean(decided) : tab === "mine" ? Boolean(mineData) : Boolean(data);
  const decidedCount = data?.counts?.decided ?? (decided && !decidedMine ? decided.items?.length : null) ?? null;
  const tabs = [["waiting", "Waiting for me", waiting.length], ["mine", "Requested by me", mineCount], ["all", "All waiting", all.length],
    ["decided", "Decided", decidedCount >= DECIDED_LIMIT ? `${DECIDED_LIMIT}+` : decidedCount]].filter(([k]) => may(k));
  const myName = me?.full_name || [me?.first_name, me?.last_name].filter(Boolean).join(" ");
  const help = helpFor({ isFa, situation, waiting: waiting.length, myName });
  const approverNames = situation?.approvers || [];
  const elsewhere = all.length - waiting.length;
  const others = elsewhere > 0 ? `${elsewhere} waiting for ${neverDecides && approverNames.length === 1 ? approverNames[0] : "someone else"}` : null;

  // Other pages link to the help and to what is with Zoiko: #approval-setup and #waiting-for-zoiko open them.
  const [zoikoOpen, setZoikoOpen] = useState(false);
  const [helpAsked, setHelpAsked] = useState(false);
  useEffect(() => {
    if (location.hash === "#approval-setup") setHelpAsked(true);
    if (location.hash === "#waiting-for-zoiko") setZoikoOpen(true);
  }, [location.hash]);
  useEffect(() => { if (data && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView?.(); }, [location.hash, data, helpAsked, zoikoOpen]);
  const helpShown = !collapsed || helpAsked;
  const showHelp = (yes) => { setCollapsed(!yes); setHelpAsked(false); writeCollapsed(!yes); };
  const last = data?.last_decided;

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4 sm:p-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-x-3">
          <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900"><ClipboardCheck className="h-6 w-6" aria-hidden="true" /> Approvals</h1>
          {data && !helpShown ? <button type="button" onClick={() => showHelp(true)} className={`inline-flex min-h-11 items-center gap-1 text-sm md:min-h-8 ${ZOIKO_LINK}`}><Info size={14} aria-hidden="true" /> Show help</button> : null}
        </div>
        <p className="text-sm text-slate-700">Every request that needs a decision, and what was decided. <Link to="/billing/my-actions" className="font-semibold text-blue-800 underline">My actions</Link> shows only what is yours to do next.</p>
        {data ? <SummaryLine data={data} waiting={waiting.length} others={others} open={zoikoOpen} onToggle={() => setZoikoOpen((v) => !v)} /> : null}
      </header>
      {data && zoikoOpen && data.waiting_for_zoiko?.items?.length ? <WaitingForZoiko zoiko={data.waiting_for_zoiko} now={now} /> : null}

      <div ref={noticeRef} />
      <SuccessMessage message={done} onDismiss={() => setDone(null)} />
      {gone ? (
        <p role="status" className="flex flex-wrap items-center gap-x-2 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-800">
          That request is no longer waiting: it was already decided or withdrawn.
          <Link to="/billing/approvals?tab=decided" onClick={() => setGone(false)} className="font-semibold text-blue-800 underline">See what was decided</Link>
        </p>
      ) : null}

      {data && helpShown ? <SetupCard data={data} line={help} isFa={isFa} onHide={() => showHelp(false)} /> : null}

      <ScrollRow className="border-b border-slate-200" activeKey={`${tab}:${Boolean(data)}`}>
        <div role="tablist" aria-label="Approval lists" className="flex min-w-max gap-1">
          {tabs.map(([key, label, n]) => (
            <button key={key} id={`approvals-tab-${key}`} role="tab" type="button" aria-selected={tab === key} aria-controls="approvals-panel" data-testid={`tab-${key}`}
              onClick={() => openTab(key)}
              className={`inline-flex min-h-11 items-center gap-2 whitespace-nowrap rounded-t-lg border-b-[3px] px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${tab === key ? "border-blue-700 bg-blue-50 text-blue-900" : "border-transparent text-slate-700 hover:bg-slate-50 hover:text-slate-950"}`}>
              {label}{data && n != null ? <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${tab === key ? "bg-blue-700 text-white" : "bg-slate-100 text-slate-800"}`}>{n}</span> : null}
            </button>
          ))}
        </div>
      </ScrollRow>

      {/* Nothing in this list: nothing to filter (item 277). */}
      {listReady && base.length > 0 ? (
      <div role="search" aria-label="Filter approvals" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_10.5rem_10.5rem] lg:items-start">
        <div>
          <label htmlFor="ap-q" className={FILTER_LABEL}>Search</label>
          <div className="relative">
            <Search size={15} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input id="ap-q" type="search" value={q} onChange={(e) => setParam("q", e.target.value)} placeholder="Number, customer or requester"
              className={`${FILTER_BOX} pl-9 pr-3`} />
          </div>
        </div>
        {/* On a phone the requests come first: the rest of the filters open on demand (item 123). */}
        <button type="button" onClick={() => setMoreFilters((v) => !v)} aria-expanded={moreFilters}
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-800 sm:hidden">
          <SlidersHorizontal size={15} aria-hidden="true" /> {moreFilters ? "Fewer filters" : "More filters"}{!moreFilters && (type || from || to) ? " (on)" : ""}
        </button>
        <div className={phoneOnly}>
          <label htmlFor="ap-type" className={FILTER_LABEL}>Type</label>
          <FullLabelSelect id="ap-type" value={type} onChange={(e) => setParam("type", e.target.value)} className={`${FILTER_BOX} px-3`}>
            <option value="">All types</option>
            {TYPE_ORDER.map((k) => <option key={k} value={k}>{TYPE_LABELS[k]}</option>)}
          </FullLabelSelect>
        </div>
        <div className={phoneOnly}>
          <label htmlFor="ap-from" className={FILTER_LABEL}>From</label>
          <DateInput compact placeholder="Any date" id="ap-from" value={from} onChange={(e) => setParam("from", e.target.value)} className={`${FILTER_BOX} px-3`} />
        </div>
        <div className={phoneOnly}>
          <label htmlFor="ap-to" className={FILTER_LABEL}>To</label>
          <DateInput compact placeholder="Any date" id="ap-to" value={to} min={from || undefined} onChange={(e) => setParam("to", e.target.value)} className={`${FILTER_BOX} px-3`} />
        </div>
        {filtered ? (
          <div className="sm:col-span-2 lg:col-span-4">
            <button type="button" onClick={clearFilters} className={CLEAR_BUTTON}><X size={14} aria-hidden="true" /> {clearLabel}</button>
          </div>
        ) : null}
      </div>
      ) : null}

      {isDecided && listReady && (base.length > 0 || decidedMine) ? (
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
            {base.length > 0 ? (
              <EmptyState icon={Search} title="No requests match these filters"
                action={<button type="button" onClick={clearFilters} className={`mt-2 ${CLEAR_BUTTON}`}><X size={14} aria-hidden="true" /> {clearLabel}</button>}>
                Try a different search or date range.
              </EmptyState>
            ) : isDecided ? (
              <EmptyState icon={Search} title="Nothing decided yet">Approved and rejected requests appear here, with who decided and why.</EmptyState>
            ) : (
              <EmptyState icon={CheckCircle2} title={tab === "mine" ? "None of your requests is waiting" : "You're all caught up"}
                action={last ? (
                  <p className="mt-2 text-sm text-slate-700" data-testid="last-decided">
                    Last decided: {last.link ? <Link to={last.link} className="font-semibold text-slate-900 underline">{last.title}</Link> : last.title}, {(DECIDED[last.status] || DECIDED.expired).label.toLowerCase()}{last.decided_by ? ` by ${last.decided_by}` : ""}{last.decided_at ? `, ${fullDate(last.decided_at)}` : ""} · <button type="button" onClick={() => openTab("decided")} className={`min-h-9 ${ZOIKO_LINK}`}>See decided</button>
                  </p>
                ) : null}>
                {neverDecides || tab === "mine" ? "Requests you send appear here until they are decided." : "New requests from your team will appear here."}
              </EmptyState>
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

      {review ? <ReviewDrawer item={review} suspended={Boolean(dialog)} onClose={() => setReview(null)} onDecide={(item, mode) => { setDialogError(null); setDialog({ item, mode }); }} /> : null}
      {dialog && (
        <DecisionDialog item={dialog.item} mode={dialog.mode} busy={busy} error={dialogError}
          onCancel={() => { if (!busy) setDialog(null); }} onSubmit={submit} />
      )}
    </div>
  );
}
