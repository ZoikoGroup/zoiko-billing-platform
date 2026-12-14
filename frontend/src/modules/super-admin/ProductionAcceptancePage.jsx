import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ClipboardCheck, Clock, Info, RefreshCw, XCircle } from "lucide-react";
import { getProductionAcceptanceReport } from "../../service/commercialService";
import { Button, PageHeader, SectionCard } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";
import { formatDateTime } from "./constants";
import { CRITERION_LABELS, RELEASE_AREAS, STATUS_INFO, areaFor } from "./releaseControlLabels";

/** Blocking first — the criteria that stop go-live must never be scrolled past. */
const STATUS_ORDER = { FAIL: 0, WARNING: 1, NOT_CONFIGURED: 2, PASS: 3, NOT_APPLICABLE: 4 };
const TILE_ORDER = ["FAIL", "WARNING", "NOT_CONFIGURED", "PASS", "NOT_APPLICABLE"];

/** The page re-runs every 5 min while open, so an hour-old result means re-runs are failing. */
const STALE_AFTER_MS = 60 * 60 * 1000;

// The server recomputes every criterion on each request, so the page keeps
// itself current instead of asking the operator to reload: it re-runs on a
// timer while the tab is visible and as soon as the tab regains focus.
export const AUTO_REFRESH_MS = 5 * 60 * 1000;

const needsWork = (s) => s === "WARNING" || s === "NOT_CONFIGURED";

const FILTERS = [
  { key: "ALL", label: "All", match: () => true },
  { key: "BLOCKING", label: "Blocking", match: (s) => s === "FAIL" },
  { key: "ATTENTION", label: "Needs work", match: needsWork },
  { key: "CLEAR", label: "Done", match: (s) => s === "PASS" },
  { key: "NA", label: "Not applicable", match: (s) => s === "NOT_APPLICABLE" },
];

// What an empty filter means. Zero blocking criteria is the good outcome, so
// that filter stays clickable and says so instead of greying out.
const EMPTY_FILTER_MESSAGES = {
  BLOCKING: "Nothing is blocking go-live — no requirement is failing.",
  ATTENTION: "No requirements need work.",
  CLEAR: "No requirements are done yet.",
  NA: "Every requirement applies to this platform.",
};

// The API serializes naive UTC datetimes (no "Z"). Read as-is, the browser
// takes them as local time, which shifted "assessed at" by the viewer's UTC
// offset — in India a fresh report read as "5 h ago" and was flagged stale.
export function parseServerDate(value) {
  if (!value) return null;
  const text = String(value);
  const date = new Date(/([zZ]|[+-]\d{2}:?\d{2})$/.test(text) || !text.includes("T") ? text : `${text}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function describeAge(date) {
  if (!date) return null;
  const elapsed = Date.now() - date.getTime();
  const minutes = Math.floor(elapsed / 60000);
  if (minutes < 1) return { text: "just now", stale: false };
  if (minutes < 60) return { text: `${minutes} min ago`, stale: false };
  const hours = Math.floor(minutes / 60);
  const stale = elapsed > STALE_AFTER_MS;
  if (hours < 24) return { text: `${hours} h ago`, stale };
  return { text: `${Math.floor(hours / 24)} d ago`, stale };
}

// Evidence is written by engineers and names database fields and settings
// (is_placeholder_pricing, MFA_STEP_UP_ENABLED=false, CommercialPlanVersion).
// Setting those apart as code lets the plain sentence around them read normally.
const CODE_TOKEN = /(\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*(?:=[A-Za-z0-9_]+)?|\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+){2,}(?:\(s\))?)/g;

function EvidenceText({ text }) {
  const parts = String(text || "").split(CODE_TOKEN);
  return parts.map((part, i) =>
    i % 2 === 1 ? (
      <code key={i} className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.8em] text-slate-700">
        {part}
      </code>
    ) : (
      <React.Fragment key={i}>{part}</React.Fragment>
    )
  );
}

function StatusPill({ status }) {
  const info = STATUS_INFO[status];
  if (!info) return <span className="text-xs font-semibold text-slate-500">{status}</span>;
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${info.badge}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${info.dot}`} aria-hidden="true" />
      {info.label}
    </span>
  );
}

const LONG_EVIDENCE = 220;

