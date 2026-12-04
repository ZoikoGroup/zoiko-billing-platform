import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import {
  Download, RefreshCw, DollarSign, TrendingUp, PieChart as PieChartIcon, BarChart3, Box, UserMinus, UserPlus, CalendarClock,
  Package, Layers, Gauge, Award, Repeat, ShieldCheck, PauseCircle, AlertTriangle, ChevronRight, CalendarRange, Tag,
} from "lucide-react";
import {
  BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, AreaChart, Area,
} from "recharts";
import HRPage from "../../../components/HRPage";
import { productApi, subscriptionApi, dashboardApi } from "../../../service/billingService";
import { useCurrency } from "../utils/CurrencyContext";
import { resolveDateRange } from "../utils/DateRangeContext";
import { extractArray, formatCompactMoney } from "../../../utils/billing-helpers";
import { Spinner, ErrorState, EmptyState, DateRangeFilter, useDateRange, ExportMenu } from "../../../components/billing-shared";
import { filterByDateRange, downloadExcel, downloadJSON, downloadCSV } from "../../../utils/export-helpers";
import { KpiGrid, KpiCard } from "../utils/KpiGrid";

const COLORS = ["var(--color-accent-invoicing)", "#FF9B4D", "#FFC9A6", "#f59e0b", "#10b981", "#ef4444", "#3b82f6", "#ec4898", "#14b8a6", "#f97316"];

const PRESETS = [
  { id: "this_month", label: "This Month" },
  { id: "this_quarter", label: "This Quarter" },
  { id: "custom", label: "Custom" },
];

const TABS = [
  { key: "revenue", label: "Revenue", icon: DollarSign },
  { key: "performance", label: "Performance", icon: TrendingUp },
  { key: "utilization", label: "Utilization", icon: BarChart3 },
  { key: "category", label: "Category", icon: PieChartIcon },
  { key: "usage", label: "Usage", icon: Box },
];

// Chart / table panel with an icon header that tints on hover.
function Panel({ icon: Icon, title, description, action, children, panelRef }) {
  return (
    <section ref={panelRef} className="group/panel scroll-mt-24 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm transition-shadow duration-200 hover:shadow-md hover:shadow-slate-200/60">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          {Icon && (
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-50 text-slate-500 ring-1 ring-slate-100 transition-colors duration-200 group-hover/panel:bg-brand-50 group-hover/panel:text-brand-600">
              <Icon size={17} />
            </span>
          )}
          <div>
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
          </div>
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

// Recharts tooltip in the same style as the KPI tooltips.
function ChartTip({ active, payload, label, format = (v) => v }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl bg-slate-900 px-3 py-2 text-xs text-white shadow-lg">
      {label != null && <p className="mb-1 font-semibold">{label}</p>}
      {payload.map((p) => (
        <p key={p.dataKey || p.name} className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color || p.payload?.color || p.fill }} />
          <span className="text-slate-300">{p.name}</span>
          <span className="ml-auto font-semibold tabular-nums">{format(p.value)}</span>
        </p>
      ))}
    </div>
  );
}

const RANK_STYLES = ["bg-amber-100 text-amber-700 ring-amber-200", "bg-slate-100 text-slate-600 ring-slate-200", "bg-orange-100 text-orange-700 ring-orange-200"];
const ExportButton = ({ onClick }) => (
  <button type="button" onClick={onClick}
    className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-200 hover:text-slate-800">
    <Download className="h-3.5 w-3.5" /> Export
  </button>
);

