import useCapabilities from "../../../hooks/useCapabilities";
import React, { useState, useEffect, useMemo, useCallback, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { DollarSign, TrendingUp, Receipt, Users, FileSignature, UserCheck, FileText, Clock,
  BarChart3, RefreshCw, Download, AlertCircle, CheckCircle, Activity,
  Wallet, ChevronRight, Settings2, ArrowUpRight, ArrowDownRight,
  UserPlus, Package, CreditCard, PlusCircle, ClipboardCheck } from "lucide-react"
import {
  LineChart, Line, BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, AreaChart, Area
} from "recharts";
import {
  dashboardApi, invoiceApi, paymentApi, customerApi, subscriptionApi, contractApi, collectionApi, auditApi, settingsApi
} from "../../../service/billingService";
import { extractArray, formatDisplayCurrency, formatCompactMoney, formatDisplayDate, formatPercent, parseInstant } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { useBillingDateRange } from "../utils/DateRangeContext";
import { listApprovalHistory, listApprovals } from "../../../service/approvalsService";
import { ConversionNote, CurrencyFigures, exactFigures, perCurrency } from "./currency-figures";
import { ApprovalsWaiting, approvalActivity, rangeWords } from "./approvals-waiting";
import ApproverRow from "./approver-row";
import {
  DashboardChartCard as ChartCard, DashboardEmptyPanel as EmptyStateWidget,
  DashboardChartCardSkeleton as SkeletonChart,
  DashboardChartErrorBoundary as ChartErrorBoundary, DASHBOARD_CHART_GRID, DASHBOARD_CHART_GRID_3,
  DashboardDateRangeFilter, BusinessInsights, QuickActions, ActionCenter,
  exportDashboardToCsv as exportToCsv, exportDashboardToJson as exportToJson,
} from "../../../components/billing-shared";
import {
  Button, PageHeader, DataTable,
} from "../../../components/billing-ui";
import usePolling from "../../../hooks/usePolling";
import { KpiGrid, KpiCard, KpiSection, KpiCardSkeleton } from "../utils/KpiGrid";
import useDeferredLoad from "../../../hooks/useDeferredLoad";
import { createRequestQueue } from "../../../utils/requestQueue";

// At most this many dashboard requests are in flight at once; the rest queue.
const MAX_CONCURRENT_REQUESTS = 6;
// Queue priorities (higher runs first): headline KPIs, then the other
// above-the-fold widgets, then deferred widgets, then the slow health probe.
const PRIORITY_HEADLINE = 100;
const PRIORITY_CORE = 50;
const PRIORITY_DEFERRED = 10;
const PRIORITY_BACKGROUND = 0;

class WidgetErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch() {
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="bg-white border border-slate-200 rounded-3xl p-6 card-shadow" role="region">
          <div className="flex flex-col items-center justify-center h-48 text-center">
            <AlertCircle className="h-8 w-8 text-slate-300 mb-2" />
            <p className="text-slate-600 text-sm font-medium">{this.props.title || "This section"} couldn't be displayed</p>
            <p className="text-slate-500 text-xs mt-1">Refresh the dashboard to try again.</p>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const formatNumber = (value) => {
  if (value === null || value === undefined) return "0";
  const num = typeof value === "string" ? Number(value) : value;
  if (isNaN(num)) return "0";
  if (Number.isInteger(num)) return num.toLocaleString();
  return num.toLocaleString(undefined, { maximumFractionDigits: 0 });
};

// Signed percent for growth figures: "+12.3%", "-0.5%", "0%".
const formatGrowth = (value) => {
  const num = Number(value);
  if (Number.isNaN(num)) return "\u2014";
  if (num === 0) return "0%";
  return `${num > 0 ? "+" : "-"}${formatPercent(Math.abs(num))}`;
};

export const formatUpdatedAgo = (date) => {
  const diffMs = Math.max(0, new Date() - (parseInstant(date) || new Date()));
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return "Updated just now";
  if (diffMins === 1) return "Updated 1 minute ago";
  if (diffMins < 60) return `Updated ${diffMins} minutes ago`;
  const diffHrs = Math.floor(diffMins / 60);
  if (diffHrs < 24) return `Updated ${diffHrs} hour${diffHrs > 1 ? "s" : ""} ago`;
  return `Updated ${formatDisplayDate(date)}`;
};

const CHART_COLORS = ["var(--color-brand)", "#60A5FA", "#93C5FD", "#f59e0b", "#10b981", "#ef4444", "var(--color-brand-700)", "#ec4899"];
// Current (not yet due) through 91+ days past due, green to red.
const AGING_COLORS = ["#10b981", "#eab308", "#f59e0b", "#f97316", "#ef4444"];

function SkeletonTable({ className }) {
  return (
    <div className={`bg-white border border-slate-200 rounded-3xl p-6 animate-pulse ${className}`} aria-hidden="true">
      <div className="h-5 bg-slate-200 rounded w-40 mb-6" />
      <div className="space-y-3">
        <div className="h-8 bg-slate-100 rounded" />
        <div className="h-8 bg-slate-100 rounded" />
        <div className="h-8 bg-slate-100 rounded" />
        <div className="h-8 bg-slate-100 rounded" />
        <div className="h-8 bg-slate-100 rounded" />
      </div>
    </div>
  );
}

function SkeletonBlock({ className = "" }) {
  return <div className={`bg-white border border-slate-200 rounded-2xl animate-pulse ${className}`} aria-hidden="true" />;
}


function ChartTooltip({ active, payload, label, format }) {
  if (!active || !payload?.length) return null;
  const fmt = format || ((v) => (typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: 0 }) : v));
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 shadow-xl">
      {label != null && label !== "" && <p className="mb-1.5 text-xs font-semibold text-slate-500">{label}</p>}
      {payload.map((entry, idx) => (
        <p key={idx} className="flex items-center gap-2 text-sm font-bold text-slate-800">
          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: entry.color || entry.fill || "var(--color-brand)" }} />
          {fmt(entry.value)}
        </p>
      ))}
    </div>
  );
}


