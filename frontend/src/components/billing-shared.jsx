import DateInput from "./DateInput";
import { Component, memo, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, AlertTriangle, ArrowUpRight, Check, CheckCircle, Minus, Plus, RefreshCw, Search, Star, Clock, X, ChevronDown, Calendar, Download, ChevronRight, TrendingUp, TrendingDown, FileText, Sparkles, Lock } from "lucide-react";
import { errorReferenceFor, formatReference } from "../service/errorReference";
import { formatCompactMoney, formatCompactNumber } from "../utils/billing-helpers";
// ZB-SA-CMD-003 §17 — Domain B containment: shared export entry points are
// gated on the privileged-session suppression flag owned by
// CommandCenterContext (see utils/export-helpers.js).
import { assertExportsAllowed, getExportSuppression, triggerDownload } from "../utils/export-helpers";
// NOTE: billing-shared must stay free of chart libraries (recharts) — it is
// imported by ~100+ pages, and a recharts dep here would ship a chart bundle
// to every one of them. The stat-card sparkline below is hand-rolled SVG for
// exactly this reason; ExecutiveSummary is likewise recharts-free by design.
import { ExecutiveSummary } from "./executive-summary";
import { accentOf, KpiRing, KpiSparkline, percentOf } from "./kpi-visuals";
import { CrumbLink, OverflowMenu } from "./billing-ui";
import useMediaQuery, { BELOW_SM } from "../hooks/useMediaQuery";
import { parseInstant } from "../utils/billing-helpers";
import { getStoredUser } from "../api/client";
import { mayFollowLink } from "../config/roles";
import { mayEditBilling } from "./EditorOnly";

export function formatLastUpdated(value, options = { hour: "2-digit", minute: "2-digit" }) {
  if (value === null || value === undefined || value === "") return null;
  const date = value instanceof Date ? value : parseInstant(value);   // server times without a zone are UTC
  if (!date || Number.isNaN(date.getTime())) return null;
  return date.toLocaleTimeString([], options);
}

export function Spinner() {
  return (
    <div role="status" aria-label="Loading" className="flex items-center justify-center py-12">
      <div className="h-8 w-8 rounded-full border-4 border-slate-200 border-t-brand animate-spin" aria-hidden="true" />
    </div>
  );
}

export function SkeletonBlock({ className = "" }) {
  return <div className={`animate-pulse rounded-xl bg-slate-200/80 ${className}`} />;
}

export function PageSkeleton({ rows = 5 }) {
  return (
    <div className="space-y-4" aria-label="Loading content">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <SkeletonBlock className="h-24" />
        <SkeletonBlock className="h-24" />
        <SkeletonBlock className="h-24" />
      </div>
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <SkeletonBlock className="mb-4 h-10" />
        <div className="space-y-3">
          {Array.from({ length: rows }).map((_, idx) => <SkeletonBlock key={idx} className="h-12" />)}
        </div>
      </div>
    </div>
  );
}

export function SuccessMessage({ message, onDismiss }) {
  if (!message) return null;
  return (
    <div className="mb-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800" role="status" aria-live="polite">
      <CheckCircle size={18} className="mt-0.5 shrink-0" />
      <span className="flex-1">{message}</span>
      {onDismiss && <button type="button" onClick={onDismiss} className="text-emerald-700 hover:text-emerald-800" aria-label="Dismiss success message"><X size={16} /></button>}
    </div>
  );
}

// Both ErrorState and EmptyState appear often (every failed fetch, every
// zero-row table) and shouldn't visually shout each time — a calmer
// treatment consistent with SectionCard's "quiet" tier, in billing-ui.jsx.
// Neither's structure (message/onRetry/title, or icon/title/message/
// actionLabel/onAction) changed — only the presentational classes did.
export function ErrorState({ message, onRetry, title, reference }) {
  // R3-15: show the request's correlation id when the server sent one.
  const ref = reference || errorReferenceFor(message);
  const content = (
    <div className="flex flex-col items-center justify-center py-12 text-center">
      <div className="h-14 w-14 rounded-full bg-red-50 text-red-500 flex items-center justify-center mb-4"><AlertCircle size={28} /></div>
      {title && <h3 className="text-base font-bold text-slate-800 mb-1.5">{title}</h3>}
      <p className="text-sm text-slate-600 mb-6 max-w-md">{message}</p>
      {ref && <p className="text-xs text-slate-600 mb-6 -mt-4" data-testid="error-reference">{formatReference(ref)}</p>}
      {onRetry && (
        <button type="button" onClick={onRetry} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition-colors hover:border-slate-300 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          <RefreshCw size={16} /> Try Again
        </button>
      )}
    </div>
  );
  return content;
}

export function EmptyState({ icon: Icon, title, message, actionLabel, onAction }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 px-6 py-12 text-center">
      {Icon && <Icon className="mb-3 h-9 w-9 text-slate-300" />}
      <p className="mb-1 text-sm font-semibold text-slate-600">{title}</p>
      {message && <p className="max-w-sm text-xs text-slate-600">{message}</p>}
      {actionLabel && onAction && (
        <button type="button" onClick={onAction} className="mt-4 inline-flex items-center justify-center rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-white hover:bg-brand-hover focus:outline-none focus:ring-2 focus:ring-brand focus:ring-offset-2">
          {actionLabel}
        </button>
      )}
    </div>
  );
}

/**
 * Canonical status metadata for every Billing lifecycle enum (payments,
 * refunds, write-offs, dunning, promise-to-pay, collections, invoices).
 * One palette per state — replaces the per-page STATUS_STYLES clones that
 * drifted across refunds/write-offs/dunning/promise-to-pay/collections.
 * `StatusBadge` falls back to this map when no `options` are supplied;
 * explicit `options` still win for page-specific vocabularies.
 */
export const STATUS_META = {
  // shared workflow states
  draft: { label: "Draft", color: "bg-slate-100 text-slate-700" },
  pending_approval: { label: "Pending Approval", color: "bg-amber-100 text-amber-700" },
  pending: { label: "Pending", color: "bg-amber-100 text-amber-700" },
  approved: { label: "Approved", color: "bg-indigo-100 text-indigo-700" },
  processing: { label: "Processing", color: "bg-blue-100 text-blue-700" },
  completed: { label: "Completed", color: "bg-emerald-100 text-emerald-700" },
  cancelled: { label: "Cancelled", color: "bg-slate-200 text-slate-600" },
  failed: { label: "Failed", color: "bg-red-100 text-red-700" },
  rejected: { label: "Rejected", color: "bg-red-100 text-red-700" },
  // payments
  cleared: { label: "Cleared", color: "bg-emerald-100 text-emerald-700" },
  partial: { label: "Partial", color: "bg-cyan-100 text-cyan-700" },
  partially_paid: { label: "Partially Paid", color: "bg-cyan-100 text-cyan-700" },
  paid: { label: "Paid", color: "bg-emerald-100 text-emerald-700" },
  credited: { label: "Credited", color: "bg-violet-100 text-violet-700" },
  overdue: { label: "Overdue", color: "bg-red-100 text-red-700" },
  sent: { label: "Sent", color: "bg-blue-100 text-blue-700" },
  // write-offs
  executed: { label: "Executed", color: "bg-emerald-100 text-emerald-700" },
  reversed: { label: "Reversed", color: "bg-orange-100 text-orange-700" },
  // credit notes
  issued: { label: "Issued", color: "bg-teal-100 text-teal-700" },
  partially_applied: { label: "Partially Applied", color: "bg-cyan-100 text-cyan-700" },
  void: { label: "Void", color: "bg-slate-200 text-slate-600" },
  // dunning / collections / promise-to-pay
  active: { label: "Active", color: "bg-emerald-100 text-emerald-700" },
  paused: { label: "Paused", color: "bg-yellow-100 text-yellow-700" },
  closed: { label: "Closed", color: "bg-slate-200 text-slate-600" },
  escalated: { label: "Escalated", color: "bg-purple-100 text-purple-700" },
  open: { label: "Open", color: "bg-blue-100 text-blue-700" },
  in_progress: { label: "In Progress", color: "bg-amber-100 text-amber-700" },
  fulfilled: { label: "Fulfilled", color: "bg-emerald-100 text-emerald-700" },
  broken: { label: "Broken", color: "bg-red-100 text-red-700" },
  resolved: { label: "Resolved", color: "bg-emerald-100 text-emerald-700" },
  // invoices / credit notes
  refunded: { label: "Refunded", color: "bg-pink-100 text-pink-700" },
  written_off: { label: "Written Off", color: "bg-slate-100 text-slate-600" },
  fully_applied: { label: "Fully Applied", color: "bg-emerald-100 text-emerald-700" },
  voided: { label: "Voided", color: "bg-slate-200 text-slate-600" },
  // quotations / contracts / subscriptions
  accepted: { label: "Accepted", color: "bg-emerald-100 text-emerald-700" },
  converted: { label: "Converted", color: "bg-indigo-100 text-indigo-700" },
  expired: { label: "Expired", color: "bg-slate-100 text-slate-600" },
  terminated: { label: "Terminated", color: "bg-red-100 text-red-700" },
  past_due: { label: "Past Due", color: "bg-red-100 text-red-700" },
  // customers / products / catalog records
  inactive: { label: "Inactive", color: "bg-slate-100 text-slate-600" },
  suspended: { label: "Suspended", color: "bg-amber-100 text-amber-700" },
  archived: { label: "Archived", color: "bg-slate-100 text-slate-600" },
  deprecated: { label: "Deprecated", color: "bg-slate-100 text-slate-600" },
};

/** Lookup helper — returns `{ label, color }` or undefined for unknown states. */
export function statusMeta(status) {
  return STATUS_META[status];
}

/**
 * Per-domain accent tokens mirroring the `--color-accent-*` definitions in
 * index.css (D1 in docs/BILLING_UI_UX_REMEDIATION_PLAN.md). Use these instead
 * of hardcoded hexes for header icon chips and chart palettes. Chart colors
 * reference the CSS variables directly so they stay theme-aware.
 */
export const DOMAIN_ACCENTS = {
  payments: {
    chip: "from-accent-payments to-accent-payments-hover",
    chart: ["var(--color-accent-payments)", "var(--color-status-ready)", "var(--color-chart-4)", "var(--color-chart-5)"],
  },
  refunds: {
    chip: "from-accent-refund to-accent-refund-hover",
    chart: ["var(--color-accent-refund)", "var(--color-chart-1)", "var(--color-chart-5)", "var(--color-chart-4)"],
  },
  writeoffs: {
    chip: "from-accent-writeoff to-accent-writeoff-hover",
    chart: ["var(--color-accent-writeoff)", "var(--color-chart-8)", "var(--color-chart-3)", "var(--color-chart-2)"],
  },
  invoicing: {
    chip: "from-accent-invoicing to-accent-invoicing-hover",
    chart: ["var(--color-accent-invoicing)", "var(--color-accent-invoicing-hover)", "var(--color-chart-4)", "var(--color-status-muted)"],
  },
  collections: {
    chip: "from-accent-collections to-accent-collections-hover",
    chart: ["var(--color-accent-collections)", "var(--color-chart-2)", "var(--color-chart-4)", "var(--color-status-overdue)"],
  },
  tax: {
    chip: "from-accent-tax to-accent-tax-hover",
    chart: ["var(--color-accent-tax)", "var(--color-chart-1)", "var(--color-chart-2)", "var(--color-chart-4)"],
  },
};

