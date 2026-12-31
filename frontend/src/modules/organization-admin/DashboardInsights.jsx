import DateInput from "../../components/DateInput";
import { useState, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell, XAxis, YAxis,
  CartesianGrid, Tooltip, Legend,
} from "recharts";
import {
  Activity, AlertCircle, RefreshCw, CalendarRange, Receipt, BadgeCheck, FileStack, Hourglass,
  LineChart as LineIcon, Wallet, PieChart as PieIcon, UserPlus, ChevronRight,
} from "lucide-react";
import { getOrganizationDashboardInsights } from "../../service/orgAdminService";
import { formatDisplayCurrency } from "../../utils/billing-helpers";
import useLatestRequest from "../billing/utils/useLatestRequest";
import { RANGE_PRESETS, DEFAULT_PRESET, resolvePreset, validateCustomRange } from "./dashboardRanges";
import { KPI_TONES, KpiCard, KpiCardSkeleton } from "./KpiCard";
import { parseInstant } from "../../utils/billing-helpers";

const LINE = "var(--saas-line, var(--color-slate-200))";
const GRID = "var(--saas-grid, var(--color-chart-grid))";
const INK = "var(--saas-ink, var(--color-slate-900))";
const INK_SOFT = "var(--saas-ink-soft, var(--color-slate-600))";
const INK_FAINT = "var(--saas-ink-faint, var(--color-slate-600))";
const STATUS_COLORS = {
  paid: "var(--color-emerald-600)", sent: "var(--color-chart-1)", partially_paid: "var(--color-chart-2)", overdue: "var(--color-red-600)", draft: "var(--color-status-muted)",
  cancelled: "var(--color-slate-500)", void: "var(--color-slate-500)", refunded: "var(--color-chart-4)", written_off: "var(--color-chart-5)",
};
const AXIS_TICK = { fontSize: 10.5, fill: INK_FAINT };
const TOOLTIP_PROPS = {
  contentStyle: { borderRadius: 10, border: `1px solid ${LINE}`, boxShadow: "0 10px 24px -12px rgba(15,23,42,0.25)", fontSize: 12, padding: "8px 10px" },
  labelStyle: { color: INK, fontWeight: 700, marginBottom: 4 },
  cursor: { stroke: "var(--color-slate-300)", strokeDasharray: "4 4" },
};

