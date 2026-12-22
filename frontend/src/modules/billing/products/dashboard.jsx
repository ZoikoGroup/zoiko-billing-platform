import { useState, useEffect, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { DollarSign, TrendingUp, Package, Box, Boxes, Layers, Award, Flame, AlertCircle, RefreshCw, PlusCircle, Gauge, PauseCircle, CheckCircle, Tags, ChevronRight } from "lucide-react";
import { PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, AreaChart, Area } from "recharts";
import { productApi, dashboardApi } from "../../../service/billingService";
import {
  DashboardHeader, DashboardChartCard,
  DashboardChartCardSkeleton, DashboardChartErrorBoundary, DashboardEmptyPanel,
  DASHBOARD_CHART_GRID,
  exportDashboardToCsv, exportDashboardToJson,
  BusinessInsights, QuickActions, ActionCenter,
} from "../../../components/billing-shared";
import { Button } from "../../../components/billing-ui";
import { KpiGrid, KpiCard, KpiSection, KpiCardSkeleton } from "../utils/KpiGrid";
import { extractArray, formatDisplayCurrency, formatCompactMoney } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { useBillingDateRange } from "../utils/DateRangeContext";

const CHART_COLORS = ["var(--color-accent-invoicing)", "#FF9B4D", "#FFC9A6", "#f59e0b", "#10b981", "#ef4444", "#3b82f6", "#ec4899", "#14b8a6", "#f97316"];

function filterByCreatedAt(items, dateFrom, dateTo) {
  if (!dateFrom && !dateTo) return items;
  return items.filter((item) => {
    if (!item?.created_at) return true;
    const created = String(item.created_at).slice(0, 10);
    if (dateFrom && created < dateFrom) return false;
    if (dateTo && created > dateTo) return false;
    return true;
  });
}

function monthKey(dateStr) {
  if (!dateStr) return null;
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}

// Rank badge: gold / silver / bronze for the top three, neutral after.
const RANK_STYLES = ["bg-amber-100 text-amber-700 ring-amber-200", "bg-slate-100 text-slate-600 ring-slate-200", "bg-orange-100 text-orange-700 ring-orange-200"];
function RankBadge({ rank }) {
  return (
    <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold ring-1 ${RANK_STYLES[rank - 1] || "bg-white text-slate-500 ring-slate-200"}`}>{rank}</span>
  );
}

// One ranked row: name, figure, share bar; the whole row opens the product.
function RankedRow({ rank, name, figure, share, barClass, onOpen }) {
  return (
    <li>
      <button type="button" onClick={onOpen}
        className="group flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left transition-all duration-150 hover:bg-slate-50 hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
        <RankBadge rank={rank} />
        <span className="min-w-0 flex-1">
          <span className="mb-1 flex items-center justify-between gap-2">
            <span className="truncate text-sm font-medium text-slate-700 group-hover:text-slate-900">{name}</span>
            <span className="shrink-0 text-sm font-semibold tabular-nums text-slate-800">{figure}</span>
          </span>
          <span className="block h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
            <span className={`block h-full rounded-full ${barClass} transition-all duration-500`} style={{ width: `${Math.max(4, share)}%` }} />
          </span>
        </span>
        <ChevronRight size={15} className="shrink-0 text-slate-300 opacity-0 transition-all duration-150 group-hover:translate-x-0.5 group-hover:opacity-100" />
      </button>
    </li>
  );
}

export default function ProductsDashboard() {
  const navigate = useNavigate();
  const { formatCurrency, baseCurrency } = useCurrency();
  const {
    range: dateRangeValue, setRange: setDateRangeValue,
    customStart, customEnd, applyCustomRange, reset: resetDateRange,
    dateRange,
  } = useBillingDateRange();
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(new Date());

  const [products, setProducts] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [errorProducts, setErrorProducts] = useState(null);

  const [categories, setCategories] = useState([]);
  const [errorCategories, setErrorCategories] = useState(null);


  const [revenueData, setRevenueData] = useState([]);
  const [errorRevenue, setErrorRevenue] = useState(null);

  // "Daily" is now the finest available bucketing (see revenueChartData) --
  // defaulting to it keeps the initial chart showing the full 12-point
  // series, same as before this label/bucket-count mapping was corrected.
  const [revenueGranularity, setRevenueGranularity] = useState("daily");

  const [productLineItems, setProductLineItems] = useState([]); // flattened invoice line items, recent paid-invoice sample
  const [errorLineItems, setErrorLineItems] = useState(null);

  const fetchDashboardData = useCallback(async () => {
    try {
      setRefreshing(true);
      setErrorProducts(null); setErrorCategories(null); setErrorRevenue(null); setErrorLineItems(null);

      const [productsData, summaryRes, categoriesData, revenueRes, recentPaidInvoices] = await Promise.allSettled([
        productApi.list({ per_page: 200 }),
        // Product / meter / plan counts by real state, each counted once
        // (GET /products/catalog-summary). The old client-side sum fetched
        // the meter list twice -- once with is_active=false, which means
        // "include inactive too" -- so 1 meter showed as 2.
        productApi.getCatalogSummary(),
        // root_only defaults to true server-side, which hid every
        // subcategory (and its products) from the Category Distribution
        // chart entirely.
        productApi.listCategories({ per_page: 100, root_only: false }),
        dashboardApi.getMonthlyRevenue(12),
        // Billed revenue per product over ALL billed invoices (canonical
        // definition) -- was a 15-paid-invoice sample summed in the browser.
        productApi.getRevenueByProduct({ limit: 200 }),
      ]);

      let productItems = [];
      if (productsData.status === "fulfilled") {
        productItems = extractArray(productsData.value);
        setProducts(productItems);
      } else {
        setErrorProducts(productsData.reason?.message || "Failed to load products");
      }
      setSummary(summaryRes.status === "fulfilled" ? summaryRes.value : null);

      if (categoriesData.status === "fulfilled") {
        setCategories(extractArray(categoriesData.value));
      } else {
        setErrorCategories(categoriesData.reason?.message || "Failed to load categories");
      }

      if (revenueRes.status === "fulfilled" && revenueRes.value) {
        const raw = Array.isArray(revenueRes.value) ? revenueRes.value : revenueRes.value?.monthly_revenue || revenueRes.value?.data || revenueRes.value?.items || [];
        const mapped = raw.map((r) => ({
          month: r.month || r.label || "",
          revenue: parseFloat(r.revenue || r.amount || r.total || 0),
        })).filter((r) => r.month);
        setRevenueData(mapped);
      } else if (revenueRes.status === "rejected") {
        setErrorRevenue(revenueRes.reason?.message || "Failed to load revenue data");
      }

      if (recentPaidInvoices.status === "fulfilled") {
        setProductLineItems(Array.isArray(recentPaidInvoices.value) ? recentPaidInvoices.value : []);
      } else {
        setErrorLineItems(recentPaidInvoices.reason?.message || "Failed to load product revenue");
      }

      setLastUpdated(new Date());
    } catch (err) {
      setErrorProducts(`Dashboard error: ${err?.message || "Unknown"}`);
    } finally {
      setRefreshing(false);
      setLoadingProducts(false);
    }
  }, []);

  useEffect(() => { fetchDashboardData(); }, [fetchDashboardData]);

  const filteredProducts = useMemo(
    () => filterByCreatedAt(products, dateRange.date_from, dateRange.date_to),
    [products, dateRange.date_from, dateRange.date_to]
  );
  const filteredCategories = useMemo(
    () => filterByCreatedAt(categories, dateRange.date_from, dateRange.date_to),
    [categories, dateRange.date_from, dateRange.date_to]
  );

  const activeProducts = useMemo(() => filteredProducts.filter((p) => p.status === "active"), [filteredProducts]);

  const totalRevenue = useMemo(() => revenueData.reduce((sum, r) => sum + r.revenue, 0), [revenueData]);

  const revenueTrend = useMemo(() => {
    const series = revenueData.filter((r) => r.revenue > 0);
    if (series.length < 2) return null;
    const last = series[series.length - 1].revenue;
    const prev = series[series.length - 2].revenue;
    if (prev <= 0) return null;
    const pct = ((last - prev) / prev) * 100;
    return {
      trend: pct >= 0 ? "up" : "down",
      trendValue: `${Math.abs(pct).toFixed(1)}% MoM`,
    };
  }, [revenueData]);

  // Revenue series re-bucketed by granularity — aggregates the trailing 12
  // monthly points into coarser buckets (no synthetic sub-month data, so
  // "Daily" can't literally mean daily resolution; the best available
  // approximation is the full 12 monthly points, i.e. the LEAST aggregation
  // -- previously "Daily" mapped to 4 buckets (the MOST aggregation, ~3
  // months per bar) and "Monthly" to 12, the exact opposite of what the
  // labels promise).
  const revenueChartData = useMemo(() => {
    if (!revenueData.length) return [];
    const buckets = revenueGranularity === "daily" ? 12 : revenueGranularity === "weekly" ? 6 : 4;
    const size = Math.max(1, Math.ceil(revenueData.length / buckets));
    const out = [];
    for (let i = 0; i < revenueData.length; i += size) {
      const slice = revenueData.slice(i, i + size);
      out.push({
        label: slice.length === 1 ? slice[0].month : `${slice[0].month} – ${slice[slice.length - 1].month}`,
        revenue: slice.reduce((s, r) => s + r.revenue, 0),
      });
    }
    return out;
  }, [revenueData, revenueGranularity]);

  const counts = summary?.products || { active: 0, inactive: 0, archived: 0, goods_active: 0, total: 0 };
  const meterCounts = summary?.meters || { active: 0, total: 0 };
  const activeMetersCount = meterCounts.active;

  const categoryChartData = useMemo(() =>
    filteredCategories.map((cat, i) => ({
      name: cat.name || cat.category_name || `Category ${i + 1}`,
      value: cat.product_count ?? cat.products_count ?? 0,
      color: CHART_COLORS[i % CHART_COLORS.length],
    })).filter((c) => c.value > 0),
    [filteredCategories]
  );

  // Product Growth: how many products were added to the catalog per month,
  // over the last 6 calendar months — computed client-side from created_at
  // since there is no dedicated product-growth endpoint.
  const productGrowthData = useMemo(() => {
    const now = new Date();
    const buckets = [];
    for (let i = 5; i >= 0; i--) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      buckets.push({ key: d.toLocaleDateString("en-US", { month: "short", year: "2-digit" }), count: 0 });
    }
    const bucketIndex = new Map(buckets.map((b, idx) => [b.key, idx]));
    products.forEach((p) => {
      const key = monthKey(p.created_at);
      if (key != null && bucketIndex.has(key)) buckets[bucketIndex.get(key)].count += 1;
    });
    return buckets.map((b) => ({ month: b.key, products: b.count }));
  }, [products]);

  const productNameById = useMemo(() => {
    const map = new Map();
    products.forEach((p) => map.set(p.id, p.name || `Product #${p.id}`));
    return map;
  }, [products]);

  // Top Products (by revenue) and Most Used (by invoice lines).
  // productLineItems holds GET /products/revenue-by-product rows: one per
  // product with billed revenue, invoice-line count and units.
  const { topProductsByRevenue, mostUsedProducts } = useMemo(() => {
    const rows = productLineItems.map((r) => ({
      id: r.product_id, name: r.product_name || productNameById.get(r.product_id) || `Product #${r.product_id}`,
      revenue: r.revenue, count: r.line_count,
    }));
    return {
      topProductsByRevenue: [...rows].sort((a, b) => b.revenue - a.revenue).slice(0, 5),
      mostUsedProducts: [...rows].sort((a, b) => b.count - a.count).slice(0, 5),
    };
  }, [productLineItems, productNameById]);

  const topPerformer = useMemo(() => topProductsByRevenue[0] || null, [topProductsByRevenue]);

  // `products`/`filteredProducts` only ever contain ACTIVE products (the
  // main list fetch's own server-side default), so filteredProducts.length
  // - activeProducts.length was always 0 -- this never surfaced the
  // inactive-products insight/warning no matter how many actually existed.
  const inactiveProductsCount = counts.inactive;

  const categoryTotal = categoryChartData.reduce((sum, c) => sum + c.value, 0) || 1;

  const topCategory = useMemo(() => {
    if (!categoryChartData.length) return null;
    const totalCategorized = categoryChartData.reduce((sum, c) => sum + c.value, 0);
    if (totalCategorized <= 0) return null;
    const top = categoryChartData.reduce((max, c) => (c.value > max.value ? c : max), categoryChartData[0]);
    return { name: top.name, share: (top.value / totalCategorized) * 100 };
  }, [categoryChartData]);

  const insightItems = useMemo(() => {
    const items = [];
    if (topProductsByRevenue.length > 0) {
      const top = topProductsByRevenue[0];
      const denom = topProductsByRevenue.reduce((sum, p) => sum + p.revenue, 0) || top.revenue;
      const share = denom > 0 ? (top.revenue / denom) * 100 : 0;
      items.push({
        tone: "up",
        icon: Award,
        text: `${top.name} leads with ${share.toFixed(0)}% of top-product revenue`,
      });
    }
    if (topCategory) {
      items.push({
        tone: "neutral",
        icon: Layers,
        text: `${topCategory.name} is the largest category at ${topCategory.share.toFixed(0)}% of products`,
      });
    }
    if (inactiveProductsCount > 0) {
      items.push({
        tone: "warning",
        icon: PauseCircle,
        text: `${inactiveProductsCount} product${inactiveProductsCount === 1 ? "" : "s"} inactive and not sellable`,
      });
    }
    if (!items.length) {
      items.push({ tone: "up", icon: CheckCircle, text: "Catalog is healthy — all products active" });
    }
    return items;
  }, [topProductsByRevenue, topCategory, inactiveProductsCount]);

  // Active products that have never been billed -- scoped to active
  // products so it doesn't double-count ones already flagged inactive.
  const noRecentSalesCount = useMemo(() => {
    const soldProductIds = new Set(productLineItems.map((r) => r.product_id));
    return activeProducts.filter((p) => !soldProductIds.has(p.id)).length;
  }, [activeProducts, productLineItems]);

  const actionItems = useMemo(() => {
    const items = [];
    if (inactiveProductsCount > 0) {
      items.push({
        icon: PauseCircle,
        tone: "neutral",
        priority: "low",
        title: `${inactiveProductsCount} inactive product${inactiveProductsCount === 1 ? "" : "s"}`,
        description: "Not currently available for sale",
        href: "/billing/products",
      });
    }
    if (noRecentSalesCount > 0) {
      items.push({
        icon: AlertCircle,
        tone: "warning",
        priority: "medium",
        title: `${noRecentSalesCount} active product${noRecentSalesCount === 1 ? "" : "s"} never billed`,
        description: "Not on any line of an issued invoice yet",
        href: "/billing/products",
      });
    }
    return items;
  }, [inactiveProductsCount, noRecentSalesCount]);

  const productQuickActions = useMemo(() => [
    { label: "Add Product", hint: "Create a new product or service", href: "/billing/products", icon: Package },
    { label: "Categories", hint: "Organize your catalog", href: "/billing/products/categories", icon: Layers },
    { label: "Pricing", hint: "Manage pricing plans", href: "/billing/pricing", icon: DollarSign },
    { label: "Per-unit products", hint: "Products priced per unit", href: "/billing/usage-billing", icon: Gauge },
  ], []);

  const handleExport = useCallback((format) => {
    const payload = {
      products: filteredProducts,
      categories: filteredCategories,
      revenue_trend: revenueData,
      top_products_by_revenue: topProductsByRevenue,
      most_used_products: mostUsedProducts,
      product_growth: productGrowthData,
    };
    if (format === "csv") exportDashboardToCsv(payload, "products-dashboard");
    else exportDashboardToJson(payload, "products-dashboard");
  }, [filteredProducts, filteredCategories, revenueData, topProductsByRevenue, mostUsedProducts, productGrowthData]);

  const num = (v) => Number(v || 0).toLocaleString();
  const compactMoney = (v) => formatCompactMoney(Number(v || 0), baseCurrency);
  const fullMoney = (v) => formatDisplayCurrency(Number(v || 0), baseCurrency);
  const share = (part, whole) => (whole ? Math.round((Number(part || 0) / Number(whole)) * 100) : 0);
  const planCounts = summary?.plans || { live: 0, scheduled: 0, total: 0 };
  const billedTotal = productLineItems.reduce((sum, r) => sum + (Number(r.revenue) || 0), 0);
  const openProduct = (id) => navigate(id ? `/billing/products/${id}` : "/billing/products");

  const headerProps = {
    title: "Products Dashboard",
    subtitle: "Catalog health, category mix, and product performance at a glance",
    icon: Package,
    crumbs: [{ label: "Billing", href: "/billing" }, { label: "Products" }],
    primaryAction: (
      <Button variant="primary" icon={PlusCircle} onClick={() => navigate("/billing/products")}>
        Add Product
      </Button>
    ),
    lastUpdated,
    onRefresh: fetchDashboardData,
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

  if (loadingProducts && products.length === 0) {
    return (
      <div className="space-y-8" aria-label="Loading products dashboard">
        <DashboardHeader {...headerProps} />
        {[0, 1].map((row) => (
          <KpiGrid key={row} count={4}>{Array.from({ length: 4 }).map((_, i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
        ))}
        <div className={DASHBOARD_CHART_GRID}>
          <DashboardChartCardSkeleton />
          <DashboardChartCardSkeleton />
        </div>
        <div className={DASHBOARD_CHART_GRID}>
          <DashboardChartCardSkeleton />
          <DashboardChartCardSkeleton />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <DashboardHeader {...headerProps} />

      {errorProducts && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" /> {errorProducts}
          <button onClick={fetchDashboardData} className="ml-auto inline-flex items-center gap-1 px-3 py-1 text-xs font-medium text-red-700 bg-red-100 rounded-lg hover:bg-red-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-400">
            <RefreshCw className="h-3 w-3" /> Retry
          </button>
        </div>
      )}

      <BusinessInsights items={insightItems} />

      <ActionCenter items={actionItems} />

      <KpiSection title="Catalog" description="Products, goods and categories in your catalog right now">
        <KpiGrid count={4}>
          <KpiCard label="Total Products" value={num(counts.total)} hint={`${num(counts.active)} active · ${num(counts.inactive)} inactive · ${num(counts.archived)} archived`}
            icon={Package} tone="indigo" to="/billing/products" progress={share(counts.active, counts.total)}
            tooltip="Every product record, including inactive and archived ones; the bar is the active share" />
          <KpiCard label="Active Products" value={num(counts.active)} hint={`${share(counts.active, counts.total)}% of the catalog is sellable`}
            icon={Boxes} tone="emerald" to="/billing/products?status=active" progress={share(counts.active, counts.total)} />
          <KpiCard label="Physical Goods" value={num(counts.goods_active)} hint="Active goods (no stock tracking)"
            icon={Box} tone="amber" to="/billing/products?type=good" progress={share(counts.goods_active, counts.active)}
            tooltip="Active products of type Good; the bar is their share of active products" />
          <KpiCard label="Categories" value={num(filteredCategories.length)}
            hint={topCategory ? `Largest: ${topCategory.name} (${topCategory.share.toFixed(0)}%)` : "No categorized products yet"}
            icon={Layers} tone="sky" to="/billing/products/categories" progress={topCategory ? topCategory.share : null}
            tooltip="Product categories, including subcategories; the bar is the largest category's share of categorized products" />
        </KpiGrid>
      </KpiSection>

      <KpiSection title="Performance" description="What is selling, and how products are priced and metered">
        <KpiGrid count={4}>
          <KpiCard label="Revenue" value={compactMoney(totalRevenue)} exact={fullMoney(totalRevenue)} hint="Trailing 12 months"
            icon={DollarSign} tone="violet" to="/billing/products/reports"
            spark={revenueData.length > 1 ? revenueData.map((r) => r.revenue) : null}
            trend={revenueTrend ? { value: revenueTrend.trendValue, direction: revenueTrend.trend } : null}
            tooltip="Monthly revenue over the last 12 months; the chip compares the last two months with revenue" />
          <KpiCard label="Top Product" value={topPerformer ? topPerformer.name : "—"}
            hint={topPerformer ? `${fullMoney(topPerformer.revenue)} billed` : "No sales yet"}
            icon={Award} tone="amber" to={topPerformer?.id ? `/billing/products/${topPerformer.id}` : "/billing/products"}
            progress={topPerformer && billedTotal > 0 ? share(topPerformer.revenue, billedTotal) : null}
            tooltip="Highest billed revenue across all issued invoices; the bar is its share of all billed product revenue" />
          <KpiCard label="Live Pricing Plans" value={num(planCounts.live)}
            hint={planCounts.total ? `${num(planCounts.total)} plans · ${num(planCounts.scheduled)} scheduled` : "No pricing plans yet"}
            icon={Tags} tone="cyan" to="/billing/products/pricing-plans" progress={planCounts.total ? share(planCounts.live, planCounts.total) : null}
            tooltip="Plans in effect today; scheduled plans start later, expired ones have ended" />
          <KpiCard label="Active Meters" value={num(activeMetersCount)}
            hint={meterCounts.total > 0 ? `${num(meterCounts.total)} meters in total` : "No meters yet"}
            icon={Gauge} tone="orange" to="/billing/usage-billing" progress={meterCounts.total ? share(activeMetersCount, meterCounts.total) : null}
            tooltip="Usage-based products that record metered usage" />
        </KpiGrid>
      </KpiSection>

      <QuickActions actions={productQuickActions} />

      <div className={DASHBOARD_CHART_GRID}>
        <div className="xl:col-span-2">
          <DashboardChartCard
            title="Revenue Trend"
            action={
              <div className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-50 p-0.5">
                {[
                  { id: "daily", label: "Daily" },
                  { id: "weekly", label: "Weekly" },
                  { id: "monthly", label: "Monthly" },
                ].map((g) => (
                  <button key={g.id} onClick={() => setRevenueGranularity(g.id)} aria-label={`${g.label} view`}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${revenueGranularity === g.id ? "bg-white text-brand-700 shadow-sm" : "text-slate-500 hover:text-slate-700"}`}>
                    {g.label}
                  </button>
                ))}
              </div>
            }
          >
            <DashboardChartErrorBoundary>
              {errorRevenue && revenueData.length === 0 ? (
                <DashboardEmptyPanel title={errorRevenue} message="Revenue data unavailable right now." icon={DollarSign} />
              ) : revenueChartData.length === 0 ? (
                <DashboardEmptyPanel title="No revenue data" message="Monthly revenue from invoices and dashboards will show up here." icon={DollarSign} />
              ) : (
                <ResponsiveContainer width="100%" height={300}>
                  <AreaChart data={revenueChartData}>
                    <defs>
                      <linearGradient id="revenueTrendGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--color-accent-invoicing)" stopOpacity={0.3} />
                        <stop offset="95%" stopColor="var(--color-accent-invoicing)" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatCompactMoney(v, baseCurrency)} />
                    <Tooltip formatter={(v) => [formatDisplayCurrency(v, baseCurrency), "Revenue"]} />
                    <Area type="monotone" dataKey="revenue" stroke="var(--color-accent-invoicing)" strokeWidth={2} fill="url(#revenueTrendGrad)" name="Revenue" />
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </DashboardChartErrorBoundary>
          </DashboardChartCard>
        </div>
      </div>

      <div className={DASHBOARD_CHART_GRID}>
        <DashboardChartCard title="Product Growth">
          <DashboardChartErrorBoundary>
            {productGrowthData.every((b) => b.products === 0) ? (
              <DashboardEmptyPanel title="No growth data" message="New products added to the catalog will show up here month over month." icon={TrendingUp} ctaText="Add Product" onCtaClick={() => navigate("/billing/products")} steps={[
                { label: "Categories", icon: Layers, onClick: () => navigate("/billing/products/categories") },
                { label: "Physical goods", icon: Box, onClick: () => navigate("/billing/products?type=good") },
              ]} />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <AreaChart data={productGrowthData}>
                  <defs>
                    <linearGradient id="productGrowthGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="var(--color-accent-invoicing)" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="var(--color-accent-invoicing)" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                  <Tooltip formatter={(v) => [`${v} product${v === 1 ? "" : "s"}`, "Added"]} />
                  <Area type="monotone" dataKey="products" stroke="var(--color-accent-invoicing)" strokeWidth={2} fill="url(#productGrowthGrad)" name="New Products" />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title="Category Distribution">
          <DashboardChartErrorBoundary>
            {categoryChartData.length === 0 ? (
              <DashboardEmptyPanel title={errorCategories || "No category data"} message="Products will be grouped by category here." icon={Layers} />
            ) : (
              <div className="grid items-center gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,12rem)]">
                <ResponsiveContainer width="100%" height={260}>
                  <PieChart>
                    <Pie data={categoryChartData} cx="50%" cy="50%" outerRadius={100} innerRadius={62} paddingAngle={3} dataKey="value">
                      {categoryChartData.map((entry, i) => (
                        <Cell key={i} fill={entry.color} className="cursor-pointer outline-none transition-opacity hover:opacity-80" onClick={() => navigate("/billing/products/categories")} />
                      ))}
                    </Pie>
                    <Tooltip formatter={(value) => [`${value} product${value === 1 ? "" : "s"}`, "Products"]} />
                  </PieChart>
                </ResponsiveContainer>
                <ul className="space-y-1">
                  {categoryChartData.slice(0, 8).map((c) => (
                    <li key={c.name}>
                      <button type="button" onClick={() => navigate("/billing/products/categories")}
                        className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: c.color }} />
                        <span className="min-w-0 flex-1 truncate font-medium text-slate-700">{c.name}</span>
                        <span className="shrink-0 tabular-nums text-slate-500">{Math.round((c.value / categoryTotal) * 100)}%</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>
      </div>

      <div className={DASHBOARD_CHART_GRID}>
        <DashboardChartCard title="Top Products" action={<span className="text-xs text-slate-500 flex items-center gap-1"><Award size={12} /> By revenue</span>}>
          <DashboardChartErrorBoundary>
            {topProductsByRevenue.length === 0 ? (
              <DashboardEmptyPanel title={errorLineItems || "No revenue data yet"} message="Ranks products by billed revenue across all issued invoices." icon={Award} />
            ) : (
              <div>
                <p className="mb-2 text-xs text-slate-500">Billed revenue across all issued invoices · click a product to open it</p>
                <ul className="space-y-0.5">
                  {topProductsByRevenue.map((p, idx) => (
                    <RankedRow key={p.id} rank={idx + 1} name={p.name} figure={fullMoney(p.revenue)}
                      share={((p.revenue || 0) / (topProductsByRevenue[0].revenue || 1)) * 100}
                      barClass="bg-gradient-to-r from-violet-500 to-indigo-500" onOpen={() => openProduct(p.id)} />
                  ))}
                </ul>
              </div>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>

        <DashboardChartCard title="Most Used" action={<span className="text-xs text-slate-500 flex items-center gap-1"><Flame size={12} /> By frequency</span>}>
          <DashboardChartErrorBoundary>
            {mostUsedProducts.length === 0 ? (
              <DashboardEmptyPanel title={errorLineItems || "No usage data yet"} message="Ranks products by how many invoice lines they appear on." icon={Flame} />
            ) : (
              <div>
                <p className="mb-2 text-xs text-slate-500">Invoice lines across all issued invoices · click a product to open it</p>
                <ul className="space-y-0.5">
                  {mostUsedProducts.map((p, idx) => (
                    <RankedRow key={p.id} rank={idx + 1} name={p.name} figure={`${num(p.count)}×`}
                      share={((p.count || 0) / (mostUsedProducts[0].count || 1)) * 100}
                      barClass="bg-gradient-to-r from-amber-500 to-orange-500" onOpen={() => openProduct(p.id)} />
                  ))}
                </ul>
              </div>
            )}
          </DashboardChartErrorBoundary>
        </DashboardChartCard>
      </div>
    </div>
  );
}