// Every `{ value, label, color }` option across the app already encodes its
// semantic meaning in its Tailwind color family (red/rose = bad, emerald/
// green = good, amber/orange/yellow = caution, slate/gray/zinc = neutral,
// everything else = informational) — that's ~150 option definitions across
// every hub's constants file, none of which needed to change to get a
// severity-tiered visual weight. StatusBadge derives the tier from the
// family already present in `color` and renders a refined treatment for it;
// an unrecognised family falls back to the exact original pill unchanged.
const FAMILY_TIER = {
  red: "critical", rose: "critical",
  emerald: "positive", green: "positive",
  amber: "caution", orange: "caution", yellow: "caution",
  slate: "neutral", gray: "neutral", zinc: "neutral",
};

// One literal, fully-written class string per (tier, family) pair — never
// built from a template string, so Tailwind's build-time scanner can see and
// emit every one of them. Reuses the exact "-50 background / -700 text"
// pairing already trusted elsewhere in this file (ErrorState, SuccessMessage)
// rather than inventing new, unverified color combinations.
const TIER_PILL_CLASSES = {
  critical_red: "bg-red-50 text-red-700 ring-1 ring-inset ring-red-600/15 font-semibold",
  critical_rose: "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/15 font-semibold",
  caution_amber: "bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-600/10",
  caution_orange: "bg-orange-50 text-orange-700 ring-1 ring-inset ring-orange-600/10",
  caution_yellow: "bg-yellow-50 text-yellow-700 ring-1 ring-inset ring-yellow-600/10",
  neutral_slate: "bg-slate-100/70 text-slate-600",
  neutral_gray: "bg-gray-100/70 text-gray-600",
  neutral_zinc: "bg-zinc-100/70 text-zinc-600",
};

// Steady-state positive statuses (Active, Verified, Healthy, Resolved) get
// the calmest treatment of all — a dot, not a filled pill — so they never
// compete for attention with an amber or red status sitting next to them.
const POSITIVE_DOT_CLASSES = {
  emerald: { text: "text-emerald-700", dot: "bg-emerald-500" },
  green: { text: "text-green-700", dot: "bg-green-500" },
};

function extractColorFamily(colorClasses) {
  const match = /bg-([a-z]+)-\d+/.exec(colorClasses || "");
  return match ? match[1] : null;
}

/**
 * Shared status pill — renders a colored badge from a per-page `options`
 * list of `{ value, label, color }`, falling back to the canonical
 * STATUS_META map. `icon` (a component) is optional. The color-to-meaning
 * mapping every `options` array already defines is unchanged; only the
 * visual weight per severity tier is refined (see FAMILY_TIER above).
 */
