import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Users, Info, DollarSign, TrendingUp, TrendingDown, Percent, PackageSearch, Search, X, RefreshCw,
  ArrowUpRight, ChevronRight, Gauge, BarChart3, Scale, Table2,
} from "lucide-react";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from "recharts";
import HRPage from "../../../components/HRPage";
import { customerApi } from "../../../service/billingService";
import { useCurrency } from "../utils/CurrencyContext";
import { formatCurrency } from "../../../utils/locale";
import { ErrorState, ExportMenu, DateRangeFilter, useDateRange } from "../../../components/billing-shared";
import { downloadCSV, downloadExcel, downloadJSON } from "../../../utils/export-helpers";
import { DataTable } from "../../../components/billing-ui";
import { resolveDateRange } from "../utils/DateRangeContext";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";

// Definitions (backend metrics.BillingMetrics.profitability_by_customer):
//   Revenue       billed revenue: issued invoices (not draft/cancelled), tax included,
//                 the same figure as every other revenue KPI.
//   Net revenue   revenue excluding tax.
//   Cost          quantity x the product's cost price, for lines whose product has one.
//   Gross profit  net revenue of those costed lines - their cost.
//   Margin        gross profit / costed net revenue. A customer with no cost data
//                 shows "No cost data" -- never an estimated margin.
const HEADERS = ["Customer", "Status", "Invoices", "Revenue", "Net revenue", "Cost", "Gross profit", "Margin %", "Cost coverage %"];

export function marginLabel(c) {
  return c.margin_pct == null ? "No cost data" : `${Number(c.margin_pct).toFixed(1)}%`;
}

const marginTone = (m) => (m == null ? "bg-slate-100 text-slate-500 ring-slate-200"
  : m >= 50 ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
  : m >= 20 ? "bg-amber-50 text-amber-700 ring-amber-200"
  : "bg-red-50 text-red-700 ring-red-200");

const marginFill = (m) => (m == null ? "#cbd5e1" : m >= 50 ? "#10b981" : m >= 20 ? "#f59e0b" : "#ef4444");

