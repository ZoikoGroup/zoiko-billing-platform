import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { Users, DollarSign, FileText, TrendingUp, Clock, CheckCircle, AlertCircle, RefreshCw, CreditCard, UserPlus, Target, Inbox, Globe, Sparkles, ChevronRight, Activity, Upload } from "lucide-react";
import { PieChart, Pie, Cell, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, AreaChart, Area } from "recharts";
import { customerApi } from "../../../service/billingService";
import { extractArray, formatRelativeTime as formatSharedRelativeTime, parseInstant } from "../../../utils/billing-helpers";
import { formatDisplayCurrency } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { useTerminology } from "../utils/TerminologyContext";
import { useBillingDateRange, DASHBOARD_DATE_RANGE_OPTIONS } from "../utils/DateRangeContext";
import useLatestRequest from "../utils/useLatestRequest";
import {
  DashboardHeader, DashboardChartCard,
  DashboardChartCardSkeleton, DashboardChartErrorBoundary, DashboardEmptyPanel,
  DASHBOARD_CHART_GRID, DASHBOARD_CHART_GRID_3,
  exportDashboardToCsv, exportDashboardToJson, ErrorState, BusinessInsights, QuickActions, ActionCenter,
} from "../../../components/billing-shared";
import { Button } from "../../../components/billing-ui";
import { KpiGrid, KpiCard, KpiSection, KpiCardSkeleton } from "../utils/KpiGrid";
import { formatCompactMoney } from "../../../utils/billing-helpers";
import EditorOnly from "../../../components/EditorOnly";

const COLORS = ["var(--color-accent-invoicing)", "#FF9B4D", "#FFC9A6", "#f59e0b", "#10b981", "#ef4444", "#3b82f6", "#ec4898", "#14b8a6", "#f97316"];

function formatRelativeTime(dateStr) {
  return formatSharedRelativeTime(dateStr);
}

const ACTIVITY_META = {
  invoice_issued: { label: "Invoice issued", tone: "bg-blue-100 text-blue-700" },
  payment_received: { label: "Payment received", tone: "bg-emerald-100 text-emerald-700" },
  quote_accepted: { label: "Quote accepted", tone: "bg-violet-100 text-violet-700" },
};

