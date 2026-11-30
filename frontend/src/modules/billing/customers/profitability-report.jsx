import { useState, useEffect, useCallback, useMemo } from "react";
import { Users, Info } from "lucide-react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from "recharts";
import HRPage from "../../../components/HRPage";
import { customerApi } from "../../../service/billingService";
import { useCurrency } from "../utils/CurrencyContext";
import { formatCurrency } from "../../../utils/locale";
import { Spinner, EmptyState, ExportMenu, DateRangeFilter, useDateRange } from "../../../components/billing-shared";
import { downloadCSV, downloadExcel, downloadJSON } from "../../../utils/export-helpers";
import { DataTable } from "../../../components/billing-ui";
import { resolveDateRange } from "../utils/DateRangeContext";

// Definitions (backend metrics.BillingMetrics.profitability_by_customer):
//   Revenue       billed revenue: issued invoices (not draft/cancelled), tax included,
//                 the same figure as every other revenue KPI.
//   Net revenue   revenue excluding tax.
//   Cost          quantity x the product's cost price, for lines whose product has one.
//   Gross profit  net revenue of those costed lines - their cost.
//   Margin        gross profit / costed net revenue. A customer with no cost data
//                 shows "No cost data" -- never an estimated margin.
const HEADERS = ["Customer", "Status", "Invoices", "Revenue", "Net revenue", "Cost", "Gross profit", "Margin %", "Cost coverage %"];

function marginLabel(c) {
  return c.margin_pct == null ? "No cost data" : `${c.margin_pct.toFixed(1)}%`;
}

