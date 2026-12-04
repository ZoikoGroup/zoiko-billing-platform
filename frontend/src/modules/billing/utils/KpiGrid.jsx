import { useInRouterContext, useNavigate } from "react-router-dom";
import { ArrowUpRight, Check, TrendingDown, TrendingUp } from "lucide-react";

// Light, tinted KPI cards laid out in a full-width grid (no ragged last row
// for the counts pages use). A card is interactive when it has `to` (navigate)
// or `onClick` (e.g. filter the list below): it is then a keyboard-operable
// button whose accessible name is "Label: value[. tooltip]", lifts on hover,
// shows an arrow, and an `active` card shows it is the filter in use.
// Optional extras: `progress` (0-100 bar), `spark` (mini trend line), `trend`
// ({ value, direction }) and `tooltip` (hover/focus bubble).

export const KPI_TONES = {
  indigo:  { bg: "bg-indigo-50/80",  border: "border-indigo-100",  hover: "hover:border-indigo-300 hover:shadow-indigo-100",   icon: "text-indigo-600 ring-indigo-100",   bar: "bg-indigo-500",  stroke: "#6366f1", glow: "bg-indigo-200/60",  ring: "ring-indigo-400" },
  sky:     { bg: "bg-sky-50/80",     border: "border-sky-100",     hover: "hover:border-sky-300 hover:shadow-sky-100",         icon: "text-sky-600 ring-sky-100",         bar: "bg-sky-500",     stroke: "#0ea5e9", glow: "bg-sky-200/60",     ring: "ring-sky-400" },
  emerald: { bg: "bg-emerald-50/80", border: "border-emerald-100", hover: "hover:border-emerald-300 hover:shadow-emerald-100", icon: "text-emerald-600 ring-emerald-100", bar: "bg-emerald-500", stroke: "#10b981", glow: "bg-emerald-200/60", ring: "ring-emerald-400" },
  amber:   { bg: "bg-amber-50/80",   border: "border-amber-100",   hover: "hover:border-amber-300 hover:shadow-amber-100",     icon: "text-amber-600 ring-amber-100",     bar: "bg-amber-500",   stroke: "#f59e0b", glow: "bg-amber-200/60",   ring: "ring-amber-400" },
  rose:    { bg: "bg-rose-50/80",    border: "border-rose-100",    hover: "hover:border-rose-300 hover:shadow-rose-100",       icon: "text-rose-600 ring-rose-100",       bar: "bg-rose-500",    stroke: "#f43f5e", glow: "bg-rose-200/60",    ring: "ring-rose-400" },
  violet:  { bg: "bg-violet-50/80",  border: "border-violet-100",  hover: "hover:border-violet-300 hover:shadow-violet-100",   icon: "text-violet-600 ring-violet-100",   bar: "bg-violet-500",  stroke: "#8b5cf6", glow: "bg-violet-200/60",  ring: "ring-violet-400" },
  cyan:    { bg: "bg-cyan-50/80",    border: "border-cyan-100",    hover: "hover:border-cyan-300 hover:shadow-cyan-100",       icon: "text-cyan-600 ring-cyan-100",       bar: "bg-cyan-500",    stroke: "#06b6d4", glow: "bg-cyan-200/60",    ring: "ring-cyan-400" },
  orange:  { bg: "bg-orange-50/80",  border: "border-orange-100",  hover: "hover:border-orange-300 hover:shadow-orange-100",   icon: "text-orange-600 ring-orange-100",   bar: "bg-orange-500",  stroke: "#f97316", glow: "bg-orange-200/60",  ring: "ring-orange-400" },
  slate:   { bg: "bg-slate-50",      border: "border-slate-200",   hover: "hover:border-slate-300 hover:shadow-slate-200",     icon: "text-slate-600 ring-slate-200",     bar: "bg-slate-500",   stroke: "#64748b", glow: "bg-slate-200/70",   ring: "ring-slate-400" },
};