const Card = ({ title, subtitle, icon: Icon, tone = KPI_TONES.blue, action, children, testId, className = "" }) => (
  <section className={`rounded-2xl border bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-shadow hover:shadow-md ${className}`} style={{ borderColor: LINE }} data-testid={testId}>
    <div className="mb-4 flex items-start justify-between gap-3">
      <div className="flex items-center gap-3">
        {Icon && (
          <div className="tone-chip flex h-9 w-9 items-center justify-center rounded-lg" style={{ background: tone.soft, color: tone.from }}>
            <Icon className="h-4.5 w-4.5" strokeWidth={2.25} />
          </div>
        )}
        <div>
          <h3 className="text-[14px] font-bold" style={{ color: INK }}>{title}</h3>
          {subtitle && <p className="text-[11.5px]" style={{ color: INK_FAINT }}>{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
    {children}
  </section>
);

const Empty = ({ text, icon: Icon = Activity }) => (
  <div className="flex h-[230px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed text-xs" style={{ color: INK_FAINT, borderColor: LINE, background: "var(--saas-soft, var(--color-slate-50))" }}>
    <Icon className="h-5 w-5" />
    {text}
  </div>
);

const Skeleton = () => <div className="h-[230px] animate-pulse rounded-xl bg-slate-100" aria-hidden="true" />;

function timeAgo(iso) {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const min = Math.floor(diff / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const hrs = Math.floor(min / 60);
  if (hrs < 24) return `${hrs} h ago`;
  return (parseInstant(iso) || new Date(iso)).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const ENTITY_TONES = {
  invoice: KPI_TONES.blue, payment: KPI_TONES.emerald, refund: KPI_TONES.amber, customer: KPI_TONES.violet,
  subscription: KPI_TONES.indigo, creditnote: KPI_TONES.rose, credit_note: KPI_TONES.rose,
};
const ACTIVITY_PREVIEW = 5;
/** "BillingCustomer" is our name for it; people read "Customer". */
const entityWords = (type) => {
  const words = String(type || "").replace(/^Billing(?=[A-Z])/, "").replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return words ? words[0].toUpperCase() + words.slice(1) : "";
};

const entityTone = (t) => ENTITY_TONES[String(t || "").toLowerCase().replace(/\s+/g, "")] || KPI_TONES.cyan;

export default function DashboardInsights() {
  const navigate = useNavigate();
  const beginRequest = useLatestRequest();
  const [preset, setPreset] = useState(DEFAULT_PRESET);
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [applied, setApplied] = useState(() => resolvePreset(DEFAULT_PRESET));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showAllActivity, setShowAllActivity] = useState(false);
  const customError = preset === "custom" ? validateCustomRange(custom.from, custom.to) : null;

  const load = useCallback(async (range) => {
    const isCurrent = beginRequest();
    setLoading(true);
    setError(null);
    try {
      const res = await getOrganizationDashboardInsights(range);
      if (isCurrent()) setData(res);
    } catch (err) {
      if (isCurrent()) { setError(err?.detail || err?.message || "Failed to load dashboard insights"); setData(null); }
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [beginRequest]);

  useEffect(() => { load(applied); }, [applied, load]);

  const choose = (id) => {
    setPreset(id);
    if (id !== "custom") setApplied(resolvePreset(id));
  };
  const applyCustom = () => { if (!customError) setApplied({ date_from: custom.from, date_to: custom.to }); };

  const currency = data?.currency;
  const money = useCallback((v) => formatDisplayCurrency(v, currency), [currency]);
  const compact = useCallback((v) => {
    try { return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(v); } catch { return String(v); }
  }, []);

  const hasRevenue = useMemo(() => (data?.revenue_series || []).some((p) => p.revenue || p.collected), [data]);
  const hasPayments = useMemo(() => (data?.payment_series || []).some((p) => p.amount), [data]);
  const growth = data?.customer_growth || [];
  const hasGrowth = growth.some((p) => p.new_customers);
  const statusData = (data?.invoice_status || []).map((s) => ({ ...s, name: s.status.replace(/_/g, " ") }));
  const statusTotal = statusData.reduce((sum, s) => sum + (s.count || 0), 0);

  const k = data?.kpis;
  const collectedPct = k && Number(k.billed) > 0 ? Math.min(100, Math.round((Number(k.collected) / Number(k.billed)) * 100)) : null;
  const firstLoad = loading && !data;

  const periodKpis = [
    { label: "Billed in period", value: k ? money(k.billed) : "—", sub: "Invoices issued", icon: Receipt, tone: KPI_TONES.violet, path: "/billing/invoices" },
    { label: "Collected in period", value: k ? money(k.collected) : "—", sub: "Cleared payments", icon: BadgeCheck, tone: KPI_TONES.emerald, path: "/billing/payments",
      progress: collectedPct, progressLabel: "Collected of billed" },
    { label: "Invoices issued", value: k ? String(k.invoices_issued) : "—", sub: "In this period", icon: FileStack, tone: KPI_TONES.sky, path: "/billing/invoices" },
    { label: "Outstanding now", value: k ? money(k.outstanding) : "—", sub: k ? `${k.overdue_count} overdue` : "", icon: Hourglass, tone: KPI_TONES.blue, path: "/billing/invoices",
      badge: k?.overdue_count > 0 ? { text: "Overdue", alert: true } : null },
  ];

  return (
    <div className="mb-8 space-y-4" data-testid="dashboard-insights">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-bold tracking-tight" style={{ color: INK }}>Billing activity</h2>
          <p className="mt-0.5 text-[12px]" style={{ color: INK_FAINT }} data-testid="insights-range">
            {applied.date_from} to {applied.date_to}{data?.range?.granularity ? ` · by ${data.range.granularity}` : ""}
            {currency ? ` · ${currency}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-white p-1.5 shadow-sm" style={{ borderColor: LINE }}>
          <div className="relative">
            <CalendarRange className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2" style={{ color: INK_FAINT }} />
            <label className="sr-only" htmlFor="insights-range-select">Date range</label>
            <select id="insights-range-select" value={preset} onChange={(e) => choose(e.target.value)}
              className="cursor-pointer appearance-none rounded-lg bg-slate-50 py-1.5 pl-8 pr-7 text-xs font-semibold outline-none hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-blue-500" style={{ color: INK }}>
              {RANGE_PRESETS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
            <ChevronRight className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 rotate-90" style={{ color: INK_FAINT }} />
          </div>
          {preset === "custom" && (
            <>
              <DateInput compact aria-label="Start date" value={custom.from} max={custom.to || undefined}
                onChange={(e) => setCustom((c) => ({ ...c, from: e.target.value }))}
                className="rounded-lg border bg-white px-2 py-1 text-xs" style={{ borderColor: LINE }} />
              <DateInput compact aria-label="End date" value={custom.to} min={custom.from || undefined}
                onChange={(e) => setCustom((c) => ({ ...c, to: e.target.value }))}
                className="rounded-lg border bg-white px-2 py-1 text-xs" style={{ borderColor: LINE }} />
              <button type="button" onClick={applyCustom} disabled={Boolean(customError)}
                className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50">Apply</button>
            </>
          )}
          <button type="button" onClick={() => load(applied)} aria-label="Refresh billing activity"
            className="rounded-lg p-1.5 transition hover:bg-slate-100" style={{ color: INK_SOFT }}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
      </div>
      {preset === "custom" && customError && (custom.from || custom.to) && (
        <p role="alert" className="text-xs text-amber-700">{customError}</p>
      )}

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
          <AlertCircle size={14} /> {error}
          <button type="button" className="ml-auto font-semibold underline" onClick={() => load(applied)}>Retry</button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" data-testid="insights-kpis">
        {periodKpis.map((p) => (firstLoad ? <KpiCardSkeleton key={p.label} compact /> : (
          <KpiCard
            key={p.label}
            compact
            label={p.label}
            value={p.value}
            supporting={p.sub}
            icon={p.icon}
            tone={p.tone}
            badge={p.badge}
            progress={p.progress}
            progressLabel={p.progressLabel}
            onClick={() => navigate(p.path)}
          />
        )))}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Revenue" subtitle="Billed vs collected" icon={LineIcon} tone={KPI_TONES.blue} testId="chart-revenue">
          {firstLoad ? <Skeleton /> : !hasRevenue ? <Empty text="No invoices or payments in this period." icon={LineIcon} /> : (
            <ResponsiveContainer width="100%" height={240}>
              <AreaChart data={data.revenue_series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gBilled" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-chart-1)" stopOpacity={0.28} />
                    <stop offset="100%" stopColor="var(--color-chart-1)" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gCollected" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-emerald-600)" stopOpacity={0.28} />
                    <stop offset="100%" stopColor="var(--color-emerald-600)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
                <XAxis dataKey="period" tick={AXIS_TICK} tickLine={false} axisLine={false} interval="preserveStartEnd" />
                <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} tickFormatter={compact} width={48} />
                <Tooltip {...TOOLTIP_PROPS} formatter={(v, n) => [money(v), n]} />
                <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11.5, paddingTop: 6 }} />
                <Area type="monotone" dataKey="revenue" name="Billed" stroke="var(--color-chart-1)" strokeWidth={2.25} fill="url(#gBilled)" activeDot={{ r: 5 }} />
                <Area type="monotone" dataKey="collected" name="Collected" stroke="var(--color-emerald-600)" strokeWidth={2.25} fill="url(#gCollected)" activeDot={{ r: 5 }} />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Payments received" subtitle="Cleared payments over time" icon={Wallet} tone={KPI_TONES.emerald} testId="chart-payments">
          {firstLoad ? <Skeleton /> : !hasPayments ? <Empty text="No payments received in this period." icon={Wallet} /> : (
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={data.payment_series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gPayments" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-status-ready)" />
                    <stop offset="100%" stopColor="var(--color-emerald-600)" />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
                <XAxis dataKey="period" tick={AXIS_TICK} tickLine={false} axisLine={false} interval="preserveStartEnd" />
                <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} tickFormatter={compact} width={48} />
                <Tooltip {...TOOLTIP_PROPS} cursor={{ fill: "rgba(16,185,129,0.08)" }}
                  formatter={(v, n, p) => [`${money(v)} (${p.payload.count} payment${p.payload.count === 1 ? "" : "s"})`, "Received"]} />
                <Bar dataKey="amount" name="Received" fill="url(#gPayments)" radius={[6, 6, 0, 0]} maxBarSize={36} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Invoice status" subtitle="Invoices issued in this period" icon={PieIcon} tone={KPI_TONES.violet} testId="chart-status">
          {firstLoad ? <Skeleton /> : statusData.length === 0 ? <Empty text="No invoices issued in this period." icon={PieIcon} /> : (
            <div className="flex flex-col items-center gap-4 sm:flex-row">
              <div className="relative w-full sm:w-1/2">
                <ResponsiveContainer width="100%" height={220}>
                  <PieChart>
                    <Pie data={statusData} dataKey="count" nameKey="name" innerRadius={62} outerRadius={92} paddingAngle={2}
                      stroke="var(--saas-card, white)" strokeWidth={2}>
                      {statusData.map((s) => <Cell key={s.status} fill={STATUS_COLORS[s.status] || "var(--color-status-muted)"} />)}
                    </Pie>
                    <Tooltip {...TOOLTIP_PROPS} cursor={false} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-[22px] font-extrabold leading-none" style={{ color: INK }}>{statusTotal}</span>
                  <span className="mt-1 text-[10.5px] font-semibold uppercase tracking-wide" style={{ color: INK_FAINT }}>invoices</span>
                </div>
              </div>
              <ul className="w-full space-y-1.5 sm:w-1/2" aria-label="Invoice status breakdown">
                {statusData.map((s) => {
                  const pct = statusTotal ? Math.round((s.count / statusTotal) * 100) : 0;
                  const color = STATUS_COLORS[s.status] || "var(--color-status-muted)";
                  return (
                    <li key={s.status} className="flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs transition hover:bg-slate-50">
                      <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color }} />
                      <span className="flex-1 font-medium capitalize" style={{ color: INK_SOFT }}>{s.name}</span>
                      <span className="font-bold tabular-nums" style={{ color: INK }}>{s.count}</span>
                      <span className="w-9 text-right tabular-nums" style={{ color: INK_FAINT }}>{pct}%</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </Card>

        <Card title="Customer growth" subtitle="New customers and running total" icon={UserPlus} tone={KPI_TONES.indigo} testId="chart-growth">
          {firstLoad ? <Skeleton /> : !hasGrowth ? <Empty text="No new customers in this period." icon={UserPlus} /> : (
            <ResponsiveContainer width="100%" height={240}>
              <LineChart data={growth} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={GRID} vertical={false} />
                <XAxis dataKey="period" tick={AXIS_TICK} tickLine={false} axisLine={false} interval="preserveStartEnd" />
                <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} allowDecimals={false} width={32} />
                <Tooltip {...TOOLTIP_PROPS} />
                <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11.5, paddingTop: 6 }} />
                <Line type="monotone" dataKey="new_customers" name="New" stroke="var(--color-chart-2)" strokeWidth={2.25} dot={false} activeDot={{ r: 5 }} />
                <Line type="monotone" dataKey="total_customers" name="Total" stroke={INK} strokeWidth={2} strokeDasharray="5 4" dot={false} activeDot={{ r: 5 }} />
              </LineChart>
            </ResponsiveContainer>
          )}
        </Card>
      </div>

      <Card title="Recent activity" subtitle="Latest events recorded for your organization" icon={Activity} tone={KPI_TONES.cyan} testId="activity-feed">
        {firstLoad ? <Skeleton /> : !data?.activity?.length ? (
          <div className="flex items-center gap-2 py-6 text-xs" style={{ color: INK_FAINT }}><Activity size={14} /> No activity has been recorded yet.</div>
        ) : (
          <ul className="space-y-1">
            {(showAllActivity ? data.activity : data.activity.slice(0, ACTIVITY_PREVIEW)).map((e) => {
              const tone = entityTone(e.entity_type);
              return (
                <li key={e.id} className="flex items-start gap-3 rounded-xl px-3 py-2.5 text-sm transition hover:bg-slate-50 sm:items-center">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[10px] font-bold uppercase" style={{ background: tone.soft, color: tone.ink }} aria-hidden="true">
                    {entityWords(e.entity_type).slice(0, 2) || "•"}
                  </span>
                  {/* Phones: who and when go on their own line under the title. From sm up they sit on the right. */}
                  <div className="min-w-0 flex-1 sm:flex sm:items-center sm:gap-3">
                    <div className="min-w-0 sm:flex-1">
                      {e.href ? (
                        <button type="button" onClick={() => navigate(e.href)} title={e.title} className="block max-w-full break-words text-left font-semibold hover:underline sm:truncate" style={{ color: "var(--saas-link, var(--color-brand-700))" }}>{e.title}</button>
                      ) : <span title={e.title} className="block break-words font-semibold sm:truncate" style={{ color: INK }}>{e.title}</span>}
                      {e.entity_type && <p className="text-[11px]" style={{ color: INK_FAINT }}>{entityWords(e.entity_type)}</p>}
                    </div>
                    <p className="mt-0.5 break-words text-[11px] sm:mt-0 sm:max-w-[45%] sm:shrink-0 sm:text-right" style={{ color: INK_FAINT }}>
                      {e.actor ? `${e.actor} · ` : ""}<time dateTime={e.at} className="whitespace-nowrap">{timeAgo(e.at)}</time>
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {data?.activity?.length > ACTIVITY_PREVIEW && (
          <div className="mt-2 border-t pt-2 text-center" style={{ borderColor: LINE }}>
            <button type="button" onClick={() => setShowAllActivity((v) => !v)} aria-expanded={showAllActivity}
              className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:underline">
              {showAllActivity ? "Show less" : `View more (${data.activity.length - ACTIVITY_PREVIEW})`}
              <ChevronRight size={14} className={showAllActivity ? "-rotate-90" : "rotate-90"} />
            </button>
          </div>
        )}
      </Card>
    </div>
  );
}