export default function CustomerProfitabilityReport() {
  const { baseCurrency } = useCurrency();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange("all_time");
  const bounds = useMemo(() => (range === "all_time" ? {} : resolveDateRange(range, customStart, customEnd) || {}), [range, customStart, customEnd]);

  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const data = await customerApi.getProfitability(bounds);
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load profitability");
    } finally {
      setLoading(false);
    }
  }, [bounds]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const kpis = useMemo(() => {
    const costed = rows.filter((c) => c.margin_pct != null);
    const totalRevenue = rows.reduce((s, c) => s + c.revenue, 0);
    const costedRevenue = costed.reduce((s, c) => s + c.costed_revenue, 0);
    const grossProfit = costed.reduce((s, c) => s + c.gross_profit, 0);
    const byProfit = [...costed].sort((a, b) => b.gross_profit - a.gross_profit);
    return {
      totalRevenue,
      grossProfit,
      overallMargin: costedRevenue > 0 ? (grossProfit / costedRevenue) * 100 : null,
      costedCount: costed.length,
      uncostedCount: rows.length - costed.length,
      mostProfitable: byProfit[0] || null,
      leastProfitable: byProfit.length > 1 ? byProfit[byProfit.length - 1] : null,
    };
  }, [rows]);

  const chartData = useMemo(
    () => rows.slice(0, 10).map((c) => ({ name: c.customer_name, revenue: c.revenue, gross_profit: c.gross_profit ?? 0 })),
    [rows],
  );

  const exportRows = (raw) => rows.map((c) => [
    c.customer_name, c.customer_status || "", c.invoice_count,
    raw ? c.revenue : c.revenue.toFixed(2), raw ? c.net_revenue : c.net_revenue.toFixed(2),
    c.cost == null ? "" : (raw ? c.cost : c.cost.toFixed(2)),
    c.gross_profit == null ? "" : (raw ? c.gross_profit : c.gross_profit.toFixed(2)),
    c.margin_pct == null ? "" : c.margin_pct, c.cost_coverage_pct,
  ]);
  const stamp = new Date().toISOString().slice(0, 10);

  if (loading) {
    return (
      <HRPage title="Customer Profitability Report" subtitle="Billed revenue, cost and margin by customer">
        <Spinner />
      </HRPage>
    );
  }

  if (error) {
    return (
      <HRPage title="Customer Profitability Report" subtitle="Billed revenue, cost and margin by customer">
        <EmptyState icon={Users} title="Unable to load report" message={error} actionLabel="Retry" onAction={fetchData} />
      </HRPage>
    );
  }

  return (
    <HRPage title="Customer Profitability Report" subtitle="Billed revenue, cost and margin by customer">
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <DateRangeFilter
            value={range} onChange={setRange}
            customStart={customStart} customEnd={customEnd}
            onCustomStartChange={setCustomStart} onCustomEndChange={setCustomEnd}
          />
          <ExportMenu
            onExportCSV={() => downloadCSV(exportRows(false), HEADERS, `customer-profitability-${stamp}.csv`)}
            onExportExcel={() => downloadExcel(exportRows(true), HEADERS, `customer-profitability-${stamp}.xlsx`, "Profitability")}
            onExportJSON={() => downloadJSON(rows, `customer-profitability-${stamp}.json`)}
            filename="customer-profitability"
          />
        </div>

        <div className="flex items-start gap-2 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600" role="note">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            <strong>Revenue</strong> is billed revenue (issued invoices, tax included), the same figure as the dashboard.{" "}
            <strong>Cost</strong> is quantity × each product&apos;s cost price. <strong>Margin</strong> is gross profit ÷ net revenue
            of the lines that have a cost price. Customers whose products have no cost price show &quot;No cost data&quot;. Add cost prices
            on the products to include them. Inactive customers&apos; history is included.
          </p>
        </div>

        {rows.length === 0 ? (
          <EmptyState icon={Users} title="No profitability data" message="No billed invoices in the selected period." />
        ) : (
          <>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm">
                <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Revenue</p>
                <p className="mt-1 truncate text-xl font-bold text-slate-900" title={formatCurrency(kpis.totalRevenue, baseCurrency)}>{formatCurrency(kpis.totalRevenue, baseCurrency)}</p>
                <p className="mt-0.5 text-xs text-slate-500">{rows.length} customers</p>
              </div>
              <div className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm">
                <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Gross profit</p>
                <p className="mt-1 truncate text-xl font-bold text-slate-900">{kpis.costedCount ? formatCurrency(kpis.grossProfit, baseCurrency) : "—"}</p>
                <p className="mt-0.5 text-xs text-slate-500">{kpis.overallMargin == null ? "No cost data yet" : `${kpis.overallMargin.toFixed(1)}% margin on costed lines`}</p>
              </div>
              <div className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm">
                <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Most profitable</p>
                <p className="mt-1 truncate text-xl font-bold text-slate-900" title={kpis.mostProfitable?.customer_name}>{kpis.mostProfitable?.customer_name || "—"}</p>
                <p className="mt-0.5 text-xs font-semibold text-emerald-700">{kpis.mostProfitable ? formatCurrency(kpis.mostProfitable.gross_profit, baseCurrency) : "Needs cost data"}</p>
              </div>
              <div className="rounded-3xl border border-slate-200 bg-white p-4 shadow-sm">
                <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">No cost data</p>
                <p className="mt-1 text-xl font-bold text-slate-900">{kpis.uncostedCount}</p>
                <p className="mt-0.5 text-xs text-slate-500">customers excluded from margin</p>
              </div>
            </div>

            <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
              <h3 className="mb-4 text-sm font-semibold text-slate-800">Top 10 customers: revenue and gross profit</h3>
              <ResponsiveContainer width="100%" height={320}>
                <BarChart data={chartData} layout="vertical" margin={{ left: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => `${(v / 1000).toFixed(0)}k`} />
                  <YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} width={110} />
                  <Tooltip formatter={(v) => formatCurrency(v, baseCurrency)} />
                  <Legend />
                  <Bar dataKey="revenue" fill="var(--color-accent-invoicing)" radius={[0, 4, 4, 0]} name="Revenue" />
                  <Bar dataKey="gross_profit" fill="#10b981" radius={[0, 4, 4, 0]} name="Gross profit" />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
              <h3 className="mb-4 text-sm font-semibold text-slate-800">Customer profitability details</h3>
              <DataTable
                stickyHeader={false}
                data={rows}
                rowKey={(c) => c.customer_id}
                columns={[
                  { key: "customer_name", label: "Customer", render: (c) => (
                    <span className="font-medium text-slate-800">
                      {c.customer_name}
                      {c.customer_status && c.customer_status !== "active" && <span className="ml-2 text-xs text-slate-400">({c.customer_status})</span>}
                    </span>
                  ) },
                  { key: "revenue", label: "Revenue", numeric: true, render: (c) => formatCurrency(c.revenue, baseCurrency) },
                  { key: "net_revenue", label: "Net revenue", numeric: true, render: (c) => formatCurrency(c.net_revenue, baseCurrency) },
                  { key: "cost", label: "Cost", numeric: true, render: (c) => (c.cost == null ? <span className="text-slate-400">—</span> : formatCurrency(c.cost, baseCurrency)) },
                  { key: "gross_profit", label: "Gross profit", numeric: true, render: (c) => (c.gross_profit == null ? <span className="text-slate-400">—</span> : formatCurrency(c.gross_profit, baseCurrency)) },
                  { key: "margin_pct", label: "Margin", numeric: true, mobileRole: "badge", render: (c) => (
                    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${
                      c.margin_pct == null ? "bg-slate-100 text-slate-500"
                        : c.margin_pct >= 50 ? "bg-emerald-100 text-emerald-700"
                        : c.margin_pct >= 20 ? "bg-amber-100 text-amber-700" : "bg-red-100 text-red-700"
                    }`} title={c.margin_pct == null ? "No product on these invoices has a cost price" : `${c.cost_coverage_pct}% of net revenue has cost data`}>
                      {marginLabel(c)}
                    </span>
                  ) },
                ]}
              />
            </div>
          </>
        )}
      </div>
    </HRPage>
  );
}