// Literal class names so Tailwind keeps them. Every count fills its rows.
const GRID_COLS = {
  1: "grid-cols-1",
  2: "grid-cols-1 sm:grid-cols-2",
  3: "grid-cols-1 sm:grid-cols-3",
  4: "grid-cols-2 lg:grid-cols-4",
  5: "grid-cols-2 md:grid-cols-5",
  6: "grid-cols-2 md:grid-cols-3 2xl:grid-cols-6",
  8: "grid-cols-2 lg:grid-cols-4",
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
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          {description && <p className="text-xs text-slate-500">{description}</p>}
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

function Sparkline({ points, stroke }) {
  const vals = (points || []).map(Number).filter(Number.isFinite);
  if (vals.length < 2) return null;
  const max = Math.max(...vals), min = Math.min(...vals);
  const span = max - min || 1;
  const w = 84, h = 28;
  const coords = vals.map((v, i) => [(i / (vals.length - 1)) * w, h - 2 - ((v - min) / span) * (h - 4)]);
  const line = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${w} ${h}`} className="h-7 w-[84px] overflow-visible opacity-70 transition-opacity duration-200 group-hover:opacity-100">
      <polygon points={`0,${h} ${line} ${w},${h}`} fill={stroke} opacity="0.12" />
      <polyline points={line} fill="none" stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={coords[coords.length - 1][0]} cy={coords[coords.length - 1][1]} r="2.5" fill={stroke} />
    </svg>
  );
}

export function KpiCard({
  label, value, exact, hint, icon: Icon, tone = "slate", to, onClick, active, ariaLabel,
  tooltip, progress, spark, trend, valueClassName = "text-slate-900", testId,
}) {
  const navigate = useSafeNavigate();
  const t = KPI_TONES[tone] || KPI_TONES.slate;
  const handle = onClick || (to ? () => navigate(to) : undefined);
  const interactive = Boolean(handle);
  const full = exact ?? (typeof value === "string" || typeof value === "number" ? String(value) : "");
  const pct = progress == null ? null : Math.max(0, Math.min(100, Number(progress) || 0));

  const interactiveProps = interactive ? {
    role: "button",
    tabIndex: 0,
    onClick: handle,
    onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handle(); } },
    "aria-label": ariaLabel || `${label}: ${full}${tooltip ? `. ${tooltip}` : ""}`,
    "aria-pressed": active === undefined ? undefined : Boolean(active),
  } : {};

  return (
    <div className="group/tip relative min-w-0" data-testid={testId}>
      <div
        {...interactiveProps}
        className={`group relative flex h-full min-h-[132px] flex-col overflow-hidden rounded-2xl border p-4 text-left transition-all duration-200 ${t.bg} ${active ? `${t.border} ring-2 ${t.ring} shadow-md` : t.border} ${
          interactive ? `cursor-pointer hover:-translate-y-0.5 hover:shadow-lg ${t.hover} focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40` : "hover:shadow-sm"
        }`}
      >
        <span aria-hidden="true" className={`pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full blur-2xl transition-transform duration-300 group-hover:scale-150 ${t.glow}`} />
        <div className="relative flex items-start justify-between gap-3">
          <p className="min-w-0 truncate text-[11px] font-semibold uppercase tracking-wider text-slate-500" title={label}>{label}</p>
          {active ? (
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white shadow-sm ring-1 ${t.icon}`} title="Filter applied"><Check size={17} strokeWidth={2.5} /></span>
          ) : Icon && (
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white shadow-sm ring-1 transition-transform duration-200 group-hover:scale-110 group-hover:-rotate-3 ${t.icon}`}><Icon size={17} /></span>
          )}
        </div>

        <div className="relative mt-1 flex items-end justify-between gap-2">
          <p className={`min-w-0 truncate text-2xl font-bold tabular-nums tracking-tight ${valueClassName}`} title={full || undefined}>{value}</p>
          {spark && <Sparkline points={spark} stroke={t.stroke} />}
        </div>

        <div className="relative mt-auto pt-2">
          {pct != null && (
            <div className="mb-2 h-1.5 w-full overflow-hidden rounded-full bg-white/90 ring-1 ring-inset ring-black/[0.03]" aria-hidden="true">
              <div className={`h-full rounded-full ${t.bar} transition-all duration-500`} style={{ width: `${pct}%` }} />
            </div>
          )}
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-1.5">
              {trend && trend.value != null && (
                <span className={`inline-flex shrink-0 items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[11px] font-semibold ${trend.direction === "down" ? "bg-rose-100 text-rose-700" : "bg-emerald-100 text-emerald-700"}`}>
                  {trend.direction === "down" ? <TrendingDown size={11} /> : <TrendingUp size={11} />}{trend.value}
                </span>
              )}
              {hint && <p className="min-w-0 truncate text-xs text-slate-500" title={typeof hint === "string" ? hint : undefined}>{hint}</p>}
            </div>
            {interactive && (
              <ArrowUpRight aria-hidden="true" size={15} className="shrink-0 -translate-x-1 translate-y-1 text-slate-400 opacity-0 transition-all duration-200 group-hover:translate-x-0 group-hover:translate-y-0 group-hover:opacity-100" />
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
    <div className="min-h-[132px] animate-pulse rounded-2xl border border-slate-100 bg-slate-50 p-4" aria-hidden="true">
      <div className="flex justify-between"><div className="h-3 w-20 rounded bg-slate-200" /><div className="h-9 w-9 rounded-xl bg-slate-200" /></div>
      <div className="mt-3 h-7 w-24 rounded bg-slate-200" />
      <div className="mt-5 h-3 w-32 rounded bg-slate-200" />
    </div>
  );
}
