// Shared drawing pieces for every KPI card (the look itself is `.kpi-card` in
// index.css). Colours are passed as CSS colours through the `--kpi` variable.

const HUES = {
  brand: "var(--color-brand-600)", blue: "var(--color-brand-600)", indigo: "var(--color-brand-600)",
  sky: "var(--color-brand-cyan-strong)", cyan: "var(--color-brand-cyan-strong)", teal: "var(--color-accent-collections)",
  emerald: "var(--color-emerald-600)", green: "var(--color-green-600)", amber: "var(--color-amber-600)", orange: "var(--color-orange-600)",
  red: "var(--color-red-600)", rose: "var(--color-rose-600)", pink: "var(--color-pink-600)", purple: "var(--color-violet-600)",
  violet: "var(--color-violet-600)", slate: "var(--color-slate-600)", gray: "var(--color-slate-600)",
  "accent-payments": "var(--color-accent-payments)", "accent-refund": "var(--color-brand-cyan-strong)", "accent-writeoff": "var(--color-accent-writeoff)",
  "accent-invoicing": "var(--color-orange-600)", "accent-collections": "var(--color-accent-collections)", "accent-tax": "var(--color-accent-tax)",
};

/** The accent behind a Tailwind gradient such as "from-amber-500 to-orange-500". */
export function accentOf(gradient) {
  const from = /from-(?:\[(#[0-9a-fA-F]{3,8})\]|([a-z]+(?:-[a-z]+)?))/.exec(String(gradient || ""));
  return from?.[1] || HUES[from?.[2]] || HUES.brand;
}

/** 0–100 when a KPI value is a percentage in that range, otherwise null. */
export function percentOf(value) {
  const match = /^\s*(\d+(?:\.\d+)?)\s*%\s*$/.exec(typeof value === "string" ? value : "");
  const n = match ? Number(match[1]) : NaN;
  return n >= 0 && n <= 100 ? n : null;
}

/** A ring gauge around an icon. Decorative: the card always prints the number. */
export function KpiRing({ percent, children, size = 48 }) {
  const r = 20;
  const length = 2 * Math.PI * r;
  const filled = (Math.max(0, Math.min(100, percent)) / 100) * length;
  return (
    <span className="kpi-ring relative flex shrink-0 items-center justify-center" style={{ width: size, height: size, color: "var(--kpi)" }} aria-hidden="true">
      <svg viewBox="0 0 48 48" className="absolute inset-0 h-full w-full -rotate-90">
        <circle cx="24" cy="24" r={r} fill="none" stroke="currentColor" strokeOpacity="0.16" strokeWidth="4.5" />
        {filled > 0 && (
          <circle cx="24" cy="24" r={r} fill="none" stroke="currentColor" strokeWidth="4.5" strokeLinecap="round"
            strokeDasharray={`${filled} ${length}`} className="transition-[stroke-dasharray] duration-700" />
        )}
      </svg>
      {children}
    </span>
  );
}

/** A trend line with a soft fill; width follows the container. */
export function KpiSparkline({ data, className = "h-9 w-full" }) {
  const values = (data || []).map(Number).filter(Number.isFinite);
  if (values.length < 2) return null;
  const w = 120, h = 36, pad = 3;
  const min = Math.min(...values), range = Math.max(...values) - min || 1;
  const points = values.map((v, i) => [(i / (values.length - 1)) * w, pad + (1 - (v - min) / range) * (h - pad * 2)]);
  const line = points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className={className} style={{ color: "var(--kpi)" }} aria-hidden="true">
      <polygon points={`0,${h} ${line} ${w},${h}`} fill="currentColor" opacity="0.13" />
      <polyline points={line} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
