import { useState, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { TrendingUp, Info, BarChart3, RefreshCw, Target, Wallet, Gauge, CalendarRange, Percent, Activity } from "lucide-react";
import {
  ComposedChart, Line, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, ReferenceLine, ReferenceArea,
} from "recharts";
import { dashboardApi, subscriptionApi } from "../../../service/billingService";
import { extractArray } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { formatCurrency, formatCompactCurrency } from "../../../utils/locale";
import { DashboardHeader, DashboardEmptyPanel, DashboardChartCardSkeleton, ErrorState } from "../../../components/billing-shared";
import { downloadCSV, downloadExcel, downloadJSON } from "../../../utils/export-helpers";
import { KpiGrid, KpiCard, KpiSection, KpiCardSkeleton } from "../utils/KpiGrid";

const HORIZON = 6;          // default months projected
const HORIZONS = [3, 6, 12];
const MIN_HISTORY = 3;      // months of real activity needed before projecting

// Least-squares line through {x, y}; r2 says how well it fits (0..1).
export function linearFit(points) {
  const n = points.length;
  if (n === 0) return { slope: 0, intercept: 0, r2: 0 };
  if (n === 1) return { slope: 0, intercept: points[0].y, r2: 0 };
  let sx = 0, sy = 0, sxy = 0, sx2 = 0;
  points.forEach(({ x, y }) => { sx += x; sy += y; sxy += x * y; sx2 += x * x; });
  const denom = n * sx2 - sx * sx;
  if (denom === 0) return { slope: 0, intercept: sy / n, r2: 0 };
  const slope = (n * sxy - sx * sy) / denom;
  const intercept = (sy - slope * sx) / n;
  const mean = sy / n;
  let res = 0, tot = 0;
  points.forEach(({ x, y }) => { res += (y - (slope * x + intercept)) ** 2; tot += (y - mean) ** 2; });
  return { slope, intercept, r2: tot === 0 ? 0 : Math.max(0, 1 - res / tot) };
}

const monthKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
const parseKey = (key) => {
  const [y, m] = String(key || "").split("-").map(Number);
  return y && m ? new Date(y, m - 1, 1) : null;
};
const monthLabel = (d) => d.toLocaleDateString("en-US", { month: "short", year: "numeric" });

/**
 * History + projection from real data only.
 * - Billed and collected come from the canonical monthly series.
 * - MRR comes from the subscription service's month-end MRR (never derived
 *   from invoices).
 * - Leading months with no activity are ignored so a new account's empty
 *   months don't drag the line down. Fewer than MIN_HISTORY active months
 *   means no projection is shown at all.
 */
export function buildForecast(revenueSeries, mrrTrend, now = new Date(), horizon = HORIZON) {
  const mrrByKey = Object.fromEntries((mrrTrend || []).map((p) => [p.month, Number(p.mrr) || 0]));
  const history = (revenueSeries || []).map((r) => {
    const date = parseKey(r.key);
    return {
      key: r.key || r.period,
      label: date ? monthLabel(date) : (r.period || r.key || ""),
      date,
      billed: Number(r.revenue) || 0,
      collected: Number(r.collected) || 0,
      mrr: r.key in mrrByKey ? mrrByKey[r.key] : null,
    };
  });
  const firstActive = history.findIndex((m) => m.billed > 0 || m.collected > 0 || (m.mrr || 0) > 0);
  const active = firstActive === -1 ? [] : history.slice(firstActive);
  const enough = active.length >= MIN_HISTORY;

  const fit = (field) => linearFit(active.filter((m) => m[field] != null).map((m, i) => ({ x: i, y: m[field] })));
  const billedFit = fit("billed");
  const collectedFit = fit("collected");
  const mrrPoints = active.filter((m) => m.mrr != null);
  const mrrFit = linearFit(mrrPoints.map((m, i) => ({ x: i, y: m.mrr })));

  const lastDate = history.length && history[history.length - 1].date ? history[history.length - 1].date : new Date(now.getFullYear(), now.getMonth(), 1);
  const projection = [];
  if (enough) {
    for (let i = 1; i <= horizon; i++) {
      const date = new Date(lastDate.getFullYear(), lastDate.getMonth() + i, 1);
      const x = active.length - 1 + i;
      projection.push({
        key: monthKey(date),
        label: monthLabel(date),
        billed: Math.max(0, billedFit.slope * x + billedFit.intercept),
        collected: Math.max(0, collectedFit.slope * x + collectedFit.intercept),
        mrr: mrrPoints.length >= MIN_HISTORY ? Math.max(0, mrrFit.slope * (mrrPoints.length - 1 + i) + mrrFit.intercept) : null,
      });
    }
  }

  const totalBilled = active.reduce((s, m) => s + m.billed, 0);
  const totalCollected = active.reduce((s, m) => s + m.collected, 0);
  const avgBilled = active.length ? totalBilled / active.length : 0;
  const recent = active.slice(-3);
  return {
    history,
    active,
    projection,
    enough,
    projectedBilled: projection.reduce((s, m) => s + m.billed, 0),
    projectedCollected: projection.reduce((s, m) => s + m.collected, 0),
    recentAvgBilled: recent.length ? recent.reduce((s, m) => s + m.billed, 0) / recent.length : 0,
    monthlyTrendPct: avgBilled > 0 ? (billedFit.slope / avgBilled) * 100 : 0,
    collectionRate: totalBilled > 0 ? (totalCollected / totalBilled) * 100 : null,
    fit: billedFit.r2,
  };
}

const fitLabel = (r2) => (r2 >= 0.7 ? "Strong" : r2 >= 0.4 ? "Moderate" : "Weak");
const scrollTo = (id) => document.getElementById(id)?.scrollIntoView?.({ behavior: "smooth", block: "start" });

function Panel({ id, title, description, icon: Icon, action, children, className = "" }) {
  return (
    <section id={id} className={`group/panel min-w-0 scroll-mt-24 rounded-3xl border border-slate-200 bg-white shadow-[0_4px_20px_rgba(0,0,0,0.02)] transition-all duration-200 hover:border-slate-300 hover:shadow-[0_10px_30px_rgba(15,23,42,0.06)] ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4 sm:px-6">
        <div className="flex min-w-0 items-start gap-3">
          {Icon && (
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-50 text-slate-500 ring-1 ring-slate-100 transition-colors duration-200 group-hover/panel:bg-brand-50 group-hover/panel:text-brand-600 group-hover/panel:ring-brand-100">
              <Icon size={17} aria-hidden="true" />
            </span>
          )}
          <div className="min-w-0">
            <h3 className="text-base font-bold text-slate-800">{title}</h3>
            {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
          </div>
        </div>
        {action}
      </div>
      <div className="p-5 sm:p-6">{children}</div>
    </section>
  );
}

function ChartTip({ active, payload, label, currency }) {
  if (!active || !payload?.length) return null;
  const rows = payload.filter((p) => p.value != null);
  if (!rows.length) return null;
  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2.5 text-white shadow-xl">
      <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-400">{label}</p>
      {rows.map((p) => (
        <p key={p.dataKey} className="flex items-center justify-between gap-6 text-sm">
          <span className="flex items-center gap-2 text-slate-300">
            <span className={`h-2 w-2 rounded-full ${String(p.dataKey).includes("forecast") ? "ring-2 ring-white/30" : ""}`} style={{ background: p.color }} />{p.name}
          </span>
          <span className="font-semibold tabular-nums">{formatCurrency(p.value, currency)}</span>
        </p>
      ))}
    </div>
  );
}

export default function ForecastReport() {
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [revenueSeries, setRevenueSeries] = useState([]);
  const [reporting, setReporting] = useState(null);
  const [horizon, setHorizon] = useState(HORIZON);

  const fetchData = useCallback(async () => {
    setError(null);
    const [rev, rep] = await Promise.allSettled([dashboardApi.getMonthlyRevenue(12), subscriptionApi.getReporting()]);
    if (rev.status === "rejected") {
      setError(rev.reason?.message || "The revenue history could not be loaded.");
    } else {
      setRevenueSeries(extractArray(rev.value) || []);
      setReporting(rep.status === "fulfilled" ? rep.value : null);
      setLastUpdated(new Date());
    }
    setLoading(false);
  }, []);

  useEffect(() => { fetchData(); }, [fetchData]);

  const currency = reporting?.reporting_currency || baseCurrency;
  const model = useMemo(() => buildForecast(revenueSeries, reporting?.mrr_trend, new Date(), horizon), [revenueSeries, reporting, horizon]);

  const chartData = useMemo(() => {
    const rows = model.history.map((m) => ({ name: m.label, Billed: m.billed, Collected: m.collected, "Billed (forecast)": null, "Collected (forecast)": null }));
    if (model.projection.length && rows.length) {
      // Join the dashed forecast to the last actual point so the line is continuous.
      const last = rows[rows.length - 1];
      last["Billed (forecast)"] = last.Billed;
      last["Collected (forecast)"] = last.Collected;
    }
    model.projection.forEach((m) => rows.push({ name: m.label, Billed: null, Collected: null, "Billed (forecast)": m.billed, "Collected (forecast)": m.collected }));
    return rows;
  }, [model]);

  const mrrChart = useMemo(() => (reporting?.mrr_trend || []).map((p) => {
    const d = parseKey(p.month);
    return { name: d ? monthLabel(d) : p.month, MRR: Number(p.mrr) || 0 };
  }), [reporting]);

  const tableRows = useMemo(() => [
    ...model.history.map((m) => ({ ...m, type: "Actual" })),
    ...model.projection.map((m) => ({ ...m, type: "Forecast" })),
  ], [model]);

  const exportRows = () => tableRows.map((m) => [m.label, m.type, m.billed.toFixed(2), m.collected.toFixed(2), m.mrr == null ? "" : m.mrr.toFixed(2)]);
  const EXPORT_HEADERS = ["Month", "Type", "Billed", "Collected", "MRR"];
  const stamp = () => new Date().toISOString().slice(0, 10);

  const headerProps = {
    title: "Revenue Forecast",
    subtitle: "Projection based on your actual billing, collections and recurring revenue",
    icon: TrendingUp,
    iconGradient: "from-[var(--color-brand)] to-[var(--color-brand-700)]",
    crumbs: [{ label: "Billing", href: "/billing" }, { label: "Reports", href: "/billing/reports" }, { label: "Forecast" }],
    lastUpdated,
    refreshing,
    onRefresh: () => { setRefreshing(true); fetchData().finally(() => setRefreshing(false)); },
    onExportCSV: tableRows.length ? () => downloadCSV(exportRows(), EXPORT_HEADERS, `revenue-forecast-${stamp()}.csv`) : undefined,
    onExportExcel: tableRows.length ? () => downloadExcel(exportRows().map((r) => r.map((v, i) => (i >= 2 && v !== "" ? Number(v) : v))), EXPORT_HEADERS, `revenue-forecast-${stamp()}.xlsx`, "Forecast") : undefined,
    onExportJSON: tableRows.length ? () => downloadJSON({ currency, horizon_months: horizon, history: model.history, forecast: model.projection, method: "linear trend" }, `revenue-forecast-${stamp()}.json`) : undefined,
  };

  if (loading) {
    return (
      <div className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6" aria-label="Loading forecast">
        <DashboardHeader {...headerProps} />
        <KpiGrid count={4}>{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
        <DashboardChartCardSkeleton />
      </div>
    );
  }

  if (error) {
    return (
      <div className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
        <DashboardHeader {...headerProps} />
        <ErrorState title="Couldn't load the forecast" message={error} onRetry={fetchData} />
      </div>
    );
  }

  const mrrNow = reporting?.mrr != null ? Number(reporting.mrr) : null;
  const arrNow = reporting?.arr != null ? Number(reporting.arr) : (mrrNow != null ? mrrNow * 12 : null);
  const mrrStart = mrrChart.find((p) => p.MRR > 0)?.MRR;
  const mrrChange = mrrNow != null && mrrStart ? ((mrrNow - mrrStart) / mrrStart) * 100 : null;
  const signed = (v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
  const compact = (v) => formatCompactCurrency(v, currency);
  const lastActual = model.history[model.history.length - 1]?.label;
  const lastForecast = model.projection[model.projection.length - 1]?.label;
  const billedSpark = [...model.active.map((m) => m.billed), ...model.projection.map((m) => m.billed)];
  const collectedSpark = [...model.active.map((m) => m.collected), ...model.projection.map((m) => m.collected)];
  const expectedShare = model.enough && model.projectedBilled > 0 ? Math.min(100, (model.projectedCollected / model.projectedBilled) * 100) : null;
  const recentMonths = Math.min(3, model.active.length);

  const horizonControl = (
    <div role="radiogroup" aria-label="Forecast horizon" className="inline-flex items-center gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5 shadow-inner">
      {HORIZONS.map((h) => (
        <button key={h} type="button" role="radio" aria-checked={horizon === h} onClick={() => setHorizon(h)}
          className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-all duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${horizon === h ? "bg-white text-brand-700 shadow-sm ring-1 ring-brand-100" : "text-slate-500 hover:bg-white/70 hover:text-slate-800"}`}>
          {h} months
        </button>
      ))}
    </div>
  );

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
      <DashboardHeader {...headerProps} />

      <KpiSection title={`Next ${horizon} months`} description="Projected from the straight-line trend of your actual history" action={horizonControl}>
        <KpiGrid count={4}>
          <KpiCard label={`Projected billing (${horizon} mo)`} icon={Target} tone="indigo"
            value={model.enough ? compact(model.projectedBilled) : "—"} exact={model.enough ? formatCurrency(model.projectedBilled, currency) : undefined}
            hint={model.enough ? `${formatCurrency(model.projectedBilled / horizon, currency)} / month on average` : "Needs 3 months of billing history"}
            spark={model.enough ? billedSpark : null} onClick={() => scrollTo("forecast-chart")}
            tooltip="Sum of the projected monthly billing over the selected horizon." />
          <KpiCard label="Expected collections" icon={Wallet} tone="emerald"
            value={model.enough ? compact(model.projectedCollected) : "—"} exact={model.enough ? formatCurrency(model.projectedCollected, currency) : undefined}
            hint={expectedShare != null ? `${expectedShare.toFixed(0)}% of projected billing` : "Shown after 3 months of history"}
            progress={expectedShare} spark={model.enough ? collectedSpark : null} onClick={() => scrollTo("forecast-table")}
            tooltip="Projected cleared payments over the horizon, from the collections trend." />
          <KpiCard label="Billing trend" icon={TrendingUp} tone={model.enough && model.monthlyTrendPct < 0 ? "rose" : "sky"}
            value={model.enough ? `${signed(model.monthlyTrendPct)} / mo` : "—"}
            trend={model.enough && model.monthlyTrendPct !== 0 ? { value: model.monthlyTrendPct > 0 ? "Growing" : "Declining", direction: model.monthlyTrendPct > 0 ? "up" : "down" } : null}
            hint={model.enough ? `Recent average ${formatCurrency(model.recentAvgBilled, currency)} / month` : "Not enough history yet"}
            onClick={() => scrollTo("forecast-chart")} tooltip="Monthly change of the fitted billing line, relative to your average month." />
          <KpiCard label="Forecast reliability" icon={Gauge} tone={!model.enough ? "slate" : model.fit >= 0.7 ? "emerald" : model.fit >= 0.4 ? "amber" : "rose"}
            value={model.enough ? fitLabel(model.fit) : "—"}
            hint={model.enough ? `Trend explains ${Math.round(model.fit * 100)}% of month-to-month variation` : "Shown once there is enough history"}
            progress={model.enough ? model.fit * 100 : null} onClick={() => scrollTo("forecast-method")}
            tooltip="How closely past months follow a straight line (R²). Weak means treat the projection as a rough guide." />
        </KpiGrid>
      </KpiSection>

      <KpiSection title="Where you are today" description="The actual figures the projection starts from">
        <KpiGrid count={4}>
          <KpiCard label="Current MRR" icon={RefreshCw} tone="violet" value={mrrNow == null ? "—" : compact(mrrNow)} exact={mrrNow == null ? undefined : formatCurrency(mrrNow, currency)}
            hint={mrrNow == null ? "No subscription data" : "From active subscriptions"} spark={mrrChart.length > 1 ? mrrChart.map((p) => p.MRR) : null}
            trend={mrrChange != null && mrrChange !== 0 ? { value: `${signed(mrrChange)} / 12 mo`, direction: mrrChange > 0 ? "up" : "down" } : null}
            to="/billing/subscriptions/reports" tooltip="Monthly recurring revenue from subscriptions active today." />
          <KpiCard label="ARR" icon={CalendarRange} tone="cyan" value={arrNow == null ? "—" : compact(arrNow)} exact={arrNow == null ? undefined : formatCurrency(arrNow, currency)}
            hint="Annual run rate (MRR × 12)" to="/billing/subscriptions/reports" />
          <KpiCard label="Recent monthly billing" icon={Activity} tone="sky" value={model.active.length ? compact(model.recentAvgBilled) : "—"}
            exact={model.active.length ? formatCurrency(model.recentAvgBilled, currency) : undefined}
            hint={model.active.length ? `Average of the last ${recentMonths} month${recentMonths === 1 ? "" : "s"}` : "No billing yet"}
            to="/billing/reports" tooltip="Average billed per month over the most recent months. Opens the revenue report." />
          <KpiCard label="Historical collection rate" icon={Percent} tone="amber" value={model.collectionRate == null ? "—" : `${model.collectionRate.toFixed(1)}%`}
            hint="Collected ÷ billed since activity began" progress={model.collectionRate} to="/billing/payments?status=cleared"
            tooltip="Share of everything billed in the history shown that has been collected." />
        </KpiGrid>
      </KpiSection>

      {!model.active.length ? (
        <Panel icon={TrendingUp} title="Revenue forecast">
          <DashboardEmptyPanel icon={TrendingUp} title="No billing history yet"
            message="The forecast is built from the invoices you issue and the payments you collect. Issue your first invoice to start building history."
            ctaText="Create invoice" onCtaClick={() => navigate("/billing/invoices/create")} />
        </Panel>
      ) : (
        <div className="grid gap-6 xl:grid-cols-3">
          <Panel id="forecast-chart" icon={BarChart3} className="xl:col-span-2" title="Billed and collected: actual vs forecast"
            description={model.projection.length ? `Solid lines are actual months; dashed lines over the shaded area are the ${horizon}-month projection.` : "Actual months so far."}
            action={model.projection.length > 0 && (
              <span className="flex items-center gap-3 text-[11px] font-medium text-slate-500">
                <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded bg-slate-500" />Actual</span>
                <span className="flex items-center gap-1.5"><span className="w-4 border-t-2 border-dashed border-slate-500" />Projected</span>
              </span>
            )}>
            {!model.enough && (
              <p className="mb-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                <Info size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                Only {model.active.length} month{model.active.length === 1 ? "" : "s"} of activity so far. A projection appears after {MIN_HISTORY} months.
              </p>
            )}
            <ResponsiveContainer width="100%" height={340}>
              <ComposedChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 0 }}>
                <defs>
                  <linearGradient id="forecastBilledFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6366f1" stopOpacity={0.18} />
                    <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#64748b" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} />
                <YAxis tick={{ fontSize: 11, fill: "#64748b" }} tickLine={false} axisLine={false} width={64} tickFormatter={(v) => formatCompactCurrency(v, currency)} />
                <Tooltip content={<ChartTip currency={currency} />} cursor={{ stroke: "#cbd5e1", strokeDasharray: "4 4" }} />
                <Legend iconType="plainline" wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
                {model.projection.length > 0 && lastActual && lastForecast && (
                  <ReferenceArea x1={lastActual} x2={lastForecast} fill="#eef2ff" fillOpacity={0.7} strokeOpacity={0} />
                )}
                {model.projection.length > 0 && <ReferenceLine x={lastActual} stroke="#94a3b8" strokeDasharray="4 4" label={{ value: "Today", position: "insideTopRight", fontSize: 11, fill: "#64748b" }} />}
                <Area type="monotone" dataKey="Billed" stroke="#6366f1" strokeWidth={2.5} fill="url(#forecastBilledFill)" dot={false} activeDot={{ r: 4 }} />
                <Line type="monotone" dataKey="Collected" stroke="#10b981" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                {model.projection.length > 0 && <Line type="monotone" dataKey="Billed (forecast)" stroke="#6366f1" strokeWidth={2} strokeDasharray="6 4" dot={{ r: 2.5 }} activeDot={{ r: 4 }} />}
                {model.projection.length > 0 && <Line type="monotone" dataKey="Collected (forecast)" stroke="#10b981" strokeWidth={2} strokeDasharray="6 4" dot={{ r: 2.5 }} activeDot={{ r: 4 }} />}
              </ComposedChart>
            </ResponsiveContainer>
          </Panel>
          <Panel icon={RefreshCw} title="Monthly recurring revenue" description="Month-end MRR from your subscriptions.">
            {mrrChart.some((p) => p.MRR > 0) ? (
              <ResponsiveContainer width="100%" height={340}>
                <AreaChart data={mrrChart} margin={{ top: 8, right: 8, left: 4, bottom: 0 }}>
                  <defs>
                    <linearGradient id="forecastMrr" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                  <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#64748b" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} interval="preserveStartEnd" />
                  <YAxis tick={{ fontSize: 11, fill: "#64748b" }} tickLine={false} axisLine={false} width={60} tickFormatter={(v) => formatCompactCurrency(v, currency)} />
                  <Tooltip content={<ChartTip currency={currency} />} cursor={{ stroke: "#cbd5e1", strokeDasharray: "4 4" }} />
                  <Area type="monotone" dataKey="MRR" stroke="#8b5cf6" strokeWidth={2.5} fill="url(#forecastMrr)" activeDot={{ r: 4 }} />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <DashboardEmptyPanel icon={Wallet} title="No recurring revenue" message="MRR appears here once you have active subscriptions." />
            )}
          </Panel>
        </div>
      )}

      {tableRows.length > 0 && (
        <section id="forecast-table" className="scroll-mt-24 overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-[0_4px_20px_rgba(0,0,0,0.02)] transition-shadow duration-200 hover:shadow-[0_10px_30px_rgba(15,23,42,0.06)]">
          <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-slate-100 px-6 py-4">
            <h2 className="text-lg font-bold text-slate-800">Month by month</h2>
            <p className="text-xs text-slate-500">All amounts in {currency}{model.projection.length ? " · projected rows are shaded" : ""}</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50/80">
                <tr>
                  {["Month", "Billed", "Collected", "MRR", ""].map((h, i) => (
                    <th key={h || i} scope="col" className={`px-6 py-3 text-xs font-semibold uppercase tracking-wide text-slate-500 ${i === 0 ? "text-left" : "text-right"}`}>{h || <span className="sr-only">Type</span>}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {tableRows.map((m) => {
                  const forecast = m.type === "Forecast";
                  return (
                    <tr key={`${m.type}-${m.key}`} className={`transition-colors ${forecast ? "bg-indigo-50/40 hover:bg-indigo-50/80" : "hover:bg-slate-50/80"}`}>
                      <td className="whitespace-nowrap px-6 py-3 font-medium text-slate-800">{m.label}</td>
                      <td className={`px-6 py-3 text-right tabular-nums ${forecast ? "text-slate-600 italic" : "text-slate-900"}`}>{formatCurrency(m.billed, currency)}</td>
                      <td className={`px-6 py-3 text-right tabular-nums ${forecast ? "text-slate-600 italic" : "text-slate-900"}`}>{formatCurrency(m.collected, currency)}</td>
                      <td className={`px-6 py-3 text-right tabular-nums ${forecast ? "text-slate-600 italic" : "text-slate-900"}`}>{m.mrr == null ? "—" : formatCurrency(m.mrr, currency)}</td>
                      <td className="px-6 py-3 text-right">
                        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${forecast ? "bg-indigo-100 text-indigo-700 ring-1 ring-inset ring-indigo-200" : "bg-slate-100 text-slate-600"}`}>
                          {forecast && <TrendingUp size={11} aria-hidden="true" />}{m.type}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <p id="forecast-method" className="flex scroll-mt-24 items-start gap-2 rounded-2xl border border-slate-200 bg-slate-50/70 px-4 py-3 text-xs leading-relaxed text-slate-500">
        <Info size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
        Projections extend the straight-line trend of your actual monthly billing, collections and MRR. They don't include signed contracts,
        scheduled invoices or seasonality, so treat them as a guide rather than a commitment.
      </p>
    </div>
  );
}
