import { useState, useEffect, useCallback, useMemo } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  BarChart3, Download, FileText, DollarSign, Receipt, TrendingUp, Percent, Wallet, RefreshCw, ArrowRight, Users, CalendarClock,
  AlertTriangle, ChevronRight, Layers, Activity,
} from "lucide-react";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, Cell } from "recharts";
import { dashboardApi, invoiceApi, paymentApi, taxApi, subscriptionApi } from "../../../service/billingService";
import { extractArray, formatDisplayDate } from "../../../utils/billing-helpers";
import {
  DashboardHeader, useDateRange, DashboardChartCardSkeleton,
  DashboardChartErrorBoundary as ChartErrorBoundary, DashboardEmptyPanel, ErrorState,
} from "../../../components/billing-shared";
import { downloadCSV } from "../../../utils/export-helpers";
import { formatCurrency, formatCompactCurrency } from "../../../utils/locale";
import { useCurrency } from "../utils/CurrencyContext";
import { DataTable } from "../../../components/billing-ui";
import { resolveDateRange } from "../utils/DateRangeContext";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";
import { mayEditBilling } from "../../../components/EditorOnly";

const REPORTS = [
  { id: "revenue", label: "Revenue", icon: DollarSign, description: "What you billed and collected each month.", more: { label: "Revenue forecast", href: "/billing/reports/forecast" } },
  { id: "invoice", label: "Invoices", icon: FileText, description: "Invoices issued in the period and where they stand.", more: { label: "Detailed invoice reports", href: "/billing/invoicing/reports" } },
  { id: "payment", label: "Payments", icon: Receipt, description: "Cleared payments received in the period.", more: { label: "Detailed payment reports", href: "/billing/payments/reports" } },
  { id: "tax", label: "Tax", icon: Percent, description: "Tax charged on invoices in the period, by tax type.", more: { label: "Detailed tax reports", href: "/billing/tax/reports" } },
  { id: "subscription", label: "Subscriptions", icon: TrendingUp, description: "Recurring revenue, plan mix and churn.", more: { label: "Detailed subscription reports", href: "/billing/subscriptions/reports" } },
];
const REPORT_IDS = REPORTS.map((r) => r.id);

const STATUS_STYLES = {
  paid: "bg-emerald-50 text-emerald-700 ring-emerald-200", cleared: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  completed: "bg-emerald-50 text-emerald-700 ring-emerald-200", active: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  sent: "bg-blue-50 text-blue-700 ring-blue-200", issued: "bg-blue-50 text-blue-700 ring-blue-200", trialing: "bg-blue-50 text-blue-700 ring-blue-200",
  partially_paid: "bg-amber-50 text-amber-700 ring-amber-200", pending: "bg-amber-50 text-amber-700 ring-amber-200", paused: "bg-amber-50 text-amber-700 ring-amber-200",
  overdue: "bg-red-50 text-red-700 ring-red-200", failed: "bg-red-50 text-red-700 ring-red-200", past_due: "bg-red-50 text-red-700 ring-red-200",
};
const STATUS_BAR_COLORS = { paid: "#10b981", sent: "#3b82f6", issued: "#3b82f6", partially_paid: "#f59e0b", overdue: "#ef4444", draft: "#94a3b8", void: "#cbd5e1", cancelled: "#cbd5e1" };
const PLAN_COLORS = ["var(--color-brand)", "#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#64748b"];
const TAX_COLORS = ["#f59e0b", "#f97316", "#eab308", "#fb923c", "#facc15", "#fdba74"];

const titleCase = (s) => String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
const pct = (part, whole) => (whole > 0 ? `${((part / whole) * 100).toFixed(1)}%` : "—");
const share = (part, whole) => (whole > 0 ? Math.min(100, (part / whole) * 100) : 0);
const scrollTo = (id) => document.getElementById(id)?.scrollIntoView?.({ behavior: "smooth", block: "start" });

