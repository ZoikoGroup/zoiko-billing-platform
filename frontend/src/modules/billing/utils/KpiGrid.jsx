import { useInRouterContext, useNavigate } from "react-router-dom";
import { getStoredUser } from "../../../api/client";
import { mayFollowLink } from "../../../config/roles";
import { KpiRing, KpiSparkline } from "../../../components/kpi-visuals";
import { ArrowUpRight, Check, TrendingDown, TrendingUp } from "lucide-react";

// KPI cards (look: `.kpi-card` in index.css) laid out in a full-width grid (no ragged last row
// for the counts pages use). A card is interactive when it has `to` (navigate)
// or `onClick` (e.g. filter the list below): it is then a keyboard-operable
// button whose accessible name is "Label: value[. tooltip]", lifts on hover,
// shows an arrow, and an `active` card shows it is the filter in use.
// Optional extras: `progress` (0-100 bar), `spark` (mini trend line), `trend`
// ({ value, direction }), `tooltip` (hover/focus bubble) and `period` ("Last 30 days", "All open invoices": what the
// figure covers, shown under the label). An abbreviated `value` (₹5.8K) needs `exact` (₹5,800.00): it is the hover text and
// what a screen reader says.

export const KPI_TONES = {
  brand: "var(--color-brand-600)",
  indigo: "var(--color-brand-600)", // beside the brand's own blue a second one only clashes (item 374)
  sky: "var(--color-brand-cyan-strong)",
  emerald: "var(--color-emerald-600)",
  amber: "var(--color-amber-600)",
  rose: "var(--color-rose-600)",
  violet: "var(--color-violet-600)",
  cyan: "var(--color-brand-cyan-strong)",
  orange: "var(--color-orange-600)",
  slate: "var(--color-slate-600)",
};

// Literal class names so Tailwind keeps them. Every count fills its rows.
const GRID_COLS = {
  1: "grid-cols-1",
  2: "grid-cols-1 sm:grid-cols-2",
  3: "grid-cols-1 sm:grid-cols-3",
  4: "grid-cols-2 xl:grid-cols-4",
  5: "grid-cols-2 md:grid-cols-5",
  6: "grid-cols-2 md:grid-cols-3 2xl:grid-cols-6",
  8: "grid-cols-2 xl:grid-cols-4",
};

export function KpiGrid({ children, count, className = "", label }) {
  const n = count ?? (Array.isArray(children) ? children.filter(Boolean).length : 1);
  return (
    <div role={label ? "group" : undefined} aria-label={label} className={`grid gap-3 sm:gap-4 ${GRID_COLS[n] || "grid-cols-2 lg:grid-cols-4"} ${className}`}>
      {children}
    </div>
  );
}

