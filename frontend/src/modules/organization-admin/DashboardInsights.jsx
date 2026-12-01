import { useState, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell, XAxis, YAxis,
  CartesianGrid, Tooltip, Legend,
} from "recharts";
import { Activity, AlertCircle, RefreshCw } from "lucide-react";
import { getOrganizationDashboardInsights } from "../../service/orgAdminService";
import { formatDisplayCurrency } from "../../utils/billing-helpers";
import useLatestRequest from "../billing/utils/useLatestRequest";
import { RANGE_PRESETS, DEFAULT_PRESET, resolvePreset, validateCustomRange } from "./dashboardRanges";

const LINE = "#E5E7EB";
const INK = "#0F172A";
const INK_FAINT = "#6B7280";
const STATUS_COLORS = {
  paid: "#059669", sent: "#2563EB", partially_paid: "#0EA5E9", overdue: "#DC2626", draft: "#94A3B8",
  cancelled: "#6B7280", void: "#6B7280", refunded: "#D97706", written_off: "#7C3AED",
};

const Card = ({ title, subtitle, children, testId }) => (
  <section className="rounded-xl border bg-white p-4 shadow-sm" style={{ borderColor: LINE }} data-testid={testId}>
    <h3 className="text-[13px] font-bold" style={{ color: INK }}>{title}</h3>
    {subtitle && <p className="mb-3 text-[11px]" style={{ color: INK_FAINT }}>{subtitle}</p>}
    {children}
  </section>
);

const Empty = ({ text }) => (
  <div className="flex h-48 items-center justify-center text-xs" style={{ color: INK_FAINT }}>{text}</div>
);

const Skeleton = () => <div className="h-56 animate-pulse rounded-lg bg-slate-100" aria-hidden="true" />;