export function StatusBadge({ status, options, icon: Icon, fallbackColor = "bg-gray-100 text-gray-700" }) {
  const option = options?.find((o) => o.value === status) ||
    (status && !options ? STATUS_META[status] : null);
  const label = option?.label || humanizeStatus(status);
  const family = extractColorFamily(option?.color);
  const tier = family ? FAMILY_TIER[family] : null;

  if (tier === "positive" && POSITIVE_DOT_CLASSES[family] && !Icon) {
    const dot = POSITIVE_DOT_CLASSES[family];
    return (
      <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${dot.text}`}>
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${dot.dot}`} aria-hidden="true" />
        {label}
      </span>
    );
  }

  const pillClasses = tier && family ? TIER_PILL_CLASSES[`${tier}_${family}`] : null;
  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium ${pillClasses || option?.color || fallbackColor}`}>
      {Icon && <Icon size={12} />}
      {label}
    </span>
  );
}

function humanizeStatus(status) {
  return status ? status.replace(/_/g, " ") : "unknown";
}

/**
 * Shared numbered pagination bar — the Prev/window-of-10/Next pattern used
 * identically across every Billing list page. `children` renders as the
 * left-side summary text (e.g. "42 total customer(s)") so each caller keeps
 * its own wording.
 */
export function Pagination({ page, totalPages, onPageChange, children }) {
  if (totalPages <= 1) return null;
  const safePage = Math.min(Math.max(1, page), totalPages);
  return (
    <div className="flex justify-between items-center px-6 py-4 border-t border-slate-100">
      <span className="text-xs text-slate-600">{children}</span>
      <div className="flex gap-1">
        <button onClick={() => onPageChange(Math.max(1, safePage - 1))} disabled={safePage <= 1}
          className="px-3 py-1.5 text-xs border border-slate-200 rounded-lg disabled:opacity-40 hover:bg-slate-50 transition-colors">Prev</button>
        {Array.from({ length: Math.min(totalPages, 10) }, (_, i) => {
          const start = Math.max(1, Math.min(safePage - 5, totalPages - 9));
          const pageNum = start + i;
          if (pageNum > totalPages) return null;
          return (
            <button key={pageNum} onClick={() => onPageChange(pageNum)}
              className={`px-3 py-1.5 text-xs border rounded-lg transition-colors ${pageNum === safePage ? "bg-brand text-white border-brand" : "border-slate-200 hover:bg-slate-50"}`}>
              {pageNum}
            </button>
          );
        })}
        <button onClick={() => onPageChange(Math.min(totalPages, safePage + 1))} disabled={safePage >= totalPages}
          className="px-3 py-1.5 text-xs border border-slate-200 rounded-lg disabled:opacity-40 hover:bg-slate-50 transition-colors">Next</button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------- *
 * Standard dashboard primitives — shared across every Billing dashboard
 * (Invoice Dashboard is the reference implementation these were lifted from)
 * ---------------------------------------------------------------------- */

export const DASHBOARD_KPI_GRID = "kpi-rows grid gap-3 grid-cols-2 sm:gap-4 xl:grid-cols-4";
export const DASHBOARD_CHART_GRID = "grid gap-6 xl:grid-cols-2 items-stretch";
export const DASHBOARD_CHART_GRID_3 = "grid gap-6 md:grid-cols-2 xl:grid-cols-3 items-stretch";
export const DASHBOARD_TIME_RANGES = ["week", "month", "quarter", "year"];

const DASHBOARD_DATE_RANGE_OPTIONS_DEFAULT = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "last_7_days", label: "Last 7 Days" },
  { value: "last_30_days", label: "Last 30 Days" },
  { value: "this_month", label: "This Month" },
  { value: "last_month", label: "Last Month" },
  { value: "this_quarter", label: "This Quarter" },
  { value: "financial_year", label: "Financial Year" },
  { value: "last_financial_year", label: "Last Financial Year" },
  { value: "custom", label: "Custom Range" },
];

/**
 * Single date-range selector — a compact dropdown that shows only the
 * currently selected preset ("Last 30 Days ▾") and expands to the full
 * preset list plus the custom start/end pickers. Replaces the old row of
 * mutually-exclusive buttons; props are unchanged so every caller keeps
 * working.
 */
export function DashboardDateRangeFilter({
  range,
  onRangeChange,
  customStart,
  customEnd,
  onApplyCustom,
  onResetCustom,
  options = DASHBOARD_DATE_RANGE_OPTIONS_DEFAULT,
  className = "",
}) {
  const [open, setOpen] = useState(false);
  const [draftStart, setDraftStart] = useState(customStart || "");
  const [draftEnd, setDraftEnd] = useState(customEnd || "");
  const containerRef = useRef(null);

  useEffect(() => { setDraftStart(customStart || ""); }, [customStart]);
  useEffect(() => { setDraftEnd(customEnd || ""); }, [customEnd]);

  useEffect(() => {
    if (!open) return;
    const handler = (e) => { if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const selected = options.find((o) => o.value === range);
  const selectedLabel = selected?.label || (range === "custom" ? "Custom Range" : "All Time");

  const selectRange = (value) => {
    onRangeChange(value);
    if (value !== "custom") setOpen(false);
  };

  return (
    <div ref={containerRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Select date range"
        className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 max-sm:min-h-11"
      >
        <Calendar size={15} className="text-brand-500" />
        <span className="whitespace-nowrap">{selectedLabel}</span>
        <ChevronDown size={15} className={`text-slate-500 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div role="listbox" aria-label="Date range presets"
          className="absolute right-0 z-50 mt-2 w-60 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
          {options.map((opt) => (
            <button
              key={opt.value}
              type="button"
              role="option"
              aria-selected={range === opt.value}
              onClick={() => selectRange(opt.value)}
              className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium transition-colors ${
                range === opt.value ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              {opt.label}
              {range === opt.value && <Check size={14} className="text-brand-600" />}
            </button>
          ))}

          {range === "custom" && (
            <div className="mt-1 border-t border-slate-100 pt-2">
              <div className="flex items-center gap-1.5 px-1">
                <DateInput compact value={draftStart} max={draftEnd || undefined} onChange={(e) => setDraftStart(e.target.value)}
                  className="w-full min-w-0 rounded-lg border border-slate-200 px-2 py-1.5 text-xs focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100"
                  aria-label="Custom range start date" />
                <span className="text-xs text-slate-500">to</span>
                <DateInput compact value={draftEnd} min={draftStart || undefined} onChange={(e) => setDraftEnd(e.target.value)}
                  className="w-full min-w-0 rounded-lg border border-slate-200 px-2 py-1.5 text-xs focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100"
                  aria-label="Custom range end date" />
              </div>
              <div className="mt-2 flex items-center gap-1.5 px-1">
                <button type="button"
                  onClick={() => { if (onApplyCustom) { onApplyCustom(draftStart, draftEnd); setOpen(false); } }}
                  disabled={!draftStart || !draftEnd}
                  className="flex-1 rounded-lg bg-brand px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-brand-hover disabled:opacity-50 disabled:cursor-not-allowed">
                  Apply
                </button>
                <button type="button"
                  onClick={() => { setDraftStart(""); setDraftEnd(""); onResetCustom?.(); }}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-50">
                  Reset
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function DashboardHeader({
  title,
  subtitle,
  icon: Icon,
  iconGradient = "from-brand-500 to-brand-700",
  crumbs = [],
  primaryAction,
  lastUpdated,
  onRefresh,
  refreshing,
  onExportCSV,
  onExportJSON,
  onExportExcel,
  timeRange,
  onTimeRangeChange,
  timeRanges = DASHBOARD_TIME_RANGES,
  dateRange,
  onDateRangeChange,
  customStart,
  customEnd,
  onApplyCustomRange,
  onResetDateRange,
  dateRangeOptions,
}) {
  // Phones: Refresh and Export move into a "⋯" menu next to the primary
  // action, so the header is one tidy row instead of several wrapped ones.
  // The export items keep ExportMenu's privileged-session suppression gate.
  const isPhone = useMediaQuery(BELOW_SM);
  const exportSuppression = getExportSuppression();
  const overflowItems = isPhone
    ? [
        onRefresh && { key: "refresh", label: refreshing ? "Refreshing…" : "Refresh", icon: RefreshCw, onClick: onRefresh, disabled: refreshing },
        onExportCSV && { key: "csv", label: "Export CSV", icon: Download, onClick: onExportCSV, disabled: Boolean(exportSuppression) },
        onExportJSON && { key: "json", label: "Export JSON", icon: Download, onClick: onExportJSON, disabled: Boolean(exportSuppression) },
        onExportExcel && { key: "excel", label: "Export Excel", icon: Download, onClick: onExportExcel, disabled: Boolean(exportSuppression) },
      ].filter(Boolean)
    : [];

  return (
    <div className="page-hero card-shadow rounded-3xl bg-white border border-slate-200 p-4 sm:p-6">
      {crumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-600 sm:mb-3">
          {crumbs.map((crumb, idx) => {
            const isLast = idx === crumbs.length - 1;
            return (
              <span key={crumb.label + idx} className="inline-flex items-center gap-1.5">
                {idx > 0 && <ChevronRight size={13} className="text-slate-300" />}
                {!isLast && crumb.href ? (
                  <CrumbLink href={crumb.href}>{crumb.label}</CrumbLink>
                ) : (
                  <span className={isLast ? "font-semibold text-slate-600" : ""}>{crumb.label}</span>
                )}
              </span>
            );
          })}
        </nav>
      )}
      <div className="flex flex-col gap-5 xl:flex-row xl:flex-nowrap xl:items-center xl:justify-between xl:gap-6">
        <div className="min-w-0">
          <div className="flex items-center gap-3">
            {Icon && (
              <div className={`h-11 w-11 rounded-xl bg-gradient-to-br ${iconGradient} text-white flex items-center justify-center shadow-md shadow-slate-900/10 ring-1 ring-inset ring-white/20 shrink-0`}>
                <Icon size={22} />
              </div>
            )}
            <div>
              <h1 className="wrap-break-word text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight dark:text-white">{title}</h1>
              {subtitle && <p className="text-slate-500 text-sm mt-0.5 dark:text-slate-400">{subtitle}</p>}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 no-print xl:flex-nowrap xl:justify-end">
          {dateRange && onDateRangeChange ? (
            <DashboardDateRangeFilter
              range={dateRange}
              onRangeChange={onDateRangeChange}
              customStart={customStart}
              customEnd={customEnd}
              onApplyCustom={onApplyCustomRange}
              onResetCustom={onResetDateRange}
              options={dateRangeOptions}
              className="shrink-0 xl:min-w-40"
            />
          ) : timeRange && onTimeRangeChange ? (
            <div className="flex items-center gap-2 flex-wrap shrink-0">
              {timeRanges.map((range) => (
                <button key={range} onClick={() => onTimeRangeChange(range)}
                  className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-all ${
                    timeRange === range ? "bg-brand text-white" : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
                  }`}>
                  {range.charAt(0).toUpperCase() + range.slice(1)}
                </button>
              ))}
            </div>
          ) : null}

          {onRefresh && !isPhone && (
            <button onClick={onRefresh} disabled={refreshing}
              className="shrink-0 px-3.5 py-2 rounded-xl bg-slate-50 border border-slate-200 hover:bg-slate-100 text-slate-700 text-xs font-medium transition-colors disabled:opacity-50 flex items-center gap-1.5 shadow-sm"
              aria-label="Refresh dashboard">
              <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
              <span>Refresh</span>
            </button>
          )}

          {!isPhone && (
            <div className="relative shrink-0">
              <ExportMenu onExportCSV={onExportCSV} onExportJSON={onExportJSON} onExportExcel={onExportExcel} />
            </div>
          )}

          {/* Shrinkable below xl so a page's (flex-wrap) action group can wrap
              onto its own row on phones instead of being clipped. */}
          {primaryAction && <div className="min-w-0 max-w-full whitespace-nowrap xl:shrink-0">{primaryAction}</div>}

          {overflowItems.length > 0 && <OverflowMenu items={overflowItems} label="More actions" />}
        </div>
      </div>

      {formatLastUpdated(lastUpdated) && (
        <p className="mt-3 text-xs text-slate-600 no-print">
          <span className="font-medium text-slate-600">Updated:</span> {formatLastUpdated(lastUpdated)}
        </p>
      )}
    </div>
  );
}

/**
 * BusinessInsights — the "Business Insights" section every Billing
 * dashboard leads with, right under the header. Thin wrapper over
 * `ExecutiveSummary` (executive-summary.jsx) so every dashboard shares one
 * heading + pill-strip implementation instead of hand-rolling the section.
 * `items` is `[{ text, tone?: 'up'|'down'|'neutral'|'warning', icon? }]`
 * built from data the page already fetched — never a new API call.
 */
export function BusinessInsights({ items = [], title = "Business Insights" }) {
  if (!items.length) return null;
  return (
    <section aria-label={title} className="space-y-2">
      <div className="flex items-center gap-2 px-1">
        <Sparkles size={14} className="text-brand-500" />
        <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600">{title}</h2>
      </div>
      <ExecutiveSummary items={items} />
    </section>
  );
}

const ACTION_TONES = {
  danger: { icon: "text-red-600 bg-red-50 border-red-200", ring: "hover:border-red-300" },
  warning: { icon: "text-amber-600 bg-amber-50 border-amber-200", ring: "hover:border-amber-300" },
  neutral: { icon: "text-slate-500 bg-slate-100 border-slate-200", ring: "hover:border-brand-200" },
};

const PRIORITY_BADGES = {
  high: "bg-red-50 text-red-700 border-red-200",
  medium: "bg-amber-50 text-amber-700 border-amber-200",
  low: "bg-slate-100 text-slate-600 border-slate-200",
};

const PRIORITY_LABELS = { high: "High", medium: "Medium", low: "Low" };

const ActionCenterRow = memo(function ActionCenterRow({ icon: Icon = AlertTriangle, title, description, tone = "neutral", priority, href, actionLabel = "Review", onClick }) {
  const navigate = useNavigate();
  const handleClick = onClick || (href && mayFollowLink(getStoredUser()?.role, href) ? () => navigate(href) : undefined);
  const toneClasses = ACTION_TONES[tone] || ACTION_TONES.neutral;
  return (
    <div className={`flex items-center gap-3 rounded-2xl border border-transparent px-3 py-2.5 transition-colors ${toneClasses.ring} hover:bg-brand-50`}>
      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border ${toneClasses.icon}`}>
        <Icon size={16} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-2 truncate text-sm font-semibold text-slate-800" title={title}>
          <span className="truncate">{title}</span>
          {priority && (
            <span className={`shrink-0 inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${PRIORITY_BADGES[priority] || PRIORITY_BADGES.low}`}>
              {PRIORITY_LABELS[priority] || priority}
            </span>
          )}
        </p>
        {description && <p className="truncate text-xs text-slate-500" title={description}>{description}</p>}
      </div>
      {handleClick && (
        <button
          type="button"
          onClick={handleClick}
          className="shrink-0 inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-brand-600 transition-colors hover:bg-brand-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
        >
          {actionLabel} <ChevronRight size={13} />
        </button>
      )}
    </div>
  );
});

/**
 * ActionCenter — the "what needs my attention right now" section every
 * Billing dashboard leads with, right after Business Insights. Unlike
 * `BusinessInsights` (a pill-strip of narrative facts), this renders an
 * actionable row list, each linking to an existing filtered view — never
 * a new route. `items` must be built from data the page already fetched;
 * when a dashboard only has aggregate counts (not itemized records), each
 * row is still valid as a count + link (e.g. "3 credit notes awaiting
 * approval → Review"), it just isn't a per-record row.
 * `items`: `[{ icon, title, description?, tone?: 'danger'|'warning'|'neutral', priority?: 'high'|'medium'|'low', href, actionLabel? }]`
 */
export function ActionCenter({ title = "Action Center", items = [] }) {
  return (
    <section aria-label={title} className="space-y-3">
      <div className="flex items-center gap-2 px-1">
        <AlertTriangle size={15} className="text-brand-500" />
        <h2 className="text-sm font-bold uppercase tracking-wider text-slate-600">{title}</h2>
        <span className="h-px flex-1 bg-slate-200/70" />
      </div>
      {items.length > 0 ? (
        <div className="divide-y divide-slate-100 rounded-3xl border border-slate-200 bg-white p-2 shadow-[0_4px_20px_rgba(0,0,0,0.02)]">
          {items.map((item, idx) => (
            <ActionCenterRow key={item.title + idx} {...item} />
          ))}
        </div>
      ) : (
        <div className="flex items-center gap-3 rounded-3xl border border-slate-200 bg-white p-5 shadow-[0_4px_20px_rgba(0,0,0,0.02)]">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-700">
            <CheckCircle size={16} />
          </span>
          <p className="text-sm font-medium text-slate-600">All caught up — nothing needs your attention right now.</p>
        </div>
      )}
    </section>
  );
}

/**
 * QuickActions — module-specific shortcut tiles, generalized from the
 * `QuickActionTile` pattern the main Billing dashboard introduced.
 * `actions` is `[{ icon, label, hint?, href }]`; every href must be an
 * existing route — this component only renders navigation, it never
 * introduces new routes.
 */
const QuickActionTile = memo(function QuickActionTile({ icon: Icon, label, hint, href, onClick }) {
  const navigate = useNavigate();
  const handleClick = onClick || (href ? () => navigate(href) : undefined);
  return (
    <button
      type="button"
      onClick={handleClick}
      className="group card-shadow flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-3.5 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-brand/40 hover:shadow-lg hover:shadow-brand/10 max-sm:flex-col max-sm:items-start focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
    >
      <span className="flex h-9 w-9 items-center justify-center shrink-0 rounded-xl border border-brand-100 bg-brand-50 text-brand-600 transition-colors duration-200 group-hover:border-brand group-hover:bg-brand group-hover:text-white">
        <Icon size={17} />
      </span>
      <span>
        <span className="block text-sm font-semibold text-slate-700">{label}</span>
        {hint && <span className="mt-0.5 block text-xs text-slate-500">{hint}</span>}
      </span>
    </button>
  );
});

/** `writes: true` marks a shortcut that starts a change: only people who may make it see it. A link the person may not open is
 *  left out too, so no tile ends in "no access" (item 121). */
export function QuickActions({ title = "Quick Actions", actions: all = [] }) {
  const role = getStoredUser()?.role;
  const actions = all.filter((a) => (!a.writes || mayEditBilling(role)) && mayFollowLink(role, a.href));
  if (!actions.length) return null;
  return (
    <section aria-label={title} className="space-y-3">
      <div className="flex items-center gap-2 px-1">
        <h2 className="text-sm font-bold uppercase tracking-wider text-slate-600">{title}</h2>
        <span className="h-px flex-1 bg-slate-200/70" />
      </div>
      <div className="grid gap-4 grid-cols-2 sm:grid-cols-3 xl:grid-cols-4">
        {actions.map((action, idx) => (
          <QuickActionTile key={action.label + idx} {...action} />
        ))}
      </div>
    </section>
  );
}

export function DashboardStatCard({
  title,
  value,
  icon: Icon,
  color = "from-brand to-brand-hover",
  trend,
  trendValue,
  subtitle,
  href,
  onClick,
  currency,
  compact = true,
  sparkline,
  tooltip,
  // Optional: marks the card whose filter is currently applied to the list
  // below, so a click visibly "takes" (pages pass it; others ignore it).
  active,
  // The one figure that leads the page: filled card, light text.
  featured = false,
}) {
  const navigate = useNavigate();
  const handleClick = onClick || (href && mayFollowLink(getStoredUser()?.role, href) ? () => navigate(href) : undefined);
  const interactive = Boolean(handleClick);

  const displayValue = useMemo(() => {
    if (typeof value === "number" && Number.isFinite(value)) {
      if (!compact) return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
      return currency ? formatCompactMoney(value, currency) : formatCompactNumber(value);
    }
    if (value === null || value === undefined || (typeof value === "number" && Number.isNaN(value))) {
      return "—";
    }
    return value;
  }, [value, compact, currency]);

  const fullValue = typeof value === "number" && Number.isFinite(value) ? value.toLocaleString("en-US", { maximumFractionDigits: 2 }) : value;
  const hasSparkline = sparkline && sparkline.length > 1;
  // The card's form follows its number: a rate draws a ring, money gets the
  // tinted wash, a plain count gets the accent edge.
  const percent = percentOf(value);
  const look = featured ? "kpi-solid" : currency || percent != null || hasSparkline ? "kpi-wash" : "kpi-edge";

  return (
    <div
      className={`kpi-card group flex h-full flex-col p-4 sm:p-5 ${look} ${interactive ? "is-link" : ""} ${active ? "is-active" : ""}`}
      style={{ "--kpi": featured ? "var(--color-brand-200)" : accentOf(color) }}
      onClick={handleClick}
      aria-pressed={interactive && active !== undefined ? Boolean(active) : undefined}
      role={interactive ? "button" : undefined}
      tabIndex={interactive ? 0 : undefined}
      onKeyDown={interactive ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleClick(); } } : undefined}
      aria-label={interactive ? `${title}: ${fullValue}${tooltip ? `. ${tooltip}` : ""}` : undefined}
      title={tooltip || undefined}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="kpi-label text-xs font-semibold uppercase tracking-wider leading-snug line-clamp-2">{title}</p>
          {/* Not a heading: this is a KPI value, not a document section —
              rendering it as <h3> put a bare number directly into the page's
              heading outline (often straight after <h1>, skipping levels,
              flagged by axe-core's heading-order rule) with no useful
              meaning for heading-based screen-reader navigation. */}
          <p className="kpi-value mt-2 text-lg font-extrabold leading-tight wrap-anywhere sm:truncate sm:text-2xl" title={fullValue}>{displayValue}</p>
        </div>
        {percent != null ? (
          <KpiRing percent={percent}>{Icon && <Icon size={17} />}</KpiRing>
        ) : Icon ? (
          <span className="kpi-icon"><Icon size={19} /></span>
        ) : null}
      </div>
      {trend ? (
        <span
          title={trendValue}
          className={`mt-2 inline-flex max-w-full items-center gap-1 self-start rounded-full border px-2 py-0.5 text-xs font-semibold ${
            trend === "up"
              ? "text-emerald-700 bg-emerald-50 border-emerald-200"
              : trend === "down"
              ? "text-red-700 bg-red-50 border-red-200"
              : "text-slate-600 bg-slate-50 border-slate-200"
          }`}
        >
          {trend === "up" ? <TrendingUp size={12} /> : trend === "down" ? <TrendingDown size={12} /> : <Minus size={12} />}
          <span className="truncate">{trendValue}</span>
        </span>
      ) : subtitle || interactive ? (
        <div className="mt-auto flex items-end justify-between gap-2 pt-2">
          <p className="kpi-sub min-w-0 truncate text-xs" title={typeof subtitle === "string" ? subtitle : undefined}>{subtitle}</p>
          {interactive && (
            <ArrowUpRight size={15} aria-hidden="true" className="kpi-sub shrink-0 -translate-x-1 translate-y-1 opacity-0 transition-all duration-200 group-hover:translate-x-0 group-hover:translate-y-0 group-hover:opacity-100" />
          )}
        </div>
      ) : null}
      {hasSparkline && (
        <div className="-mx-4 -mb-4 mt-2 sm:-mx-5 sm:-mb-5" aria-hidden="true">
          <KpiSparkline data={sparkline} className="block h-10 w-full" />
        </div>
      )}
    </div>
  );
}

export function DashboardStatCardSkeleton() {
  return (
    <div className="bg-white border border-slate-200 rounded-3xl p-5 animate-pulse h-full" aria-hidden="true">
      <div className="flex justify-between items-center">
        <div className="flex-1 min-w-0">
          <div className="h-3 bg-slate-200 rounded w-24 mb-3" />
          <div className="h-7 bg-slate-200 rounded w-32 mb-2" />
          <div className="h-3 bg-slate-200 rounded w-20" />
        </div>
        <div className="h-12 w-12 rounded-2xl bg-slate-200 shrink-0 ml-3" />
      </div>
    </div>
  );
}

export function DashboardChartCardSkeleton() {
  return (
    <div className="bg-white border border-slate-200 rounded-3xl p-4 sm:p-6 animate-pulse h-full" aria-hidden="true">
      <div className="h-5 bg-slate-200 rounded w-40 mb-6" />
      <div className="h-64 bg-slate-100 rounded-lg" />
    </div>
  );
}

export class DashboardChartErrorBoundary extends Component {
  constructor(props) { super(props); this.state = { hasError: false }; }
  static getDerivedStateFromError() { return { hasError: true }; }
  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" aria-live={this.props.ariaLive || "polite"} className="flex flex-col items-center justify-center h-64 bg-slate-50/50 rounded-xl border border-slate-100 p-6 text-center">
          <FileText className="h-8 w-8 text-slate-300 mb-2" />
          <p className="text-slate-500 text-sm font-medium">No chart data available</p>
          <p className="text-slate-500 text-xs mt-1">Data will populate automatically when available</p>
        </div>
      );
    }
    return this.props.children;
  }
}