function CriteriaCard({ item }) {
  const plain = CRITERION_LABELS[item.id];
  const long = (item.evidence || "").length > LONG_EVIDENCE;
  // A blocking item is the one thing an operator must act on, so its
  // explanation starts open; everything else starts as a two-line preview.
  const [open, setOpen] = useState(item.status === "FAIL");
  const accent =
    item.status === "FAIL"
      ? "border-l-red-400"
      : needsWork(item.status)
        ? "border-l-amber-400"
        : item.status === "PASS"
          ? "border-l-emerald-400"
          : "border-l-slate-200";

  return (
    <li className={`rounded-xl border border-l-4 border-slate-200 bg-white p-4 ${accent}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h4 className="text-sm font-semibold text-slate-900">{plain?.title ?? item.criterion}</h4>
          {plain?.why && <p className="mt-1 text-sm leading-6 text-slate-600">{plain.why}</p>}
        </div>
        <StatusPill status={item.status} />
      </div>

      {item.evidence && (
        <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5">
          <p className="text-xs font-semibold text-slate-500">
            {item.status === "PASS" ? "How we know" : item.status === "NOT_APPLICABLE" ? "Why it doesn't apply" : "What we found"}
          </p>
          <p className={`mt-1 text-[13px] leading-6 text-slate-700 ${long && !open ? "line-clamp-2" : ""}`}>
            <EvidenceText text={item.evidence} />
          </p>
          {long && (
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
              className="mt-1 text-xs font-semibold text-teal-700 hover:text-teal-800 hover:underline"
            >
              {open ? "Show less" : "Show full details"}
            </button>
          )}
        </div>
      )}

      {/* The standard's own wording, kept verbatim for audit — under the plain title, not instead of it. */}
      <p className="mt-2.5 text-xs leading-5 text-slate-400">
        <span className="font-mono font-semibold text-slate-500">{item.id}</span>
        {plain && (
          <>
            {" · Official requirement: "}
            <span>{item.criterion}</span>
          </>
        )}
      </p>
    </li>
  );
}

function describeHeadline({ counts, attention }) {
  if (counts.FAIL > 0) {
    return {
      tone: "border-red-200 bg-red-50 text-red-900",
      Icon: XCircle,
      iconTone: "text-red-600",
      title: `Not ready for go-live — ${counts.FAIL} ${counts.FAIL === 1 ? "requirement is" : "requirements are"} blocking`,
      detail: "Fix the blocking items first. They are listed at the top.",
    };
  }
  if (attention > 0) {
    return {
      tone: "border-amber-200 bg-amber-50 text-amber-900",
      Icon: AlertTriangle,
      iconTone: "text-amber-600",
      title: `No blockers, but ${attention} ${attention === 1 ? "requirement still needs" : "requirements still need"} work`,
      detail: "These don't stop go-live on their own, but each should be completed or knowingly accepted before sign-off.",
    };
  }
  return {
    tone: "border-emerald-200 bg-emerald-50 text-emerald-900",
    Icon: CheckCircle2,
    iconTone: "text-emerald-600",
    title: "All automated checks are done",
    detail: "Go-live still needs every team to sign the go-live record (GO-01).",
  };
}

/**
 * `embedded` drops this page's own PageHeader when it is mounted as a tab of
 * the System Health hub, which renders the tab-aware header itself; leaving it
 * on stacks two headers. The standalone route
 * (/super-admin/production-readiness) keeps the header.
 */
export default function ProductionAcceptancePage({ embedded = false } = {}) {
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState("ALL");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState(null);
  // Re-renders the "N min ago" label without refetching.
  const [, setClock] = useState(0);
  const inFlight = useRef(false);

  // First load shows a spinner; later re-runs keep the current report on
  // screen and only mark it as refreshing, so the checklist never blanks out.
  const load = useCallback((background = false) => {
    if (inFlight.current) return;
    inFlight.current = true;
    if (background) setRefreshing(true);
    else {
      setLoading(true);
      setError(null);
    }
    setRefreshError(null);
    getProductionAcceptanceReport()
      .then(setReport)
      .catch((e) => {
        const message = e?.message || "Failed to load the go-live checklist.";
        if (background) setRefreshError(message);
        else setError(message);
      })
      .finally(() => {
        inFlight.current = false;
        setLoading(false);
        setRefreshing(false);
      });
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const rerun = () => {
      if (document.visibilityState === "visible") load(true);
    };
    const timer = setInterval(rerun, AUTO_REFRESH_MS);
    const tick = setInterval(() => setClock((n) => n + 1), 60 * 1000);
    document.addEventListener("visibilitychange", rerun);
    return () => {
      clearInterval(timer);
      clearInterval(tick);
      document.removeEventListener("visibilitychange", rerun);
    };
  }, [load]);

  const items = useMemo(() => report?.items ?? [], [report]);

  const counts = useMemo(() => {
    const tally = { PASS: 0, WARNING: 0, FAIL: 0, NOT_CONFIGURED: 0, NOT_APPLICABLE: 0 };
    for (const item of items) if (item.status in tally) tally[item.status] += 1;
    return tally;
  }, [items]);

  // Grouped by area so related requirements sit together; areas with the
  // worst status come first, and within an area blocking items lead.
  const groups = useMemo(() => {
    const active = FILTERS.find((f) => f.key === filter) ?? FILTERS[0];
    const byArea = new Map();
    for (const item of items) {
      if (!active.match(item.status)) continue;
      const area = areaFor(item.id);
      if (!byArea.has(area.prefix)) byArea.set(area.prefix, { area, items: [] });
      byArea.get(area.prefix).items.push(item);
    }
    const rank = (s) => STATUS_ORDER[s] ?? 9;
    const areaIndex = (p) => {
      const i = RELEASE_AREAS.findIndex((a) => a.prefix === p);
      return i === -1 ? RELEASE_AREAS.length : i;
    };
    const list = [...byArea.values()];
    for (const g of list) {
      g.items.sort((a, b) => rank(a.status) - rank(b.status));
      g.worst = rank(g.items[0]?.status);
    }
    return list.sort((a, b) => a.worst - b.worst || areaIndex(a.area.prefix) - areaIndex(b.area.prefix));
  }, [items, filter]);

  const assessedAt = parseServerDate(report?.generated_at);
  const age = describeAge(assessedAt);
  const attention = counts.WARNING + counts.NOT_CONFIGURED;
  // Not-applicable requirements are excluded from the denominator — they can
  // never pass, so counting them would understate progress.
  const applicable = items.length - counts.NOT_APPLICABLE;
  const pct = applicable > 0 ? Math.round((counts.PASS / applicable) * 100) : 0;
  const headline = describeHeadline({ counts, attention });

  return (
    <div className={embedded ? "" : "p-4 sm:p-6 lg:p-8"}>
      {!embedded && (
        <PageHeader
          title="Production Readiness"
          description="The go-live checklist: every requirement Zoiko Billing must meet before launch, checked automatically against the live system."
          icon={ClipboardCheck}
          meta={assessedAt ? `Checked ${formatDateTime(assessedAt)}` : null}
          accent="teal"
        />
      )}

      <div className={embedded ? "" : "mt-6"}>
        {loading ? (
          <Spinner />
        ) : error ? (
          // Arrow wrapper: passing `load` directly handed it the click event as
          // `background`, so a successful retry never cleared the error.
          <ErrorState message={error} onRetry={() => load()} title="Unable to load the go-live checklist" />
        ) : (
          <div className="space-y-5">
            <div className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-4 text-sm leading-6 text-slate-600">
              <Info size={18} className="mt-0.5 shrink-0 text-teal-600" />
              <p>
                Before Zoiko Billing can go live it has to meet {items.length || "each of the"} requirements from the
                production acceptance checklist (ZB-COM-BILL-001 §26). This page checks each one against the live
                system and explains what it found. It can't approve the launch itself — that happens when every team
                signs the go-live record (<span className="font-mono text-xs">GO-01</span>).
              </p>
            </div>

            <SectionCard variant="standard">
              {items.length > 0 && (
                <>
                  <div className={`flex items-start gap-3 rounded-xl border px-4 py-3 ${headline.tone}`}>
                    <headline.Icon size={20} className={`mt-0.5 shrink-0 ${headline.iconTone}`} />
                    <div>
                      <p className="text-sm font-bold">{headline.title}</p>
                      <p className="mt-0.5 text-xs opacity-90">{headline.detail}</p>
                    </div>
                  </div>

                  <div className="mt-5">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <p className="text-sm font-semibold text-slate-800">
                        {counts.PASS} of {applicable} requirements done
                      </p>
                      <p className="text-xs text-slate-500">
                        {counts.NOT_APPLICABLE > 0 ? `${counts.NOT_APPLICABLE} not applicable, not counted` : ""}
                      </p>
                    </div>
                    <div
                      className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-100"
                      role="progressbar"
                      aria-label="Go-live requirements done"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={pct}
                    >
                      <div className="h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${pct}%` }} />
                    </div>
                  </div>

                  {/* Each tile says what its status asks of the reader, so the
                      five states don't need a separate legend. */}
                  <dl className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                    {TILE_ORDER.map((status) => {
                      const info = STATUS_INFO[status];
                      const n = counts[status];
                      return (
                        <div
                          key={status}
                          className={`rounded-xl border p-3 ${
                            n > 0 && status === "FAIL" ? "border-red-200 bg-red-50/50" : "border-slate-200 bg-white"
                          }`}
                        >
                          <dt className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                            <span className={`h-2 w-2 rounded-full ${info.dot}`} aria-hidden="true" />
                            {info.label}
                          </dt>
                          <dd className={`mt-1 text-2xl font-extrabold ${n > 0 ? info.number : "text-slate-300"}`}>{n}</dd>
                          <dd className="mt-0.5 text-[11px] leading-4 text-slate-500">{info.meaning}</dd>
                        </div>
                      );
                    })}
                  </dl>
                </>
              )}

              {age && (
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4">
                  <p className={`flex items-center gap-1.5 text-xs ${age.stale ? "font-semibold text-amber-700" : "text-slate-500"}`}>
                    <Clock size={13} className="shrink-0" />
                    <span>
                      Last checked {formatDateTime(assessedAt)} ({age.text}) · re-checks automatically every{" "}
                      {AUTO_REFRESH_MS / 60000} min while this page is open.
                      {age.stale ? " The last automatic re-check did not complete — re-run it now." : ""}
                    </span>
                  </p>
                  <Button size="sm" variant="secondary" icon={RefreshCw} loading={refreshing} onClick={() => load(true)}>
                    {refreshing ? "Re-running…" : "Re-run now"}
                  </Button>
                </div>
              )}
              {refreshError && (
                <p role="alert" className="mt-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                  Re-run failed: {refreshError}. Showing the previous results.
                </p>
              )}
            </SectionCard>

            <SectionCard variant="standard">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-sm font-bold text-slate-800">Requirements</h3>
                <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter requirements">
                  {FILTERS.map((f) => {
                    const total = items.filter((item) => f.match(item.status)).length;
                    const active = filter === f.key;
                    return (
                      <button
                        key={f.key}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setFilter(f.key)}
                        className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition ${
                          active
                            ? "border-slate-800 bg-slate-800 text-white"
                            : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                        }`}
                      >
                        {f.label}
                        <span className="ml-1.5 font-mono opacity-70">{total}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {groups.length === 0 ? (
                <div className="mt-4 flex items-center gap-2 rounded-2xl border border-dashed border-slate-200 bg-slate-50 p-5 text-sm text-slate-600">
                  <CheckCircle2 size={16} className="shrink-0 text-emerald-600" />
                  {EMPTY_FILTER_MESSAGES[filter] || "No requirements in this view."}
                </div>
              ) : (
                <div className="mt-5 space-y-6">
                  {groups.map(({ area, items: groupItems }) => (
                    <section key={area.prefix} aria-label={area.label}>
                      <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">
                        {area.label}
                        <span className="ml-2 font-normal normal-case tracking-normal text-slate-400">
                          {groupItems.length} {groupItems.length === 1 ? "requirement" : "requirements"}
                        </span>
                      </h3>
                      <ul className="space-y-3">
                        {groupItems.map((item, i) => (
                          <CriteriaCard key={`${item.id}-${i}`} item={item} />
                        ))}
                      </ul>
                    </section>
                  ))}
                </div>
              )}
            </SectionCard>
          </div>
        )}
      </div>
    </div>
  );
}