function timeAgo(iso) {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const min = Math.floor(diff / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const hrs = Math.floor(min / 60);
  if (hrs < 24) return `${hrs} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export default function DashboardInsights() {
  const navigate = useNavigate();
  const beginRequest = useLatestRequest();
  const [preset, setPreset] = useState(DEFAULT_PRESET);
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [applied, setApplied] = useState(() => resolvePreset(DEFAULT_PRESET));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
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

  return (
    <div className="mb-8 space-y-4" data-testid="dashboard-insights">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-[14px] font-bold tracking-tight" style={{ color: INK }}>Billing activity</h2>
          <p className="text-[11px]" style={{ color: INK_FAINT }} data-testid="insights-range">
            {applied.date_from} to {applied.date_to}{data?.range?.granularity ? ` · by ${data.range.granularity}` : ""}
            {currency ? ` · ${currency}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="insights-range-select">Date range</label>
          <select id="insights-range-select" value={preset} onChange={(e) => choose(e.target.value)}
            className="rounded-lg border bg-white px-3 py-2 text-xs font-medium" style={{ borderColor: LINE, color: INK }}>
            {RANGE_PRESETS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select>
          {preset === "custom" && (
            <>
              <input type="date" aria-label="Start date" value={custom.from} max={custom.to || undefined}
                onChange={(e) => setCustom((c) => ({ ...c, from: e.target.value }))}
                className="rounded-lg border bg-white px-2 py-1.5 text-xs" style={{ borderColor: LINE }} />
              <input type="date" aria-label="End date" value={custom.to} min={custom.from || undefined}
                onChange={(e) => setCustom((c) => ({ ...c, to: e.target.value }))}
                className="rounded-lg border bg-white px-2 py-1.5 text-xs" style={{ borderColor: LINE }} />
              <button type="button" onClick={applyCustom} disabled={Boolean(customError)}
                className="rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">Apply</button>
            </>
          )}
          <button type="button" onClick={() => load(applied)} aria-label="Refresh billing activity"
            className="rounded-lg border bg-white p-2" style={{ borderColor: LINE }}><RefreshCw size={14} /></button>
        </div>
      </div>
      {preset === "custom" && customError && (custom.from || custom.to) && (
        <p role="alert" className="text-xs text-amber-700">{customError}</p>
      )}

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
          <AlertCircle size={14} /> {error}
          <button type="button" className="ml-auto underline" onClick={() => load(applied)}>Retry</button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="insights-kpis">
        {[
          ["Billed in period", data ? money(data.kpis.billed) : null, "Invoices issued"],
          ["Collected in period", data ? money(data.kpis.collected) : null, "Cleared payments"],
          ["Invoices issued", data ? String(data.kpis.invoices_issued) : null, "In this period"],
          ["Outstanding now", data ? money(data.kpis.outstanding) : null, data ? `${data.kpis.overdue_count} overdue` : ""],
        ].map(([label, value, sub]) => (
          <div key={label} className="rounded-xl border bg-white p-3" style={{ borderColor: LINE }}>
            <p className="text-[10.5px] font-semibold uppercase tracking-wide" style={{ color: INK_FAINT }}>{label}</p>
            {loading && !data ? <div className="mt-2 h-6 w-20 animate-pulse rounded bg-slate-100" /> : (
              <p className="mt-1 text-lg font-extrabold" style={{ color: INK }}>{value ?? "—"}</p>
            )}
            <p className="text-[10.5px]" style={{ color: INK_FAINT }}>{sub}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Revenue" subtitle="Billed vs collected" testId="chart-revenue">
          {loading && !data ? <Skeleton /> : !hasRevenue ? <Empty text="No invoices or payments in this period." /> : (
            <ResponsiveContainer width="100%" height={230}>
              <AreaChart data={data.revenue_series}>
                <CartesianGrid strokeDasharray="3 3" stroke={LINE} />
                <XAxis dataKey="period" tick={{ fontSize: 10 }} interval="preserveStartEnd" />
                <YAxis tick={{ fontSize: 10 }} tickFormatter={compact} width={48} />
                <Tooltip formatter={(v, n) => [money(v), n]} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Area type="monotone" dataKey="revenue" name="Billed" stroke="#2563EB" fill="#DBEAFE" />
                <Area type="monotone" dataKey="collected" name="Collected" stroke="#059669" fill="#D1FAE5" />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Payments received" subtitle="Cleared payments over time" testId="chart-payments">
          {loading && !data ? <Skeleton /> : !hasPayments ? <Empty text="No payments received in this period." /> : (
            <ResponsiveContainer width="100%" height={230}>
              <BarChart data={data.payment_series}>
                <CartesianGrid strokeDasharray="3 3" stroke={LINE} />
                <XAxis dataKey="period" tick={{ fontSize: 10 }} interval="preserveStartEnd" />
                <YAxis tick={{ fontSize: 10 }} tickFormatter={compact} width={48} />
                <Tooltip formatter={(v, n, p) => [`${money(v)} (${p.payload.count} payment${p.payload.count === 1 ? "" : "s"})`, "Received"]} />
                <Bar dataKey="amount" name="Received" fill="#059669" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Invoice status" subtitle="Invoices issued in this period" testId="chart-status">
          {loading && !data ? <Skeleton /> : statusData.length === 0 ? <Empty text="No invoices issued in this period." /> : (
            <ResponsiveContainer width="100%" height={230}>
              <PieChart>
                <Pie data={statusData} dataKey="count" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2}
                  label={({ name, value }) => `${name}: ${value}`}>
                  {statusData.map((s) => <Cell key={s.status} fill={STATUS_COLORS[s.status] || "#94A3B8"} />)}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Customer growth" subtitle="New customers and running total" testId="chart-growth">
          {loading && !data ? <Skeleton /> : !hasGrowth ? <Empty text="No new customers in this period." /> : (
            <ResponsiveContainer width="100%" height={230}>
              <LineChart data={growth}>
                <CartesianGrid strokeDasharray="3 3" stroke={LINE} />
                <XAxis dataKey="period" tick={{ fontSize: 10 }} interval="preserveStartEnd" />
                <YAxis tick={{ fontSize: 10 }} allowDecimals={false} width={32} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Line type="monotone" dataKey="new_customers" name="New" stroke="#6366F1" dot={false} />
                <Line type="monotone" dataKey="total_customers" name="Total" stroke="#0F172A" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          )}
        </Card>
      </div>

      <Card title="Recent activity" subtitle="Latest events recorded for your organization" testId="activity-feed">
        {loading && !data ? <Skeleton /> : !data?.activity?.length ? (
          <div className="flex items-center gap-2 py-6 text-xs" style={{ color: INK_FAINT }}><Activity size={14} /> No activity has been recorded yet.</div>
        ) : (
          <ul className="divide-y" style={{ borderColor: LINE }}>
            {data.activity.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                {e.href ? (
                  <button type="button" onClick={() => navigate(e.href)} className="text-left font-medium text-blue-700 hover:underline">{e.title}</button>
                ) : <span className="font-medium" style={{ color: INK }}>{e.title}</span>}
                <span className="shrink-0 text-[11px]" style={{ color: INK_FAINT }}>
                  {e.actor ? `${e.actor} · ` : ""}<time dateTime={e.at}>{timeAgo(e.at)}</time>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