export default function ZoikoBillingModule() {
  const { can: canDo } = useCapabilities();
  // Items 59, 60 and 62 (28 Dec 2026): a Finance Approver decides, and cannot create billing documents (the server refuses it).
  const canCreate = canDo("billing_document.write");
  const seesApprovals = canDo("approvals.view");
  const decides = canDo("approvals.decide");
  const readsAudit = canDo("audit_log.read");
  const navigate = useNavigate();
  const { baseCurrency, currencySymbol, formatCurrency: ctxFormatCurrency } = useCurrency();
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(new Date());
  const {
    range: dateRangeValue, setRange: setDateRangeValue,
    customStart, customEnd, applyCustomRange, reset: resetDateRange,
    dateRange,
  } = useBillingDateRange();
  const [showExportMenu, setShowExportMenu] = useState(false);
  const mountedRef = useRef(true);
  const loadingRef = useRef(true);
  const dateRangeRef = useRef(dateRange);
  const dateRangeValueRef = useRef(dateRangeValue);
  const requestIdRef = useRef(0);
  // Per-widget request bookkeeping: each data source applies its own result as
  // soon as it arrives (no single page-wide loading flag). `ready[key]` flips
  // true once that source has settled (success OR failure) at least once.
  const [ready, setReady] = useState({});
  const taskSeqRef = useRef({});
  const queueRef = useRef(null);
  if (queueRef.current === null) queueRef.current = createRequestQueue(MAX_CONCURRENT_REQUESTS);

  const isCustomRangeReady = dateRangeValue !== "custom" || (!!dateRange.date_from && !!dateRange.date_to);

  useEffect(() => { dateRangeRef.current = dateRange; }, [dateRange]);
  useEffect(() => { dateRangeValueRef.current = dateRangeValue; }, [dateRangeValue]);

  const [subscriptionReporting, setSubscriptionReporting] = useState(null);
  const [healthSummary, setHealthSummary] = useState(null);

  const [dashboardData, setDashboardData] = useState({
    full: null,
    kpis: null,
    revenue: [],
    invoices: [],
    payments: [],
    customers: [],
    activeSubscriptions: [],
    activeContracts: [],
    expiringContracts: [],
    agingBuckets: [],
    auditLogs: [],
    paymentTrend: [],
    approvals: null,
  });

  // Below-the-fold / secondary widgets are only fetched once triggered:
  // audit + aging when they scroll near the viewport, expiring contracts and
  // the product count after first paint (idle). Polling refreshes include a
  // deferred source only if it has already been triggered.
  const auditDeferred = useDeferredLoad({ strategy: "visible" });
  const agingDeferred = useDeferredLoad({ strategy: "visible" });
  const expiringDeferred = useDeferredLoad({ strategy: "idle" });
  const deferredRef = useRef({});
  deferredRef.current = {
    aging: agingDeferred.triggered,
    expiring: expiringDeferred.triggered,
    audit: auditDeferred.triggered,
  };

  const markReady = useCallback((keys) => {
    setReady((prev) => {
      const list = Array.isArray(keys) ? keys : [keys];
      if (list.every((k) => prev[k])) return prev;
      const next = { ...prev };
      list.forEach((k) => { next[k] = true; });
      return next;
    });
  }, []);

  // Fetch one data source through the shared concurrency-capped queue and apply
  // its result independently. A failed request degrades exactly like the old
  // Promise.allSettled path: the slice is set to its empty value.
  const startTask = useCallback((key, range) => {
    const setList = (field) => (v) => {
      setDashboardData((p) => ({ ...p, [field]: (v ? extractArray(v) : null) || [] }));
    };
    const defs = {
      full: [PRIORITY_HEADLINE, () => dashboardApi.getFull(undefined, range), (v) => {
        setDashboardData((p) => ({ ...p, full: v, kpis: v?.kpis ?? null, revenue: extractArray(v?.monthly_revenue) || [] }));
      }],
      paymentTrend: [PRIORITY_CORE, () => dashboardApi.getPaymentTrend(undefined, range), (v) => {
        setDashboardData((p) => ({ ...p, paymentTrend: v?.payment_trend || [] }));
      }],
      invoices: [PRIORITY_CORE, () => invoiceApi.list({ per_page: 5, date_from: range.date_from, date_to: range.date_to }), setList("invoices")],
      payments: [PRIORITY_CORE, () => paymentApi.list({ per_page: 5, date_from: range.date_from, date_to: range.date_to }), setList("payments")],
      customers: [PRIORITY_CORE, () => customerApi.list({ per_page: 5, date_from: range.date_from, date_to: range.date_to }), setList("customers")],
      activeSubscriptions: [PRIORITY_CORE, () => subscriptionApi.listActive(), setList("activeSubscriptions")],
      activeContracts: [PRIORITY_CORE, () => contractApi.listActive(), setList("activeContracts")],
      reporting: [PRIORITY_CORE, () => subscriptionApi.getReporting(), (v) => setSubscriptionReporting(v)],
      agingBuckets: [PRIORITY_DEFERRED, () => collectionApi.getAgingBuckets(), setList("agingBuckets")],
      expiringContracts: [PRIORITY_DEFERRED, () => contractApi.listExpiring(30), setList("expiringContracts")],
      // Someone who may not read the audit log sees the approvals and requests of their organization instead (item 62).
      auditLogs: readsAudit ? [PRIORITY_DEFERRED, () => auditApi.list({ per_page: 10 }), setList("auditLogs")]
        : [PRIORITY_DEFERRED, () => (seesApprovals ? Promise.all([listApprovals({}), listApprovalHistory({})]) : Promise.resolve(null)),
          (v) => setDashboardData((p) => ({ ...p, auditLogs: v ? approvalActivity(v[0], v[1]) : [] }))],
      approvals: [PRIORITY_CORE, () => listApprovals({}), (v) => setDashboardData((p) => ({ ...p, approvals: v }))],
    };
    const [priority, call, apply] = defs[key];
    const id = (taskSeqRef.current[key] = (taskSeqRef.current[key] || 0) + 1);
    return queueRef.current.run(call, { priority }).then(
      (v) => ({ v }),
      () => ({ v: null }),
    ).then(({ v }) => {
      if (!mountedRef.current || id !== taskSeqRef.current[key]) return;
      apply(v);
      markReady(key);
    });
  }, [markReady, readsAudit, seesApprovals]);

  const fetchDashboardData = useCallback(async () => {
    const currentRequestId = ++requestIdRef.current;
    try {
      setError(null);
      if (!loadingRef.current) setRefreshing(true);

      const range = dateRangeRef.current;
      const coreKeys = ["full", "paymentTrend", "invoices", "payments", "customers", "activeSubscriptions", "activeContracts", "reporting"];
      if (dateRangeValueRef.current === "custom" && (!range.date_from || !range.date_to)) {
        // Custom Date Range selected but not fully chosen yet — hold the
        // previous data on screen instead of silently falling back to all-time.
        setRefreshing(false);
        loadingRef.current = false;
        markReady(coreKeys);
        return;
      }

      // invoiceApi.getDashboardStats()/getOutstandingTotal() used to be
      // fetched here too, but everything they returned (paid/overdue/sent/
      // draft counts+amounts, outstanding_amount) is already present in
      // dashboardApi.getFull()'s own invoice_summary/outstanding_amount --
      // those were two extra backend round trips on every load and every
      // 60s poll purely to duplicate numbers already in `full`. Dropped;
      // see the `kpis`/`invoiceStatusData` memos below, which now read
      // straight from `full`. getTotalCollected() is fetched lazily, only
      // when the user actually clicks "Export CSV" (see handleExport) --
      // it was previously paid on every load/poll for a feature most page
      // views never use.
      const keys = [...coreKeys];
      if (seesApprovals) keys.push("approvals");
      const deferred = deferredRef.current;
      if (deferred.aging) keys.push("agingBuckets");
      if (deferred.expiring) keys.push("expiringContracts");
      if (deferred.audit) keys.push("auditLogs");
      await Promise.all(keys.map((k) => startTask(k, range)));

      if (currentRequestId !== requestIdRef.current) return;
      if (mountedRef.current) setLastUpdated(new Date());
    } catch (err) {
      if (mountedRef.current) setError("Failed to load dashboard data. Please try again.");
    } finally {
      if (mountedRef.current && currentRequestId === requestIdRef.current) {
        setRefreshing(false);
        loadingRef.current = false;
      }
    }
  }, [startTask, markReady, seesApprovals]);

  useEffect(() => {
    mountedRef.current = true;
    loadingRef.current = true;
    const queue = queueRef.current;
    fetchDashboardData();
    return () => {
      mountedRef.current = false;
      queue.clear();
    };
  }, [fetchDashboardData]);

  usePolling(fetchDashboardData, 60000);

  // First-trigger fetch for each deferred widget (later polls include it via
  // deferredRef). These sources do not depend on the date range.
  useEffect(() => { if (agingDeferred.triggered) startTask("agingBuckets", dateRangeRef.current); }, [agingDeferred.triggered, startTask]);
  useEffect(() => { if (expiringDeferred.triggered) startTask("expiringContracts", dateRangeRef.current); }, [expiringDeferred.triggered, startTask]);
  useEffect(() => { if (auditDeferred.triggered) startTask("auditLogs", dateRangeRef.current); }, [auditDeferred.triggered, startTask]);

  // System Health badge (readiness score / "N of M components healthy") is a
  // secondary diagnostic widget, not a revenue KPI -- it must never gate the
  // dashboard's critical rendering path. settingsApi.getHealth() runs a live
  // SMTP connectivity probe server-side (admin_service.py::run_billing_
  // health_check) that alone can take 10+ seconds. Fetched here
  // independently, on mount only (not on every poll), at the lowest queue
  // priority -- a failed or slow health check silently leaves the badge
  // absent, exactly like the other best-effort widgets on this page.
  useEffect(() => {
    let cancelled = false;
    if (!canDo("settings_health.read")) return undefined;     // roles that cannot read it do not ask
    queueRef.current.run(() => settingsApi.getHealth(), { priority: PRIORITY_BACKGROUND })
      .then((data) => { if (!cancelled && mountedRef.current) setHealthSummary(data); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!loadingRef.current) {
      setRefreshing(true);
      fetchDashboardData();
    }
  }, [dateRangeValue, dateRange.date_from, dateRange.date_to, fetchDashboardData]);

  const handleRefresh = useCallback(() => {
    setRefreshing(true);
    fetchDashboardData();
  }, [fetchDashboardData]);

  const handleExport = useCallback(async (format) => {
    const prefix = `billing-dashboard-${new Date().toISOString().split("T")[0]}`;
    if (format === "csv") {
      // getTotalCollected() is only needed for this export, not for the
      // dashboard's normal render -- fetched here on demand instead of on
      // every page load/60s poll.
      const totalCollected = await paymentApi.getTotalCollected().catch(() => null);
      exportToCsv({
        kpis: dashboardData.kpis,
        totalCollected,
        date_from: dateRange.date_from,
        date_to: dateRange.date_to,
      }, prefix);
    } else if (format === "json") {
      exportToJson({ ...dashboardData, dateRange }, prefix);
    } else if (format === "pdf") {
      window.print();
    }
    setShowExportMenu(false);
  }, [dashboardData, dateRange]);

  const d = dashboardData;

  const reportingCurrency = subscriptionReporting?.reporting_currency || baseCurrency;
  // Month-over-month MRR change from the real month-end MRR series
  // (subscription reporting's mrr_trend). No series, no badge.
  const mrrChange = (() => {
    const trend = Array.isArray(subscriptionReporting?.mrr_trend) ? subscriptionReporting.mrr_trend : [];
    if (trend.length < 2) return null;
    const prev = Number(trend[trend.length - 2]?.mrr) || 0;
    const last = Number(trend[trend.length - 1]?.mrr) || 0;
    return prev > 0 ? ((last - prev) / prev) * 100 : null;
  })();

  const customerMap = useMemo(() => {
    const map = {};
    d.customers.forEach((c) => {
      const name = c.display_name || [c.first_name, c.last_name].filter(Boolean).join(" ") || c.company_name || `Customer #${c.id}`;
      map[c.id] = name;
    });
    return map;
  }, [d.customers]);

  const getCustomerName = useCallback((customerId) => {
    return customerMap[customerId] || `Customer #${customerId}`;
  }, [customerMap]);

  const kpis = useMemo(() => {
    const full = d.full || {};
    const kpi = d.kpis || {};
    // kpi (= full.kpis, from BillingDashboardService.get_kpis) already
    // includes paid_amount/overdue_amount/outstanding_amount/total_invoices
    // directly -- the invoiceApi.getDashboardStats()/getOutstandingTotal()
    // calls this used to fall back to duplicated the same numbers via two
    // extra backend round trips. full.invoice_summary (fetched below in
    // invoiceStatusData) is the remaining fallback source when kpi itself
    // is unavailable.
    const invSummary = full.invoice_summary || {};
    const totalRev = kpi.total_revenue ?? full.total_revenue ?? 0;
    const totalInv = kpi.total_invoices ?? invSummary.total_invoices ?? d.invoices.length;
    const collections = kpi.collections ?? 0;
    const revData = d.revenue;
    let monthlyGrowth = kpi.monthly_growth ?? full.monthly_growth ?? 0;
    if (monthlyGrowth === 0 && revData.length >= 2) {
      const last = revData[revData.length - 1]?.revenue ?? 0;
      const prev = revData[revData.length - 2]?.revenue ?? 0;
      if (prev > 0) monthlyGrowth = ((last - prev) / prev) * 100;
    }
    return {
      totalRevenue: totalRev,
      monthlyRevenue: kpi.monthly_revenue ?? full.monthly_revenue ?? 0,
      outstandingAmount: kpi.outstanding_amount ?? full.outstanding_amount ?? 0,
      paidAmount: kpi.paid_amount ?? invSummary.paid_amount ?? 0,
      overdueAmount: kpi.overdue_amount ?? full.overdue_amount ?? invSummary.overdue_amount ?? 0,
      activeCustomers: kpi.active_customers ?? full.total_customers ?? d.customers.length,
      activeContracts: d.activeContracts.length,
      activeSubscriptions: kpi.active_subscriptions ?? full.active_subscriptions ?? d.activeSubscriptions.length,
      totalInvoices: totalInv,
      pendingPayments: kpi.pending_payments ?? 0,
      avgInvoiceValue: totalInv > 0 ? totalRev / totalInv : 0,
      collectionRate: totalRev > 0 ? Math.min(100, (collections / totalRev) * 100) : totalRev === 0 && collections > 0 ? 100 : 0,
      monthlyGrowth: monthlyGrowth,
      // No revenue-recognition schedule data feeds this dashboard yet (that
      // engine is a separate, later-phase concern) — this is total billed
      // revenue, labeled as such below rather than as "recognized" revenue.
      revenueRecognition: kpi.revenue_recognition ?? totalRev,
    };
  }, [d]);

  const renderSkeletonLoading = () => (
    <div className="space-y-8" aria-label="Loading dashboard">
      <div className="flex justify-between items-center bg-white border border-slate-200 rounded-2xl p-4 animate-pulse">
        <div className="h-10 bg-slate-200 rounded-lg w-48" />
        <div className="h-10 bg-slate-200 rounded-lg w-64" />
      </div>
      <KpiGrid count={4}>
        {Array.from({ length: 4 }).map((_, i) => <KpiCardSkeleton key={i} />)}
      </KpiGrid>
      <KpiGrid count={8}>
        {Array.from({ length: 8 }).map((_, i) => <KpiCardSkeleton key={i} />)}
      </KpiGrid>
      <div className={DASHBOARD_CHART_GRID}>
        <SkeletonChart />
        <SkeletonChart />
      </div>
      <div className={DASHBOARD_CHART_GRID_3}>
        <SkeletonChart />
        <SkeletonChart />
        <SkeletonChart />
      </div>
      <div className={DASHBOARD_CHART_GRID}>
        <SkeletonChart />
        <SkeletonChart />
      </div>
      <div className={DASHBOARD_CHART_GRID}>
        <SkeletonTable />
        <SkeletonTable />
      </div>
      <div className={DASHBOARD_CHART_GRID_3}>
        <SkeletonTable />
        <SkeletonTable />
        <SkeletonTable />
      </div>
    </div>
  );

  const renderErrorState = () => (
    <div className="flex flex-col items-center justify-center py-20">
      <div className="h-16 w-16 rounded-full bg-red-100 text-red-600 flex items-center justify-center mb-4">
        <AlertCircle size={32} />
      </div>
      <h3 className="text-xl font-bold text-slate-800 mb-2">Something went wrong</h3>
      <p className="text-slate-600 mb-6 text-center max-w-md">{error}</p>
      <button onClick={handleRefresh}
        className="px-6 py-3 bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white rounded-xl font-medium hover:shadow-lg transition-all flex items-center gap-2">
        <RefreshCw size={18} />
        Try Again
      </button>
    </div>
  );

  const renderEmptyState = () => (
    <div className="flex flex-col items-center justify-center py-20">
      <div className="h-16 w-16 rounded-full bg-slate-100 text-slate-500 flex items-center justify-center mb-4">
        <FileText size={32} />
      </div>
      <h3 className="text-xl font-bold text-slate-800 mb-2">No billing data yet</h3>
      <p className="text-slate-600 mb-6 text-center max-w-md">{canCreate ? "Create an invoice to start billing customers — your revenue, collections, and activity analytics will appear here."
          : "Revenue, collections and activity appear here once your team starts billing customers."}</p>
      <div className="flex flex-wrap items-center justify-center gap-3">
        {canCreate && <><button onClick={() => navigate("/billing/invoices/create")}
          className="px-6 py-3 bg-gradient-to-r from-[var(--color-brand)] to-[var(--color-brand-700)] text-white rounded-xl font-medium hover:shadow-lg transition-all flex items-center gap-2">
          <PlusCircle size={18} />
          Create Invoice
        </button>
        <button onClick={() => navigate("/billing/customers")}
          className="px-5 py-3 bg-white border border-slate-200 text-slate-700 rounded-xl font-medium hover:bg-slate-50 transition-all flex items-center gap-2">
          <Users size={18} />
          Add Customer
        </button>
        <button onClick={() => navigate("/billing/products")}
          className="px-5 py-3 bg-white border border-slate-200 text-slate-700 rounded-xl font-medium hover:bg-slate-50 transition-all flex items-center gap-2">
          <Package size={18} />
          Add Product
        </button></>}
        <button onClick={handleRefresh}
          className="px-5 py-3 bg-white border border-slate-200 text-slate-500 rounded-xl font-medium hover:bg-slate-50 transition-all flex items-center gap-2">
          <RefreshCw size={18} />
          Refresh Data
        </button>
      </div>
    </div>
  );

  // Billed revenue per point (same definition as Total Revenue) plus the
  // collected line, from the canonical series.
  const revenueChartData = d.revenue;

  const invoiceStatusData = useMemo(() => {
    const summary = d.full?.invoice_summary || {};
    const totalPaid = summary.paid_count ?? 0;
    const totalSent = summary.sent_count ?? 0;
    const totalOverdue = summary.overdue_count ?? 0;
    const totalDraft = summary.draft_count ?? 0;
    return [
      { name: "Paid", value: totalPaid, color: "#10b981" },
      { name: "Sent", value: totalSent, color: "#f59e0b" },
      { name: "Overdue", value: totalOverdue, color: "#ef4444" },
      { name: "Draft", value: totalDraft, color: "#6b7280" },
    ].filter((d) => d.value > 0);
  }, [d]);

  const subscriptionChartData = useMemo(() => {
    const data = d.activeSubscriptions.length > 0 ? d.activeSubscriptions : [];
    const grouped = data.reduce((acc, sub) => {
      const key = sub.plan_name || `Plan #${sub.plan_id}`;
      acc[key] = (acc[key] || 0) + 1;
      return acc;
    }, {});
    return Object.entries(grouped).map(([name, value]) => ({ name, value }));
  }, [d]);

  // Canonical aging (GET /collections/aging): Current, 1-30, 31-60, 61-90,
  // 91+ -- the bars sum to the Outstanding card. Empty only when nothing is
  // outstanding at all.
  const agingData = useMemo(
    () => (d.agingBuckets.some((b) => Number(b.amount) > 0) ? d.agingBuckets : []),
    [d.agingBuckets],
  );

  const quickActions = useMemo(() => [
    ...(decides ? [{ label: "Review approvals", hint: "Requests waiting for a decision", href: "/billing/my-work", icon: ClipboardCheck }] : []),
    ...(canCreate ? [
    { label: "Create Invoice", hint: "Bill a customer", href: "/billing/invoices/create", icon: Receipt },
    { label: "Add Customer", hint: "Add a new customer", href: "/billing/customers", icon: UserPlus },
    { label: "New Subscription", hint: "Start a recurring plan", href: "/billing/subscriptions/create", icon: CreditCard },
    { label: "New Contract", hint: "Draft a contract", href: "/billing/contracts/create", icon: FileText },
    { label: "Add Product", hint: "Add a product or service", href: "/billing/products", icon: Package },
    { label: "Record Payment", hint: "Log an incoming payment", href: "/billing/payments", icon: Wallet },
    { label: "Send Quote", hint: "Create a quotation", href: "/billing/quotations/create", icon: FileSignature },
    ] : []),
    { label: "View Reports", hint: "Revenue and collections", href: "/billing/reports", icon: BarChart3 },
  ], [canCreate, decides]);

  const insightItems = useMemo(() => {
    const items = [];
    if (kpis.monthlyGrowth !== 0) {
      const positive = kpis.monthlyGrowth > 0;
      items.push({
        icon: positive ? ArrowUpRight : ArrowDownRight,
        tone: positive ? "up" : "down",
        text: `Revenue ${positive ? "grew" : "declined"} ${formatPercent(Math.abs(kpis.monthlyGrowth))} versus last month`,
      });
    }
    if (kpis.collectionRate >= 80) {
      items.push({ icon: CheckCircle, tone: "up", text: `Collection is strong at ${formatPercent(kpis.collectionRate)} of billed revenue` });
    } else if (kpis.collectionRate > 0) {
      items.push({ icon: Activity, tone: "warning", text: `Collection rate of ${formatPercent(kpis.collectionRate)} needs attention` });
    }
    if (kpis.overdueAmount > 0) {
      items.push({ icon: AlertCircle, tone: "warning", text: `${formatDisplayCurrency(kpis.overdueAmount, baseCurrency)} is overdue and awaiting payment` });
    }
    if (d.expiringContracts.length > 0) {
      items.push({ icon: Clock, tone: "neutral", text: `${d.expiringContracts.length} contract${d.expiringContracts.length > 1 ? "s" : ""} renew${d.expiringContracts.length > 1 ? "" : "s"} within the next 30 days` });
    }
    return items.slice(0, 4);
  }, [kpis, d.expiringContracts, baseCurrency]);

  const actionItems = useMemo(() => {
    const items = [];
    // Counts come from the organisation-wide summary, not the 5 recent rows.
    const overdueCount = Number(d.full?.invoice_summary?.overdue_count) || d.invoices.filter((r) => r.status === "overdue").length;
    if (overdueCount > 0 || kpis.overdueAmount > 0) {
      items.push({
        icon: AlertCircle, tone: "danger", priority: "high",
        title: overdueCount > 0 ? `${overdueCount} invoice${overdueCount > 1 ? "s" : ""} overdue` : "Invoices overdue",
        description: `${formatDisplayCurrency(kpis.overdueAmount, baseCurrency)} past due`,
        href: "/billing/invoices?status=overdue",
      });
    }
    if (d.expiringContracts.length > 0) {
      items.push({
        icon: Clock, tone: "warning", priority: "medium",
        title: `${d.expiringContracts.length} contract${d.expiringContracts.length > 1 ? "s" : ""} expiring soon`,
        description: "Renews or lapses within the next 30 days",
        href: "/billing/contracts",
      });
    }
    const failedPayments = d.payments.filter((r) => r.status === "failed");
    if (failedPayments.length > 0) {
      items.push({
        icon: AlertCircle, tone: "danger", priority: "high",
        title: `${failedPayments.length} recent payment${failedPayments.length > 1 ? "s" : ""} failed`,
        description: "Review the payment or ask the customer to retry",
        href: "/billing/payments?status=failed",
      });
    }
    const unhealthyComponents = healthSummary?.components?.filter((c) => c.status !== "healthy") || [];
    if (unhealthyComponents.length > 0) {
      items.push({
        icon: Activity, tone: "warning", priority: "medium",
        title: `${unhealthyComponents.length} system component${unhealthyComponents.length > 1 ? "s" : ""} need attention`,
        description: "Billing system health check flagged an issue",
        href: "/billing/settings",
      });
    }
    return items.slice(0, 4);
  }, [d.full, d.invoices, d.payments, d.expiringContracts, kpis.overdueAmount, baseCurrency, healthSummary]);

  const invoiceColumns = useMemo(() => [
    { key: "id", label: "Invoice", render: (r) => r.invoice_number || `#${r.id}` },
    { key: "customer_name", label: "Customer", render: (r) => r.customer_name || getCustomerName(r.customer_id) },
    { key: "total", label: "Amount", render: (r) => formatDisplayCurrency(r.total_amount || r.total || r.amount, baseCurrency) },
    { key: "status", label: "Status", render: (r) => (
      <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
        r.status === "paid" || r.status === "cleared" ? "bg-green-100 text-green-700" :
        r.status === "overdue" ? "bg-red-100 text-red-700" :
        r.status === "pending" || r.status === "draft" ? "bg-amber-100 text-amber-700" :
        "bg-slate-100 text-slate-700"
      }`}>{r.status ? r.status.charAt(0).toUpperCase() + r.status.slice(1) : "\u2014"}</span>
    )},
  ], [baseCurrency, getCustomerName]);

  const paymentColumns = useMemo(() => [
    { key: "id", label: "Transaction", render: (r) => r.payment_number || `#${r.id}` },
    { key: "customer_name", label: "Customer", render: (r) => r.customer_name || getCustomerName(r.customer_id) },
    { key: "amount", label: "Amount", render: (r) => formatDisplayCurrency(r.amount, baseCurrency) },
    { key: "method", label: "Method", render: (r) => r.method || r.payment_method || "—" },
    { key: "status", label: "Status", render: (r) => (
      <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
        r.status === "completed" || r.status === "cleared" ? "bg-green-100 text-green-700" :
        r.status === "pending" ? "bg-amber-100 text-amber-700" :
        r.status === "failed" ? "bg-red-100 text-red-700" :
        "bg-slate-100 text-slate-700"
      }`}>{r.status ? r.status.charAt(0).toUpperCase() + r.status.slice(1) : "\u2014"}</span>
    )},
  ], [baseCurrency, getCustomerName]);

  const customerColumns = useMemo(() => [
    { key: "name", label: "Name", render: (r) => r.display_name || [r.first_name, r.last_name].filter(Boolean).join(" ") || r.company_name || "—" },
    { key: "email", label: "Email", render: (r) => r.email || "—" },
    { key: "status", label: "Status", render: (r) => {
      if (!r.status) return <span className="text-slate-400">—</span>;
      const s = r.status;
      return (
      <span className={`inline-flex px-2 py-1 text-xs font-semibold rounded-full ${
        s === "active" ? "bg-green-100 text-green-700" :
        s === "suspended" ? "bg-amber-100 text-amber-700" :
        "bg-slate-100 text-slate-700"
      }`}>{s.charAt(0).toUpperCase() + s.slice(1)}</span>
    ); }},
  ], []);

  const activityColumns = useMemo(() => [
    { key: "action", label: "Activity", render: (r) => {
      if (r.text) return <span className="font-medium text-slate-800">{r.text}</span>;
      const raw = r.action || r.event || r.description || "\u2014";
      if (raw === "\u2014") return raw;
      const entity = (r.entity_type || r.resource_type || "").replace(/BillingConfiguration/i, "Billing Configuration");
      const entityId = r.entity_id || r.resource_id || "";
      let text = raw.replace(/_/g, " ");

      if (/^(approve|create|send|update|cancel|delete|pay|void)\s+/i.test(text)) {
        const parts = text.split(/\s+/);
        const verb = parts[0].toLowerCase();
        let pastVerb = verb + "d";
        if (verb === "approve") pastVerb = "Approved";
        else if (verb === "create") pastVerb = "Created";
        else if (verb === "send") pastVerb = "Sent";
        else if (verb === "update") pastVerb = "Updated";
        else if (verb === "cancel") pastVerb = "Cancelled";
        else if (verb === "delete") pastVerb = "Deleted";
        else if (verb === "pay") pastVerb = "Paid";
        else if (verb === "void") pastVerb = "Voided";

        const targetEntity = entity ? entity : parts.slice(1).join(" ");
        const idStr = entityId ? ` #${entityId}` : "";
        return (
          <span className="font-medium text-slate-800">
            {targetEntity}{idStr} <span className="text-slate-500 font-normal">{pastVerb}</span>
          </span>
        );
      }

      return <span className="font-medium text-slate-800">{text.charAt(0).toUpperCase() + text.slice(1)}</span>;
    }},
    { key: "user", label: "Actor", render: (r) => {
      const name = r.changed_by || r.user || r.actor || "System";
      return <span className="text-xs font-semibold px-2 py-0.5 rounded-md bg-slate-100 text-slate-600">{name}</span>;
    }},
    { key: "created_at", label: "Time", render: (r) => {
      if (!r.created_at) return <span className="text-slate-400 text-xs">—</span>;
      const date = parseInstant(r.created_at);
      if (!date) return <span className="text-slate-400 text-xs">—</span>;
      const now = new Date();
      const diffMs = now - date;
      const diffMins = Math.floor(diffMs / 60000);
      const diffHrs = Math.floor(diffMs / 3600000);
      const diffDays = Math.floor(diffMs / 86400000);
      let relative;
      if (diffMins < 1) relative = "Just now";
      else if (diffMins < 60) relative = `${diffMins} min ago`;
      else if (diffHrs < 24) relative = `${diffHrs}h ago`;
      else if (diffDays === 1) relative = "Yesterday";
      else if (diffDays < 7) relative = `${diffDays} days ago`;
      else relative = date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
      return <span title={date.toLocaleString()} className="text-slate-500 text-xs font-medium whitespace-nowrap">{relative}</span>;
    }},
  ], []);

  const renewalColumns = useMemo(() => [
    { key: "customer_name", label: "Customer", render: (r) => r.customer_name || getCustomerName(r.customer_id) },
    { key: "end_date", label: "Expires", render: (r) => r.end_date ? formatDisplayDate(r.end_date) : "—" },
    { key: "value", label: "Value", render: (r) => formatDisplayCurrency(r.value || r.amount || r.total, baseCurrency) },
  ], [baseCurrency]);


  const hasData = d.full || d.kpis || d.invoices.length > 0 || d.payments.length > 0;
  // Headline sources (full + the two recent lists) decide between the page and
  // the "no billing data yet" empty state; until they settle -- and unless the
  // headline KPIs already arrived -- show the full-page skeleton.
  const coreSettled = !!(ready.full && ready.invoices && ready.payments);
  const initialPending = !hasData && !coreSettled;

  if (initialPending) {
    return (
      <div className="text-slate-800">
        <div className="mb-6">
          <PageHeader
            crumbs={[{ label: "Billing", href: "/billing" }, { label: "Dashboard" }]}
            title="Billing Dashboard"
            description="Loading your billing metrics\u2026"
            icon={BarChart3}
          />
        </div>
        {renderSkeletonLoading()}
      </div>
    );
  }

  if (error && !d.full && !d.kpis) {
    return (
      <div className="text-slate-800">
        <div className="mb-6">
          <PageHeader
            crumbs={[{ label: "Billing", href: "/billing" }, { label: "Dashboard" }]}
            title="Billing Dashboard"
            description="Live billing overview"
            icon={BarChart3}
          />
        </div>
        {renderErrorState()}
      </div>
    );
  }

  const r = ready;
  const money = (v, cur = baseCurrency) => (v == null || Number.isNaN(Number(v)) ? "\u2014" : formatCompactMoney(Number(v), cur));
  const period = rangeWords(dateRangeValue, dateRange);
  const exactMoney = (v) => formatDisplayCurrency(Number(v || 0), baseCurrency);
  const pctOf = (part, whole) => (Number(whole) > 0 ? Math.min(100, (Number(part || 0) / Number(whole)) * 100) : 0);
  const revenueRows = perCurrency(d.kpis || d.full?.kpis, "revenue");                    // item 267
  const outstandingRows = perCurrency(d.kpis || d.full?.kpis, "outstanding");
  const overdueRows = outstandingRows?.filter((x) => Number(x.overdue) > 0) || [];
  const revenueSpark = revenueChartData.map((x) => Number(x.revenue) || 0);
  const collectedSpark = revenueChartData.some((x) => x.collected != null) ? revenueChartData.map((x) => Number(x.collected) || 0) : null;
  const mrrSpark = Array.isArray(subscriptionReporting?.mrr_trend) ? subscriptionReporting.mrr_trend.map((x) => Number(x.mrr) || 0) : null;
  const insightsReady = !!(r.full && r.invoices && r.payments && r.activeSubscriptions);

  return (
    <div className="text-slate-800">
      <style>{`@media print { body { -webkit-print-color-adjust: exact; print-color-adjust: exact; } .no-print { display: none !important; } }`}</style>

      <div className="mb-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Dashboard" }]}
          title="Billing Dashboard"
          description="Revenue, collections, customers and subscriptions at a glance. Refreshes every minute."
          icon={BarChart3}
          meta={
            <span className="whitespace-nowrap">
              <span className="font-medium text-slate-500">{formatUpdatedAgo(lastUpdated)}</span>
            </span>
          }
          actions={
            <div className="flex flex-wrap items-center gap-3 no-print xl:flex-nowrap xl:justify-end">
              <DashboardDateRangeFilter
                range={dateRangeValue}
                onRangeChange={setDateRangeValue}
                customStart={customStart}
                customEnd={customEnd}
                onApplyCustom={applyCustomRange}
                onResetCustom={resetDateRange}
                className="shrink-0 xl:min-w-40"
              />

              <Button variant="secondary" icon={RefreshCw} onClick={handleRefresh} disabled={refreshing} loading={refreshing} aria-label="Refresh dashboard" className="shrink-0">
                Refresh
              </Button>

              <div className="relative shrink-0">
                <Button variant="secondary" icon={Download} onClick={() => setShowExportMenu(!showExportMenu)} aria-label="Export data">
                  Export
                </Button>
                {showExportMenu && (
                  <div className="absolute top-12 right-0 bg-white border border-slate-200 rounded-2xl p-3 shadow-xl z-50 w-44">
                    <p className="text-xs font-semibold text-slate-500 px-2 py-1 uppercase tracking-wider">Export Format</p>
                    <div className="space-y-1 mt-1">
                      <button onClick={() => handleExport("json")} className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-slate-50 transition-colors text-xs font-medium text-slate-700">Export as JSON</button>
                      <button onClick={() => handleExport("csv")} className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-slate-50 transition-colors text-xs font-medium text-slate-700">Export as CSV</button>
                      <button onClick={() => handleExport("pdf")} className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-slate-50 transition-colors text-xs font-medium text-slate-700">Print / PDF Report</button>
                    </div>
                  </div>
                )}
              </div>

              {canCreate ? (
                <Button variant="primary" icon={Receipt} onClick={() => navigate("/billing/invoices/create")} aria-label="Create invoice" className="shrink-0 whitespace-nowrap">
                  Create Invoice
                </Button>
              ) : decides ? (
                <Button variant="primary" icon={ClipboardCheck} onClick={() => navigate("/billing/my-work")} className="shrink-0 whitespace-nowrap">
                  Review approvals
                </Button>
              ) : null}
            </div>
          }
        />
      </div>

      {dateRangeValue === "custom" && !isCustomRangeReady && (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-3 mb-6 no-print text-xs text-amber-700">
          Pick a start and end date above, then click Apply to load the custom range.
        </div>
      )}

      {decides ? <ApproverRow /> : seesApprovals ? <ApprovalsWaiting data={d.approvals} ready={!!r.approvals} /> : null}

      {!hasData ? renderEmptyState() : (
        <div className="space-y-8">
          {insightsReady ? <BusinessInsights items={insightItems} /> : <SkeletonBlock className="h-28" />}

          {/* Nothing in here is not "all caught up" for somebody with requests waiting above (item 302). */}
          {decides && insightsReady && !actionItems.length ? null : insightsReady ? <ActionCenter items={actionItems} /> : <SkeletonBlock className="h-28" />}

          <KpiSection title="Revenue & collections" description="Billed revenue and how much of it has been collected">
            <KpiGrid count={4}>
              {r.full ? <KpiCard label="Total Revenue" period={period} value={revenueRows ? <CurrencyFigures rows={revenueRows} field="revenue" /> : money(kpis.totalRevenue)} exact={revenueRows ? exactFigures(revenueRows, "revenue") : exactMoney(kpis.totalRevenue)} icon={DollarSign} tone="indigo"
                hint="Billed on issued invoices" to="/billing/reports" spark={revenueRows ? undefined : revenueSpark}
                trend={revenueSpark.length >= 2 ? { value: formatGrowth(kpis.monthlyGrowth), direction: kpis.monthlyGrowth < 0 ? "down" : "up" } : undefined}
                tooltip={revenueRows ? "Issued invoices (not drafts or cancelled), in the currency of each invoice" : "Issued invoices (not drafts or cancelled) in your base currency; the chip compares the last two months"} /> : <KpiCardSkeleton />}
              {r.full ? <KpiCard label="Outstanding" period="All open invoices" value={outstandingRows ? <CurrencyFigures rows={outstandingRows} field="outstanding" /> : money(kpis.outstandingAmount)} exact={outstandingRows ? exactFigures(outstandingRows, "outstanding") : exactMoney(kpis.outstandingAmount)} icon={Wallet} tone="amber"
                hint={outstandingRows ? (overdueRows.length ? `${exactFigures(overdueRows, "overdue")} overdue` : "Nothing overdue") : kpis.overdueAmount > 0 ? `${exactMoney(kpis.overdueAmount)} of it overdue` : "Nothing overdue"} to="/billing/invoices"
                progress={pctOf(kpis.overdueAmount, kpis.outstandingAmount)} valueClassName={kpis.outstandingAmount > 0 ? "text-amber-700" : "text-slate-900"}
                tooltip="Unpaid balance on open invoices; the bar is the overdue share" /> : <KpiCardSkeleton />}
              {r.full ? <KpiCard label="Paid Amount" period={period} value={money(kpis.paidAmount)} exact={exactMoney(kpis.paidAmount)} icon={CheckCircle} tone="emerald"
                hint="Settled on invoices" to="/billing/payments" spark={collectedSpark}
                tooltip="Amount paid against invoices, in your base currency" /> : <KpiCardSkeleton />}
              {r.full ? <KpiCard label="Collection Rate" period={period} value={formatPercent(kpis.collectionRate)} icon={Activity} tone={kpis.collectionRate >= 80 ? "emerald" : kpis.collectionRate >= 50 ? "sky" : "rose"}
                hint="Share of billed revenue collected" to="/billing/payments" progress={kpis.collectionRate}
                tooltip="Cleared payments divided by billed revenue for the same range" /> : <KpiCardSkeleton />}
            </KpiGrid>
            {r.full && <ConversionNote kpis={d.kpis || d.full?.kpis} />}
          </KpiSection>

          <KpiSection title="Customers & subscriptions" description="Recurring revenue, relationships and what is waiting to be paid">
            <KpiGrid count={8}>
              {!(r.reporting && r.full) ? <KpiCardSkeleton /> : <KpiCard label="MRR" period="Right now" value={money(subscriptionReporting?.mrr, reportingCurrency)}
                exact={subscriptionReporting?.mrr != null ? formatDisplayCurrency(subscriptionReporting.mrr, reportingCurrency) : undefined}
                icon={RefreshCw} tone="violet" to="/billing/subscriptions/reports" spark={mrrSpark} hint="Monthly recurring revenue"
                trend={mrrChange != null ? { value: `${formatGrowth(mrrChange)} MoM`, direction: mrrChange < 0 ? "down" : "up" } : undefined}
                tooltip="Active subscriptions normalised to one month; the chip compares month-end MRR" />}
              {!(r.reporting && r.full) ? <KpiCardSkeleton /> : <KpiCard label="ARR" period="Right now" value={money(subscriptionReporting?.arr, reportingCurrency)}
                exact={subscriptionReporting?.arr != null ? formatDisplayCurrency(subscriptionReporting.arr, reportingCurrency) : undefined}
                icon={TrendingUp} tone="indigo" to="/billing/subscriptions/reports" hint="MRR × 12" tooltip="Annual run rate of the current recurring revenue" />}
              {r.full && r.customers ? <KpiCard label="Active Customers" period="Right now" value={formatNumber(kpis.activeCustomers)} icon={Users} tone="sky"
                hint="With an active account" to="/billing/customers?status=active" /> : <KpiCardSkeleton />}
              {r.activeContracts ? <KpiCard label="Active Contracts" period="Right now" value={formatNumber(kpis.activeContracts)} icon={FileSignature} tone="cyan"
                hint="Currently in force" to="/billing/contracts" /> : <KpiCardSkeleton />}
              {r.full && r.activeSubscriptions ? <KpiCard label="Subscriptions" period="Right now" value={formatNumber(kpis.activeSubscriptions)} icon={UserCheck} tone="emerald"
                hint="Active right now" to="/billing/subscriptions" /> : <KpiCardSkeleton />}
              {r.full ? <KpiCard label="Pending Payments" period="All payments" value={formatNumber(kpis.pendingPayments)} icon={Clock} tone="orange"
                hint={kpis.pendingPayments ? "Awaiting clearance" : "Nothing pending"} to="/billing/payments" /> : <KpiCardSkeleton />}
              {r.full && r.invoices ? <KpiCard label="Avg Invoice" period={period} value={money(kpis.avgInvoiceValue)} exact={exactMoney(kpis.avgInvoiceValue)} icon={FileText} tone="slate"
                hint={`Across ${formatNumber(kpis.totalInvoices)} invoices`} to="/billing/invoices" tooltip="Billed revenue divided by the number of issued invoices" /> : <KpiCardSkeleton />}
              {r.full ? <KpiCard label="Overdue" period="All open invoices" value={money(kpis.overdueAmount)} exact={exactMoney(kpis.overdueAmount)} icon={AlertCircle} tone={kpis.overdueAmount > 0 ? "rose" : "emerald"}
                hint={kpis.overdueAmount > 0 ? `${formatPercent(pctOf(kpis.overdueAmount, kpis.outstandingAmount))} of outstanding` : "All invoices on time"}
                to="/billing/invoices?status=overdue" progress={pctOf(kpis.overdueAmount, kpis.outstandingAmount)}
                valueClassName={kpis.overdueAmount > 0 ? "text-rose-700" : "text-slate-900"} /> : <KpiCardSkeleton />}
            </KpiGrid>
          </KpiSection>

          <QuickActions actions={quickActions} />

          {healthSummary && (
            <div className={`rounded-2xl border px-5 py-3 flex flex-wrap items-center gap-4 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md ${
              healthSummary.overall_status === "healthy" ? "border-emerald-100 bg-emerald-50/70 hover:border-emerald-300"
                : healthSummary.overall_status === "warning" || healthSummary.overall_status === "degraded" ? "border-amber-100 bg-amber-50/70 hover:border-amber-300"
                : "border-rose-100 bg-rose-50/70 hover:border-rose-300"}`}>
              <div className="flex items-center gap-2">
                <Activity size={16} className="text-slate-500" />
                <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">System Health</span>
              </div>
              <div className="flex items-center gap-2">
                <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium ${
                  healthSummary.overall_status === "healthy" ? "bg-green-100 text-green-700" :
                  healthSummary.overall_status === "warning" || healthSummary.overall_status === "degraded" ? "bg-amber-100 text-amber-700" :
                  "bg-red-100 text-red-700"
                }`}>
                  {healthSummary.overall_status === "healthy" ? <CheckCircle size={12} /> : <AlertCircle size={12} />}
                  {healthSummary.overall_status ? healthSummary.overall_status.charAt(0).toUpperCase() + healthSummary.overall_status.slice(1) : "Unknown"}
                </span>
              </div>
              {healthSummary.readiness_score !== undefined && (
                <>
                  <div className="h-4 w-px bg-slate-200" />
                  <span className="text-xs text-slate-500">
                    Readiness: <span className="font-semibold text-slate-700">{healthSummary.readiness_score}%</span>
                  </span>
                  <div className="w-24 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                    <div className={`h-full rounded-full transition-all ${
                      healthSummary.readiness_score >= 80 ? "bg-green-500" :
                      healthSummary.readiness_score >= 40 ? "bg-amber-500" : "bg-red-500"
                    }`} style={{ width: `${healthSummary.readiness_score}%` }} />
                  </div>
                </>
              )}
              {healthSummary.components && (
                <>
                  <div className="h-4 w-px bg-slate-200" />
                  <span className="text-xs text-slate-500">
                    {healthSummary.components.filter((c) => c.status === "healthy").length} of {healthSummary.components.length} services healthy
                  </span>
                  {healthSummary.components.some((c) => c.status !== "healthy") && (
                    <span data-testid="unhealthy-component" className="text-xs text-amber-700"
                      title={healthSummary.components.filter((c) => c.status !== "healthy").map((c) => `${String(c.name).replace(/_/g, " ")}: ${c.message || c.status}`).join("\n")}>
                      Needs attention: {healthSummary.components.filter((c) => c.status !== "healthy").map((c) => String(c.name).replace(/_/g, " ")).join(", ")}
                    </span>
                  )}
                </>
              )}
              <div className="ml-auto">
                <button onClick={() => navigate("/billing/settings")}
                  className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-xs font-semibold text-[var(--color-brand)] shadow-sm ring-1 ring-slate-200 transition-all hover:text-[var(--color-brand-700)] hover:ring-brand-200">
                  <Settings2 size={12} /> View details
                </button>
              </div>
            </div>
          )}

          <div className={DASHBOARD_CHART_GRID}>
            {r.full ? (
<WidgetErrorBoundary title="Revenue Trend">
              <ChartCard title="Revenue Trend">
                <ChartErrorBoundary aria-live="polite">
                  {revenueChartData.length > 0 ? (
                    <ResponsiveContainer width="100%" height={300}>
                      <AreaChart data={revenueChartData}>
                        <defs>
                          <linearGradient id="revenueGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="var(--color-brand)" stopOpacity={0.3} />
                            <stop offset="95%" stopColor="var(--color-brand)" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey="period" tick={{ fontSize: 12 }} />
                        <YAxis tickFormatter={(v) => formatCompactMoney(v, baseCurrency)} width={64} tick={{ fontSize: 12 }} />
                        <Tooltip content={<ChartTooltip format={(v) => formatDisplayCurrency(v, baseCurrency)} />} />
                        <Legend verticalAlign="top" height={28} formatter={(value) => <span className="text-xs text-slate-600 font-medium">{value}</span>} />
                        <Area type="monotone" dataKey="revenue" name="Billed" stroke="var(--color-brand)" strokeWidth={3} fill="url(#revenueGrad)" dot={{ fill: "var(--color-brand)", strokeWidth: 2, r: 4 }} />
                        <Area type="monotone" dataKey="collected" name="Collected" stroke="#10b981" strokeWidth={2} fill="none" dot={false} />
                      </AreaChart>
                    </ResponsiveContainer>
                  ) : (
                    <EmptyStateWidget message="No revenue data available" icon={BarChart3} />
                  )}
                </ChartErrorBoundary>
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonChart />}

            {r.paymentTrend && r.payments ? (
<WidgetErrorBoundary title="Payment Trend">
              <ChartCard title="Payment Trend">
                <ChartErrorBoundary aria-live="polite">
                  {d.paymentTrend.length > 0 ? (
                    <ResponsiveContainer width="100%" height={300}>
                      <BarChart data={d.paymentTrend}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey="period" tick={{ fontSize: 11 }} />
                        <YAxis tickFormatter={(v) => formatCompactMoney(v, baseCurrency)} width={64} tick={{ fontSize: 12 }} />
                        <Tooltip content={<ChartTooltip format={(v) => formatDisplayCurrency(v, baseCurrency)} />} />
                        <Bar dataKey="amount" fill="#10b981" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  ) : (
                    <EmptyStateWidget title="No payments in this period" message="Cleared payments will be charted here." icon={Receipt} />
                  )}
                </ChartErrorBoundary>
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonChart />}
          </div>

          <div className={DASHBOARD_CHART_GRID_3}>
            {r.full ? (
<WidgetErrorBoundary title="Invoice Status">
              <ChartCard title="Invoice Status">
                <ChartErrorBoundary aria-live="polite">
                  {invoiceStatusData.length > 0 ? (
                    <ResponsiveContainer width="100%" height={300}>
                      <PieChart>
                        <Pie
                          data={invoiceStatusData}
                          cx="50%"
                          cy="45%"
                          innerRadius={55}
                          outerRadius={85}
                          paddingAngle={4}
                          dataKey="value"
                          label={({ percent }) => (percent >= 0.05 ? `${(percent * 100).toFixed(0)}%` : "")}
                        >
                          {invoiceStatusData.map((entry, idx) => (
                            <Cell key={idx} fill={entry.color} />
                          ))}
                        </Pie>
                        <Tooltip formatter={(v, name) => [v, `Invoices (${name})`]} />
                        <Legend verticalAlign="bottom" height={36} formatter={(value) => <span className="text-xs text-slate-600 font-medium">{value}</span>} />
                      </PieChart>
                    </ResponsiveContainer>
                  ) : (
                    <EmptyStateWidget
                      title="No invoices found"
                      message="There are no invoices for the selected period."
                      icon={FileText}
                      ctaText={canCreate ? "Create Invoice" : undefined}
                      onCtaClick={canCreate ? () => navigate("/billing/invoices/create") : undefined}
                    />
                  )}
                </ChartErrorBoundary>
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonChart />}

            {r.activeSubscriptions ? (
<WidgetErrorBoundary title="Subscription Distribution">
              <ChartCard title="Subscription Distribution">
                <ChartErrorBoundary aria-live="polite">
                  {subscriptionChartData.length > 0 ? (
                    <ResponsiveContainer width="100%" height={300}>
                      <BarChart data={subscriptionChartData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                        <YAxis tick={{ fontSize: 12 }} />
                        <Tooltip content={<ChartTooltip format={(v) => v.toLocaleString("en-US")} />} />
                        <Bar dataKey="value" radius={[4, 4, 0, 0]}>
                          {subscriptionChartData.map((_, idx) => (
                            <Cell key={idx} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  ) : (
                    <EmptyStateWidget message="No subscription data available" icon={UserCheck} />
                  )}
                </ChartErrorBoundary>
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonChart />}

            {r.agingBuckets ? (
<WidgetErrorBoundary title="Outstanding Aging">
              <ChartCard title="Outstanding Aging">
                <ChartErrorBoundary aria-live="polite">
                  {agingData.length > 0 ? (
                    <ResponsiveContainer width="100%" height={300}>
                      <BarChart data={agingData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                        <XAxis dataKey={agingData[0]?.bucket ? "bucket" : "name"} tick={{ fontSize: 12 }} />
                        <YAxis tickFormatter={(v) => formatCompactMoney(v, baseCurrency)} width={64} tick={{ fontSize: 12 }} />
                        <Tooltip content={<ChartTooltip format={(v) => formatDisplayCurrency(v, baseCurrency)} />} />
                        <Bar dataKey="amount" radius={[4, 4, 0, 0]}>
                          {agingData.map((_, idx) => (
                            <Cell key={idx} fill={AGING_COLORS[idx % AGING_COLORS.length]} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  ) : (
                    <EmptyStateWidget message="No aging data available" icon={Clock} />
                  )}
                </ChartErrorBoundary>
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <div ref={agingDeferred.ref}><SkeletonChart /></div>}
          </div>

          <div className={DASHBOARD_CHART_GRID}>
            {r.invoices && r.customers ? (
<WidgetErrorBoundary title="Recent Invoices">
              <ChartCard title="Recent Invoices" action={<button onClick={() => navigate("/billing/invoices")} className="group/va inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-[var(--color-brand)] transition-colors hover:bg-brand-50 hover:text-[var(--color-brand-700)]">View all <ChevronRight size={14} className="transition-transform group-hover/va:translate-x-0.5" /></button>}>
                <DataTable columns={invoiceColumns} minWidth={0} data={d.invoices.slice(0, 5)} onRowClick={(row) => row?.id && navigate(`/billing/invoices/${row.id}`)} emptyTitle="No invoices yet" emptyMessage={null} emptyIcon={FileText} />
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonTable />}

            {r.payments && r.customers ? (
<WidgetErrorBoundary title="Recent Payments">
              <ChartCard title="Recent Payments" action={<button onClick={() => navigate("/billing/payments")} className="group/va inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-[var(--color-brand)] transition-colors hover:bg-brand-50 hover:text-[var(--color-brand-700)]">View all <ChevronRight size={14} className="transition-transform group-hover/va:translate-x-0.5" /></button>}>
                <DataTable columns={paymentColumns} minWidth={0} data={d.payments.slice(0, 5)} onRowClick={(row) => row?.id && navigate(`/billing/payments/${row.id}`)} emptyTitle="No payments yet" emptyMessage={null} emptyIcon={Receipt} />
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonTable />}
          </div>

          <div className={DASHBOARD_CHART_GRID}>
            {r.customers ? (
<WidgetErrorBoundary title="Recent Customers">
              <ChartCard title="Recent Customers" action={<button onClick={() => navigate("/billing/customers")} className="group/va inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-[var(--color-brand)] transition-colors hover:bg-brand-50 hover:text-[var(--color-brand-700)]">View all <ChevronRight size={14} className="transition-transform group-hover/va:translate-x-0.5" /></button>}>
                <DataTable columns={customerColumns} minWidth={0} data={d.customers.slice(0, 5)} onRowClick={(row) => row?.id && navigate(`/billing/customers/${row.id}`)} emptyTitle="No customers yet" emptyMessage={null} emptyIcon={Users} />
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonTable />}

            {r.expiringContracts && r.customers ? (
<WidgetErrorBoundary title="Upcoming Renewals">
              <ChartCard title="Upcoming Renewals" action={<button onClick={() => navigate("/billing/contracts")} className="group/va inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-[var(--color-brand)] transition-colors hover:bg-brand-50 hover:text-[var(--color-brand-700)]">View all <ChevronRight size={14} className="transition-transform group-hover/va:translate-x-0.5" /></button>}>
                <DataTable columns={renewalColumns} minWidth={0} data={d.expiringContracts.slice(0, 5)} onRowClick={(row) => row?.id && navigate(`/billing/contracts/${row.id}`)} emptyTitle="No upcoming renewals" emptyMessage={null} emptyIcon={Clock} />
              </ChartCard>
            </WidgetErrorBoundary>
            ) : <SkeletonTable />}
          </div>

          {r.auditLogs ? (
<WidgetErrorBoundary title="Recent Activities">
            <ChartCard title="Recent Activities">
              <DataTable columns={activityColumns} data={d.auditLogs.slice(0, 10)} emptyTitle="No recent activity" emptyMessage={readsAudit ? null : "You'll see approvals and requests here."} emptyIcon={FileText} />
            </ChartCard>
          </WidgetErrorBoundary>
            ) : <div ref={auditDeferred.ref}><SkeletonTable /></div>}
        </div>
      )}
    </div>
  );
}
