import React, { useState, useEffect, useCallback, useMemo } from "react";
import { BarChart3, Download, RefreshCw, AlertCircle, FileText, DollarSign, Receipt, TrendingUp, Calendar, Percent, Users } from "lucide-react";
import { BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from "recharts";
import { dashboardApi, invoiceApi, paymentApi, taxApi, subscriptionApi } from "../../../service/billingService";
import { extractArray, formatDisplayDate } from "../../../utils/billing-helpers";
import {
  DashboardHeader, useDateRange, DashboardStatCard, DASHBOARD_KPI_GRID,
  DashboardChartErrorBoundary as ChartErrorBoundary, DashboardEmptyPanel,
} from "../../../components/billing-shared";
import { filterByDateRange } from "../../../utils/export-helpers";
import { formatCurrency, formatCompactCurrency } from "../../../utils/locale";
import { useCurrency } from "../utils/CurrencyContext";
import { DataTable as SharedDataTable } from "../../../components/billing-ui";
import { resolveDateRange } from "../utils/DateRangeContext";
import { convertToBaseCurrency } from "../../../utils/currency-conversion";

const CHART_COLORS = ["var(--color-brand)", "#60A5FA", "#BFDBFE", "#f59e0b", "#10b981", "#ef4444", "#3b82f6", "#ec4899"];
const STAT_CARD_COLORS = [
  "from-blue-600 to-blue-700",
  "from-blue-500 to-cyan-500",
  "from-indigo-500 to-indigo-600",
  "from-green-500 to-emerald-500",
];

function ReportSection({ title, icon: Icon, children }) {
  return (
    <div className="bg-white border border-slate-200 rounded-3xl p-6 shadow-[0_4px_20px_rgba(0,0,0,0.02)]">
      <div className="flex items-center gap-3 mb-6">
        <div className="h-10 w-10 rounded-xl bg-gradient-to-r from-brand to-brand-hover text-white flex items-center justify-center">
          <Icon size={22} />
        </div>
        <h2 className="text-xl font-bold text-slate-800">{title}</h2>
      </div>
      {children}
    </div>
  );
}

function DataTable({ columns, data, maxRows = 10 }) {
  if (!data || data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-10 bg-slate-50/50 rounded-xl border border-slate-100">
        <FileText size={20} className="text-slate-300 mb-2" />
        <p className="text-slate-500 text-sm">No data available</p>
      </div>
    );
  }
  const sliced = data.slice(0, maxRows);
  // The shared table: rows become cards on phones when there are more than
  // four columns (invoices, payments); narrower reports stay a table.
  return (
    <SharedDataTable
      columns={columns.map((col) => ({ ...col, render: (row) => (col.render ? col.render(row) : row[col.key] ?? "—") }))}
      data={sliced}
      stickyHeader={false}
      footer={data.length > maxRows ? (
        <div className="px-4 py-2 bg-slate-50/50 text-xs text-slate-500">
          Showing {maxRows} of {data.length} rows
        </div>
      ) : null}
    />
  );
}

