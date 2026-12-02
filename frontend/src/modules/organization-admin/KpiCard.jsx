import { ArrowUpRight, AlertCircle } from "lucide-react";

// Colour tones for KPI cards. Each card gets its own accent so the grid reads
// at a glance: `from`/`to` drive the accent bar and icon tile, `soft` tints
// the card, `ink` colours text on the soft background.
export const KPI_TONES = {
  rose:    { from: "#E11D48", to: "#FB7185", soft: "#FFF1F2", ink: "#BE123C", glow: "rgba(225,29,72,0.22)" },
  emerald: { from: "#059669", to: "#34D399", soft: "#ECFDF5", ink: "#047857", glow: "rgba(5,150,105,0.22)" },
  blue:    { from: "#2563EB", to: "#60A5FA", soft: "#EFF6FF", ink: "#1D4ED8", glow: "rgba(37,99,235,0.22)" },
  violet:  { from: "#7C3AED", to: "#A78BFA", soft: "#F5F3FF", ink: "#6D28D9", glow: "rgba(124,58,237,0.22)" },
  amber:   { from: "#D97706", to: "#FBBF24", soft: "#FFFBEB", ink: "#B45309", glow: "rgba(217,119,6,0.22)" },
  cyan:    { from: "#0891B2", to: "#22D3EE", soft: "#ECFEFF", ink: "#0E7490", glow: "rgba(8,145,178,0.22)" },
  indigo:  { from: "#4F46E5", to: "#818CF8", soft: "#EEF2FF", ink: "#4338CA", glow: "rgba(79,70,229,0.22)" },
  sky:     { from: "#0284C7", to: "#38BDF8", soft: "#F0F9FF", ink: "#0369A1", glow: "rgba(2,132,199,0.22)" },
};

const INK = "#0F172A";
const INK_SOFT = "#475569";
const LINE = "#E2E8F0";

export function KpiCard({ label, value, supporting, icon: Icon, tone = KPI_TONES.blue, badge, progress, progressLabel, onClick, compact = false }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`group relative flex w-full flex-col overflow-hidden rounded-2xl border bg-white text-left transition-all duration-200 ${
        onClick ? "cursor-pointer hover:-translate-y-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2" : ""
      } ${compact ? "p-4" : "p-5"}`}
      style={{
        borderColor: LINE,
        background: `linear-gradient(160deg, ${tone.soft} 0%, #FFFFFF 55%)`,
        boxShadow: "0 1px 2px rgba(15,23,42,0.04)",
        "--tw-ring-color": tone.from,
        "--kpi-glow": tone.glow,
      }}
      onMouseEnter={onClick ? (e) => { e.currentTarget.style.boxShadow = `0 14px 30px -14px ${tone.glow}, 0 1px 2px rgba(15,23,42,0.04)`; e.currentTarget.style.borderColor = tone.to; } : undefined}
      onMouseLeave={onClick ? (e) => { e.currentTarget.style.boxShadow = "0 1px 2px rgba(15,23,42,0.04)"; e.currentTarget.style.borderColor = LINE; } : undefined}
    >
      <span className="absolute inset-x-0 top-0 h-1" style={{ background: `linear-gradient(90deg, ${tone.from}, ${tone.to})` }} aria-hidden="true" />

      <div className={`flex items-start justify-between ${compact ? "mb-3" : "mb-4"}`}>
        {Icon && (
          <div
            className={`flex items-center justify-center text-white shadow-sm ${compact ? "h-9 w-9 rounded-lg" : "h-11 w-11 rounded-xl"}`}
            style={{ background: `linear-gradient(135deg, ${tone.from}, ${tone.to})`, boxShadow: `0 6px 14px -6px ${tone.glow}` }}
          >
            <Icon className={compact ? "h-4 w-4" : "h-5 w-5"} strokeWidth={2.25} />
          </div>
        )}
        <div className="flex items-center gap-2">
          {badge && (
            <span
              className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
              style={badge.alert ? { background: "#FEE2E2", color: "#B91C1C" } : { background: tone.soft, color: tone.ink }}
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
        <p className="mt-2 text-[12px] font-medium" style={{ color: tone.ink }}>{supporting}</p>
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
            <p className="mt-1 text-[10.5px] font-medium" style={{ color: "#94A3B8" }}>{progressLabel} &middot; {progress}%</p>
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