// A section heading over a KpiGrid.
export function KpiSection({ title, description, action, children }) {
  return (
    <section aria-label={title} className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
        <div>
          <h2 className="text-sm font-bold text-slate-900">{title}</h2>
          {description && <p className="text-xs text-slate-600">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

// Cards render outside a router in some bare tests/embeds: `to` then falls
// back to a full page load instead of crashing. Router presence never changes
// for a mounted card, so the conditional hook call is stable.
function useSafeNavigate() {
  const inRouter = useInRouterContext();
  // eslint-disable-next-line react-hooks/rules-of-hooks
  const navigate = inRouter ? useNavigate() : null;
  return navigate || ((to) => { window.location.assign(to); });
}

export function KpiCard({
  label, value, exact, hint, icon: Icon, tone = "slate", to, onClick, active, ariaLabel,
  tooltip, progress, spark, trend, valueClassName = "", testId, featured = false, period,
}) {
  const navigate = useSafeNavigate();
  const handle = onClick || (to && mayFollowLink(getStoredUser()?.role, to) ? () => navigate(to) : undefined);
  const interactive = Boolean(handle);
  const full = exact ?? (typeof value === "string" || typeof value === "number" ? String(value) : "");
  const pct = progress == null ? null : Math.max(0, Math.min(100, Number(progress) || 0));
  // A value that is itself the percentage draws a ring; otherwise `progress`
  // is a share of something else and draws a bar.
  const ring = pct != null && typeof value === "string" && value.trim().endsWith("%");
  const look = featured ? "kpi-solid" : spark || ring || pct == null ? "kpi-wash" : "kpi-edge";
  const accent = featured ? "var(--color-brand-200)" : KPI_TONES[tone] || KPI_TONES.slate;

  const interactiveProps = interactive ? {
    role: "button",
    tabIndex: 0,
    onClick: handle,
    onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handle(); } },
    "aria-label": ariaLabel || `${label}${period ? `, ${period}` : ""}: ${full}${tooltip ? `. ${tooltip}` : ""}`,
    "aria-pressed": active === undefined ? undefined : Boolean(active),
  } : {};

  return (
    <div className="group/tip relative min-w-0" data-testid={testId}>
      <div
        {...interactiveProps}
        style={{ "--kpi": accent }}
        className={`kpi-card group flex h-full min-h-[132px] flex-col p-4 text-left ${look} ${interactive ? "is-link" : ""} ${active ? "is-active" : ""}`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="kpi-label min-w-0 text-[11px] font-semibold uppercase leading-snug tracking-wider line-clamp-3 sm:line-clamp-2" title={label}>{label}</p>
            {period && <p className="kpi-sub mt-0.5 text-[11px] leading-snug" data-testid="kpi-period">{period}</p>}
          </div>
          {active ? (
            <span className="kpi-icon" title="Filter applied"><Check size={18} strokeWidth={2.5} /></span>
          ) : ring ? (
            <KpiRing percent={pct}>{Icon && <Icon size={16} />}</KpiRing>
          ) : Icon && (
            <span className="kpi-icon"><Icon size={18} /></span>
          )}
        </div>

        <div className="mt-1 flex items-end justify-between gap-2">
          <p className={`kpi-value min-w-0 text-lg font-extrabold leading-tight wrap-anywhere sm:truncate sm:text-2xl ${valueClassName}`} title={full || undefined}>
            {exact && typeof value === "string" && exact !== value ? <><span aria-hidden="true">{value}</span><span className="sr-only">{exact}</span></> : value}
          </p>
          {spark && <KpiSparkline data={spark} className="h-8 w-[84px] shrink-0 max-sm:hidden" />}
        </div>

        <div className="mt-auto pt-2">
          {pct != null && !ring && (
            <div className="mb-2 h-1.5 w-full overflow-hidden rounded-full" style={{ background: "color-mix(in srgb, var(--kpi) 15%, var(--saas-card, white))" }} aria-hidden="true">
              <div className="h-full rounded-full transition-all duration-500" style={{ width: `${pct}%`, background: "linear-gradient(90deg, var(--kpi), color-mix(in srgb, var(--kpi) 60%, white))" }} />
            </div>
          )}
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-1.5">
              {trend && trend.value != null && (
                <span className={`inline-flex shrink-0 items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[11px] font-semibold ${trend.direction === "down" ? "bg-rose-100 text-rose-700" : "bg-emerald-100 text-emerald-700"}`}>
                  {trend.direction === "down" ? <TrendingDown size={11} /> : <TrendingUp size={11} />}{trend.value}
                </span>
              )}
              {hint && <p className="kpi-sub min-w-0 text-xs wrap-anywhere sm:truncate" title={typeof hint === "string" ? hint : undefined}>{hint}</p>}
            </div>
            {interactive && (
              <ArrowUpRight aria-hidden="true" size={15} className="kpi-sub shrink-0 -translate-x-1 translate-y-1 opacity-0 transition-all duration-200 group-hover:translate-x-0 group-hover:translate-y-0 group-hover:opacity-100" />
            )}
          </div>
        </div>
      </div>
      {tooltip && (
        <span role="tooltip" className="pointer-events-none absolute bottom-full left-3 right-3 z-20 mb-2 rounded-lg bg-slate-900 px-2.5 py-1.5 text-[11px] leading-snug text-white opacity-0 shadow-lg transition-opacity duration-150 group-hover/tip:opacity-100 group-focus-within/tip:opacity-100">
          {tooltip}
        </span>
      )}
    </div>
  );
}

export function KpiCardSkeleton() {
  return (
    <div className="min-h-[132px] animate-pulse rounded-2xl border border-slate-200 bg-white p-4" aria-hidden="true">
      <div className="flex justify-between"><div className="h-3 w-20 rounded bg-slate-200" /><div className="h-9 w-9 rounded-xl bg-slate-200" /></div>
      <div className="mt-3 h-7 w-24 rounded bg-slate-200" />
      <div className="mt-5 h-3 w-32 rounded bg-slate-200" />
    </div>
  );
}