export default function ReportsPage() {
  const { baseCurrency, currencySymbol } = useCurrency();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [activeReport, setActiveReport] = useState("revenue");

  // Every total on this page comes from a canonical server aggregate
  // (services/metrics.py) for the selected range -- not from 100-row lists
  // re-added in the browser by created_at.
  const bounds = useMemo(() => (range === "all_time" ? {} : resolveDateRange(range, customStart, customEnd) || {}), [range, customStart, customEnd]);
  const [revenueData, setRevenueData] = useState([]);
  const [invoiceStats, setInvoiceStats] = useState(null);
  const [invoices, setInvoices] = useState([]);
  const [paymentTrend, setPaymentTrend] = useState([]);
  const [payments, setPayments] = useState([]);
  const [taxSummary, setTaxSummary] = useState(null);
  const [subscriptions, setSubscriptions] = useState([]);

  const fetchReports = useCallback(async () => {
    try {
      setError(null);
      setRefreshing(true);
      const listRange = { date_from: bounds.date_from, date_to: bounds.date_to };
      const seriesRange = range === "all_time" ? undefined : bounds;
      const results = await Promise.allSettled([
        dashboardApi.getMonthlyRevenue(12, undefined, seriesRange),
        invoiceApi.getEnterpriseDashboard(listRange),
        invoiceApi.list({ per_page: 10, sort_by: "issue_date", sort_order: "desc", ...listRange }),
        dashboardApi.getPaymentTrend(undefined, seriesRange),
        paymentApi.list({ per_page: 10, status: "cleared", ...listRange }),
        taxApi.getSummary(bounds.date_from, bounds.date_to),
        subscriptionApi.list({ per_page: 100 }),
      ]);
      const safe = (result, transform) =>
        result.status === "fulfilled" ? (transform ? transform(result.value) : result.value) : null;
      const [revenueResult, statsResult, invoiceResult, payTrendResult, paymentResult, taxResult, subResult] = results;
      setRevenueData(safe(revenueResult, extractArray) || []);
      setInvoiceStats(safe(statsResult) || null);
      setInvoices(safe(invoiceResult, extractArray) || []);
      setPaymentTrend(safe(payTrendResult, (v) => v?.payment_trend || []) || []);
      setPayments(safe(paymentResult, extractArray) || []);
      setTaxSummary(safe(taxResult) || null);
      setSubscriptions(safe(subResult, extractArray) || []);
      setLastUpdated(new Date());
    } catch (err) {
      setError("Failed to load reports data.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [bounds, range]);

  useEffect(() => {
    fetchReports();
  }, [fetchReports]);

  const fRevenue = revenueData;
  const fInvoices = invoices;
  const fPayments = payments;
  const fTaxData = useMemo(
    () => Object.entries(taxSummary?.breakdown_by_type || {}).map(([type, amount]) => ({ jurisdiction: type.toUpperCase(), collected: amount })),
    [taxSummary],
  );
  const fSubscriptions = useMemo(() => filterByDateRange(subscriptions, "created_at", range, customStart, customEnd), [subscriptions, range, customStart, customEnd]);

  const handleRefresh = () => {
    setRefreshing(true);
    fetchReports();
  };

  const handleExport = (section) => {
    const dataMap = { revenue: fRevenue, invoice: fInvoices, payment: fPayments, tax: fTaxData, subscription: fSubscriptions };
    const data = dataMap[section] || [];
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `billing-${section}-report-${new Date().toISOString().split("T")[0]}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const headerProps = {
    title: "Billing Reports",
    subtitle: "Generate and export billing reports",
    icon: BarChart3,
    iconGradient: "from-[var(--color-brand)] to-[var(--color-brand-700)]",
    lastUpdated,
    refreshing,
    onRefresh: handleRefresh,
    dateRange: range,
    onDateRangeChange: setRange,
    customStart,
    customEnd,
    onApplyCustomRange: (start, end) => { setCustomStart(start); setCustomEnd(end); },
    onResetDateRange: () => { setCustomStart(""); setCustomEnd(""); },
  };

  const reportTabs = [
    { id: "revenue", label: "Revenue Report", icon: DollarSign },
    { id: "invoice", label: "Invoice Report", icon: FileText },
    { id: "payment", label: "Payment Report", icon: Receipt },
    { id: "tax", label: "Tax Report", icon: BarChart3 },
    { id: "subscription", label: "Subscription Report", icon: TrendingUp },
  ];

  const renderRevenueReport = () => (
    <ReportSection title="Revenue Report" icon={DollarSign}>
      <div className="mb-6">
        <div className="grid gap-5 grid-cols-1 sm:grid-cols-3 mb-6">
          <DashboardStatCard title="Total Revenue" icon={DollarSign} color={STAT_CARD_COLORS[0]}
            value={formatCurrency(fRevenue.reduce((a, r) => a + (Number(r.revenue) || 0), 0), baseCurrency)} />
          <DashboardStatCard title="Periods" icon={Calendar} color={STAT_CARD_COLORS[1]} value={fRevenue.length} />
          <DashboardStatCard title="Average Monthly" icon={TrendingUp} color={STAT_CARD_COLORS[2]}
            value={fRevenue.length > 0 ? formatCurrency(fRevenue.reduce((a, r) => a + (Number(r.revenue) || 0), 0) / fRevenue.length, baseCurrency) : `${currencySymbol}0.00`} />
        </div>
        <ChartErrorBoundary aria-live="polite">
          {fRevenue.length > 0 ? (
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={fRevenue} margin={{ top: 10, right: 20, left: 10, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                <XAxis dataKey="period" tick={{ fontSize: 11, fill: "#64748b" }} />
                <YAxis tickFormatter={(v) => formatCompactCurrency(v, baseCurrency)} tick={{ fontSize: 11, fill: "#64748b" }} />
                <Tooltip formatter={(v) => formatCurrency(v, baseCurrency)} />
                <Legend />
                <Bar dataKey="revenue" name="Billed" fill="var(--color-brand)" radius={[4, 4, 0, 0]} />
                <Bar dataKey="collected" name="Collected" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <DashboardEmptyPanel message="No revenue data recorded" icon={BarChart3} />
          )}
        </ChartErrorBoundary>
      </div>
      <button onClick={() => handleExport("revenue")} className="flex items-center gap-2 px-4 py-2 bg-[var(--color-brand)] text-white rounded-xl text-xs font-semibold hover:bg-[var(--color-brand-700)] transition-colors shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
        <Download size={15} /> Export Revenue Report
      </button>
    </ReportSection>
  );

  const renderInvoiceReport = () => {
    // Status counts are a current snapshot; billed / collected are for the range.
    const statusData = Object.entries(invoiceStats?.status_counts || {}).map(([name, value]) => ({ name: name.replace(/_/g, " "), value }));
    const totalAmount = Number(invoiceStats?.total_amount) || 0;
    const paidAmount = Number(invoiceStats?.collected_amount) || 0;

    const columns = [
      { key: "invoice_number", label: "Invoice", render: (r) => r.invoice_number || `#${r.id}` },
      { key: "customer_name", label: "Customer", render: (r) => r.customer_name || r.customer?.name || r.customer_display_name || (r.customer_id ? `Customer #${r.customer_id}` : "Unassigned Customer") },
      { key: "total_amount", label: "Amount", render: (r) => <span className="whitespace-nowrap font-medium text-slate-900">{formatCurrency(r.total_amount, r.currency || baseCurrency)}</span> },
      { key: "status", label: "Status", render: (r) => <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 capitalize">{r.status || "—"}</span> },
      { key: "issue_date", label: "Issued", render: (r) => r.issue_date ? formatDisplayDate(r.issue_date) : "—" },
    ];

    return (
      <ReportSection title="Invoice Report" icon={FileText}>
        <div className={`${DASHBOARD_KPI_GRID} mb-6`}>
          <DashboardStatCard title="Invoices Issued" icon={FileText} color={STAT_CARD_COLORS[0]} value={invoiceStats?.total_invoices ?? 0} />
          <DashboardStatCard title="Billed" icon={DollarSign} color={STAT_CARD_COLORS[1]} value={formatCurrency(totalAmount, baseCurrency)} />
          <DashboardStatCard title="Collected" icon={Receipt} color={STAT_CARD_COLORS[2]} value={formatCurrency(paidAmount, baseCurrency)} />
          <DashboardStatCard title="Collection Rate" icon={Percent} color={STAT_CARD_COLORS[3]} value={totalAmount > 0 ? `${((paidAmount / totalAmount) * 100).toFixed(1)}%` : "0%"} />
        </div>
        <div className="grid xl:grid-cols-2 gap-6 mb-6 items-stretch">
          <ChartErrorBoundary aria-live="polite">
            {statusData.length > 0 ? (
              <ResponsiveContainer width="100%" height={320}>
                <PieChart>
                  <Pie
                    data={statusData}
                    cx="50%"
                    cy="45%"
                    innerRadius={55}
                    outerRadius={85}
                    paddingAngle={4}
                    dataKey="value"
                    label={({ percent }) => (percent >= 0.05 ? `${(percent * 100).toFixed(0)}%` : "")}
                  >
                    {statusData.map((_, idx) => (
                      <Cell key={idx} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v, name) => [v, `Invoices (${name})`]} />
                  <Legend verticalAlign="bottom" height={36} formatter={(value) => <span className="text-xs text-slate-600 font-medium">{value}</span>} />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <DashboardEmptyPanel title="No invoices found" message="There are no invoices for the selected period." icon={FileText} />
            )}
          </ChartErrorBoundary>
          <DataTable columns={columns} data={fInvoices.slice(0, 10)} />
        </div>
        <button onClick={() => handleExport("invoice")} className="flex items-center gap-2 px-4 py-2 bg-[var(--color-brand)] text-white rounded-xl text-xs font-semibold hover:bg-[var(--color-brand-700)] transition-colors shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
          <Download size={15} /> Export Invoice Report
        </button>
      </ReportSection>
    );
  };

  const renderPaymentReport = () => {
    // Collected (cleared payments) for the range, from the canonical series.
    const totalAmount = paymentTrend.reduce((a, p) => a + (Number(p.amount) || 0), 0);
    const paymentCount = paymentTrend.reduce((a, p) => a + (Number(p.count) || 0), 0);
    const byMethod = fPayments.reduce((acc, p) => {
      const m = p.method || p.payment_method || "Other";
      const { convertedAmount } = convertToBaseCurrency(p.amount || 0, p.currency || baseCurrency, baseCurrency, p.exchange_rate);
      acc[m] = (acc[m] || 0) + convertedAmount;
      return acc;
    }, {});
    const methodData = Object.entries(byMethod).map(([name, value]) => ({ name, value }));

    const columns = [
      { key: "payment_number", label: "Payment", render: (r) => r.payment_number || `#${r.id}` },
      { key: "customer_name", label: "Customer", render: (r) => r.customer_name || r.customer?.name || r.customer_display_name || (r.customer_id ? `Customer #${r.customer_id}` : "Unassigned Customer") },
      { key: "amount", label: "Amount", render: (r) => <span className="whitespace-nowrap font-medium text-slate-900">{formatCurrency(r.amount, r.currency || baseCurrency)}</span> },
      { key: "method", label: "Method" },
      { key: "status", label: "Status", render: (r) => <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-green-100 text-green-700 capitalize">{r.status || "Completed"}</span> },
    ];

    return (
      <ReportSection title="Payment Report" icon={Receipt}>
        <div className="grid gap-5 grid-cols-1 sm:grid-cols-3 mb-6">
          <DashboardStatCard title="Cleared Payments" icon={Receipt} color={STAT_CARD_COLORS[0]} value={paymentCount} />
          <DashboardStatCard title="Collected" icon={DollarSign} color={STAT_CARD_COLORS[1]} value={formatCurrency(totalAmount, baseCurrency)} />
          <DashboardStatCard title="Methods (latest 10)" icon={BarChart3} color={STAT_CARD_COLORS[2]} value={methodData.length} />
        </div>
        <div className="grid xl:grid-cols-2 gap-6 mb-6 items-stretch">
          <ChartErrorBoundary aria-live="polite">
            {methodData.length > 0 ? (
              <ResponsiveContainer width="100%" height={320}>
                <PieChart>
                  <Pie data={methodData} cx="50%" cy="50%" innerRadius={60} outerRadius={100} dataKey="value" label={({ name, percent }) => `${name} ${(percent * 100).toFixed(1)}%`}>
                    {methodData.map((_, idx) => (
                      <Cell key={idx} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                    ))}
                    <Tooltip formatter={(v) => [formatCurrency(v, baseCurrency), "Payments"]} />
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <DashboardEmptyPanel message="No payment method records" icon={Receipt} />
            )}
          </ChartErrorBoundary>
          <DataTable columns={columns} data={fPayments.slice(0, 10)} />
        </div>
        <button onClick={() => handleExport("payment")} className="flex items-center gap-2 px-4 py-2 bg-[var(--color-brand)] text-white rounded-xl text-xs font-semibold hover:bg-[var(--color-brand-700)] transition-colors shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
          <Download size={15} /> Export Payment Report
        </button>
      </ReportSection>
    );
  };

  const renderTaxReport = () => {
    const columns = [
      { key: "jurisdiction", label: "Tax type" },
      { key: "collected", label: "Tax invoiced", render: (r) => <span className="whitespace-nowrap font-medium text-slate-900">{formatCurrency(r.collected || 0, baseCurrency)}</span> },
    ];

    return (
      <ReportSection title="Tax Report" icon={BarChart3}>
        <div className="grid gap-5 grid-cols-1 sm:grid-cols-3 mb-6">
          <DashboardStatCard title="Tax Invoiced" icon={DollarSign} color={STAT_CARD_COLORS[0]} value={formatCurrency(Number(taxSummary?.total_tax) || 0, baseCurrency)} />
          <DashboardStatCard title="Taxed Invoices" icon={BarChart3} color={STAT_CARD_COLORS[1]} value={taxSummary?.total_records ?? 0} />
          <DashboardStatCard title="Tax Types" icon={Users} color={STAT_CARD_COLORS[2]} value={fTaxData.length} />
        </div>
        <ChartErrorBoundary aria-live="polite">
          {fTaxData.length > 0 ? (
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={fTaxData} margin={{ top: 10, right: 20, left: 10, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                <XAxis dataKey="jurisdiction" tick={{ fontSize: 11, fill: "#64748b" }} />
                <YAxis tickFormatter={(v) => formatCompactCurrency(v, baseCurrency)} tick={{ fontSize: 11, fill: "#64748b" }} />
                <Tooltip formatter={(v) => formatCurrency(v, baseCurrency)} />
                <Bar dataKey="collected" name="Tax invoiced" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <DashboardEmptyPanel message="No tax data available" icon={Receipt} />
          )}
        </ChartErrorBoundary>
        <div className="mt-6">
          <DataTable columns={columns} data={fTaxData} />
        </div>
        <button onClick={() => handleExport("tax")} className="mt-4 flex items-center gap-2 px-4 py-2 bg-[var(--color-brand)] text-white rounded-xl text-xs font-semibold hover:bg-[var(--color-brand-700)] transition-colors shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
          <Download size={15} /> Export Tax Report
        </button>
      </ReportSection>
    );
  };

  const renderSubscriptionReport = () => {
    const byPlan = fSubscriptions.reduce((acc, sub) => {
      const plan = sub.plan_name || sub.plan?.name || sub.plan || (sub.plan_id ? `Plan #${sub.plan_id}` : "No Plan Assigned");
      acc[plan] = (acc[plan] || 0) + 1;
      return acc;
    }, {});
    const planData = Object.entries(byPlan).map(([name, value]) => ({ name, value }));

    const columns = [
      { key: "id", label: "Subscription" },
      { key: "customer_name", label: "Customer", render: (r) => r.customer_name || r.customer?.name || r.customer_display_name || (r.customer_id ? `Customer #${r.customer_id}` : "Unassigned Customer") },
      { key: "plan_name", label: "Plan", render: (r) => r.plan_name || r.plan?.name || r.plan || (r.plan_id ? `Plan #${r.plan_id}` : "Unassigned Plan") },
      { key: "status", label: "Status", render: (r) => <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-green-100 text-green-700 capitalize">{r.status || "Active"}</span> },
    ];

    return (
      <ReportSection title="Subscription Report" icon={TrendingUp}>
        <div className={`${DASHBOARD_KPI_GRID} mb-6`}>
          <DashboardStatCard title="Total Subscriptions" icon={TrendingUp} color={STAT_CARD_COLORS[0]} value={fSubscriptions.length} />
          <DashboardStatCard title="Unique Plans" icon={FileText} color={STAT_CARD_COLORS[1]} value={planData.length} />
        </div>
        <div className="grid xl:grid-cols-2 gap-6 mb-6">
          <ChartErrorBoundary aria-live="polite">
            {planData.length > 0 ? (
              <ResponsiveContainer width="100%" height={320}>
                <PieChart>
                  <Pie
                    data={planData}
                    cx="50%"
                    cy="45%"
                    innerRadius={55}
                    outerRadius={85}
                    paddingAngle={4}
                    dataKey="value"
                    label={({ percent }) => (percent >= 0.05 ? `${(percent * 100).toFixed(0)}%` : "")}
                  >
                    {planData.map((_, idx) => (
                      <Cell key={idx} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v, name) => [v, `Subscriptions (${name})`]} />
                  <Legend verticalAlign="bottom" height={36} formatter={(value) => <span className="text-xs text-slate-600 font-medium">{value}</span>} />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <DashboardEmptyPanel title="No subscriptions" message="No subscription distribution data for the selected period." icon={TrendingUp} />
            )}
          </ChartErrorBoundary>
          <DataTable columns={columns} data={fSubscriptions.slice(0, 10)} />
        </div>
        <button onClick={() => handleExport("subscription")} className="flex items-center gap-2 px-4 py-2 bg-[var(--color-brand)] text-white rounded-xl text-xs font-semibold hover:bg-[var(--color-brand-700)] transition-colors shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]/50">
          <Download size={15} /> Export Subscription Report
        </button>
      </ReportSection>
    );
  };

  if (loading) {
    return (
      <div className="space-y-8">
        <DashboardHeader {...headerProps} />
        <div className="flex flex-col items-center justify-center py-20">
          <div className="relative">
            <div className="h-12 w-12 rounded-full border-4 border-slate-200 border-t-[var(--color-brand)] animate-spin" />
          </div>
          <p className="mt-4 text-slate-500 text-sm font-medium">Loading reports...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="space-y-8">
        <DashboardHeader {...headerProps} />
        <div className="flex flex-col items-center justify-center py-20">
          <div className="h-14 w-14 rounded-full bg-red-50 text-red-500 flex items-center justify-center mb-3">
            <AlertCircle size={28} />
          </div>
          <h3 className="text-lg font-bold text-slate-800 mb-1">Unable to load reports</h3>
          <p className="text-slate-500 text-sm mb-6 text-center max-w-md">{error}</p>
          <button onClick={handleRefresh}
            className="px-5 py-2.5 bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white rounded-xl text-xs font-semibold hover:shadow-md transition-all flex items-center gap-2">
            <RefreshCw size={14} /> Try Again
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <DashboardHeader {...headerProps} />
      <div className="space-y-6">
        <div className="flex justify-between items-center bg-white border border-slate-200 rounded-2xl p-4 shadow-sm">
          <div className="flex flex-wrap items-center gap-2">
            {reportTabs.map((tab) => (
              <button key={tab.id} onClick={() => setActiveReport(tab.id)}
                className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition-all ${
                  activeReport === tab.id ? "bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white shadow-sm" : "bg-slate-50 text-slate-600 hover:bg-slate-100"
                }`}>
                <tab.icon size={15} />
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {activeReport === "revenue" && renderRevenueReport()}
        {activeReport === "invoice" && renderInvoiceReport()}
        {activeReport === "payment" && renderPaymentReport()}
        {activeReport === "tax" && renderTaxReport()}
        {activeReport === "subscription" && renderSubscriptionReport()}
      </div>
    </div>
  );
}