export default function CustomerDashboard() {
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();
  const { singular, plural } = useTerminology();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(new Date());
  const [kpiData, setKpiData] = useState(null);
  const [customerSample, setCustomerSample] = useState([]);
  const {
    range: dateRangeValue, setRange: setDateRangeValue,
    customStart, customEnd, applyCustomRange, reset: resetDateRange,
    dateRange,
  } = useBillingDateRange();

  const hasLoadedOnce = useRef(false);
  // The customer sample (recent customers / growth / type charts) is not
  // date-filtered, so it is only (re)fetched on first load and on an
  // explicit refresh -- not on every date-range change.
  const sampleLoadedRef = useRef(false);
  // Only the most recently started fetch may update state, so a previous
  // range's slower response can never overwrite the current range.
  const beginRequest = useLatestRequest();

  const [recentActivity, setRecentActivity] = useState([]);

  const fetchData = async (isRefresh = false, includeSample = true) => {
    const isCurrent = beginRequest();
    try {
      if (isRefresh) setRefreshing(true);
      else setLoading(true);
      setError(null);
      const [data, customersResp, activityResp] = await Promise.all([
        customerApi.getKPI(undefined, dateRange),
        includeSample
          ? customerApi.list({ per_page: 200, sort_by: "created_at", sort_order: "desc", include_inactive: true }).catch(() => null)
          : Promise.resolve(null),
        Promise.resolve().then(() => customerApi.getRecentActivity(8)).catch(() => null),
      ]);
      if (!isCurrent()) return;
      setKpiData(data);
      if (Array.isArray(activityResp)) setRecentActivity(activityResp);
      if (customersResp) {
        setCustomerSample(extractArray(customersResp));
        sampleLoadedRef.current = true;
      }
      setLastUpdated(new Date());
    } catch (err) {
      if (!isCurrent()) return;
      setError(err?.message || "Failed to load customer dashboard data");
    } finally {
      if (isCurrent()) {
        setLoading(false);
        setRefreshing(false);
        hasLoadedOnce.current = true;
      }
    }
  };

  useEffect(() => {
    fetchData(hasLoadedOnce.current, !sampleLoadedRef.current);
  }, [dateRange.date_from, dateRange.date_to]);

  const d = kpiData || {};
  const revenueByCustomer = Array.isArray(d.revenue_by_customer) ? d.revenue_by_customer : [];
  const outstandingByCustomer = Array.isArray(d.outstanding_by_customer) ? d.outstanding_by_customer : [];

  // Derived from the actual customer sample (real created_at/customer_type
  // values) rather than a synthetic percentage of total_customers — the KPI
  // endpoint doesn't return a per-month or per-type breakdown, so this reads
  // it straight from the customer list already fetched for the dashboard.
  const customerGrowthData = useMemo(() => {
    const months = [];
    const now = new Date();
    for (let i = 5; i >= 0; i--) {
      const date = new Date(now.getFullYear(), now.getMonth() - i, 1);
      months.push({
        key: `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`,
        month: date.toLocaleString("en-US", { month: "short", year: "numeric" }),
        new: 0,
      });
    }
    const byKey = Object.fromEntries(months.map((m) => [m.key, m]));
    customerSample.forEach((c) => {
      if (!c.created_at) return;
      const created = parseInstant(c.created_at);
      if (!created) return;
      const key = `${created.getFullYear()}-${String(created.getMonth() + 1).padStart(2, "0")}`;
      if (byKey[key]) byKey[key].new += 1;
    });
    let running = Math.max((d.total_customers || 0) - months.reduce((s, m) => s + byKey[m.key].new, 0), 0);
    return months.map((m) => {
      running += byKey[m.key].new;
      return { month: m.month, new: byKey[m.key].new, cumulative: running };
    });
  }, [customerSample, d.total_customers]);

  const statusData = [
    { name: "Active", value: d.active_customers || 0, color: "#10b981" },
    { name: "Inactive", value: d.inactive_customers || 0, color: "#6b7280" },
  ].filter((x) => x.value > 0);

  const categoryData = useMemo(() => {
    const labels = { business: "Business", individual: "Individual", government: "Government", non_profit: "Non-Profit" };
    const colors = { business: "var(--color-accent-invoicing)", individual: "#FF9B4D", government: "#FFC9A6", non_profit: "#f59e0b" };
    const counts = {};
    customerSample.forEach((c) => {
      const type = c.customer_type || "business";
      counts[type] = (counts[type] || 0) + 1;
    });
    return Object.entries(counts)
      .map(([type, value]) => ({ name: labels[type] || type, value, color: colors[type] || "#6b7280" }))
      .filter((x) => x.value > 0);
  }, [customerSample]);

  // Country breakdown isn't returned by the KPI endpoint, so — same pattern
  // as customerGrowthData/categoryData above — it's aggregated client-side
  // from the already-fetched customer sample's billing_country field.
  const countryData = useMemo(() => {
    const counts = {};
    customerSample.forEach((c) => {
      const country = c.billing_country || c.shipping_country || "Unknown";
      counts[country] = (counts[country] || 0) + 1;
    });
    const sorted = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const top = sorted.slice(0, 7).map(([name, value], i) => ({ name, value, color: COLORS[i % COLORS.length] }));
    const restTotal = sorted.slice(7).reduce((sum, [, v]) => sum + v, 0);
    if (restTotal > 0) top.push({ name: "Other", value: restTotal, color: "#94a3b8" });
    return top;
  }, [customerSample]);

  // Number of customers created within the current calendar month — read
  // straight off the last bucket of customerGrowthData (which already walks
  // the real customer sample month-by-month) rather than duplicating that
  // aggregation here.
  const newThisMonth = customerGrowthData.length > 0 ? customerGrowthData[customerGrowthData.length - 1].new : 0;

  const customerNameMap = useMemo(() => {
    const map = {};
    customerSample.forEach((c) => {
      map[c.id] = c.display_name || c.company_name || `Customer #${c.id}`;
    });
    return map;
  }, [customerSample]);
  const getCustomerName = useCallback((id) => customerNameMap[id] || `Customer #${id}`, [customerNameMap]);

  const revenueChartData = revenueByCustomer.slice(0, 8).map((r) => ({
    name: r.customer_name || getCustomerName(r.customer_id),
    revenue: r.revenue,
  }));

  const outstandingChartData = outstandingByCustomer.slice(0, 8).map((r) => ({
    name: r.customer_name || getCustomerName(r.customer_id),
    outstanding: r.outstanding,
  }));

  const topCustomersChartData = useMemo(
    () => revenueByCustomer.slice(0, 5).map((r) => ({ ...r, name: r.customer_name || getCustomerName(r.customer_id) })),
    [revenueByCustomer, getCustomerName]
  );

  // Recent Activity: real events across all customers (GET
  // /customers/recent-activity) -- invoices issued, payments received,
  // quotes accepted -- with the customer's name and the event date.
  const periodLabel = DASHBOARD_DATE_RANGE_OPTIONS.find((o) => o.value === dateRangeValue)?.label || "Custom Range";

  // Built entirely from KPI/customer-sample data already fetched above —
  // no additional requests.
  const insightItems = useMemo(() => {
    const items = [];
    if (newThisMonth > 0) {
      items.push({ tone: "up", icon: Sparkles, text: `${newThisMonth} ${(newThisMonth === 1 ? singular : plural).toLowerCase()} joined this month` });
    }
    if (d.customers_with_outstanding_balance > 0) {
      items.push({ tone: "warning", icon: AlertCircle, text: `${d.customers_with_outstanding_balance} ${plural.toLowerCase()} with an outstanding balance` });
    }
    if (d.customers_over_credit_limit > 0) {
      items.push({ tone: "down", icon: Target, text: `${d.customers_over_credit_limit} ${plural.toLowerCase()} over their credit limit — review before further credit` });
    }
    if (!items.length) {
      items.push({ tone: "up", icon: CheckCircle, text: `All ${plural.toLowerCase()} are current with no outstanding balances` });
    }
    return items;
  }, [newThisMonth, d.customers_with_outstanding_balance, d.customers_over_credit_limit, singular, plural]);

  // Built entirely from KPI/customer-sample data already fetched above —
  // no additional requests.
  const actionItems = useMemo(() => {
    const items = [];
    if (d.customers_over_credit_limit > 0) {
      items.push({
        icon: Target, tone: "danger", priority: "high",
        title: `${d.customers_over_credit_limit} ${(d.customers_over_credit_limit === 1 ? singular : plural).toLowerCase()} over credit limit`,
        description: "May need a credit hold or follow-up",
        href: "/billing/customers",
      });
    }
    if (outstandingByCustomer.length > 0) {
      const totalOutstanding = outstandingByCustomer.reduce((sum, r) => sum + (r.outstanding || 0), 0);
      items.push({
        icon: AlertCircle, tone: "warning", priority: "medium",
        title: `${outstandingByCustomer.length} ${(outstandingByCustomer.length === 1 ? singular : plural).toLowerCase()} with an outstanding balance`,
        description: `${formatDisplayCurrency(totalOutstanding, baseCurrency)} total outstanding`,
        href: "/billing/customers",
      });
    }
    return items.slice(0, 4);
  }, [d.customers_over_credit_limit, outstandingByCustomer, singular, plural, baseCurrency]);

  const customerQuickActions = useMemo(() => [
    { label: "Add Customer", hint: `Create a new ${singular.toLowerCase()} record`, href: "/billing/customers", icon: UserPlus, writes: true },
    { label: "Import Customers", hint: `Bulk import ${plural.toLowerCase()} from a file`, href: "/billing/customers", icon: Upload, writes: true },
    { label: "Create Invoice", hint: "Start a new invoice", href: "/billing/invoices/create", icon: FileText },
  ], [singular, plural]);

  const handleExport = useCallback((format) => {
    const payload = {
      kpi_summary: d,
      revenue_by_customer: revenueByCustomer,
      outstanding_by_customer: outstandingByCustomer,
      recent_customers: customerSample,
    };
    if (format === "csv") exportDashboardToCsv(payload, "customer-dashboard");
    else exportDashboardToJson(payload, "customer-dashboard");
  }, [d, revenueByCustomer, outstandingByCustomer, customerSample]);

  const num = (v) => Number(v || 0).toLocaleString();
  const compactMoney = (v) => formatCompactMoney(Number(v || 0), baseCurrency);
  const fullMoney = (v) => formatDisplayCurrency(Number(v || 0), baseCurrency);
  const share = (part, whole) => (whole ? Math.round((Number(part || 0) / Number(whole)) * 100) : 0);
  const activeShare = share(d.active_customers, d.total_customers);
  const inactiveShare = share(d.inactive_customers, d.total_customers);
  const paidShare = share(d.period_paid_invoices, d.period_total_invoices);
  const owingShare = share(d.customers_with_outstanding_balance, d.total_customers);
  const newSpark = Array.isArray(d.new_customers_by_month) && d.new_customers_by_month.length > 1
    ? d.new_customers_by_month.map((m) => m.count)
    : customerGrowthData.map((m) => m.new);
  const revenueSpark = Array.isArray(d.revenue_by_month) ? d.revenue_by_month.map((m) => m.amount ?? m.total ?? m.revenue) : null;

  const headerProps = {
    title: `${plural} Dashboard`,
    subtitle: `${plural} analytics, KPIs, and performance metrics`,
    icon: Users,
    iconGradient: "from-brand to-brand-hover",
    crumbs: [{ label: "Billing", href: "/billing" }, { label: plural }],
    primaryAction: <EditorOnly><Button variant="primary" icon={UserPlus} onClick={() => navigate("/billing/customers")}>Add {singular}</Button></EditorOnly>,
    lastUpdated,
    onRefresh: () => fetchData(true),
    refreshing,
    onExportCSV: () => handleExport("csv"),
    onExportJSON: () => handleExport("json"),
    dateRange: dateRangeValue,
    onDateRangeChange: setDateRangeValue,
    customStart,
    customEnd,
    onApplyCustomRange: applyCustomRange,
    onResetDateRange: resetDateRange,
  };

  if (loading) {
    return (
      <div className="space-y-8" aria-label={`Loading ${plural.toLowerCase()} dashboard`}>
        <DashboardHeader {...headerProps} />
        {[0, 1, 2].map((row) => (
          <KpiGrid key={row} count={4}>
            {Array.from({ length: 4 }).map((_, i) => <KpiCardSkeleton key={i} />)}
          </KpiGrid>
        ))}
        <div className={DASHBOARD_CHART_GRID_3}>
          <DashboardChartCardSkeleton />
          <DashboardChartCardSkeleton />
          <DashboardChartCardSkeleton />
        </div>
      </div>
    );
  }

  if (error && !kpiData) {
    return (
      <div className="space-y-8">
        <DashboardHeader {...headerProps} />
        <ErrorState message={error} onRetry={() => fetchData(true)} title="Something went wrong" />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <DashboardHeader {...headerProps} />

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700 flex items-center justify-between gap-3">
          <span className="flex items-center gap-2"><AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}</span>
          <button onClick={() => fetchData(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-100 hover:bg-red-200 text-red-700 text-xs font-semibold transition-colors shrink-0">
            <RefreshCw className="h-3.5 w-3.5" /> Retry
          </button>
        </div>
      )}

      <BusinessInsights items={insightItems} />

      <ActionCenter items={actionItems} />

      <KpiSection title={periodLabel} description="Activity in the selected date range">
        <KpiGrid count={4}>
          <KpiCard label={`${periodLabel} Revenue`} value={compactMoney(d.period_revenue)} exact={fullMoney(d.period_revenue)} hint="Collected in the period"
            icon={DollarSign} tone="emerald" to="/billing/payments?status=cleared" spark={revenueSpark} />
          <KpiCard label={`${periodLabel} Invoices`} value={num(d.period_total_invoices)} hint={`${num(d.period_paid_invoices)} paid · ${paidShare}% of invoices`}
            icon={FileText} tone="sky" to="/billing/invoices" progress={paidShare} />
          <KpiCard label={`${periodLabel} Avg Invoice`} value={compactMoney(d.period_avg_invoice_value)} exact={fullMoney(d.period_avg_invoice_value)} hint="Average invoice value"
            icon={TrendingUp} tone="indigo" to="/billing/invoices" />
          <KpiCard label={`New ${plural} (${periodLabel})`} value={num(d.period_new_customers)} hint={`${newThisMonth} joined this month`}
            icon={UserPlus} tone="cyan" to="/billing/customers" spark={newSpark} />
        </KpiGrid>
      </KpiSection>

      <KpiSection title={`${singular} base`} description="All registered records, regardless of date range">
        <KpiGrid count={4}>
          <KpiCard label={`Total ${plural}`} value={num(d.total_customers)} hint="All registered (lifetime)" icon={Users} tone="violet" to="/billing/customers" />
          <KpiCard label="Active" value={num(d.active_customers)} hint={`${activeShare}% of total`} icon={CheckCircle} tone="emerald"
            to="/billing/customers?status=active" progress={activeShare} />
          <KpiCard label="Inactive" value={num(d.inactive_customers)} hint={`${inactiveShare}% of total`} icon={Clock} tone="slate"
            to="/billing/customers?status=inactive" progress={inactiveShare} />
          {/* Lifetime cleared payments ÷ all registered records (the backend's
              basis). It links to its numerator, the all-time cleared-payments
              list, NOT to Customer Reports (different basis, BUG-15). */}
          <KpiCard label={`Avg Revenue/${singular}`} value={compactMoney(d.avg_revenue_per_customer)} exact={fullMoney(d.avg_revenue_per_customer)}
            hint={`Billed revenue ÷ ${d.total_customers || 0} ${(d.total_customers === 1 ? singular : plural).toLowerCase()} (lifetime)`}
            icon={DollarSign} tone="indigo" to="/billing/payments?status=cleared&all_dates=1"
            tooltip="Lifetime collected (cleared) payments divided by all registered records" />
        </KpiGrid>
      </KpiSection>

      <KpiSection title="Revenue & collections" description="Lifetime totals and what is still owed">
        <KpiGrid count={4}>
          <KpiCard label="Total Revenue" value={compactMoney(d.total_revenue)} exact={fullMoney(d.total_revenue)} hint="All time" icon={TrendingUp} tone="sky"
            to="/billing/payments?status=cleared&all_dates=1" />
          <KpiCard label="Outstanding Balance" value={compactMoney(d.outstanding_balance)} exact={fullMoney(d.outstanding_balance)}
            hint={`${num(d.customers_with_outstanding_balance)} ${(d.customers_with_outstanding_balance === 1 ? singular : plural).toLowerCase()} owe`}
            icon={CreditCard} tone="amber" to="/billing/invoices" progress={owingShare} valueClassName={d.outstanding_balance > 0 ? "text-amber-700" : "text-slate-900"} />
          <KpiCard label="Avg Collection Period" value={`${d.avg_collection_time_days || 0} days`} hint="Average days from invoice to payment" icon={Clock} tone="cyan"
            to="/billing/payments?status=cleared" />
          <KpiCard label="Over Credit Limit" value={num(d.customers_over_credit_limit)} hint={d.customers_over_credit_limit ? "Balance above their limit" : "Everyone within limits"}
            icon={Target} tone={d.customers_over_credit_limit ? "rose" : "emerald"} to="/billing/customers?over_credit_limit=1"
            valueClassName={d.customers_over_credit_limit ? "text-rose-700" : "text-slate-900"} />
        </KpiGrid>
      </KpiSection>

      <QuickActions actions={customerQuickActions} />

      <div className="grid gap-6 md:grid-cols-2 items-stretch">
        <DashboardChartCard title={`${singular} Status`}>
          <DashboardChartErrorBoundary>
            {statusData.length === 0 ? (
              <DashboardEmptyPanel title="No status data" message={`${singular} status will appear here`} icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <PieChart>
                  <Pie data={statusData} cx="50%" cy="50%" outerRadius={90} innerRadius={50} paddingAngle={3} dataKey="value">
                    {statusData.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                  </Pie>
                  <Tooltip />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title={`${singular} Growth`}>
          <DashboardChartErrorBoundary>
            {customerGrowthData.length === 0 ? (
              <DashboardEmptyPanel title="No growth data" message={`${singular} growth trends will appear here`} icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <AreaChart data={customerGrowthData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Area type="monotone" dataKey="cumulative" stroke="var(--color-accent-invoicing)" fill="#FFC9A6" strokeWidth={2} name={plural} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title={`${singular} Type`}>
          <DashboardChartErrorBoundary>
            {categoryData.length === 0 ? (
              <DashboardEmptyPanel title="No type data" message={`${singular} types will appear here`} icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <PieChart>
                  <Pie data={categoryData} cx="50%" cy="50%" outerRadius={90} innerRadius={50} paddingAngle={3} dataKey="value">
                    {categoryData.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                  </Pie>
                  <Tooltip />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title="Country Distribution">
          <DashboardChartErrorBoundary>
            {countryData.length === 0 ? (
              <DashboardEmptyPanel title="No country data" message={`${singular} countries will appear here`} icon={Globe} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <PieChart>
                  <Pie data={countryData} cx="50%" cy="50%" outerRadius={90} innerRadius={50} paddingAngle={3} dataKey="value"
                    label={({ percent }) => (percent >= 0.08 ? `${(percent * 100).toFixed(0)}%` : "")}>
                    {countryData.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                  </Pie>
                  <Tooltip formatter={(v, name) => [v, name]} />
                  <Legend formatter={(value) => <span className="text-xs text-slate-600 font-medium">{value}</span>} />
                </PieChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>
      </div>

      <div className={DASHBOARD_CHART_GRID}>
        <DashboardChartCard title={`Revenue by ${singular}`}>
          <DashboardChartErrorBoundary>
            {revenueChartData.length === 0 ? (
              <DashboardEmptyPanel title="No revenue data" message={`Revenue by ${singular.toLowerCase()} will appear here`} icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={revenueChartData} margin={{ bottom: 12 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} interval={0} angle={-20} textAnchor="end" height={50}
                    tickFormatter={(v) => (v.length > 12 ? `${v.slice(0, 12)}…` : v)} />
                  <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <Tooltip formatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <Bar dataKey="revenue" fill="var(--color-accent-invoicing)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title={`Outstanding by ${singular}`}>
          <DashboardChartErrorBoundary>
            {outstandingChartData.length === 0 ? (
              <DashboardEmptyPanel title="No outstanding data" message="Outstanding balances will appear here" icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={outstandingChartData} margin={{ bottom: 12 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} interval={0} angle={-20} textAnchor="end" height={50}
                    tickFormatter={(v) => (v.length > 12 ? `${v.slice(0, 12)}…` : v)} />
                  <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <Tooltip formatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <Bar dataKey="outstanding" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>
      </div>

      <div className={DASHBOARD_CHART_GRID_3}>
        <DashboardChartCard title="Account snapshot">
          <DashboardChartErrorBoundary>
            <div className="grid grid-cols-2 gap-2.5">
              {[
                { label: "Paid invoices", value: num(d.paid_invoices), to: "/billing/invoices?status=paid", cls: "bg-emerald-50/80 text-emerald-700 border-emerald-100 hover:border-emerald-300" },
                { label: "Unpaid invoices", value: num(Math.max((d.total_invoices || 0) - (d.paid_invoices || 0), 0)), to: "/billing/invoices", cls: "bg-amber-50/80 text-amber-700 border-amber-100 hover:border-amber-300" },
                { label: "Open quotations", value: num(d.open_quotations), to: "/billing/quotations", cls: "bg-violet-50/80 text-violet-700 border-violet-100 hover:border-violet-300" },
                { label: "Active subscriptions", value: num(d.active_subscriptions), to: "/billing/subscriptions", cls: "bg-sky-50/80 text-sky-700 border-sky-100 hover:border-sky-300" },
                { label: "Active contracts", value: num(d.active_contracts), to: "/billing/contracts", cls: "bg-cyan-50/80 text-cyan-700 border-cyan-100 hover:border-cyan-300" },
                { label: "Credit notes", value: compactMoney(d.credit_notes_total), title: fullMoney(d.credit_notes_total), to: "/billing/credit-notes", cls: "bg-indigo-50/80 text-indigo-700 border-indigo-100 hover:border-indigo-300" },
                { label: "Refunds", value: compactMoney(d.refunds_total), title: fullMoney(d.refunds_total), to: "/billing/refunds", cls: "bg-rose-50/80 text-rose-700 border-rose-100 hover:border-rose-300", wide: true },
              ].map((x) => (
                <button key={x.label} type="button" onClick={() => navigate(x.to)} title={x.title}
                  className={`group flex items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-left transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${x.cls} ${x.wide ? "col-span-2" : ""}`}>
                  <span className="min-w-0">
                    <span className="block truncate text-[11px] font-medium uppercase tracking-wide text-slate-500">{x.label}</span>
                    <span className="block truncate text-lg font-bold tabular-nums">{x.value}</span>
                  </span>
                  <ChevronRight size={15} className="shrink-0 opacity-0 transition-all duration-200 group-hover:translate-x-0.5 group-hover:opacity-70" />
                </button>
              ))}
            </div>
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title={`Top ${plural} by Revenue`}
          action={<button onClick={() => navigate("/billing/customers")} className="text-sm font-medium text-[var(--color-accent-invoicing)] hover:text-[var(--color-accent-invoicing-hover)] flex items-center gap-1">View All <ChevronRight size={14} /></button>}>
          <DashboardChartErrorBoundary>
            {topCustomersChartData.length === 0 ? (
              <DashboardEmptyPanel title={`No top ${plural.toLowerCase()} data`} message={`Top ${plural.toLowerCase()} by revenue will appear here`} icon={Inbox} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={topCustomersChartData} layout="vertical" margin={{ left: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} width={90}
                    tickFormatter={(v) => (v.length > 14 ? `${v.slice(0, 14)}…` : v)} />
                  <Tooltip formatter={(v) => formatDisplayCurrency(v, baseCurrency)} />
                  <Bar dataKey="revenue" fill="var(--color-accent-invoicing)" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title="Recent Activity"
          action={<button onClick={() => navigate("/billing/customers")} className="text-sm font-medium text-[var(--color-accent-invoicing)] hover:text-[var(--color-accent-invoicing-hover)] flex items-center gap-1">View All <ChevronRight size={14} /></button>}>
          <DashboardChartErrorBoundary>
            {recentActivity.length === 0 ? (
              <DashboardEmptyPanel title="No recent activity" message="Issued invoices, payments and accepted quotes will appear here" icon={Activity} ctaText="Create Invoice" onCtaClick={() => navigate("/billing/invoices/create")} />
            ) : (
              <ul className="space-y-3">
                {recentActivity.map((e) => {
                  const meta = ACTIVITY_META[e.type] || { label: e.type, tone: "bg-slate-100 text-slate-600" };
                  return (
                    <li key={`${e.type}-${e.reference}`}>
                      <button type="button" onClick={() => navigate(e.link)}
                        className="flex w-full items-center gap-3 rounded-lg p-2 text-left transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30">
                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${meta.tone}`}>{meta.label}</span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-medium text-slate-800">{e.customer_name}</span>
                          <span className="block truncate text-xs text-slate-500">{e.reference} · {formatDisplayCurrency(e.amount, e.currency)} · {formatRelativeTime(e.at)}</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>
      </div>
    </div>
  );
}