export default function ProductReportsPage() {
  const navigate = useNavigate();
  const { formatCurrency, baseCurrency } = useCurrency();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange();
  const [activeTab, setActiveTab] = useState("revenue");
  const [refreshing, setRefreshing] = useState(false);
  const topListRef = useRef(null);
  const tableRef = useRef(null);

  const [products, setProducts] = useState([]);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [errorProducts, setErrorProducts] = useState(null);

  // Canonical figures: catalog counts by real state and billed revenue per
  // product (GET /products/catalog-summary, /products/revenue-by-product).
  const [summary, setSummary] = useState(null);
  // Full-dataset subscription analytics (GET /subscriptions/summary) for the selected period.
  const [subSummary, setSubSummary] = useState(null);
  const [productRevenue, setProductRevenue] = useState([]);
  const [loadingInvoices, setLoadingInvoices] = useState(false);
  const [errorInvoices, setErrorInvoices] = useState(null);

  const [subscriptions, setSubscriptions] = useState([]);
  const [loadingSubs, setLoadingSubs] = useState(false);
  const [errorSubs, setErrorSubs] = useState(null);

  const [categories, setCategories] = useState(null);
  const [loadingCats, setLoadingCats] = useState(false);
  const [errorCats, setErrorCats] = useState(null);

  const [usageProducts, setUsageProducts] = useState(null);
  const [loadingUsage, setLoadingUsage] = useState(false);
  const [errorUsage, setErrorUsage] = useState(null);

  const [revenueData, setRevenueData] = useState([]);
  const [loadingRevenue, setLoadingRevenue] = useState(false);
  const [errorRevenue, setErrorRevenue] = useState(null);

  const fetchProducts = useCallback(async () => {
    try { setLoadingProducts(true); setErrorProducts(null); const data = await productApi.list({ per_page: 100 }); setProducts(extractArray(data)); }
    catch (err) { setErrorProducts(err.message || "Failed to load products"); }
    finally { setLoadingProducts(false); }
  }, []);

  const fetchInvoices = useCallback(async () => {
    try {
      setLoadingInvoices(true); setErrorInvoices(null);
      const [sum, rev] = await Promise.all([productApi.getCatalogSummary(), productApi.getRevenueByProduct({ limit: 200 })]);
      setSummary(sum || null);
      setProductRevenue(Array.isArray(rev) ? rev : []);
    }
    catch (err) { setErrorInvoices(err?.detail || err?.message || "Failed to load product figures"); }
    finally { setLoadingInvoices(false); }
  }, []);

  const fetchSubscriptions = useCallback(async () => {
    try {
      setLoadingSubs(true); setErrorSubs(null);
      const { date_from: from, date_to: to } = range && range !== "all_time" ? resolveDateRange(range, customStart, customEnd) : {};
      const [data, sum] = await Promise.all([
        subscriptionApi.list({ per_page: 100 }),
        subscriptionApi.summary({ date_from: from || undefined, date_to: to ? `${to}T23:59:59` : undefined }),
      ]);
      setSubscriptions(extractArray(data)); setSubSummary(sum || null);
    }
    catch (err) { setErrorSubs(err.message || "Failed to load subscriptions"); }
    finally { setLoadingSubs(false); }
  }, [range, customStart, customEnd]);

  const fetchCategories = useCallback(async () => {
    // root_only defaults to true server-side, which hid subcategories.
    try { setLoadingCats(true); setErrorCats(null); const data = await productApi.listCategories({ per_page: 100, root_only: false }); setCategories(extractArray(data)); }
    catch (err) { setErrorCats(err.message || "Failed to load categories"); }
    finally { setLoadingCats(false); }
  }, []);

  const fetchUsage = useCallback(async () => {
    try { setLoadingUsage(true); setErrorUsage(null); const data = await productApi.listUsageBillable(); setUsageProducts(extractArray(data)); }
    catch (err) { setErrorUsage(err.message || "Failed to load usage products"); }
    finally { setLoadingUsage(false); }
  }, []);

  const fetchRevenue = useCallback(async () => {
    try { setLoadingRevenue(true); setErrorRevenue(null); const data = await dashboardApi.getMonthlyRevenue(12);
      const raw = Array.isArray(data) ? data : data?.monthly_revenue || data?.data || data?.items || [];
      const mapped = raw.map((r) => ({
        month: r.month || r.label || "",
        revenue: parseFloat(r.revenue || r.amount || r.total || 0),
      })).filter((r) => r.month);
      setRevenueData(mapped);
    }
    catch (err) { setErrorRevenue(err.message || "Failed to load revenue data"); }
    finally { setLoadingRevenue(false); }
  }, []);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    await Promise.allSettled([fetchProducts(), fetchInvoices(), fetchSubscriptions(), fetchCategories(), fetchUsage(), fetchRevenue()]);
    setRefreshing(false);
  }, [fetchProducts, fetchInvoices, fetchSubscriptions, fetchCategories, fetchUsage, fetchRevenue]);

  useEffect(() => { fetchProducts(); }, [fetchProducts]);
  useEffect(() => { if (activeTab === "revenue") { fetchRevenue(); } }, [activeTab, fetchRevenue]);
  useEffect(() => { if (activeTab === "performance") { fetchInvoices(); } }, [activeTab, fetchInvoices]);
  useEffect(() => { if (activeTab === "utilization") { Promise.allSettled([fetchSubscriptions(), fetchInvoices()]); } }, [activeTab, fetchSubscriptions, fetchInvoices]);
  useEffect(() => { if (activeTab === "category") { Promise.allSettled([fetchCategories(), fetchProducts()]); } }, [activeTab, fetchCategories, fetchProducts]);
  useEffect(() => { if (activeTab === "usage") { fetchUsage(); } }, [activeTab, fetchUsage]);

  const fProducts = useMemo(() => filterByDateRange(products, "created_at", range, customStart, customEnd), [products, range, customStart, customEnd]);
  const fSubscriptions = useMemo(() => filterByDateRange(subscriptions, "created_at", range, customStart, customEnd), [subscriptions, range, customStart, customEnd]);

  const money = (v, cur = baseCurrency) => formatCurrency(Number(v) || 0, cur);
  const compact = (v) => formatCompactMoney(Number(v) || 0, baseCurrency);
  const share = (part, whole) => (whole ? Math.round(((Number(part) || 0) / Number(whole)) * 100) : 0);

  const totalProductPrice = fProducts.reduce((sum, p) => sum + parseFloat(p.default_price || 0), 0);
  const averageProductPrice = fProducts.length ? totalProductPrice / fProducts.length : 0;
  const usageProductCount = fProducts.filter((p) => p.product_type === "usage").length;

  const counts = summary?.products || { active: 0, inactive: 0, archived: 0, total: 0 };
  const statusData = [
    { name: "Active", value: counts.active, color: "#10b981" },
    { name: "Inactive", value: counts.inactive, color: "#6b7280" },
    { name: "Archived", value: counts.archived, color: "#94a3b8" },
  ].filter((d) => d.value > 0);
  const billedProductRevenue = productRevenue.reduce((s2, r) => s2 + (Number(r.revenue) || 0), 0);
  const rankedRevenue = useMemo(() => [...productRevenue].sort((a, b) => (Number(b.revenue) || 0) - (Number(a.revenue) || 0)).slice(0, 10), [productRevenue]);

  const typeData = [
    { name: "Service", value: fProducts.filter((p) => p.product_type === "service").length, color: "var(--color-accent-invoicing)" },
    { name: "Good", value: fProducts.filter((p) => p.product_type === "good").length, color: "#FF9B4D" },
    { name: "Subscription", value: fProducts.filter((p) => p.product_type === "subscription").length, color: "#10b981" },
    { name: "Usage", value: fProducts.filter((p) => p.product_type === "usage").length, color: "#f59e0b" },
    { name: "Retainer", value: fProducts.filter((p) => p.product_type === "retainer").length, color: "#f97316" },
    { name: "Other", value: fProducts.filter((p) => p.product_type === "other").length, color: "#6b7280" },
  ].filter((d) => d.value > 0);

  const categoryProductCount = (categories || []).map((c, i) => ({
    id: c.id,
    name: c.name,
    count: c.product_count || c.products_count || 0,
    color: COLORS[i % COLORS.length],
  })).filter((c) => c.count > 0).sort((a, b) => b.count - a.count);
  const categorizedTotal = categoryProductCount.reduce((s2, c) => s2 + c.count, 0);

  const productTypeCatalogCount = typeData.map((d) => ({ name: d.name, count: d.value, color: d.color }));
  // Status breakdown, churn and growth come from the full-dataset summary for the
  // selected period (the same source as the Subscriptions page), not from the
  // first 100 rows of the list.
  const ss = subSummary || {};
  const subscriptionStatusData = [
    { name: "Active", value: ss.active_count || 0, color: "#10b981" },
    { name: "Paused", value: ss.paused_count || 0, color: "#f59e0b" },
    { name: "Past Due", value: ss.past_due_count || 0, color: "#f97316" },
    { name: "Cancelled", value: ss.cancelled_count || 0, color: "#ef4444" },
    { name: "Expired", value: ss.expired_count || 0, color: "#94a3b8" },
  ].filter((d) => d.value > 0);

  const subChurn = {
    total: ss.total || 0,
    cancelled: ss.churned_count || 0,
    active: ss.active_count || 0,
    churnRate: ss.churn_rate ?? null,          // null = no subscriptions: show "—", never 0.0%
    retentionRate: ss.retention_rate ?? null,
  };
  const pct = (v) => (v == null ? "—" : `${v.toFixed(1)}%`);
  const subTrend = ss.monthly || [];

  // Revenue tab figures (trailing 12 months, from the monthly revenue series).
  const revenueStats = useMemo(() => {
    const total = revenueData.reduce((s2, r) => s2 + r.revenue, 0);
    const withRevenue = revenueData.filter((r) => r.revenue > 0);
    const best = revenueData.reduce((m, r) => (!m || r.revenue > m.revenue ? r : m), null);
    const last = revenueData[revenueData.length - 1] || null;
    const prev = revenueData[revenueData.length - 2] || null;
    const mom = last && prev && prev.revenue > 0 ? ((last.revenue - prev.revenue) / prev.revenue) * 100 : null;
    return { total, best, last, mom, avg: withRevenue.length ? total / withRevenue.length : 0, activeMonths: withRevenue.length };
  }, [revenueData]);

  const usageActive = (usageProducts || []).filter((p) => p.status === "active").length;
  const usageUnits = new Set((usageProducts || []).map((p) => p.unit_label).filter(Boolean)).size;
  const usageAvgPrice = (usageProducts || []).length ? (usageProducts || []).reduce((s2, p) => s2 + (Number(p.default_price) || 0), 0) / usageProducts.length : 0;

  const scrollTo = (ref) => ref.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });

  const [exportLoading, setExportLoading] = useState(null);
  const handleExcelExport = async () => {
    setExportLoading("excel");
    try {
      const rows = fProducts.map((p) => [p.id, p.name, p.default_price, p.status, p.product_type]);
      await downloadExcel(rows, ["id", "name", "default_price", "status", "product_type"], "products-report.xlsx");
    }
    catch (e) { /* Excel export failed */ } finally { setExportLoading(null); }
  };
  const handleAllExport = async (format) => {
    setExportLoading(format);
    try {
      if (format === "json") await downloadJSON({ products: fProducts, product_revenue: productRevenue, subscriptions: fSubscriptions }, "products-data.json");
      else if (format === "csv") {
        const rows = fProducts.map((p) => [p.id, p.name, p.default_price, p.status]);
        await downloadCSV(rows, ["id", "name", "default_price", "status"], "products.csv");
      }
      else if (format === "excel") await handleExcelExport();
    } catch (e) { /* Export failed */ } finally { setExportLoading(null); }
  };

  // Counts shown on a tab once its figures are known.
  const tabCount = {
    performance: summary ? counts.total : null,
    category: categories ? categoryProductCount.length : null,
    usage: usageProducts ? usageProducts.length : null,
  };

  const renderTabNav = () => (
    <nav aria-label="Report sections" className="inline-flex max-w-full gap-1 overflow-x-auto rounded-2xl border border-slate-200 bg-slate-50/80 p-1">
      {TABS.map((tab) => {
        const Icon = tab.icon;
        const on = activeTab === tab.key;
        const count = tabCount[tab.key];
        return (
          <button key={tab.key} type="button" onClick={() => setActiveTab(tab.key)} aria-current={on ? "page" : undefined}
            className={`inline-flex items-center gap-2 whitespace-nowrap rounded-xl px-3.5 py-2 text-sm font-medium transition-all duration-150 ${
              on ? "bg-white text-brand-700 shadow-sm ring-1 ring-slate-200" : "text-slate-500 hover:bg-white/70 hover:text-slate-800"
            }`}>
            <Icon className="h-4 w-4" /> {tab.label}
            {count != null && (
              <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${on ? "bg-brand-50 text-brand-700" : "bg-slate-200/70 text-slate-600"}`}>{count}</span>
            )}
          </button>
        );
      })}
    </nav>
  );

  return (
    <HRPage title="Product Reports" subtitle="Product analytics and reporting">

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="mr-1 inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
          <CalendarClock size={14} /> Quick ranges
        </span>
        {PRESETS.map((preset) => (
          <button key={preset.id} onClick={() => setRange(preset.id)}
            className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-all duration-150 ${
              range === preset.id ? "border-brand-600 bg-brand-600 text-white shadow-sm" : "border-slate-200 bg-white text-slate-600 hover:-translate-y-px hover:bg-brand-50 hover:text-brand-700 hover:shadow-sm"
            }`}>
            {preset.label}
          </button>
        ))}
      </div>

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        {renderTabNav()}
        <div className="flex flex-wrap items-center gap-2">
          <DateRangeFilter value={range} onChange={setRange} customStart={customStart} customEnd={customEnd}
            onCustomStartChange={setCustomStart} onCustomEndChange={setCustomEnd} />
          <ExportMenu
            onExportExcel={() => handleAllExport("excel")}
            onExportCSV={() => handleAllExport("csv")}
            onExportJSON={() => handleAllExport("json")}
          />
          <button onClick={refreshAll} disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200 disabled:opacity-50">
            <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
      </div>

      {activeTab === "revenue" && (
        <div className="space-y-6">
          {loadingRevenue ? <Spinner /> : errorRevenue && revenueData.length === 0 ? (
            <ErrorState message={errorRevenue} onRetry={fetchRevenue} />
          ) : revenueData.length === 0 ? (
            <EmptyState icon={DollarSign} title="No revenue data" message="Invoice and dashboard data will appear here once available." />
          ) : (
            <>
              <KpiGrid count={4}>
                <KpiCard label="12-month revenue" value={compact(revenueStats.total)} exact={money(revenueStats.total)} hint={`${revenueStats.activeMonths} of ${revenueData.length} months with revenue`}
                  icon={DollarSign} tone="violet" spark={revenueData.map((r) => r.revenue)} to="/billing/payments?status=cleared&all_dates=1"
                  tooltip="Monthly revenue over the trailing 12 months (not limited by the date range above)" />
                <KpiCard label="Latest month" value={compact(revenueStats.last?.revenue)} exact={money(revenueStats.last?.revenue)} hint={revenueStats.last?.month}
                  icon={CalendarRange} tone="sky" to="/billing/invoices"
                  trend={revenueStats.mom == null ? null : { value: `${Math.abs(revenueStats.mom).toFixed(1)}% MoM`, direction: revenueStats.mom >= 0 ? "up" : "down" }}
                  tooltip="The most recent month in the series, compared with the month before" />
                <KpiCard label="Best month" value={compact(revenueStats.best?.revenue)} exact={money(revenueStats.best?.revenue)} hint={revenueStats.best?.month}
                  icon={Award} tone="amber" progress={share(revenueStats.best?.revenue, revenueStats.total)}
                  onClick={() => setActiveTab("performance")}
                  tooltip="Highest month in the last 12; the bar is its share of the 12-month total. Click to see which products sell most" />
                <KpiCard label="Monthly average" value={compact(revenueStats.avg)} exact={money(revenueStats.avg)} hint="Across months with revenue"
                  icon={TrendingUp} tone="emerald" progress={revenueStats.best?.revenue ? share(revenueStats.avg, revenueStats.best.revenue) : null}
                  onClick={() => setActiveTab("performance")} tooltip="Average of the months that had revenue; the bar compares it with the best month" />
              </KpiGrid>
              <Panel icon={TrendingUp} title="Revenue trend" description="Trailing 12 months of revenue">
                <ResponsiveContainer width="100%" height={300}>
                  <AreaChart data={revenueData}>
                    <defs>
                      <linearGradient id="prRevGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--color-accent-invoicing)" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="var(--color-accent-invoicing)" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                    <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => compact(v)} />
                    <Tooltip content={<ChartTip format={(v) => money(v)} />} />
                    <Area type="monotone" dataKey="revenue" stroke="var(--color-accent-invoicing)" fill="url(#prRevGrad)" strokeWidth={2.5} name="Revenue" activeDot={{ r: 5 }} />
                  </AreaChart>
                </ResponsiveContainer>
              </Panel>
            </>
          )}
        </div>
      )}

      {activeTab === "performance" && (
        <div className="space-y-6">
          {loadingProducts || loadingInvoices ? <Spinner /> : (errorProducts || errorInvoices) ? <ErrorState message={errorProducts || errorInvoices} onRetry={() => { fetchProducts(); fetchInvoices(); }} /> : (
            <>
              <KpiGrid count={4}>
                <KpiCard label="Total Products" value={counts.total.toLocaleString()} hint={`${counts.active} active · ${counts.inactive} inactive · ${counts.archived} archived`}
                  icon={Package} tone="indigo" to="/billing/products" progress={share(counts.active, counts.total)}
                  tooltip="Every product record; the bar is the active share" />
                <KpiCard label="Billed Product Revenue" value={compact(billedProductRevenue)} exact={money(billedProductRevenue)}
                  hint={`${productRevenue.length} ${productRevenue.length === 1 ? "product" : "products"} billed`}
                  icon={DollarSign} tone="violet" onClick={() => scrollTo(topListRef)}
                  tooltip="Revenue on product lines across all issued invoices. Click to see the ranking" />
                <KpiCard label="Usage Products" value={usageProductCount.toLocaleString()} hint="Metered, billed by usage"
                  icon={Gauge} tone="orange" onClick={() => setActiveTab("usage")} progress={share(usageProductCount, fProducts.length)}
                  tooltip="Products of type Usage in the selected range; the bar is their share. Click for the usage report" />
                <KpiCard label="Avg Price/Product" value={compact(averageProductPrice)} exact={money(averageProductPrice)} hint="Average list price"
                  icon={Tag} tone="sky" to="/billing/products/pricing-plans" tooltip="Average default price of products created in the selected range" />
              </KpiGrid>

              <Panel icon={Award} title="Top products by billed revenue" description="Across all issued invoices · click a product to open it" panelRef={topListRef}>
                {rankedRevenue.length === 0 ? <EmptyState icon={Award} title="No billed products yet" message="Products appear here once they are on an issued invoice." /> : (
                  <ul className="space-y-0.5">
                    {rankedRevenue.map((r, i) => {
                      const rev = Number(r.revenue) || 0;
                      const top = Number(rankedRevenue[0].revenue) || 1;
                      return (
                        <li key={r.product_id}>
                          <button type="button" onClick={() => navigate(`/billing/products/${r.product_id}`)}
                            className="group flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left transition-all duration-150 hover:bg-slate-50 hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                            <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold ring-1 ${RANK_STYLES[i] || "bg-white text-slate-500 ring-slate-200"}`}>{i + 1}</span>
                            <span className="min-w-0 flex-1">
                              <span className="mb-1 flex items-center justify-between gap-2">
                                <span className="truncate text-sm font-medium text-slate-700 group-hover:text-slate-900">{r.product_name || `Product #${r.product_id}`}</span>
                                <span className="shrink-0 text-sm font-semibold tabular-nums text-slate-800">{money(rev)}</span>
                              </span>
                              <span className="flex items-center gap-2">
                                <span className="block h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                                  <span className="block h-full rounded-full bg-gradient-to-r from-violet-500 to-indigo-500" style={{ width: `${Math.max(4, (rev / top) * 100)}%` }} />
                                </span>
                                <span className="w-24 shrink-0 text-right text-[11px] tabular-nums text-slate-500">
                                  {share(rev, billedProductRevenue)}% · {(r.line_count || 0).toLocaleString()} lines
                                </span>
                              </span>
                            </span>
                            <ChevronRight size={15} className="shrink-0 text-slate-300 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100" />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Panel>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <Panel icon={PieChartIcon} title="Product status distribution" description="Active, inactive and archived products">
                  {statusData.length === 0 ? <EmptyState icon={TrendingUp} title="No data" /> : (
                    <ResponsiveContainer width="100%" height={280}>
                      <PieChart>
                        <Pie data={statusData} cx="50%" cy="50%" innerRadius={62} outerRadius={100} paddingAngle={3} dataKey="value" label={({ name, value }) => `${name}: ${value}`}>
                          {statusData.map((entry, i) => <Cell key={i} fill={entry.color} className="outline-none transition-opacity hover:opacity-80" />)}
                        </Pie>
                        <Tooltip content={<ChartTip />} />
                      </PieChart>
                    </ResponsiveContainer>
                  )}
                </Panel>
                <Panel icon={BarChart3} title="Product type breakdown" description="Products created in the selected range, by type">
                  {typeData.length === 0 ? <EmptyState icon={PieChartIcon} title="No data" /> : (
                    <ResponsiveContainer width="100%" height={280}>
                      <BarChart data={typeData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                        <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                        <Tooltip cursor={{ fill: "#f8fafc" }} content={<ChartTip />} />
                        <Bar dataKey="value" name="Products" radius={[6, 6, 0, 0]}>
                          {typeData.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </Panel>
              </div>
            </>
          )}
        </div>
      )}

      {activeTab === "utilization" && (
        <div className="space-y-6">
          {loadingInvoices || loadingSubs ? <Spinner /> : (errorInvoices || errorSubs) ? <ErrorState message={errorInvoices || errorSubs} onRetry={() => { fetchInvoices(); fetchSubscriptions(); }} /> : (
            <>
              <KpiGrid count={8}>
                <KpiCard label="Total Subscriptions" value={String(subSummary ? subSummary.total : fSubscriptions.length)} hint="In the selected period"
                  icon={Repeat} tone="indigo" to="/billing/subscriptions" />
                <KpiCard label="Active Subs" value={String(subChurn.active)} hint={subChurn.total ? `${share(subChurn.active, subChurn.total)}% of subscriptions` : "No subscriptions yet"}
                  icon={UserPlus} tone="emerald" to="/billing/subscriptions" progress={subChurn.total ? share(subChurn.active, subChurn.total) : null} />
                <KpiCard label="Churned" value={String(subChurn.cancelled)} hint="Cancelled or expired"
                  icon={UserMinus} tone="rose" to="/billing/subscriptions" />
                <KpiCard label="Churn Rate" value={pct(subChurn.churnRate)} hint={`${subChurn.cancelled} of ${subChurn.total} subscriptions`}
                  icon={TrendingUp} tone={(subChurn.churnRate ?? 0) > 10 ? "rose" : "emerald"}
                  valueClassName={subChurn.churnRate == null ? "text-slate-900" : (subChurn.churnRate > 10 ? "text-rose-700" : "text-emerald-700")}
                  progress={subChurn.churnRate} onClick={() => scrollTo(tableRef)}
                  tooltip="Churned subscriptions as a share of all subscriptions in the period. Click for the monthly trend" />
                <KpiCard label="Retention Rate" value={pct(subChurn.retentionRate)} hint="Not cancelled or expired"
                  icon={ShieldCheck} tone="sky" progress={subChurn.retentionRate} onClick={() => scrollTo(tableRef)}
                  tooltip="Subscriptions still running as a share of all subscriptions in the period" />
                <KpiCard label="Paused" value={String(ss.paused_count || 0)} hint="Billing on hold"
                  icon={PauseCircle} tone="amber" to="/billing/subscriptions" />
                <KpiCard label="Past Due" value={String(ss.past_due_count || 0)} hint="Renewal payment outstanding"
                  icon={AlertTriangle} tone={ss.past_due_count ? "orange" : "slate"} to="/billing/subscriptions" />
                <KpiCard label="Products Billed" value={String(productRevenue.length)} hint="On at least one issued invoice"
                  icon={Package} tone="violet" onClick={() => setActiveTab("performance")}
                  tooltip="Distinct products on issued invoices. Click for the revenue ranking" />
              </KpiGrid>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <Panel icon={BarChart3} title="Product catalog by type" description="Products created in the selected range">
                  {productTypeCatalogCount.length === 0 ? (
                    <EmptyState icon={BarChart3} title="No product type data" />
                  ) : (
                    <ResponsiveContainer width="100%" height={280}>
                      <BarChart data={productTypeCatalogCount}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                        <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                        <Tooltip cursor={{ fill: "#f8fafc" }} content={<ChartTip />} />
                        <Bar dataKey="count" radius={[6, 6, 0, 0]} name="Products">
                          {productTypeCatalogCount.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  )}
                </Panel>

                <Panel icon={PieChartIcon} title="Subscription status breakdown" description="Across the selected period">
                  {subscriptionStatusData.length === 0 ? (
                    <EmptyState icon={Box} title="No subscriptions" />
                  ) : (
                    <ResponsiveContainer width="100%" height={280}>
                      <PieChart>
                        <Pie data={subscriptionStatusData} cx="50%" cy="50%" innerRadius={62} outerRadius={100} paddingAngle={3} dataKey="value" label={({ name, value }) => `${name}: ${value}`}>
                          {subscriptionStatusData.map((entry, i) => <Cell key={i} fill={entry.color} className="outline-none transition-opacity hover:opacity-80" />)}
                        </Pie>
                        <Tooltip content={<ChartTip />} />
                      </PieChart>
                    </ResponsiveContainer>
                  )}
                </Panel>
              </div>

              <Panel icon={TrendingUp} title="Subscription growth & churn" description="Monthly additions vs churned subscriptions" panelRef={tableRef}>
                {subTrend.length === 0 ? (
                  <EmptyState icon={TrendingUp} title="No subscription history" />
                ) : (
                  <ResponsiveContainer width="100%" height={300}>
                    <AreaChart data={subTrend}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                      <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                      <Tooltip content={<ChartTip />} />
                      <Area type="monotone" dataKey="added" stroke="#10b981" fill="#a7f3d0" strokeWidth={2} name="Added" activeDot={{ r: 5 }} />
                      <Area type="monotone" dataKey="churned" stroke="#ef4444" fill="#fecaca" strokeWidth={2} name="Churned" activeDot={{ r: 5 }} />
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </Panel>
            </>
          )}
        </div>
      )}

      {activeTab === "category" && (
        <div className="space-y-6">
          {loadingCats ? <Spinner /> : errorCats ? <ErrorState message={errorCats} onRetry={fetchCategories} /> : categoryProductCount.length === 0 ? (
            <EmptyState icon={PieChartIcon} title="No category data" message="Categories with products will appear here." />
          ) : (
            <>
              <KpiGrid count={4}>
                <KpiCard label="Categories in use" value={String(categoryProductCount.length)} hint={`${(categories || []).length} categories in total`}
                  icon={Layers} tone="sky" to="/billing/products/categories" progress={share(categoryProductCount.length, (categories || []).length)}
                  tooltip="Categories that hold at least one product; the bar is their share of all categories" />
                <KpiCard label="Categorized products" value={categorizedTotal.toLocaleString()} hint="Products assigned to a category"
                  icon={Package} tone="indigo" onClick={() => scrollTo(tableRef)} tooltip="Click for the per-category breakdown" />
                <KpiCard label="Largest category" value={categoryProductCount[0]?.name || "—"} hint={`${categoryProductCount[0]?.count || 0} products · ${share(categoryProductCount[0]?.count, categorizedTotal)}%`}
                  icon={Award} tone="amber" progress={share(categoryProductCount[0]?.count, categorizedTotal)} to="/billing/products/categories" />
                <KpiCard label="Avg per category" value={(categorizedTotal / (categoryProductCount.length || 1)).toFixed(1)} hint="Products per category in use"
                  icon={BarChart3} tone="emerald" onClick={() => scrollTo(tableRef)} />
              </KpiGrid>
              <Panel icon={BarChart3} title="Products by category" description="Number of products in each category"
                action={<ExportButton onClick={() => downloadJSON(categoryProductCount, "products-by-category.json")} />}>
                <ResponsiveContainer width="100%" height={320}>
                  <BarChart data={categoryProductCount}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                    <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                    <Tooltip cursor={{ fill: "#f8fafc" }} content={<ChartTip />} />
                    <Bar dataKey="count" name="Products" radius={[6, 6, 0, 0]}>
                      {categoryProductCount.map((entry, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </Panel>
              <Panel icon={Layers} title="Category details" description="Share of categorized products" panelRef={tableRef}>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-slate-100">
                        <th scope="col" className="px-3 py-3 text-left text-xs font-medium uppercase tracking-wider text-slate-500">Category</th>
                        <th scope="col" className="px-3 py-3 text-left text-xs font-medium uppercase tracking-wider text-slate-500">Share</th>
                        <th scope="col" className="px-3 py-3 text-right text-xs font-medium uppercase tracking-wider text-slate-500">Products</th>
                      </tr>
                    </thead>
                    <tbody>
                      {categoryProductCount.map((c, i) => (
                        <tr key={c.id ?? i} className="border-b border-slate-50 transition-colors hover:bg-slate-50">
                          <td className="px-3 py-3 font-medium text-slate-900">
                            <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: COLORS[i % COLORS.length] }} />{c.name}</span>
                          </td>
                          <td className="w-1/2 px-3 py-3">
                            <span className="flex items-center gap-2">
                              <span className="block h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                                <span className="block h-full rounded-full" style={{ width: `${Math.max(3, share(c.count, categorizedTotal))}%`, background: COLORS[i % COLORS.length] }} />
                              </span>
                              <span className="w-10 text-right text-xs tabular-nums text-slate-500">{share(c.count, categorizedTotal)}%</span>
                            </span>
                          </td>
                          <td className="px-3 py-3 text-right tabular-nums text-slate-700">{c.count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Panel>
            </>
          )}
        </div>
      )}

      {activeTab === "usage" && (
        <div className="space-y-6">
          {loadingUsage ? <Spinner /> : errorUsage ? <ErrorState message={errorUsage} onRetry={fetchUsage} /> : !usageProducts || usageProducts.length === 0 ? (
            <EmptyState icon={Box} title="No usage products" message="Usage-based products will appear here once created." />
          ) : (
            <>
              <KpiGrid count={4}>
                <KpiCard label="Usage products" value={String(usageProducts.length)} hint="Billed by metered usage" icon={Gauge} tone="orange" to="/billing/usage-billing" />
                <KpiCard label="Active" value={String(usageActive)} hint={`${share(usageActive, usageProducts.length)}% can record usage`} icon={ShieldCheck} tone="emerald"
                  progress={share(usageActive, usageProducts.length)} to="/billing/usage-billing" />
                <KpiCard label="Avg unit price" value={compact(usageAvgPrice)} exact={money(usageAvgPrice)} hint="Default price per unit" icon={Tag} tone="sky"
                  onClick={() => scrollTo(tableRef)} tooltip="Average default unit price across usage products. Click for the list" />
                <KpiCard label="Units of measure" value={String(usageUnits)} hint="Distinct unit labels" icon={Box} tone="violet" onClick={() => scrollTo(tableRef)} />
              </KpiGrid>
              <Panel icon={Gauge} title="Usage-based products" description="Click a product to open it" panelRef={tableRef}
                action={<ExportButton onClick={() => downloadJSON(usageProducts, "usage-products.json")} />}>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-slate-100">
                        <th scope="col" className="px-3 py-3 text-left text-xs font-medium uppercase tracking-wider text-slate-500">Product</th>
                        <th scope="col" className="px-3 py-3 text-left text-xs font-medium uppercase tracking-wider text-slate-500">Unit</th>
                        <th scope="col" className="px-3 py-3 text-right text-xs font-medium uppercase tracking-wider text-slate-500">Price</th>
                        <th scope="col" className="px-3 py-3 text-center text-xs font-medium uppercase tracking-wider text-slate-500">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usageProducts.map((p) => (
                        <tr key={p.id} onClick={() => navigate(`/billing/products/${p.id}`)} className="group cursor-pointer border-b border-slate-50 transition-colors hover:bg-slate-50">
                          <td className="px-3 py-3 font-medium text-slate-900 group-hover:text-brand-700">{p.name}</td>
                          <td className="px-3 py-3 text-slate-500">{p.unit_label || "—"}</td>
                          <td className="px-3 py-3 text-right font-medium tabular-nums text-slate-900">{money(p.default_price || 0, p.currency || baseCurrency)}</td>
                          <td className="px-3 py-3 text-center">
                            <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                              p.status === "active" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600"
                            }`}>{p.status}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Panel>
            </>
          )}
        </div>
      )}
    </HRPage>
  );
}