function StatusPill({ status }) {
  if (!status) return <span className="text-slate-400">—</span>;
  const key = String(status).toLowerCase();
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS_STYLES[key] || "bg-slate-50 text-slate-600 ring-slate-200"}`}>
      {titleCase(key)}
    </span>
  );
}

function Panel({ id, title, description, action, icon: Icon, children, className = "" }) {
  return (
    <section id={id} className={`group/panel min-w-0 scroll-mt-24 rounded-3xl border border-slate-200 bg-white card-shadow transition-all duration-200 hover:border-slate-300 hover:shadow-[0_10px_30px_rgba(15,23,42,0.06)] ${className}`}>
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

function MoneyTip({ active, payload, label, currency, count }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2.5 text-white shadow-xl">
      {label != null && <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-400">{label}</p>}
      {payload.map((p) => (
        <p key={p.dataKey} className="flex items-center justify-between gap-6 text-sm">
          <span className="flex items-center gap-2 text-slate-300"><span className="h-2 w-2 rounded-full" style={{ background: p.color || p.payload?.fill }} />{p.name}</span>
          <span className="font-semibold tabular-nums">{count ? Number(p.value).toLocaleString() : formatCurrency(p.value, currency)}</span>
        </p>
      ))}
    </div>
  );
}

const axis = { tick: { fontSize: 11, fill: "#64748b" }, tickLine: false };

function ViewAll({ href, label }) {
  return (
    <Link to={href} className="group inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-brand-600 transition-colors hover:bg-brand-50 hover:text-brand-700">
      {label} <ArrowRight size={13} aria-hidden="true" className="transition-transform duration-200 group-hover:translate-x-0.5" />
    </Link>
  );
}

export default function ReportsPage() {
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange();
  const [searchParams, setSearchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const tabParam = searchParams.get("tab");
  const activeReport = REPORT_IDS.includes(tabParam) ? tabParam : "revenue";
  const setActiveReport = (id) => {
    const next = new URLSearchParams(searchParams);
    if (id === "revenue") next.delete("tab"); else next.set("tab", id);
    setSearchParams(next, { replace: true });
  };

  // Every total comes from a server aggregate for the selected range; the
  // tables only list the latest records as examples, with links to the full lists.
  const bounds = useMemo(() => (range === "all_time" ? {} : resolveDateRange(range, customStart, customEnd) || {}), [range, customStart, customEnd]);
  const [data, setData] = useState({ revenue: [], invoiceStats: null, invoices: [], paymentTrend: [], payments: [], tax: null, reporting: null, subscriptions: [] });

  const fetchReports = useCallback(async () => {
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
      mayEditBilling() ? taxApi.getSummary(bounds.date_from, bounds.date_to) : null,
      subscriptionApi.getReporting(listRange),
      subscriptionApi.list({ per_page: 10, ...listRange }),
    ]);
    const ok = (i, f) => (results[i].status === "fulfilled" ? (f ? f(results[i].value) : results[i].value) : null);
    if (results.every((r) => r.status === "rejected")) {
      setError(results[0].reason?.message || "The reports service is not responding.");
    } else {
      setData({
        revenue: ok(0, extractArray) || [],
        invoiceStats: ok(1),
        invoices: ok(2, extractArray) || [],
        paymentTrend: ok(3, (v) => v?.payment_trend || []) || [],
        payments: ok(4, extractArray) || [],
        tax: ok(5),
        reporting: ok(6),
        subscriptions: ok(7, extractArray) || [],
      });
      setLastUpdated(new Date());
    }
    setLoading(false);
    setRefreshing(false);
  }, [bounds, range]);

  useEffect(() => { fetchReports(); }, [fetchReports]);

  const { revenue, invoiceStats, invoices, paymentTrend, payments, tax, reporting, subscriptions } = data;
  const subCurrency = reporting?.reporting_currency || baseCurrency;
  const taxRows = useMemo(
    () => Object.entries(tax?.breakdown_by_type || {}).map(([type, amount]) => ({ type: type.toUpperCase(), amount: Number(amount) || 0 })).sort((a, b) => b.amount - a.amount),
    [tax],
  );
  const paymentCount = paymentTrend.reduce((a, p) => a + (Number(p.count) || 0), 0);
  const stamp = () => new Date().toISOString().slice(0, 10);
  const money = (v, cur = baseCurrency) => formatCompactCurrency(Number(v) || 0, cur);
  const exact = (v, cur = baseCurrency) => formatCurrency(Number(v) || 0, cur);

  // Counts shown on the tabs: what each report covers in the period.
  const tabCounts = {
    invoice: invoiceStats ? Number(invoiceStats.total_invoices) || 0 : null,
    payment: paymentCount || null,
    tax: taxRows.length || null,
    subscription: reporting ? Number(reporting.status_counts?.total) || 0 : null,
  };

  const exports = {
    revenue: () => downloadCSV(revenue.map((r) => [r.period, Number(r.revenue) || 0, Number(r.collected) || 0]), ["Month", "Billed", "Collected"], `revenue-report-${stamp()}.csv`),
    invoice: () => downloadCSV(Object.entries(invoiceStats?.status_counts || {}).map(([s, n]) => [titleCase(s), n]), ["Status", "Invoices"], `invoice-report-${stamp()}.csv`),
    payment: () => downloadCSV(paymentTrend.map((p) => [p.period, Number(p.amount) || 0, Number(p.count) || 0]), ["Period", "Collected", "Payments"], `payment-report-${stamp()}.csv`),
    tax: () => downloadCSV(taxRows.map((r) => [r.type, r.amount]), ["Tax type", "Tax charged"], `tax-report-${stamp()}.csv`),
    subscription: () => downloadCSV((reporting?.plan_distribution || []).map((p) => [p.plan_name, p.count]), ["Plan", "Subscriptions"], `subscription-report-${stamp()}.csv`),
  };
  const ExportButton = ({ id, disabled }) => (
    <button type="button" onClick={exports[id]} disabled={disabled}
      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm transition-all hover:-translate-y-px hover:border-slate-300 hover:bg-slate-50 hover:shadow disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:translate-y-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
      <Download size={13} aria-hidden="true" /> Export CSV
    </button>
  );

  const headerProps = {
    title: "Reports",
    subtitle: "Revenue, invoices, payments, tax and subscriptions for the selected period",
    icon: BarChart3,
    iconGradient: "from-[var(--color-brand)] to-[var(--color-brand-700)]",
    crumbs: [{ label: "Billing", href: "/billing" }, { label: "Reports" }],
    lastUpdated,
    refreshing,
    onRefresh: fetchReports,
    dateRange: range,
    onDateRangeChange: setRange,
    customStart,
    customEnd,
    onApplyCustomRange: (start, end) => { setCustomStart(start); setCustomEnd(end); },
    onResetDateRange: () => { setCustomStart(""); setCustomEnd(""); },
  };

  const customerName = (r) => r.customer_name || r.customer?.name || r.customer_display_name || "—";

  const renderRevenue = () => {
    const billed = revenue.reduce((a, r) => a + (Number(r.revenue) || 0), 0);
    const collected = revenue.reduce((a, r) => a + (Number(r.collected) || 0), 0);
    const activeMonths = revenue.filter((r) => Number(r.revenue) || Number(r.collected));
    const months = activeMonths.length;
    const best = [...revenue].sort((a, b) => (Number(b.revenue) || 0) - (Number(a.revenue) || 0))[0];
    // Month-on-month change of billing: the last two months in the series.
    const last = revenue[revenue.length - 1], prev = revenue[revenue.length - 2];
    const mom = last && prev && Number(prev.revenue) > 0 ? ((Number(last.revenue) - Number(prev.revenue)) / Number(prev.revenue)) * 100 : null;
    const maxBilled = Math.max(1, ...revenue.map((r) => Number(r.revenue) || 0));
    return (
      <>
        <KpiGrid count={4} label="Revenue summary">
          <KpiCard label="Billed" value={money(billed)} exact={exact(billed)} hint="Invoices issued in the period" icon={DollarSign} tone="indigo"
            spark={revenue.map((r) => Number(r.revenue) || 0)} onClick={() => scrollTo("report-revenue-chart")}
            trend={mom == null ? null : { value: `${mom > 0 ? "+" : ""}${mom.toFixed(0)}%`, direction: mom < 0 ? "down" : "up" }}
            tooltip="Total of invoices issued in the selected period, in your base currency." />
          <KpiCard label="Collected" value={money(collected)} exact={exact(collected)} hint="Cleared payments in the period" icon={Wallet} tone="emerald"
            spark={revenue.map((r) => Number(r.collected) || 0)} to="/billing/payments?status=cleared"
            tooltip="Cleared payments received in the selected period." />
          <KpiCard label="Collection rate" value={pct(collected, billed)} hint="Collected ÷ billed" icon={Percent} tone="sky"
            progress={share(collected, billed)} onClick={() => scrollTo("report-revenue-table")}
            tooltip="Share of the period's billing that has been collected so far." />
          <KpiCard label="Average per month" value={months ? money(billed / months) : "No data"} exact={months ? exact(billed / months) : undefined}
            hint={months ? `Over ${months} active month${months === 1 ? "" : "s"}${best && Number(best.revenue) > 0 ? ` · best ${best.period}` : ""}` : "No billing in this period"}
            icon={TrendingUp} tone="violet" to="/billing/reports/forecast"
            tooltip="Billed revenue divided by the months that had any billing or collections. Opens the forecast." />
        </KpiGrid>
        <Panel id="report-revenue-chart" icon={BarChart3} title="Billed vs collected" description="Per month, in your base currency." action={<ExportButton id="revenue" disabled={!revenue.length} />}>
          <ChartErrorBoundary>
            {billed > 0 || collected > 0 ? (
              <ResponsiveContainer width="100%" height={320}>
                <BarChart data={revenue} margin={{ top: 8, right: 8, left: 4, bottom: 0 }} barGap={4}>
                  <defs>
                    <linearGradient id="rptBilled" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#6366f1" /><stop offset="100%" stopColor="#a5b4fc" /></linearGradient>
                    <linearGradient id="rptCollected" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#10b981" /><stop offset="100%" stopColor="#6ee7b7" /></linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                  <XAxis dataKey="period" {...axis} axisLine={{ stroke: "#e2e8f0" }} />
                  <YAxis {...axis} axisLine={false} width={64} tickFormatter={(v) => formatCompactCurrency(v, baseCurrency)} />
                  <Tooltip content={<MoneyTip currency={baseCurrency} />} cursor={{ fill: "#f1f5f9", radius: 6 }} />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
                  <Bar dataKey="revenue" name="Billed" fill="url(#rptBilled)" radius={[6, 6, 0, 0]} maxBarSize={28} />
                  <Bar dataKey="collected" name="Collected" fill="url(#rptCollected)" radius={[6, 6, 0, 0]} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <DashboardEmptyPanel icon={BarChart3} title="No revenue in this period" message="Pick a wider date range, or issue an invoice to start reporting." />
            )}
          </ChartErrorBoundary>
          {activeMonths.length > 0 && (
            <div id="report-revenue-table" className="mt-6 scroll-mt-24 overflow-x-auto rounded-2xl border border-slate-100">
              <table className="w-full text-sm">
                <thead className="bg-slate-50/80 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th scope="col" className="px-4 py-2.5 text-left font-semibold">Month</th>
                    <th scope="col" className="px-4 py-2.5 text-right font-semibold">Billed</th>
                    <th scope="col" className="px-4 py-2.5 text-right font-semibold">Collected</th>
                    <th scope="col" className="px-4 py-2.5 text-right font-semibold">Collection rate</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {revenue.map((r) => {
                    const b = Number(r.revenue) || 0, c = Number(r.collected) || 0;
                    return (
                      <tr key={r.key || r.period} className="group transition-colors hover:bg-indigo-50/40">
                        <td className="px-4 py-2.5 font-medium text-slate-800">
                          <span className="flex items-center gap-3">
                            <span className="w-20 shrink-0">{r.period}</span>
                            <span className="hidden h-1.5 w-24 overflow-hidden rounded-full bg-slate-100 sm:block" aria-hidden="true">
                              <span className="block h-full rounded-full bg-indigo-400 transition-all group-hover:bg-indigo-500" style={{ width: `${(b / maxBilled) * 100}%` }} />
                            </span>
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-900">{formatCurrency(b, baseCurrency)}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-900">{formatCurrency(c, baseCurrency)}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-600">{pct(c, b)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </>
    );
  };

  const renderInvoices = () => {
    const total = Number(invoiceStats?.total_amount) || 0;
    const collected = Number(invoiceStats?.collected_amount) || 0;
    const outstanding = Math.max(0, total - collected);
    const counts = invoiceStats?.status_counts || {};
    const overdue = Number(counts.overdue) || 0;
    const issued = invoiceStats ? Number(invoiceStats.total_invoices) || 0 : null;
    const statusData = Object.entries(counts)
      .filter(([, n]) => Number(n) > 0)
      .map(([status, value]) => ({ status, name: titleCase(status), value: Number(value) }))
      .sort((a, b) => b.value - a.value);
    const statusTotal = statusData.reduce((a, x) => a + x.value, 0);
    const columns = [
      { key: "invoice_number", label: "Invoice", render: (r) => <span className="font-medium text-slate-900">{r.invoice_number || `#${r.id}`}</span> },
      { key: "customer_name", label: "Customer", render: customerName },
      { key: "issue_date", label: "Issued", render: (r) => (r.issue_date ? formatDisplayDate(r.issue_date) : "—") },
      { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
      { key: "total_amount", label: "Amount", align: "right", render: (r) => <span className="whitespace-nowrap tabular-nums font-medium text-slate-900">{formatCurrency(r.total_amount, r.currency || baseCurrency)}</span> },
    ];
    return (
      <>
        <KpiGrid count={4} label="Invoice summary">
          <KpiCard label="Invoices issued" value={issued == null ? "No data" : issued.toLocaleString()} hint={statusData.length ? `${statusData.length} status${statusData.length === 1 ? "" : "es"}` : "In the period"}
            icon={FileText} tone="sky" to="/billing/invoices" tooltip="Invoices issued in the selected period. Opens the invoice list." />
          <KpiCard label="Billed" value={invoiceStats ? money(total) : "No data"} exact={invoiceStats ? exact(total) : undefined}
            hint={total > 0 ? `${pct(collected, total)} collected` : "Nothing billed"} icon={DollarSign} tone="indigo"
            progress={share(collected, total)} onClick={() => scrollTo("report-invoice-status")}
            tooltip="Total of invoices issued in the period; the bar is the share already collected." />
          <KpiCard label="Outstanding" value={invoiceStats ? money(outstanding) : "No data"} exact={invoiceStats ? exact(outstanding) : undefined}
            hint="Billed but not yet collected" icon={Wallet} tone="amber" to="/billing/invoices"
            valueClassName={outstanding > 0 ? "text-amber-700" : "text-slate-900"}
            tooltip="Billed minus collected for invoices issued in the period." />
          <KpiCard label="Overdue invoices" value={overdue.toLocaleString()} hint={overdue ? `${pct(overdue, statusTotal)} of invoices` : "None past due"}
            icon={AlertTriangle} tone={overdue ? "rose" : "emerald"} to="/billing/invoices?status=overdue" progress={share(overdue, statusTotal)}
            valueClassName={overdue ? "text-rose-700" : "text-slate-900"} tooltip="Invoices issued in the period that are past their due date and unpaid." />
        </KpiGrid>
        <div className="grid gap-6 xl:grid-cols-5">
          <Panel id="report-invoice-status" icon={Layers} className="xl:col-span-2" title="Invoices by status" description="Current status of invoices issued in the period. Click one to open it." action={<ExportButton id="invoice" disabled={!statusData.length} />}>
            {statusData.length ? (
              <ul className="-mx-2 space-y-1">
                {statusData.map((s) => {
                  const width = statusTotal ? (s.value / statusTotal) * 100 : 0;
                  return (
                    <li key={s.status}>
                      <button type="button" onClick={() => navigate(`/billing/invoices?status=${s.status}`)}
                        className="group w-full rounded-xl px-2 py-2 text-left transition-colors hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                        <span className="mb-1.5 flex items-center justify-between text-sm">
                          <span className="flex items-center gap-2 font-medium text-slate-700">
                            <span className="h-2.5 w-2.5 rounded-full" style={{ background: STATUS_BAR_COLORS[s.status] || "#64748b" }} />{s.name}
                          </span>
                          <span className="flex items-center gap-1 tabular-nums text-slate-500">
                            {s.value.toLocaleString()} <span className="text-slate-400">· {width.toFixed(0)}%</span>
                            <ChevronRight size={14} aria-hidden="true" className="text-slate-300 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100" />
                          </span>
                        </span>
                        <span className="block h-2 overflow-hidden rounded-full bg-slate-100">
                          <span className="block h-full rounded-full transition-all duration-500" style={{ width: `${width}%`, background: STATUS_BAR_COLORS[s.status] || "#64748b" }} />
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <DashboardEmptyPanel icon={FileText} title="No invoices in this period" message="Invoices you issue in the selected period will be summarised here." />
            )}
          </Panel>
          <Panel icon={FileText} className="xl:col-span-3" title="Latest invoices" description="The 10 most recent in the period." action={<ViewAll href="/billing/invoices" label="All invoices" />}>
            <DataTable columns={columns} data={invoices} stickyHeader={false} emptyTitle="No invoices in this period" emptyMessage={null} emptyIcon={FileText}
              onRowClick={(r) => r.id && navigate(`/billing/invoices/${r.id}`)} />
          </Panel>
        </div>
      </>
    );
  };

  const renderPayments = () => {
    const collected = paymentTrend.reduce((a, p) => a + (Number(p.amount) || 0), 0);
    const count = paymentCount;
    const busiest = count ? [...paymentTrend].sort((a, b) => (Number(b.amount) || 0) - (Number(a.amount) || 0))[0] : null;
    const columns = [
      { key: "payment_number", label: "Payment", render: (r) => <span className="font-medium text-slate-900">{r.payment_number || `#${r.id}`}</span> },
      { key: "customer_name", label: "Customer", render: customerName },
      { key: "payment_date", label: "Date", render: (r) => (r.payment_date || r.created_at ? formatDisplayDate(r.payment_date || r.created_at) : "—") },
      { key: "method", label: "Method", render: (r) => (r.method || r.payment_method ? titleCase(r.method || r.payment_method) : "—") },
      { key: "amount", label: "Amount", align: "right", render: (r) => <span className="whitespace-nowrap tabular-nums font-medium text-slate-900">{formatCurrency(r.amount, r.currency || baseCurrency)}</span> },
    ];
    return (
      <>
        <KpiGrid count={4} label="Payment summary">
          <KpiCard label="Collected" value={money(collected)} exact={exact(collected)} hint="Cleared payments" icon={Wallet} tone="emerald"
            spark={paymentTrend.map((p) => Number(p.amount) || 0)} onClick={() => scrollTo("report-payment-chart")}
            tooltip="Total of cleared payments received in the selected period." />
          <KpiCard label="Payments received" value={count.toLocaleString()} hint="Cleared in the period" icon={Receipt} tone="sky"
            spark={paymentTrend.map((p) => Number(p.count) || 0)} to="/billing/payments?status=cleared" tooltip="Number of cleared payments. Opens the payment list." />
          <KpiCard label="Average payment" value={count ? money(collected / count) : "No data"} exact={count ? exact(collected / count) : undefined}
            hint={count ? "Collected ÷ payments" : "No payments in this period"} icon={DollarSign} tone="indigo" to="/billing/payments?status=cleared" />
          <KpiCard label="Busiest period" value={busiest?.period || "No data"} hint={busiest ? `${exact(busiest.amount)} collected` : "No data"} icon={CalendarClock} tone="violet"
            onClick={() => scrollTo("report-payment-chart")} tooltip="The period with the highest amount collected." />
        </KpiGrid>
        <div className="grid gap-6 xl:grid-cols-5">
          <Panel id="report-payment-chart" icon={Activity} className="xl:col-span-2" title="Collections over time" description="Cleared payments per period." action={<ExportButton id="payment" disabled={!count} />}>
            <ChartErrorBoundary>
              {count ? (
                <ResponsiveContainer width="100%" height={300}>
                  <BarChart data={paymentTrend} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="rptPayments" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#10b981" /><stop offset="100%" stopColor="#6ee7b7" /></linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                    <XAxis dataKey="period" {...axis} axisLine={{ stroke: "#e2e8f0" }} />
                    <YAxis {...axis} axisLine={false} width={60} tickFormatter={(v) => formatCompactCurrency(v, baseCurrency)} />
                    <Tooltip content={<MoneyTip currency={baseCurrency} />} cursor={{ fill: "#f1f5f9", radius: 6 }} />
                    <Bar dataKey="amount" name="Collected" fill="url(#rptPayments)" radius={[6, 6, 0, 0]} maxBarSize={32} />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <DashboardEmptyPanel icon={Receipt} title="No payments in this period" message="Cleared payments in the selected period will appear here." />
              )}
            </ChartErrorBoundary>
          </Panel>
          <Panel icon={Receipt} className="xl:col-span-3" title="Latest payments" description="The 10 most recent cleared payments in the period." action={<ViewAll href="/billing/payments" label="All payments" />}>
            <DataTable columns={columns} data={payments} stickyHeader={false} emptyTitle="No payments in this period" emptyMessage={null} emptyIcon={Receipt}
              onRowClick={(r) => r.id && navigate(`/billing/payments/${r.id}`)} />
          </Panel>
        </div>
      </>
    );
  };

  const renderTax = () => {
    const totalTax = Number(tax?.total_tax) || 0;
    const records = tax ? Number(tax.total_records) || 0 : 0;
    const top = taxRows[0];
    return (
      <>
        <KpiGrid count={4} label="Tax summary">
          <KpiCard label="Tax charged" value={tax ? money(totalTax) : "No data"} exact={tax ? exact(totalTax) : undefined} hint="On invoices in the period" icon={Percent} tone="amber"
            to="/billing/tax/reports" tooltip="Tax on invoices issued in the period. Opens the detailed tax reports." />
          <KpiCard label="Invoices with tax" value={tax ? records.toLocaleString() : "No data"} hint="Invoices carrying any tax" icon={FileText} tone="sky" to="/billing/invoices" />
          <KpiCard label="Average per invoice" value={records ? money(totalTax / records) : "No data"} exact={records ? exact(totalTax / records) : undefined}
            hint={records ? "Tax charged ÷ taxed invoices" : "No taxed invoices"} icon={DollarSign} tone="indigo" onClick={() => scrollTo("report-tax-types")} />
          <KpiCard label="Tax types" value={taxRows.length.toLocaleString()} hint={top ? `Largest: ${top.type}` : "None charged"} icon={BarChart3} tone="orange"
            progress={top ? share(top.amount, totalTax) : null} onClick={() => scrollTo("report-tax-types")} tooltip="Distinct tax types charged; the bar is the largest type's share." />
        </KpiGrid>
        <Panel id="report-tax-types" icon={Percent} title="Tax by type" description="Tax on invoices issued in the period. Filing figures are on the detailed tax reports." action={<ExportButton id="tax" disabled={!taxRows.length} />}>
          {taxRows.length ? (
            <div className="grid gap-6 lg:grid-cols-5">
              <div className="lg:col-span-3">
                <ResponsiveContainer width="100%" height={280}>
                  <BarChart data={taxRows} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" horizontal={false} />
                    <XAxis type="number" {...axis} axisLine={false} tickFormatter={(v) => formatCompactCurrency(v, baseCurrency)} />
                    <YAxis type="category" dataKey="type" {...axis} axisLine={false} width={80} />
                    <Tooltip content={<MoneyTip currency={baseCurrency} />} cursor={{ fill: "#fffbeb", radius: 6 }} />
                    <Bar dataKey="amount" name="Tax charged" radius={[0, 6, 6, 0]} maxBarSize={26}>
                      {taxRows.map((r, i) => <Cell key={r.type} fill={TAX_COLORS[i % TAX_COLORS.length]} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <ul className="space-y-1 self-start lg:col-span-2">
                {taxRows.map((r, i) => (
                  <li key={r.type} className="rounded-xl px-3 py-2.5 transition-colors hover:bg-amber-50/60">
                    <div className="flex items-center justify-between text-sm">
                      <span className="flex items-center gap-2 font-medium text-slate-800">
                        <span className="h-2.5 w-2.5 rounded-full" style={{ background: TAX_COLORS[i % TAX_COLORS.length] }} />{r.type}
                      </span>
                      <span className="tabular-nums text-slate-900">{formatCurrency(r.amount, baseCurrency)} <span className="ml-1 text-xs text-slate-400">{pct(r.amount, totalTax)}</span></span>
                    </div>
                    <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                      <div className="h-full rounded-full" style={{ width: `${share(r.amount, totalTax)}%`, background: TAX_COLORS[i % TAX_COLORS.length] }} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <DashboardEmptyPanel icon={Percent} title="No tax charged in this period" message="Tax on invoices issued in the selected period will be broken down here." />
          )}
        </Panel>
      </>
    );
  };

  const renderSubscriptions = () => {
    const counts = reporting?.status_counts || {};
    const plans = (reporting?.plan_distribution || []).map((p, i) => ({ ...p, fill: PLAN_COLORS[i % PLAN_COLORS.length] }));
    const statusList = Object.entries(counts).filter(([k, v]) => k !== "total" && Number(v) > 0).sort((a, b) => b[1] - a[1]);
    const churn = Number(reporting?.churn_rate || 0);
    const mrrTrend = Array.isArray(reporting?.mrr_trend) ? reporting.mrr_trend.map((p) => Number(p.mrr) || 0) : null;
    const columns = [
      { key: "subscription_number", label: "Subscription", render: (r) => <span className="font-medium text-slate-900">{r.subscription_number || `#${r.id}`}</span> },
      { key: "customer_name", label: "Customer", render: customerName },
      { key: "plan_name", label: "Plan", render: (r) => r.plan_name || r.plan?.plan_name || r.plan?.name || "—" },
      { key: "start_date", label: "Started", render: (r) => (r.start_date ? formatDisplayDate(r.start_date) : "—") },
      { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
    ];
    return (
      <>
        <KpiGrid count={4} label="Subscription summary">
          <KpiCard label="MRR" value={reporting?.mrr != null ? money(reporting.mrr, subCurrency) : "No data"} exact={reporting?.mrr != null ? exact(reporting.mrr, subCurrency) : undefined}
            hint="Active subscriptions, today" icon={RefreshCw} tone="indigo" spark={mrrTrend} to="/billing/subscriptions/reports"
            tooltip="Monthly recurring revenue from subscriptions active today." />
          <KpiCard label="ARR" value={reporting?.arr != null ? money(reporting.arr, subCurrency) : "No data"} exact={reporting?.arr != null ? exact(reporting.arr, subCurrency) : undefined}
            hint="MRR × 12" icon={TrendingUp} tone="violet" to="/billing/subscriptions/reports" />
          <KpiCard label="New in period" value={reporting ? (Number(counts.total) || 0).toLocaleString() : "No data"}
            hint={reporting?.renewals_due_30d ? `${reporting.renewals_due_30d} renewal${reporting.renewals_due_30d === 1 ? "" : "s"} due in 30 days` : "Subscriptions created"}
            icon={Users} tone="sky" to="/billing/subscriptions" />
          <KpiCard label="Churn rate" value={reporting ? `${churn.toFixed(1)}%` : "No data"} hint="Cancelled or expired, of those created" icon={Percent}
            tone={churn > 0 ? "rose" : "emerald"} progress={reporting ? churn : null} onClick={() => scrollTo("report-plan-mix")}
            tooltip="Subscriptions created in the period that were cancelled or have expired." />
        </KpiGrid>
        <div className="grid gap-6 xl:grid-cols-5">
          <Panel id="report-plan-mix" icon={Layers} className="xl:col-span-2" title="Plan mix" description="Subscriptions created in the period, by plan." action={<ExportButton id="subscription" disabled={!plans.length} />}>
            {plans.length ? (
              <>
                <ResponsiveContainer width="100%" height={Math.max(160, plans.length * 40)}>
                  <BarChart data={plans} layout="vertical" margin={{ top: 0, right: 16, left: 8, bottom: 0 }}>
                    <XAxis type="number" hide allowDecimals={false} />
                    <YAxis type="category" dataKey="plan_name" {...axis} axisLine={false} width={110} />
                    <Tooltip content={<MoneyTip count />} cursor={{ fill: "#f1f5f9", radius: 6 }} />
                    <Bar dataKey="count" name="Subscriptions" radius={[0, 6, 6, 0]} maxBarSize={22}>
                      {plans.map((p) => <Cell key={p.plan_name} fill={p.fill} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
                {statusList.length > 0 && (
                  <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
                    {statusList.map(([s, n]) => (
                      <span key={s} className="inline-flex items-center gap-1.5 rounded-full bg-slate-50 py-0.5 pl-0.5 pr-2.5 text-xs text-slate-600 ring-1 ring-slate-100 transition-colors hover:bg-slate-100"><StatusPill status={s} /> {Number(n).toLocaleString()}</span>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <DashboardEmptyPanel icon={TrendingUp} title="No subscriptions in this period" message="Subscriptions created in the selected period will be summarised here." />
            )}
          </Panel>
          <Panel icon={RefreshCw} className="xl:col-span-3" title="Latest subscriptions" description="The 10 most recent in the period." action={<ViewAll href="/billing/subscriptions" label="All subscriptions" />}>
            <DataTable columns={columns} data={subscriptions} stickyHeader={false} emptyTitle="No subscriptions in this period" emptyMessage={null} emptyIcon={TrendingUp}
              onRowClick={(r) => r.id && navigate(`/billing/subscriptions/${r.id}`)} />
          </Panel>
        </div>
      </>
    );
  };

  const active = REPORTS.find((r) => r.id === activeReport);
  const renderers = { revenue: renderRevenue, invoice: renderInvoices, payment: renderPayments, tax: renderTax, subscription: renderSubscriptions };

  return (
    <div className="space-y-6">
      <DashboardHeader {...headerProps} />

      {loading ? (
        <div className="space-y-6" aria-label="Loading reports">
          <div className="h-14 animate-pulse rounded-2xl border border-slate-200 bg-white" />
          <KpiGrid count={4}>{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
          <DashboardChartCardSkeleton />
        </div>
      ) : error ? (
        <ErrorState title="Couldn't load reports" message={error} onRetry={fetchReports} />
      ) : (
        <>
          <div className="rounded-2xl border border-slate-200 bg-gradient-to-b from-white to-slate-50/60 p-1.5 shadow-sm">
            <div role="tablist" aria-label="Report" className="flex gap-1 overflow-x-auto">
              {REPORTS.filter((r) => r.id !== "tax" || mayEditBilling()).map((t) => {
                const selected = t.id === activeReport;
                const n = tabCounts[t.id];
                return (
                  <button key={t.id} type="button" role="tab" id={`report-tab-${t.id}`} aria-selected={selected} aria-controls="report-panel"
                    onClick={() => setActiveReport(t.id)}
                    className={`group flex items-center gap-2 whitespace-nowrap rounded-xl px-4 py-2.5 text-sm font-medium transition-all duration-200 max-sm:min-h-11 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${selected ? "bg-white text-brand-700 shadow-sm ring-1 ring-brand-100" : "text-slate-500 hover:bg-white/80 hover:text-slate-800 hover:shadow-sm"}`}>
                    <t.icon size={16} aria-hidden="true" className={`transition-transform duration-200 ${selected ? "text-brand-600" : "group-hover:scale-110"}`} /> {t.label}
                    {n != null && n > 0 && (
                      <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${selected ? "bg-brand-100 text-brand-700" : "bg-slate-100 text-slate-500 group-hover:bg-slate-200"}`}>{n.toLocaleString()}</span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 px-1">
            <p className="flex items-center gap-2 text-sm text-slate-500"><active.icon size={15} aria-hidden="true" className="text-slate-400" />{active.description}</p>
            <ViewAll href={active.more.href} label={active.more.label} />
          </div>

          <div id="report-panel" role="tabpanel" aria-labelledby={`report-tab-${activeReport}`} className="space-y-6">
            {renderers[activeReport]()}
          </div>
        </>
      )}
    </div>
  );
}