export function DashboardChartCard({ title, children, className = "", action }) {
  return (
    <div className={`surface-hover card-shadow bg-white border border-slate-200 rounded-3xl p-4 sm:p-6 h-full flex flex-col min-w-0 ${className}`}>
      {/* Wraps so a header action (e.g. a period toggle) drops under the
          title on phones instead of pushing past the card. */}
      <div className="flex flex-wrap items-center justify-between mb-6 gap-3">
        <h2 className="flex min-w-0 items-center gap-2.5 text-base font-bold text-slate-900">
          <span aria-hidden="true" className="h-4 w-1 shrink-0 rounded-full bg-linear-to-b from-brand-500 to-brand-cyan" />
          <span className="truncate">{title}</span>
        </h2>
        {action}
      </div>
      <div className="flex-1 min-w-0 min-h-0">{children}</div>
    </div>
  );
}

export function DashboardEmptyPanel({ title, message, icon: Icon = FileText, ctaText, onCtaClick, steps = [] }) {
  return (
    <div className="flex flex-col items-center justify-center min-h-[220px] py-8 px-4 bg-slate-50/70 rounded-2xl border border-slate-200/80 text-center">
      <div className="h-12 w-12 rounded-2xl bg-slate-100 text-slate-500 flex items-center justify-center mb-3 shadow-xs">
        <Icon className="h-6 w-6 text-slate-500" />
      </div>
      {title && <p className="text-slate-800 text-base font-bold mb-1">{title}</p>}
      <p className="text-slate-500 text-xs font-normal max-w-xs leading-relaxed mb-4">{message}</p>
      {(ctaText || steps.length > 0) && (
        <div className="flex flex-wrap items-center justify-center gap-2">
          {ctaText && onCtaClick && (
            <button onClick={onCtaClick}
              className="inline-flex items-center gap-1.5 px-4 py-2 border border-brand-200 bg-white text-brand-700 hover:bg-brand-50 text-xs font-semibold rounded-xl transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 max-sm:min-h-11">
              {/* Outlined: the page header keeps the one primary action. */}
              {ctaText}
            </button>
          )}
          {steps.map((step) => {
            const StepIcon = step.icon;
            return (
              <button key={step.label} onClick={step.onClick}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 bg-white border border-slate-200 text-slate-600 hover:border-slate-300 hover:bg-slate-50 text-xs font-semibold rounded-xl transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2">
                {StepIcon && <StepIcon size={13} className="text-slate-500" />}
                {step.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// Flatten one record's nested objects into prefixed columns
// ({ address: { city } } -> address_city). Arrays are kept as JSON in one
// cell; Dates become ISO strings.
function flattenCsvRecord(obj, prefix = "") {
  const result = {};
  if (obj === null || typeof obj !== "object") {
    result[prefix || "value"] = obj;
    return result;
  }
  for (const [key, val] of Object.entries(obj)) {
    const k = prefix ? `${prefix}_${key}` : key;
    if (val instanceof Date) {
      result[k] = Number.isNaN(val.getTime()) ? "" : val.toISOString();
    } else if (val !== null && typeof val === "object" && !Array.isArray(val)) {
      Object.assign(result, flattenCsvRecord(val, k));
    } else {
      result[k] = Array.isArray(val) ? JSON.stringify(val) : val;
    }
  }
  return result;
}

const csvCell = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;

// Build CSV text: ONE header row, then one data row per record. `data` is
// a record or an array of records. `columns` (optional) is
// [{ key, label, value?(record) }] to choose and name the columns; without
// it every flattened key becomes a column, in first-seen order.
//
// BUG-08: this used to call `items.map(flatten)`, so Array.prototype.map
// passed each row's INDEX as flatten's `prefix` argument. Row 0 kept plain
// keys (0 is falsy) but row 1 became 1_id, 1_name..., row 2 2_id..., giving
// a staircase of index-prefixed columns instead of one row per record.
export function buildDashboardCsv(data, columns) {
  const items = Array.isArray(data) ? data : [data];
  if (items.length === 0) return "";
  if (columns && columns.length) {
    const header = columns.map((c) => csvCell(c.label ?? c.key)).join(",");
    const rows = items.map((item) =>
      columns.map((c) => csvCell(c.value ? c.value(item) : item?.[c.key])).join(","));
    return [header, ...rows].join("\r\n");
  }
  const flat = items.map((item) => flattenCsvRecord(item));
  const headers = [...new Set(flat.flatMap(Object.keys))];
  return [headers.map(csvCell).join(","), ...flat.map((row) => headers.map((h) => csvCell(row[h])).join(","))].join("\r\n");
}

export function exportDashboardToCsv(data, filename, columns) {
  assertExportsAllowed();
  const items = Array.isArray(data) ? data : [data];
  if (items.length === 0) return;
  // UTF-8 BOM so Excel reads non-ASCII names and currency symbols correctly.
  triggerDownload(new Blob(["﻿", buildDashboardCsv(items, columns)], { type: "text/csv;charset=utf-8" }), `${filename}.csv`);
}

export function exportDashboardToJson(data, filename) {
  assertExportsAllowed();
  triggerDownload(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), `${filename}.json`);
}

const FAVORITES_KEY = "zoiko_product_favorites";
const RECENT_KEY = "zoiko_product_recent";
const MAX_RECENT = 8;
const MAX_FAVORITES = 20;

function loadJson(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch { return fallback; }
}
function saveJson(key, data) { try { localStorage.setItem(key, JSON.stringify(data)); } catch {} }

export function useProductFavorites() {
  const [favorites, setFavorites] = useState(() => loadJson(FAVORITES_KEY, []));
  const toggle = useCallback((productId) => {
    setFavorites((prev) => {
      const next = prev.includes(productId) ? prev.filter((id) => id !== productId) : [...prev, productId].slice(-MAX_FAVORITES);
      saveJson(FAVORITES_KEY, next);
      return next;
    });
  }, []);
  const isFavorite = useCallback((productId) => favorites.includes(productId), [favorites]);
  return { favorites, toggle, isFavorite };
}

export function useRecentProducts() {
  const [recent, setRecent] = useState(() => loadJson(RECENT_KEY, []));
  const add = useCallback((product) => {
    setRecent((prev) => {
      const filtered = prev.filter((p) => p.id !== product.id);
      const next = [{ id: product.id, name: product.name, default_price: product.default_price, currency: product.currency, product_type: product.product_type }, ...filtered].slice(0, MAX_RECENT);
      saveJson(RECENT_KEY, next);
      return next;
    });
  }, []);
  const clear = useCallback(() => { setRecent([]); saveJson(RECENT_KEY, []); }, []);
  return { recent, add, clear };
}

const PRODUCT_TYPE_BADGE_COLORS = {
  service: "bg-blue-100 text-blue-700", good: "bg-emerald-100 text-emerald-700",
  subscription: "bg-brand-100 text-brand-700", usage: "bg-amber-100 text-amber-700",
  retainer: "bg-indigo-100 text-indigo-700", other: "bg-slate-100 text-slate-600",
};

const PRODUCT_TYPE_FILTER_OPTIONS = [
  { value: "service", label: "Service" },
  { value: "good", label: "Product" },
  { value: "subscription", label: "Subscription" },
  { value: "usage", label: "Usage-Based" },
  { value: "retainer", label: "Retainer" },
  { value: "other", label: "Other" },
];

// Product.default_price is the catalog selling price (PriceResolver's base
// price); original_price is only the optional list price before discount.
// Money arrives as strings, so a "0.00" original_price is truthy -- the old
// `original_price || default_price || 0` chain showed most products as 0.00
// and turned a missing price into 0.00 too. Returns null when no price is set.
function catalogPrice(product) {
  for (const value of [product?.default_price, product?.unit_price, product?.price]) {
    if (value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value))) return Number(value);
  }
  return null;
}

const sameCurrency = (a, b) => String(a || "").toUpperCase() === String(b || "").toUpperCase();
const quantityOf = (value) => (Number(value) > 0 ? Number(value) : 1);

function ProductText({ product, price, category, currencyChip }) {
  const badge = PRODUCT_TYPE_BADGE_COLORS[product.product_type] || PRODUCT_TYPE_BADGE_COLORS.other;
  const type = PRODUCT_TYPE_FILTER_OPTIONS.find((t) => t.value === product.product_type)?.label;
  return (
    <span className="block min-w-0 flex-1">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="min-w-0 break-words text-sm font-medium text-slate-800">{product.name || `Product #${product.id}`}</span>
        {type && product.product_type !== "other" && <span className={`rounded-full px-1.5 py-0.5 text-[11px] font-medium ${badge}`}>{type}</span>}
        {currencyChip && <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[11px] font-semibold text-amber-900">{currencyChip}</span>}
      </span>
      <span className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-slate-600">
        <span className="font-semibold text-slate-700">{price}</span>
        {product.code && <span>#{product.code}</span>}
        {category && <span>{category}</span>}
      </span>
    </span>
  );
}

function FavoriteButton({ product, favorite, onToggle }) {
  return (
    <button type="button" onClick={onToggle} aria-pressed={favorite} aria-label={`${favorite ? "Remove from" : "Add to"} favorites: ${product.name}`}
      className={`shrink-0 rounded-lg p-2 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${favorite ? "text-amber-500" : "text-slate-500 hover:text-amber-600"}`}>
      <Star size={16} fill={favorite ? "currentColor" : "none"} aria-hidden="true" />
    </button>
  );
}

/** One product to pick: tick it for later, or give a quantity and add it straight away. */
function PickRow({ rowRef, text, product, selected, quantity, onTick, onKeyDown, onQuantity, onAdd, busy, favorite, onToggleFavorite }) {
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 px-3 py-1.5 last:border-b-0 ${selected ? "bg-brand-50" : "hover:bg-slate-50"}`}>
      <label className="flex min-h-11 min-w-0 flex-1 basis-56 cursor-pointer items-center gap-3">
        <input ref={rowRef} type="checkbox" checked={selected} onChange={onTick} onKeyDown={onKeyDown}
          className="h-4 w-4 shrink-0 rounded border-slate-300 text-brand-600 focus:ring-2 focus:ring-brand/50" />
        {text}
      </label>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        <label className="flex items-center gap-1.5 text-xs text-slate-600">Qty
          <input type="number" min="0" step="any" value={quantity} aria-label={`Quantity for ${product.name}`} onChange={(e) => onQuantity(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (!selected) onTick(); } }}
            className="h-9 w-16 rounded-lg border border-slate-300 bg-white px-1.5 text-center text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-brand/50" />
        </label>
        {onAdd && (
          <button type="button" onClick={onAdd} disabled={busy} aria-label={`Add ${product.name}`}
            className="inline-flex h-9 items-center gap-1 rounded-lg border border-brand-200 bg-white px-3 text-sm font-semibold text-brand-700 hover:bg-brand-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:cursor-wait disabled:text-slate-600">
            <Plus size={14} aria-hidden="true" /> Add
          </button>
        )}
        {onToggleFavorite && <FavoriteButton product={product} favorite={favorite} onToggle={onToggleFavorite} />}
      </div>
    </li>
  );
}

/** One product to choose (a field that takes one product). */
function ChooseRow({ rowRef, text, onChoose, onKeyDown }) {
  return (
    <button ref={rowRef} type="button" role="option" aria-selected={false} onClick={onChoose} onKeyDown={onKeyDown}
      className="flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand/50">
      {text}
    </button>
  );
}

function FilterChips({ label, all, options, value, onChange }) {
  const chip = (on) => `shrink-0 rounded-full px-2.5 py-1.5 text-xs font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${on ? "bg-brand-100 text-brand-800" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`;
  return (
    <div role="group" aria-label={label} className="flex items-center gap-1.5 overflow-x-auto px-3 py-2 [scrollbar-width:none] sm:flex-wrap sm:overflow-visible">
      <button type="button" aria-pressed={!value} onClick={() => onChange("")} className={chip(!value)}>{all}</button>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(value === o.value ? "" : o.value)} className={chip(value === o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

const NO_PRODUCTS = { items: [], total: 0, page: 0, status: "idle" };
const pageOf = (data, page) => {
  const items = Array.isArray(data) ? data : data?.items || [];
  return { items, total: Number(data?.total ?? items.length), page, status: "ready" };
};

/* The product picker of invoices, quotes and contracts (multiSelect), and the "choose one product" field of the pricing
 * screens. mode "panel" is the same list inside the Add Products window. Items 359-361. */
export function ProductSelector({
  onSelect,
  onSelectionChange,
  onAddSelected,
  onQuickAdd,                       // adds one product straight away; without it the rows have no Add button
  fetchProducts,
  fetchProductById,
  fetchCategories,
  formatPrice: formatPriceProp,
  multiSelect = false,
  selectedProducts = [],
  invoiceCurrency = "",
  otherCurrencyNote = "The price is converted with the current exchange rate.",
  showCategoryFilter = true,
  showFavorites = true,
  showRecent = true,
  placeholder = "Search products to add...",
  mode = "dropdown",
  showTypeFilter = false,
  perPage = 20,
}) {
  const isPanel = mode === "panel";
  const [searchTerm, setSearchTerm] = useState("");
  const [found, setFound] = useState(NO_PRODUCTS);
  const [more, setMore] = useState("");                  // "" | "loading" | "failed"
  const [attempt, setAttempt] = useState(0);
  const [open, setOpen] = useState(isPanel);
  const [categories, setCategories] = useState([]);
  const [activeCategory, setActiveCategory] = useState("");
  const [activeType, setActiveType] = useState("");
  const [activeTab, setActiveTab] = useState("search");
  const [otherCurrencies, setOtherCurrencies] = useState(false);
  const [quantities, setQuantities] = useState({});
  const [pending, setPending] = useState(null);          // products in another currency, waiting for a yes
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const containerRef = useRef(null);
  const inputRef = useRef(null);
  const moreRef = useRef(null);
  const warningRef = useRef(null);
  const rowRefs = useRef([]);
  const focusNext = useRef(null);
  const asked = useRef(0);
  const resultsId = useId();
  const { favorites, toggle: toggleFavorite, isFavorite } = useProductFavorites();
  const { recent, add: addRecent } = useRecentProducts();

  // Callers pass these as inline functions, new on every render. Only what the person typed or chose may start a search:
  // before, each render of the page around the picker started it again and the answer never settled.
  const calls = useRef({});
  calls.current = { fetchProducts, fetchProductById, fetchCategories };
  const canFetchOne = Boolean(fetchProductById);

  useEffect(() => {
    if (!showCategoryFilter || !calls.current.fetchCategories) return undefined;
    let on = true;
    Promise.resolve(calls.current.fetchCategories({ per_page: 50 }))
      .then((data) => { if (on) setCategories((Array.isArray(data) ? data : data?.items || []).filter((c) => c.is_active !== false && c.name)); })
      .catch(() => {});
    return () => { on = false; };
  }, [showCategoryFilter]);

  const term = searchTerm.trim();
  const onlyCurrency = multiSelect && !otherCurrencies ? invoiceCurrency : "";
  const query = useMemo(() => ({
    per_page: perPage, is_active: true,
    ...(term ? { search_term: term } : {}), ...(activeCategory ? { category_id: activeCategory } : {}),
    ...(activeType ? { product_type: activeType } : {}), ...(onlyCurrency ? { currency: onlyCurrency } : {}),
  }), [perPage, term, activeCategory, activeType, onlyCurrency]);
  const wanted = open && Boolean(multiSelect || term || activeCategory || activeType);

  useEffect(() => {
    const id = ++asked.current;                          // an answer to an older question is thrown away
    setMore("");
    if (!wanted || !calls.current.fetchProducts) { setFound(NO_PRODUCTS); return undefined; }
    setFound((f) => ({ ...f, status: "loading" }));
    const timer = setTimeout(async () => {
      try {
        const data = await calls.current.fetchProducts({ ...query, page: 1 });
        if (asked.current === id) setFound(pageOf(data, 1));
      } catch {
        if (asked.current === id) setFound({ ...NO_PRODUCTS, status: "failed" });
      }
    }, 250);
    return () => { clearTimeout(timer); };
  }, [query, wanted, attempt]);
  useEffect(() => () => { asked.current += 1; }, []);

  const showMore = async () => {
    const id = asked.current;
    setMore("loading");
    try {
      const next = pageOf(await calls.current.fetchProducts({ ...query, page: found.page + 1 }), found.page + 1);
      if (asked.current !== id) return;
      const fresh = next.items.filter((p) => !found.items.some((q) => q.id === p.id));
      focusNext.current = found.items.length;
      setFound({ ...next, items: [...found.items, ...fresh], total: next.items.length ? next.total : found.items.length });
      setMore("");
    } catch {
      if (asked.current === id) setMore("failed");
    }
  };

  // The one-product field floats over the page, so a click elsewhere closes it. The picker is part of the page and stays
  // open until it is closed: closing it on a click would move the page under the pointer.
  useEffect(() => {
    if (multiSelect) return undefined;
    const outside = (e) => { if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [multiSelect]);

  const [favoriteProducts, setFavoriteProducts] = useState([]);
  useEffect(() => {
    if (!favorites.length || !showFavorites || !canFetchOne) { setFavoriteProducts([]); return undefined; }
    let on = true;
    Promise.all(favorites.map((id) => Promise.resolve(calls.current.fetchProductById(id)).catch(() => null)))
      .then((items) => { if (on) setFavoriteProducts(items.filter(Boolean)); });
    return () => { on = false; };
  }, [favorites, showFavorites, canFetchOne]);

  const isOther = useCallback((p) => Boolean(invoiceCurrency && p.currency && !sameCurrency(p.currency, invoiceCurrency)), [invoiceCurrency]);
  const list = useMemo(() => {
    if (activeTab === "search") return found.items;
    return (activeTab === "favorites" ? favoriteProducts : recent).filter((p) => !onlyCurrency || !isOther(p));
  }, [activeTab, found.items, favoriteProducts, recent, onlyCurrency, isOther]);
  useEffect(() => {
    rowRefs.current.length = list.length;
    if (focusNext.current !== null) { rowRefs.current[focusNext.current]?.focus(); focusNext.current = null; }
  }, [list]);
  useEffect(() => { if (pending) warningRef.current?.focus(); }, [pending]);

  const formatPrice = (p) => {
    if (formatPriceProp) return formatPriceProp(p);
    const price = catalogPrice(p);
    return price === null ? "—" : `${p.currency || invoiceCurrency} ${price.toFixed(2)}`;
  };

  // "Recent" keeps only a name and a price; read the whole product before it goes on a line.
  const isWhole = (p) => !canFetchOne || "is_active" in p || "description" in p;
  const whole = async (p) => {
    if (isWhole(p)) return p;
    const full = await Promise.resolve(calls.current.fetchProductById(p.id)).catch(() => null);
    return full ? { ...full, ...(p.quantity ? { quantity: p.quantity } : {}) } : p;
  };

  const chooseOne = (product) => {
    addRecent(product);
    setSearchTerm(""); setOpen(false);
    if (isWhole(product)) onSelect?.(product);
    else whole(product).then((p) => onSelect?.(p));
  };

  const isPicked = (p) => selectedProducts.some((s) => s.id === p.id);
  const quantityFor = (p) => quantities[p.id] ?? selectedProducts.find((s) => s.id === p.id)?.quantity ?? 1;
  const tick = (p) => {
    setNotice("");
    if (isPicked(p)) { onSelectionChange?.(selectedProducts.filter((s) => s.id !== p.id)); return; }
    addRecent(p);
    onSelectionChange?.([...selectedProducts, p]);
  };

  const add = async ({ products, single }) => {
    setPending(null); setBusy(true);
    try {
      const items = await Promise.all(products.map((p) => whole({ ...p, quantity: quantityOf(quantityFor(p)) })));
      setQuantities((q) => Object.fromEntries(Object.entries(q).filter(([id]) => !items.some((p) => String(p.id) === id))));
      if (single) {
        addRecent(items[0]);
        if (isPicked(items[0])) onSelectionChange?.(selectedProducts.filter((s) => s.id !== items[0].id));
        setNotice(`Adding ${items[0].quantity} × ${items[0].name}…`);
        const added = await onQuickAdd(items);          // the page says why when it could not
        setNotice(added === false ? `${items[0].name} could not be added. See the message on the page.` : `Added ${items[0].quantity} × ${items[0].name}.`);
      } else {
        setSearchTerm(""); setNotice("");
        if (!isPanel) setOpen(false);
        await onAddSelected?.(items);
      }
    } finally { setBusy(false); }
  };
  // Nothing in another currency is added without a yes.
  const askThenAdd = (request) => { setNotice(""); if (request.products.some(isOther)) setPending(request); else add(request); };

  const clearSearch = () => { setSearchTerm(""); inputRef.current?.focus(); };
  const focusRow = (i) => rowRefs.current[i]?.focus();
  const onRowKey = (i, enter) => (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); if (i + 1 < list.length) focusRow(i + 1); else moreRef.current?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); if (i) focusRow(i - 1); else inputRef.current?.focus(); }
    else if (e.key === "Enter" && enter) { e.preventDefault(); enter(); }
  };
  // Esc: first the question, then the words typed, then the list itself (in the window, the window).
  const onEscape = (e) => {
    if (e.key !== "Escape") return;
    if (pending) { e.preventDefault(); setPending(null); inputRef.current?.focus(); }
    else if (searchTerm) { e.preventDefault(); clearSearch(); }
    else if (!isPanel && open) { e.preventDefault(); inputRef.current?.focus(); setOpen(false); }
  };

  const text = (p) => (
    <ProductText product={p} price={formatPrice(p)} category={categories.find((c) => c.id === p.category_id)?.name}
      currencyChip={multiSelect && isOther(p) ? `Priced in ${p.currency}` : null} />
  );
  const rows = list.map((p, i) => (multiSelect ? (
    <PickRow key={p.id} rowRef={(el) => { rowRefs.current[i] = el; }} product={p} text={text(p)} selected={isPicked(p)} quantity={quantityFor(p)}
      onTick={() => tick(p)} onKeyDown={onRowKey(i, () => tick(p))} onQuantity={(q) => setQuantities((all) => ({ ...all, [p.id]: q }))}
      onAdd={onQuickAdd ? () => askThenAdd({ products: [p], single: true }) : null} busy={busy}
      favorite={isFavorite(p.id)} onToggleFavorite={showFavorites ? () => toggleFavorite(p.id) : null} />
  ) : (
    <ChooseRow key={p.id} rowRef={(el) => { rowRefs.current[i] = el; }} text={text(p)} onChoose={() => chooseOne(p)} onKeyDown={onRowKey(i)} />
  )));

  const say = "px-3 py-6 text-center text-sm text-slate-600";
  const link = "font-semibold text-brand-700 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50";
  const emptyText = () => {
    if (activeTab === "favorites") return "No favorite products yet. Star a product to keep it here.";
    if (activeTab === "recent") return "No recently used products.";
    if (!wanted) return "Type to search products or select a category above";
    if (found.status === "loading") return "Searching…";
    if (found.status === "failed") return <>The products could not be loaded. <button type="button" className={link} onClick={() => setAttempt((n) => n + 1)}>Try again</button></>;
    return (
      <>{term ? `No products match "${term}"` : "No products found"}{onlyCurrency ? ` in ${onlyCurrency}` : ""}.
        {onlyCurrency ? <> <button type="button" className={link} onClick={() => setOtherCurrencies(true)}>Show other currencies</button></> : null}</>
    );
  };
  const hasMore = activeTab === "search" && found.items.length > 0 && found.items.length < found.total;
  const others = pending ? pending.products.filter(isOther) : [];
  const small = "min-h-9 rounded-lg border border-slate-300 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-600 disabled:hover:bg-slate-100 disabled:cursor-not-allowed";
  const tab = (key, label, Icon) => (
    <button type="button" aria-pressed={activeTab === key} onClick={() => setActiveTab(key)}
      className={`flex items-center gap-1 rounded-full px-2.5 py-1.5 text-xs font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${activeTab === key ? "bg-brand-100 text-brand-800" : "text-slate-700 hover:bg-slate-100"}`}>
      <Icon size={12} aria-hidden="true" /> {label}
    </button>
  );

  const body = (
    <>
      <div className="border-b border-slate-100">
        {showCategoryFilter && categories.length > 0 && (
          <FilterChips label="Category" all="All Categories" value={activeCategory} options={categories.slice(0, 8).map((c) => ({ value: c.id, label: c.name }))}
            onChange={(v) => { setActiveCategory(v); setActiveTab("search"); }} />
        )}
        {showTypeFilter && (
          <FilterChips label="Type" all="All Types" value={activeType} options={PRODUCT_TYPE_FILTER_OPTIONS} onChange={(v) => { setActiveType(v); setActiveTab("search"); }} />
        )}
        {(((showFavorites || showRecent) && !searchTerm) || (multiSelect && invoiceCurrency)) && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5">
            {(showFavorites || showRecent) && !searchTerm && (
              <div role="group" aria-label="Show" className="flex items-center gap-1">
                {tab("search", "Browse", Search)}
                {showFavorites && tab("favorites", "Favorites", Star)}
                {showRecent && tab("recent", "Recent", Clock)}
              </div>
            )}
            {multiSelect && invoiceCurrency && (
              <label className="flex min-h-9 cursor-pointer items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" checked={otherCurrencies} onChange={(e) => setOtherCurrencies(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-2 focus:ring-brand/50" />
                Show other currencies
                <span className="text-xs text-slate-600">{otherCurrencies ? "(showing all)" : `(showing ${invoiceCurrency})`}</span>
              </label>
            )}
          </div>
        )}
      </div>

      {rows.length === 0 ? <div className={say} role={found.status === "failed" ? "alert" : undefined}>{emptyText()}</div> : multiSelect ? (
        <ul aria-label="Products" aria-busy={found.status === "loading"}>{rows}</ul>
      ) : (
        <div role="listbox" aria-label="Products" className="max-h-80 overflow-y-auto">{rows}</div>
      )}

      {hasMore && (
        <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 border-t border-slate-100 px-3 py-2 text-sm text-slate-600">
          <span>Showing {found.items.length} of {found.total}</span>
          <button ref={moreRef} type="button" onClick={showMore} disabled={more === "loading" || found.status === "loading"} className={small}
            onKeyDown={(e) => { if (e.key === "ArrowUp") { e.preventDefault(); focusRow(list.length - 1); } }}>
            {more === "loading" ? "Loading…" : "Show more"}
          </button>
          {more === "failed" && <span role="alert" className="text-red-700">More products could not be loaded. Try again.</span>}
        </div>
      )}

      {multiSelect && (
        <div data-testid="picker-bar" className={`sticky z-20 rounded-b-xl border-t border-slate-200 bg-white px-3 py-2 shadow-[0_-4px_12px_rgba(15,23,42,0.06)] ${isPanel ? "bottom-0" : "bottom-[var(--sticky-footer-h,0px)]"}`}>
          {pending ? (
            <div ref={warningRef} tabIndex={-1} role="alert" className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900 focus:outline-none">
              <AlertTriangle size={16} className="shrink-0" aria-hidden="true" />
              <span className="min-w-0 flex-1 basis-64">
                {others.length === 1 ? `${others[0].name} is priced in ${others[0].currency}, not ${invoiceCurrency}.` : `${others.length} products are not priced in ${invoiceCurrency}: ${others.map((p) => `${p.name} (${p.currency})`).join(", ")}.`} {otherCurrencyNote}
              </span>
              <button type="button" onClick={() => add(pending)} className="min-h-9 rounded-lg bg-brand-700 px-3 text-sm font-semibold text-white hover:bg-brand-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 focus-visible:ring-offset-2">Add anyway</button>
              <button type="button" onClick={() => setPending(null)} className={small}>Don't add</button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" onClick={() => askThenAdd({ products: selectedProducts, single: false })} disabled={selectedProducts.length === 0 || busy}
                className="inline-flex min-h-9 items-center rounded-lg bg-brand-700 px-3 text-sm font-semibold text-white transition-colors hover:bg-brand-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600">
                Add Selected ({selectedProducts.length})
              </button>
              <button type="button" onClick={() => onSelectionChange?.([])} disabled={selectedProducts.length === 0} className={small}>Clear Selection</button>
              <button type="button" disabled={list.length === 0} className={small}
                onClick={() => onSelectionChange?.([...selectedProducts, ...list.filter((p) => !isPicked(p))])}>
                Select All ({list.length})
              </button>
              <span role="status" className="min-w-0 break-words text-sm text-slate-600">{notice}</span>
              {!isPanel && <button type="button" onClick={() => setOpen(false)} className={`${small} sm:ml-auto`}>Close list</button>}
            </div>
          )}
        </div>
      )}
    </>
  );

  return (
    <div ref={containerRef} className="relative" onKeyDown={onEscape}>
      <div className={isPanel ? "sticky top-0 z-20 bg-white py-3" : ""}>
        <div className="relative">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" aria-hidden="true" />
          {/* type="text": a "search" box brings the browser's own × next to ours. */}
          <input ref={inputRef} type="text" role="searchbox" inputMode="search" enterKeyHint="search" autoComplete="off" value={searchTerm}
            onChange={(e) => { setSearchTerm(e.target.value); setOpen(true); setActiveTab("search"); }}
            onFocus={() => { if (!multiSelect) setOpen(true); }} onClick={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); if (open) focusRow(0); else setOpen(true); }
              else if (e.key === "Enter") {
                e.preventDefault();
                if (found.status === "ready" && list.length === 1) { if (multiSelect) tick(list[0]); else chooseOne(list[0]); }
              }
            }}
            placeholder={placeholder} aria-label="Search products by name, SKU or category" aria-controls={open ? resultsId : undefined}
            className="w-full rounded-xl border border-slate-300 bg-white py-2.5 pl-9 pr-11 text-sm text-slate-900 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-brand/50" />
          {searchTerm ? (
            <button type="button" onClick={clearSearch} aria-label="Clear search"
              className="absolute right-1 top-1/2 inline-flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
              <X size={16} aria-hidden="true" />
            </button>
          ) : null}
        </div>
      </div>
      {open && (
        <div id={resultsId} className={multiSelect ? "mt-2 rounded-xl border border-slate-200 bg-white" : "absolute z-20 mt-1 w-full overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg"}>
          {body}
        </div>
      )}
    </div>
  );
}

// Enterprise Bulk Product Selection (Workflow B). A dedicated "Add Products /
// Services" entry point, additional to — never a replacement for — the
// existing inline Quick Add search box (Workflow A). Reuses ProductSelector
// for all search/filter/pagination/pricing-adjacent logic rather than
// duplicating it; this component only supplies the modal chrome and owns the
// in-progress selection state so callers just need `onAddSelected`.
export function BulkProductPickerModal({
  open,
  onClose,
  fetchProducts,
  fetchCategories,
  onAddSelected,
  formatPrice,
  invoiceCurrency = "",
  otherCurrencyNote,
  title = "Add Products / Services",
}) {
  const [selectedProducts, setSelectedProducts] = useState([]);
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);

  // Focus management mirroring billing-ui's Modal: move focus into the
  // dialog (the catalog search box) on open, close on Escape, and restore
  // focus to the trigger on close. The overlay deliberately does NOT close
  // on click -- a stray click must not throw away an in-progress selection.
  useEffect(() => {
    if (!open) return undefined;
    const trigger = document.activeElement;
    const panel = dialogRef.current;
    const initial = panel?.querySelector('input[role="searchbox"]')
      || panel?.querySelector('input:not([disabled]), select:not([disabled]), button:not([disabled])');
    (initial || panel)?.focus();
    const onKey = (e) => {
      // Inner widgets (e.g. a result row closing its list) may consume Escape.
      if (e.key !== "Escape" || e.defaultPrevented) return;
      setSelectedProducts([]);
      onCloseRef.current?.();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (trigger && typeof trigger.focus === "function") trigger.focus();
    };
  }, [open]);

  if (!open) return null;

  const handleClose = () => { setSelectedProducts([]); onClose?.(); };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 sm:p-4">
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="bulk-product-picker-title" className="flex h-dvh w-full max-w-4xl flex-col bg-white shadow-2xl outline-none sm:h-[92dvh] sm:rounded-2xl">
        <div className="flex shrink-0 items-center justify-between gap-3 px-4 py-4 border-b sm:px-6 border-slate-100">
          <div>
            <h2 id="bulk-product-picker-title" className="text-lg font-bold text-slate-900">{title}</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Tick the products you need, or add one straight away. You can change every line afterwards.
            </p>
          </div>
          <button type="button" onClick={handleClose} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50" aria-label="Close">
            <X size={18} />
          </button>
        </div>
        {/* The whole window scrolls, with the search on top and the selection at the bottom always in view. */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-6">
          <ProductSelector
            mode="panel"
            multiSelect
            showTypeFilter
            showFavorites={false}
            showRecent={false}
            selectedProducts={selectedProducts}
            onSelectionChange={setSelectedProducts}
            onAddSelected={(items) => { onAddSelected?.(items); setSelectedProducts([]); onClose?.(); }}
            onQuickAdd={onAddSelected}
            otherCurrencyNote={otherCurrencyNote}
            fetchProducts={fetchProducts}
            fetchCategories={fetchCategories}
            formatPrice={formatPrice}
            invoiceCurrency={invoiceCurrency}
            placeholder="Search by name, SKU or category"
          />
        </div>
      </div>
    </div>
  );
}

export function useConfirmationDialog() {
  const resolverRef = useRef(null);
  const [options, setOptions] = useState(null);
  const [typedValue, setTypedValue] = useState("");
  const panelRef = useRef(null);
  const cancelButtonRef = useRef(null);
  const typedInputRef = useRef(null);
  const triggerRef = useRef(null);

  const confirm = useCallback((nextOptions) => new Promise((resolve) => {
    resolverRef.current = resolve;
    setTypedValue("");
    setOptions({
      title: "Confirm action",
      message: "Are you sure you want to continue?",
      confirmLabel: "Confirm",
      cancelLabel: "Cancel",
      tone: "danger",
      // When set, the Confirm button stays disabled until the user types
      // this exact value — reserved for the single highest-risk actions
      // (e.g. hard-deleting an organization) rather than every dialog.
      confirmationValue: undefined,
      ...nextOptions,
    });
  }), []);

  const close = useCallback((result) => {
    resolverRef.current?.(result);
    resolverRef.current = null;
    setOptions(null);
    setTypedValue("");
  }, []);

  const typedConfirmationRequired = Boolean(options?.confirmationValue);
  const canConfirm = !typedConfirmationRequired || typedValue === options.confirmationValue;

  // Focus management: capture the trigger, move focus into the dialog on
  // open (the typed-confirmation input when present, otherwise the Cancel
  // button — the safe action, not the destructive one), trap Tab within the
  // panel, close on Escape, and restore focus to the trigger on close.
  // Mirrors billing-ui.jsx's shared Modal so every dialog in the app behaves
  // consistently, without introducing a second modal implementation.
  useEffect(() => {
    if (!options) return;
    triggerRef.current = document.activeElement;
    const focusTarget = typedConfirmationRequired ? typedInputRef.current : cancelButtonRef.current;
    focusTarget?.focus();

    const onKey = (e) => {
      if (e.key === "Escape") {
        close(false);
        return;
      }
      if (e.key !== "Tab") return;
      const focusable = Array.from(
        panelRef.current?.querySelectorAll(
          'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
        ) || []
      ).filter((el) => el.offsetParent !== null);
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      if (triggerRef.current && typeof triggerRef.current.focus === "function") {
        triggerRef.current.focus();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [options, typedConfirmationRequired, close]);

  const ConfirmationDialog = options ? (
    // Phones: edge-to-edge bottom sheet (buttons already stack full width
    // below sm); from sm up the original centred card.
    <div className="fixed inset-0 z-[110] flex items-end justify-center bg-slate-900/50 sm:items-center sm:px-4" role="dialog" aria-modal="true" aria-labelledby="billing-confirm-title">
      <div ref={panelRef} className="w-full max-w-md rounded-t-2xl bg-white p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] shadow-2xl sm:rounded-2xl sm:p-6">
        <div className={`mb-4 flex h-11 w-11 items-center justify-center rounded-full ${options.tone === "danger" ? "bg-red-100 text-red-600" : "bg-brand-100 text-brand-600"}`}>
          <AlertCircle size={22} />
        </div>
        <h2 id="billing-confirm-title" className="text-lg font-bold text-slate-900">{options.title}</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">{options.message}</p>
        {typedConfirmationRequired && (
          <label className="mt-4 block">
            <span className="text-xs font-medium text-slate-500">
              Type <span className="font-mono font-semibold text-slate-700">{options.confirmationValue}</span> to confirm
            </span>
            <input
              ref={typedInputRef}
              type="text"
              value={typedValue}
              onChange={(e) => setTypedValue(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-red-400 focus:outline-none focus:ring-2 focus:ring-red-100"
            />
          </label>
        )}
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button ref={cancelButtonRef} type="button" onClick={() => close(false)}
            className="min-h-11 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 rounded-lg transition-colors sm:min-h-0">
            {options.cancelLabel}
          </button>
          <button type="button" onClick={() => close(true)} disabled={!canConfirm}
            className={`min-h-11 px-4 py-2 text-sm font-medium text-white rounded-lg transition-colors disabled:cursor-not-allowed disabled:opacity-40 sm:min-h-0 ${
              options.tone === "danger" ? "bg-red-600 hover:bg-red-700" : "bg-brand-600 hover:bg-brand-700"
            }`}>
            {options.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  ) : null;

  return { confirm, ConfirmationDialog };
}

const DATE_RANGE_OPTIONS = [
  { value: "all_time", label: "All Time" },
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "last_7_days", label: "Last 7 Days" },
  { value: "last_30_days", label: "Last 30 Days" },
  { value: "this_month", label: "This Month" },
  { value: "last_month", label: "Last Month" },
  { value: "this_quarter", label: "This Quarter" },
  { value: "this_year", label: "This Year" },
  { value: "custom", label: "Custom Range" },
];

export function DateRangeFilter({ value, onChange, customStart, customEnd, onCustomStartChange, onCustomEndChange, className = "" }) {
  const isCustom = value === "custom";
  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>
      <div className="relative">
        <Calendar size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
        <select value={value} onChange={(e) => onChange(e.target.value)}
          className="appearance-none rounded-lg border border-slate-200 bg-white pl-8 pr-8 py-2 text-xs font-medium text-slate-700 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100 cursor-pointer"
          aria-label="Date range">
          {DATE_RANGE_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
        </select>
        <ChevronDown size={14} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
      </div>
      {isCustom && (
        <>
          <DateInput compact value={customStart || ""} onChange={(e) => onCustomStartChange?.(e.target.value)}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100" aria-label="Start date" />
          <span className="text-xs text-slate-500">to</span>
          <DateInput compact value={customEnd || ""} onChange={(e) => onCustomEndChange?.(e.target.value)}
            className="rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand-100" aria-label="End date" />
        </>
      )}
    </div>
  );
}

export function useDateRange(defaultRange = "all_time") {
  const [range, setRange] = useState(defaultRange);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const value = useMemo(() => ({ range, customStart, customEnd }), [range, customStart, customEnd]);
  return { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd, dateRange: value };
}

export function ExportMenu({ onExportCSV, onExportJSON, onExportExcel, className = "" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const suppression = getExportSuppression();

  useEffect(() => {
    const handler = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const hasAny = onExportCSV || onExportJSON || onExportExcel;
  if (!hasAny) return null;

  return (
    <div className={`relative ${className}`} ref={ref}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        disabled={Boolean(suppression)}
        title={suppression ? `Exports disabled: ${suppression}` : undefined}
        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-600 border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors disabled:cursor-not-allowed disabled:opacity-50 max-sm:min-h-11"
        aria-label="Export data"
        aria-disabled={Boolean(suppression) || undefined}
      >
        <Download size={14} /> Export{suppression ? " (disabled)" : ""}
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-1 z-40 w-40 bg-white border border-slate-200 rounded-xl shadow-lg py-1 overflow-hidden">
          {onExportCSV && (
            <button type="button" onClick={() => { onExportCSV(); setOpen(false); }} className="w-full px-4 py-2 text-xs text-slate-700 hover:bg-slate-50 text-left flex items-center gap-2">
              <span className="w-5 h-5 rounded bg-emerald-100 text-emerald-700 flex items-center justify-center text-[10px] font-bold">CSV</span> CSV
            </button>
          )}
          {onExportJSON && (
            <button type="button" onClick={() => { onExportJSON(); setOpen(false); }} className="w-full px-4 py-2 text-xs text-slate-700 hover:bg-slate-50 text-left flex items-center gap-2">
              <span className="w-5 h-5 rounded bg-blue-100 text-blue-600 flex items-center justify-center text-[10px] font-bold">JSON</span> JSON
            </button>
          )}
          {onExportExcel && (
            <button type="button" onClick={() => { onExportExcel(); setOpen(false); }} className="w-full px-4 py-2 text-xs text-slate-700 hover:bg-slate-50 text-left flex items-center justify-center gap-2">
              <span className="w-5 h-5 rounded bg-green-100 text-green-600 flex items-center justify-center text-[10px] font-bold">XLS</span> Excel
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------- *
 * Entitlement / subscription limit UX — shared across every create flow
 * gated by a numeric entitlement (see service/api.js's
 * isEntitlementLimitError and backend/app/modules/commercial/
 * entitlement_enforcement.py's EntitlementLimitExceededException).
 * ---------------------------------------------------------------------- */

/**
 * Business-facing labels for an entitlement error's `entity` slug. Wired
 * today: "customer" (billing.customer.max), "invoice"
 * (billing.invoice.monthly_limit), "user" (plan seats) and "currency"
 * (currency.enabled.max). The rest are included so a future limit-gated
 * create flow needs no new frontend mapping, just a backend call site that
 * passes `entity=` to assert_within_limit.
 */
const ENTITLEMENT_ENTITY_LABELS = {
  customer: { singular: "Customer", plural: "Customers" },
  user: { singular: "Team Member", plural: "Team Members" },
  invoice: { singular: "Invoice", plural: "Invoices" },
  product: { singular: "Product", plural: "Products" },
  quotation: { singular: "Quotation", plural: "Quotations" },
  contract: { singular: "Contract", plural: "Contracts" },
  subscription: { singular: "Subscription", plural: "Subscriptions" },
  payment: { singular: "Payment", plural: "Payments" },
  payment_provider: { singular: "Payment Provider", plural: "Payment Providers" },
  currency: { singular: "Currency", plural: "Currencies" },
  webhook: { singular: "Webhook", plural: "Webhooks" },
  sandbox: { singular: "Sandbox", plural: "Sandboxes" },
};

/**
 * Resolves a display label for an entitlement error's `entity` slug.
 * `terminology` is the optional `{ singular, plural }` pair from
 * useTerminology() (utils/TerminologyContext) — the "customer" entity
 * specifically respects the org's configured synonym (Client/Patient/
 * Member/...) instead of always saying "Customer", matching how the rest
 * of the app already refers to it.
 */
export function getEntitlementEntityLabel(entity, { plural = false, terminology } = {}) {
  if (entity === "customer" && terminology?.singular) {
    return plural ? terminology.plural : terminology.singular;
  }
  const entry = ENTITLEMENT_ENTITY_LABELS[entity];
  if (!entry) return plural ? "Items" : "Item";
  return plural ? entry.plural : entry.singular;
}

/**
 * SubscriptionLimitReached — the reusable "your plan's limit is reached"
 * panel for a SUBSCRIPTION_LIMIT_REACHED entitlement error. Renders in
 * place of a raw 403/technical message wherever a limit-gated create flow
 * hits its plan cap; never displays the internal entitlement key
 * (e.g. "billing.customer.max") — only the resolved entity label, counts, and
 * plan name. Wording stays accurate even when existing usage is already
 * above the limit (pre-existing data from before a plan downgrade, a demo
 * org, etc.) — it never claims a remaining count in that case.
 *
 * `error` is the normalized error thrown by service/api.js's apiRequest:
 * `{ entity, currentUsage, limit, remaining, planName, message }` (see
 * isEntitlementLimitError). `onPrimaryAction`/`primaryActionLabel` are
 * opt-in — omit them when no real subscription-management route exists for
 * the current viewer rather than pointing at one that doesn't.
 */
export function SubscriptionLimitReached({ error, terminology, onClose, onPrimaryAction, primaryActionLabel }) {
  if (!error) return null;
  const entityPlural = getEntitlementEntityLabel(error.entity, { plural: true, terminology }).toLowerCase();
  const entitySingular = getEntitlementEntityLabel(error.entity, { plural: false, terminology });
  const hasCounts = typeof error.currentUsage === "number" && typeof error.limit === "number";
  const overLimit = hasCounts && error.currentUsage > error.limit;

  return (
    <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5" role="alert">
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
          <Lock size={20} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-bold text-slate-800">{entitySingular} Limit Reached</h3>
          <p className="mt-1 text-sm text-slate-600">
            {error.trial ? "Your free trial" : error.planName ? `Your ${error.planName} subscription` : "Your current subscription"}
            {hasCounts
              ? ` allows a maximum of ${error.limit} ${error.limit === 1 ? entitySingular.toLowerCase() : entityPlural}.`
              : ` has reached its ${entitySingular.toLowerCase()} limit.`}
          </p>
          {hasCounts && (
            <p className="mt-2 text-sm text-slate-600">
              {overLimit ? (
                <>
                  Current usage: <span className="font-semibold text-slate-800">{error.currentUsage}</span>.
                  {" "}Your organization is already above {error.trial ? "the free trial limit" : "the current plan limit"}, so additional {entityPlural} cannot be created.
                </>
              ) : (
                <>Current usage: <span className="font-semibold text-slate-800">{error.currentUsage} / {error.limit}</span></>
              )}
            </p>
          )}
          <p className="mt-2 text-sm text-slate-600">
            To add more {entityPlural}, {error.trial ? "activate a paid plan" : "upgrade your subscription"} or contact your administrator.
          </p>
          <div className="mt-4 flex items-center gap-3">
            {onPrimaryAction && (
              <button type="button" onClick={onPrimaryAction}
                className="px-4 py-2 text-sm font-medium bg-white border border-amber-300 text-amber-800 rounded-xl hover:bg-amber-100">
                {primaryActionLabel || "View Subscription"}
              </button>
            )}
            {onClose && (
              <button type="button" onClick={onClose} className="px-4 py-2 text-sm font-medium text-slate-600 hover:bg-white/70 rounded-xl">
                Close
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
