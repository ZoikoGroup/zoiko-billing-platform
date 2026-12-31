import { ArrowUpRight, AlertCircle } from "lucide-react";

// Colour tones for KPI cards. Each card gets its own accent so the grid reads
// at a glance: `from`/`to` drive the accent bar and icon tile, `soft` tints
// the card, `ink` colours text on the soft background.
const tone = (c) => ({
  from: c, to: `color-mix(in srgb, ${c} 60%, white)`, soft: `color-mix(in srgb, ${c} 10%, var(--saas-card, white))`,
  ink: `color-mix(in srgb, ${c} 62%, var(--ink-mix, black))`, glow: `color-mix(in srgb, ${c} 22%, transparent)`,
});
export const KPI_TONES = {
  rose: tone("var(--color-rose-600)"),
  emerald: tone("var(--color-emerald-600)"),
  blue: tone("var(--color-brand-600)"),
  violet: tone("var(--color-violet-600)"),
  amber: tone("var(--color-amber-600)"),
  cyan: tone("var(--color-brand-cyan-strong)"),
  indigo: tone("var(--color-brand-600)"), // a second blue beside the brand's own only clashes (item 374)
  sky: tone("var(--color-brand-cyan-strong)"),
};

const INK = "var(--saas-ink, var(--color-slate-900))";
const INK_SOFT = "var(--saas-ink-soft, var(--color-slate-600))";
const LINE = "var(--saas-line, var(--color-slate-200))";

export function KpiCard({ label, value, supporting, icon: Icon, tone = KPI_TONES.blue, badge, progress, progressLabel, onClick, compact = false }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`kpi-card group flex w-full flex-col text-left ${progress == null && compact ? "kpi-edge" : "kpi-wash"} ${onClick ? "is-link" : ""} ${compact ? "p-4" : "p-5"}`}
      style={{ "--kpi": tone.from }}
    >
      <div className={`flex items-start justify-between ${compact ? "mb-3" : "mb-4"}`}>
        {Icon && (
          <span className="kpi-icon">
            <Icon className={compact ? "h-4 w-4" : "h-5 w-5"} strokeWidth={2.25} />
          </span>
        )}
        <div className="flex items-center gap-2">
          {badge && (
            <span
              className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
              style={badge.alert ? { background: "var(--color-red-100)", color: "var(--color-red-700)" } : { background: tone.soft, color: tone.ink }}
            >
              {badge.alert && <AlertCircle className="h-3 w-3" />}
              {badge.text}
            </span>
          )}
          {onClick && (
            <span
              className="flex h-7 w-7 items-center justify-center rounded-full opacity-0 transition-all duration-200 group-hover:opacity-100 group-focus-visible:opacity-100"
              style={{ background: tone.soft, color: tone.ink }}
              aria-hidden="true"
            >
              <ArrowUpRight className="h-3.5 w-3.5" />
            </span>
          )}
        </div>
      </div>

      <p className="text-[12px] font-semibold uppercase tracking-wide" style={{ color: INK_SOFT }}>{label}</p>
      <p className={`mt-1.5 font-extrabold leading-none tracking-tight tabular-nums ${compact ? "text-[22px]" : "text-[28px]"}`} style={{ color: INK }}>
        {value}
      </p>
      {supporting && (
        <p className="mt-2 text-[12px] font-medium" style={{ color: INK_SOFT }}>{supporting}</p>
      )}

      {progress != null && (
        <div className="mt-3" title={progressLabel ? `${progressLabel}: ${progress}%` : undefined}>
          <div className="h-1.5 w-full overflow-hidden rounded-full" style={{ background: `${tone.from}1F` }}>
            <div
              className="h-full rounded-full transition-[width] duration-700"
              style={{ width: `${Math.min(100, Math.max(0, progress))}%`, background: `linear-gradient(90deg, ${tone.from}, ${tone.to})` }}
            />
          </div>
          {progressLabel && (
            <p className="mt-1 text-[10.5px] font-medium" style={{ color: "var(--saas-ink-faint, var(--color-slate-600))" }}>{progressLabel} &middot; {progress}%</p>
          )}
        </div>
      )}
    </Tag>
  );
}

export function KpiCardSkeleton({ compact = false }) {
  return (
    <div className={`animate-pulse rounded-2xl border bg-white ${compact ? "p-4" : "p-5"}`} style={{ borderColor: LINE }} aria-hidden="true">
      <div className={`${compact ? "mb-3 h-9 w-9 rounded-lg" : "mb-4 h-11 w-11 rounded-xl"} bg-slate-100`} />
      <div className="mb-2 h-3 w-24 rounded bg-slate-100" />
      <div className="h-7 w-20 rounded bg-slate-100" />
      <div className="mt-2 h-3 w-32 rounded bg-slate-100" />
    </div>
  );
}