function Panel({ title, subtitle, action, children, className = "", icon: Icon, sectionRef }) {
  return (
    <section ref={sectionRef} className={`group/panel scroll-mt-24 rounded-3xl border border-slate-200 bg-white p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-all duration-200 hover:border-slate-300 hover:shadow-lg hover:shadow-slate-200/60 max-sm:p-4 ${className}`}>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          {Icon && (
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-slate-50 text-slate-500 ring-1 ring-slate-100 transition-colors group-hover/panel:bg-brand-50 group-hover/panel:text-brand-600 group-hover/panel:ring-brand-100">
              <Icon size={16} />
            </span>
          )}
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

const COST_FILTERS = [
  { key: "all", label: "All" },
  { key: "costed", label: "With cost data" },
  { key: "uncosted", label: "Missing cost data" },
];

function ChartTip({ active, payload, label, money }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  return (
    <div className="min-w-[10rem] rounded-xl border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-xl shadow-slate-900/10 backdrop-blur">
      <p className="mb-1 font-semibold text-slate-800">{label}</p>
      <p className="text-slate-600">Revenue: <span className="font-semibold text-slate-900">{money(row.revenue)}</span></p>
      <p className="text-slate-600">Gross profit: <span className="font-semibold text-slate-900">{row.gross_profit == null ? "No cost data" : money(row.gross_profit)}</span></p>
      {row.margin_pct != null && <p className="text-slate-600">Margin: <span className="font-semibold text-slate-900">{Number(row.margin_pct).toFixed(1)}%</span></p>}
      <p className="mt-1 border-t border-slate-100 pt-1 text-[10px] text-slate-400">Click the bar to open the customer</p>
    </div>
  );
}

const SORTERS = {
  customer_name: (a, b) => String(a.customer_name).localeCompare(String(b.customer_name)),
  invoice_count: (a, b) => a.invoice_count - b.invoice_count,
  revenue: (a, b) => a.revenue - b.revenue,
  net_revenue: (a, b) => a.net_revenue - b.net_revenue,
  cost: (a, b) => (a.cost ?? -Infinity) - (b.cost ?? -Infinity),
  gross_profit: (a, b) => (a.gross_profit ?? -Infinity) - (b.gross_profit ?? -Infinity),
  margin_pct: (a, b) => (a.margin_pct ?? -Infinity) - (b.margin_pct ?? -Infinity),
  cost_coverage_pct: (a, b) => (a.cost_coverage_pct || 0) - (b.cost_coverage_pct || 0),
};

export default function CustomerProfitabilityReport() {
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange("all_time");
  const bounds = useMemo(() => (range === "all_time" ? {} : resolveDateRange(range, customStart, customEnd) || {}), [range, customStart, customEnd]);

  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [sortKey, setSortKey] = useState("revenue");
  const [sortDir, setSortDir] = useState("desc");
  const [costFilter, setCostFilter] = useState("all");
  const tableRef = useRef(null);
  const showInTable = (key, filter = "all") => {
    setSortKey(key); setSortDir("desc"); setCostFilter(filter);
    tableRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  };

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const data = await customerApi.getProfitability(bounds);
      setRows((Array.isArray(data) ? data : []).map((c) => ({
        ...c,
        customer_name: c.customer_name || `Customer #${c.customer_id}`,
        revenue: Number(c.revenue) || 0,
        net_revenue: Number(c.net_revenue) || 0,
        invoice_count: Number(c.invoice_count) || 0,
      })));
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load profitability");
    } finally {
      setLoading(false);
    }
  }, [bounds]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const money = (v) => formatCurrency(Number(v) || 0, baseCurrency);

  const kpis = useMemo(() => {
    const costed = rows.filter((c) => c.margin_pct != null);
    const totalRevenue = rows.reduce((s, c) => s + c.revenue, 0);
    const netRevenue = rows.reduce((s, c) => s + c.net_revenue, 0);
    const costedRevenue = costed.reduce((s, c) => s + (Number(c.costed_revenue) || 0), 0);
    const grossProfit = costed.reduce((s, c) => s + (Number(c.gross_profit) || 0), 0);
    const byProfit = [...costed].sort((a, b) => b.gross_profit - a.gross_profit);
    const byMargin = [...costed].sort((a, b) => b.margin_pct - a.margin_pct);
    return {
      totalRevenue, netRevenue, grossProfit,
      overallMargin: costedRevenue > 0 ? (grossProfit / costedRevenue) * 100 : null,
      coverage: netRevenue > 0 ? (costedRevenue / netRevenue) * 100 : 0,
      costedCount: costed.length,
      uncostedCount: rows.length - costed.length,
      mostProfitable: byProfit[0] || null,
      leaders: byMargin.slice(0, 3),
      laggards: byMargin.length > 3 ? byMargin.slice(-3).reverse() : [],
    };
  }, [rows]);

  const anyCost = kpis.costedCount > 0;
  const chartData = useMemo(() => [...rows].sort((a, b) => b.revenue - a.revenue).slice(0, 10), [rows]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    const byCost = costFilter === "costed" ? rows.filter((c) => c.margin_pct != null)
      : costFilter === "uncosted" ? rows.filter((c) => c.margin_pct == null) : rows;
    const list = q ? byCost.filter((c) => c.customer_name.toLowerCase().includes(q)) : byCost;
    const fn = SORTERS[sortKey] || SORTERS.revenue;
    return [...list].sort((a, b) => (sortDir === "asc" ? fn(a, b) : fn(b, a)));
  }, [rows, search, sortKey, sortDir, costFilter]);

  const onSort = (key) => {
    if (key === sortKey) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSortKey(key); setSortDir(key === "customer_name" ? "asc" : "desc"); }
  };

  // Cost-based columns only appear once some customer has cost data: until
  // then they would be a column of dashes on every row.
  const columns = [
    { key: "customer_name", label: "Customer", sortable: true, mobileRole: "title", render: (c) => (
      <span className="flex min-w-0 items-center gap-2">
        <span className="truncate font-medium text-slate-900">{c.customer_name}</span>
        {c.customer_status && c.customer_status !== "active" && <span className="shrink-0 text-xs text-slate-400">({c.customer_status})</span>}
      </span>
    ) },
    { key: "invoice_count", label: "Invoices", numeric: true, sortable: true, render: (c) => <span className="text-slate-600">{c.invoice_count}</span> },
    { key: "revenue", label: "Revenue", numeric: true, sortable: true, mobileRole: "amount", render: (c) => <span className="font-semibold text-slate-900">{money(c.revenue)}</span> },
    { key: "net_revenue", label: "Net revenue", numeric: true, sortable: true, render: (c) => money(c.net_revenue) },
    ...(anyCost ? [
      { key: "cost", label: "Cost", numeric: true, sortable: true, render: (c) => (c.cost == null ? <span className="text-slate-400">—</span> : money(c.cost)) },
      { key: "gross_profit", label: "Gross profit", numeric: true, sortable: true, render: (c) => (c.gross_profit == null ? <span className="text-slate-400">—</span>
        : <span className={c.gross_profit < 0 ? "font-medium text-red-600" : "font-medium text-emerald-700"}>{money(c.gross_profit)}</span>) },
      { key: "cost_coverage_pct", label: "Cost data", numeric: true, sortable: true, render: (c) => (
        <span className="inline-flex items-center gap-2" title={`${Number(c.cost_coverage_pct) || 0}% of net revenue comes from products with a cost price`}>
          <span className="h-1.5 w-14 overflow-hidden rounded-full bg-slate-100"><span className="block h-full rounded-full bg-sky-400" style={{ width: `${Math.min(100, Number(c.cost_coverage_pct) || 0)}%` }} /></span>
          <span className="w-9 text-right text-xs tabular-nums text-slate-500">{Math.round(Number(c.cost_coverage_pct) || 0)}%</span>
        </span>
      ) },
    ] : []),
    { key: "margin_pct", label: "Margin", numeric: true, sortable: true, mobileRole: "badge", render: (c) => (
      <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${marginTone(c.margin_pct)}`}
        title={c.margin_pct == null ? "No product on these invoices has a cost price" : `${c.cost_coverage_pct}% of net revenue has cost data`}>
        {marginLabel(c)}
      </span>
    ) },
  ];

  const exportRows = (raw) => visible.map((c) => [
    c.customer_name, c.customer_status || "", c.invoice_count,
    raw ? c.revenue : c.revenue.toFixed(2), raw ? c.net_revenue : c.net_revenue.toFixed(2),
    c.cost == null ? "" : (raw ? c.cost : Number(c.cost).toFixed(2)),
    c.gross_profit == null ? "" : (raw ? c.gross_profit : Number(c.gross_profit).toFixed(2)),
    c.margin_pct == null ? "" : c.margin_pct, c.cost_coverage_pct,
  ]);
  const stamp = new Date().toISOString().slice(0, 10);

  const rankList = (items, tone, accent) => (
    <ul className="space-y-1">
      {items.map((c, i) => (
        <li key={c.customer_id}>
          <Link to={`/billing/customers/${c.customer_id}`} className="group flex items-center gap-3 rounded-xl px-2 py-2 transition-all duration-150 hover:bg-slate-50 hover:pl-3">
            <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${accent}`}>{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm text-slate-700 group-hover:text-brand-600">{c.customer_name}</span>
              <span className="mt-1 block h-1 w-full max-w-[9rem] overflow-hidden rounded-full bg-slate-100">
                <span className="block h-full rounded-full transition-all duration-500" style={{ width: `${Math.max(2, Math.min(100, Math.abs(Number(c.margin_pct) || 0)))}%`, background: marginFill(c.margin_pct) }} />
              </span>
            </span>
            <span className="text-xs tabular-nums text-slate-400">{money(c.gross_profit)}</span>
            <span className={`w-16 rounded-full px-2 py-0.5 text-center text-xs font-semibold ring-1 ${tone(c.margin_pct)}`}>{Number(c.margin_pct).toFixed(1)}%</span>
            <ChevronRight size={14} className="text-slate-300 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100" />
          </Link>
        </li>
      ))}
    </ul>
  );

  return (
    <HRPage title="Customer Profitability" subtitle="Billed revenue, cost and margin by customer">
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <DateRangeFilter value={range} onChange={setRange} customStart={customStart} customEnd={customEnd}
            onCustomStartChange={setCustomStart} onCustomEndChange={setCustomEnd} />
          <div className="flex items-center gap-2">
            <ExportMenu
              onExportCSV={() => downloadCSV(exportRows(false), HEADERS, `customer-profitability-${stamp}.csv`)}
              onExportExcel={() => downloadExcel(exportRows(true), HEADERS, `customer-profitability-${stamp}.xlsx`, "Profitability")}
              onExportJSON={() => downloadJSON(visible, `customer-profitability-${stamp}.json`)}
              filename="customer-profitability"
            />
            <button type="button" onClick={fetchData} disabled={loading} aria-label="Refresh"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-600 transition-all hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm disabled:opacity-50">
              <RefreshCw size={15} className={loading ? "animate-spin" : ""} /> Refresh
            </button>
          </div>
        </div>

        {loading && rows.length === 0 ? (
          <div aria-busy="true" aria-label="Loading report" className="space-y-6">
            <KpiGrid count={4}>{Array.from({ length: 4 }).map((_, i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
            <div className="h-80 animate-pulse rounded-3xl bg-slate-100" />
          </div>
        ) : error ? (
          <ErrorState message={error} onRetry={fetchData} />
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center rounded-3xl border border-dashed border-slate-200 bg-white px-6 py-16 text-center">
            <Users size={36} className="mb-3 text-slate-300" />
            <p className="font-semibold text-slate-700">No billed invoices {range === "all_time" ? "yet" : "in this period"}</p>
            <p className="mt-1 max-w-sm text-sm text-slate-500">Profitability appears once customers have issued invoices.</p>
          </div>
        ) : (
          <>
            <KpiGrid count={4} label="Profitability figures">
              <KpiCard label="Revenue" value={money(kpis.totalRevenue)} hint={`${rows.length} ${rows.length === 1 ? "customer" : "customers"} · ${money(kpis.netRevenue)} before tax`} icon={DollarSign} tone="indigo"
                active={sortKey === "revenue" && costFilter === "all" ? true : undefined} onClick={() => showInTable("revenue")}
                tooltip="Billed revenue: issued invoices, tax included. Click to rank customers by revenue." />
              <KpiCard label="Gross profit" value={anyCost ? money(kpis.grossProfit) : "—"} hint={anyCost ? "On lines with a cost price" : "Needs product cost prices"} icon={TrendingUp} tone="emerald"
                valueClassName={kpis.grossProfit < 0 ? "text-red-600" : "text-slate-900"}
                active={anyCost && sortKey === "gross_profit" ? true : undefined}
                onClick={anyCost ? () => showInTable("gross_profit", "costed") : () => navigate("/billing/products")}
                tooltip={anyCost ? "Net revenue minus cost on lines whose product has a cost price. Click to rank by profit." : "Add cost prices to your products to see profit."} />
              <KpiCard label="Margin" value={kpis.overallMargin == null ? "—" : `${kpis.overallMargin.toFixed(1)}%`} hint={kpis.mostProfitable ? `Top: ${kpis.mostProfitable.customer_name}` : "No cost data yet"} icon={Percent} tone="amber"
                progress={kpis.overallMargin == null ? undefined : Math.max(0, kpis.overallMargin)}
                active={anyCost && sortKey === "margin_pct" ? true : undefined}
                onClick={anyCost ? () => showInTable("margin_pct", "costed") : () => navigate("/billing/products")}
                tooltip="Gross profit divided by net revenue of the lines that have a cost price. Click to rank by margin." />
              <KpiCard label="Cost coverage" value={`${kpis.coverage.toFixed(0)}%`} hint={`${kpis.uncostedCount} ${kpis.uncostedCount === 1 ? "customer has" : "customers have"} no cost data`} icon={Gauge} tone="sky"
                progress={kpis.coverage} active={costFilter === "uncosted" ? true : undefined}
                onClick={kpis.uncostedCount > 0 ? () => showInTable("revenue", costFilter === "uncosted" ? "all" : "uncosted") : () => navigate("/billing/products")}
                tooltip={kpis.uncostedCount > 0 ? "Share of net revenue from products with a cost price. Click to list customers missing cost data." : "Every invoiced product has a cost price."} />
            </KpiGrid>

            {kpis.coverage < 100 && (
              <div role="note" className={`flex flex-wrap items-start gap-3 rounded-2xl border p-4 text-sm ${anyCost ? "border-slate-200 bg-slate-50 text-slate-600" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
                {anyCost ? <Info size={18} className="mt-0.5 shrink-0" /> : <PackageSearch size={18} className="mt-0.5 shrink-0 text-amber-600" />}
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">{anyCost ? "Margins cover part of your revenue" : "Add cost prices to see profit and margin"}</p>
                  <p className="mt-0.5 text-xs leading-relaxed">
                    <strong>Revenue</strong> is billed revenue (issued invoices, tax included), the same figure as the dashboard.
                    <strong> Cost</strong> is quantity × each product&apos;s cost price, and <strong>margin</strong> is gross profit ÷ net revenue of the lines that have one.
                    {anyCost ? ` ${kpis.coverage.toFixed(0)}% of net revenue has a cost price; the rest is left out of margins rather than estimated.` : " None of the invoiced products has a cost price yet, so no margin is estimated."}
                  </p>
                </div>
                <Link to="/billing/products" className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-white px-3 py-2 text-xs font-semibold text-slate-700 ring-1 ring-slate-200 transition-all hover:shadow-sm hover:ring-slate-300">
                  Set cost prices <ArrowUpRight size={13} />
                </Link>
              </div>
            )}

            <div className={`grid gap-6 ${anyCost ? "lg:grid-cols-5" : ""}`}>
              <Panel title="Top 10 customers by revenue" icon={BarChart3} subtitle={anyCost ? "Bar colour shows each customer's margin" : "Billed revenue per customer"} className={anyCost ? "lg:col-span-3" : ""}
                action={anyCost && (
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                    {[["#10b981", "50%+"], ["#f59e0b", "20–50%"], ["#ef4444", "< 20%"], ["#cbd5e1", "No cost data"]].map(([c, l]) => (
                      <span key={l} className="inline-flex items-center gap-1 rounded-full bg-slate-50 px-2 py-0.5 ring-1 ring-slate-100"><span className="h-2 w-2 rounded-full" style={{ background: c }} />{l}</span>
                    ))}
                  </div>
                )}>
                <div style={{ height: Math.max(220, chartData.length * 34) }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} layout="vertical" margin={{ left: 0, right: 16 }}>
                      <CartesianGrid horizontal={false} stroke="#f1f5f9" />
                      <XAxis type="number" tick={{ fontSize: 11, fill: "#94a3b8" }} axisLine={false} tickLine={false}
                        tickFormatter={(v) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)} />
                      <YAxis type="category" dataKey="customer_name" tick={{ fontSize: 11, fill: "#475569" }} width={130} axisLine={false} tickLine={false}
                        tickFormatter={(v) => (String(v).length > 18 ? `${String(v).slice(0, 17)}…` : v)} />
                      <Tooltip cursor={{ fill: "rgba(148,163,184,0.12)" }} content={<ChartTip money={money} />} />
                      <Bar dataKey="revenue" name="Revenue" radius={[0, 6, 6, 0]} maxBarSize={22} cursor="pointer"
                        onClick={(d) => d?.customer_id && navigate(`/billing/customers/${d.customer_id}`)}>
                        {chartData.map((c) => <Cell key={c.customer_id} fill={anyCost ? marginFill(c.margin_pct) : "var(--color-accent-invoicing, #6366f1)"} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Panel>

              {anyCost && (
                <Panel title="Margin leaders and laggards" subtitle="Customers with cost data, by margin" className="lg:col-span-2" icon={Scale}>
                  <div className="space-y-5">
                    <div>
                      <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-700"><TrendingUp size={13} /> Highest margin</p>
                      {rankList(kpis.leaders, marginTone, "bg-emerald-100 text-emerald-700")}
                    </div>
                    {kpis.laggards.length > 0 && (
                      <div className="border-t border-slate-100 pt-4">
                        <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-red-600"><TrendingDown size={13} /> Lowest margin</p>
                        {rankList(kpis.laggards, marginTone, "bg-red-100 text-red-700")}
                      </div>
                    )}
                  </div>
                </Panel>
              )}
            </div>

            <Panel title="Profitability by customer" icon={Table2} sectionRef={tableRef} subtitle={`${visible.length} of ${rows.length} customers · click a row to open the customer`}
              action={
                <div className="flex flex-wrap items-center gap-2 max-sm:w-full">
                {anyCost && kpis.uncostedCount > 0 && (
                  <div role="group" aria-label="Cost data filter" className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-0.5">
                    {COST_FILTERS.map((f) => (
                      <button key={f.key} type="button" aria-pressed={costFilter === f.key} onClick={() => setCostFilter(f.key)}
                        className={`rounded-lg px-2.5 py-1 text-xs font-medium transition-all duration-150 ${costFilter === f.key ? "bg-white text-slate-900 shadow-sm ring-1 ring-slate-200" : "text-slate-500 hover:bg-white/70 hover:text-slate-800"}`}>
                        {f.label}
                      </button>
                    ))}
                  </div>
                )}
                <div className="group/search relative w-64 max-sm:w-full">
                  <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 transition-colors group-focus-within/search:text-brand-600" />
                  <input type="text" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search customers…" aria-label="Search customers"
                    className="w-full rounded-xl border border-slate-200 py-2 pl-9 pr-8 text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  {search && <button type="button" onClick={() => setSearch("")} aria-label="Clear search" className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><X size={14} /></button>}
                </div>
                </div>
              }>
              <DataTable
                stickyHeader={false}
                data={visible}
                rowKey={(c) => c.customer_id}
                onRowClick={(c) => navigate(`/billing/customers/${c.customer_id}`)}
                sortKey={sortKey}
                sortDir={sortDir}
                onSort={onSort}
                emptyIcon={Users}
                emptyTitle="No customers match"
                emptyMessage={costFilter !== "all" ? "Try another filter or name." : "Try a different name."}
                columns={columns}
              />
            </Panel>
          </>
        )}
      </div>
    </HRPage>
  );
}
