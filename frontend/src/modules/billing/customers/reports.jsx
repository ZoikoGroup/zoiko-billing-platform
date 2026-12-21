import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  RefreshCw, Users, DollarSign, Clock, Trophy, AlertTriangle, ChevronRight, Medal,
  UserCheck, FileText, CheckCircle, Info, Wallet, UserPlus, Target, PieChart as PieIcon, BarChart3, Receipt, Crown,
} from "lucide-react";
import { BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";
import HRPage from "../../../components/HRPage";
import { customerApi, collectionApi } from "../../../service/billingService";
import { resolveDateRange } from "../utils/DateRangeContext";
import { formatCurrency } from "../../../utils/locale";
import { useCurrency } from "../utils/CurrencyContext";
import { ErrorState, DateRangeFilter, useDateRange, ExportMenu } from "../../../components/billing-shared";
import { downloadCSV, downloadExcel, downloadJSON } from "../../../utils/export-helpers";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";

// Customer Reports: three views built only from server aggregates (customer
// KPI endpoint and the aging buckets) -- no totals re-added from a page of
// rows. "Growth" and the plain all-customers list were dropped: the first
// repeated the overview chart, the second duplicated the Customers page.

const TABS = [
  { key: "overview", label: "Overview", icon: Users, hint: "Base, status and invoice health" },
  { key: "top", label: "Top customers", icon: Trophy, hint: "Who brings in the revenue" },
  { key: "receivables", label: "Receivables", icon: Wallet, hint: "What is owed and how old it is" },
];

const STATUS_META = [
  { key: "active", label: "Active", color: "#10b981" },
  { key: "inactive", label: "Inactive", color: "#94a3b8" },
  { key: "suspended", label: "Suspended", color: "#f59e0b" },
  { key: "closed", label: "Closed", color: "#ef4444" },
];

const AGING_COLORS = { current: "#10b981", "1_30": "#facc15", "31_60": "#fb923c", "61_90": "#f97316", "91_plus": "#ef4444" };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const monthLabel = (ym) => {
  const [y, mo] = String(ym || "").split("-");
  return mo ? `${MONTHS[Number(mo) - 1]} ${String(y).slice(2)}` : ym;
};
const pct = (part, whole) => (whole > 0 ? (part / whole) * 100 : 0);

// ── small building blocks ─────────────────────────────────────────────────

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

function Empty({ icon: Icon, title, message }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-200 bg-slate-50/50 px-6 py-12 text-center">
      <Icon size={28} className="mb-2 text-slate-300" />
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      {message && <p className="mt-1 max-w-xs text-xs text-slate-500">{message}</p>}
    </div>
  );
}

function Skeleton({ rows = 2 }) {
  return (
    <div aria-busy="true" aria-label="Loading report" className="space-y-6">
      <KpiGrid count={4}>{Array.from({ length: 4 }).map((_, i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
      {Array.from({ length: rows }).map((_, i) => <div key={i} className="h-72 animate-pulse rounded-3xl bg-slate-100" />)}
    </div>
  );
}

function ChartTooltip({ active, payload, label, format }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-xl shadow-slate-900/10 backdrop-blur">
      {label != null && <p className="mb-1 font-semibold text-slate-800">{label}</p>}
      {payload.map((p) => (
        <p key={p.dataKey || p.name} className="flex items-center gap-2 text-slate-600">
          <span className="h-2 w-2 rounded-full" style={{ background: p.payload?.color || p.color || p.fill }} />
          {p.name}: <span className="font-semibold text-slate-900">{format ? format(p.value) : p.value}</span>
        </p>
      ))}
    </div>
  );
}

function RankBadge({ i }) {
  const medal = ["bg-gradient-to-br from-amber-300 to-amber-500 text-white shadow-amber-200", "bg-gradient-to-br from-slate-300 to-slate-400 text-white shadow-slate-200", "bg-gradient-to-br from-orange-300 to-orange-500 text-white shadow-orange-200"][i];
  return (
    <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold transition-transform duration-200 group-hover:scale-110 ${medal ? `${medal} shadow-md` : "bg-slate-100 text-slate-500"}`}
      title={i < 3 ? ["1st", "2nd", "3rd"][i] : undefined}>
      {i < 3 ? <Medal size={15} aria-label={`Rank ${i + 1}`} /> : i + 1}
    </span>
  );
}

function ShareBar({ value, color = "bg-brand-500" }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
      <div className={`h-full rounded-full ${color} transition-all duration-500`} style={{ width: `${Math.min(100, Math.max(value, value > 0 ? 2 : 0))}%` }} />
    </div>
  );
}

// ── page ──────────────────────────────────────────────────────────────────

export default function CustomerReportsPage() {
  const { baseCurrency } = useCurrency();
  const navigate = useNavigate();
  const { range, setRange, customStart, setCustomStart, customEnd, setCustomEnd } = useDateRange();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = TABS.some((t) => t.key === searchParams.get("tab")) ? searchParams.get("tab") : "overview";
  const setTab = (key) => setSearchParams(key === "overview" ? {} : { tab: key }, { replace: true });

  const bounds = useMemo(() => (range === "all_time" ? {} : resolveDateRange(range, customStart, customEnd) || {}), [range, customStart, customEnd]);
  const hasRange = range !== "all_time";

  const [kpi, setKpi] = useState(null);
  const [kpiLoading, setKpiLoading] = useState(true);
  const [kpiError, setKpiError] = useState(null);
  const [aging, setAging] = useState(null);
  const [agingLoading, setAgingLoading] = useState(false);
  const [agingError, setAgingError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const newCustomersRef = useRef(null);
  const agingRef = useRef(null);
  const owingRef = useRef(null);
  const statusRef = useRef(null);
  const scrollTo = (ref) => ref.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });

  const fetchKpi = useCallback(async () => {
    setKpiLoading(true);
    setKpiError(null);
    try { setKpi(await customerApi.getKPI(undefined, bounds)); }
    catch (err) { setKpiError(err?.detail || err?.message || "Failed to load customer metrics"); }
    finally { setKpiLoading(false); }
  }, [bounds]);

  const fetchAging = useCallback(async () => {
    setAgingLoading(true);
    setAgingError(null);
    try { setAging(await collectionApi.getAgingBuckets()); }
    catch (err) { setAgingError(err?.detail || err?.message || "Failed to load aging"); }
    finally { setAgingLoading(false); }
  }, []);

  useEffect(() => { fetchKpi(); }, [fetchKpi]);
  useEffect(() => { if (tab === "receivables" && !aging && !agingLoading) fetchAging(); }, [tab, aging, agingLoading, fetchAging]);

  const refreshAll = async () => {
    setRefreshing(true);
    await Promise.allSettled([fetchKpi(), tab === "receivables" ? fetchAging() : null]);
    setRefreshing(false);
  };

  const money = (v) => formatCurrency(Number(v) || 0, baseCurrency);
  const compact = (v) => {
    const n = Number(v) || 0;
    return Math.abs(n) >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(Math.round(n));
  };

  // ── derived figures (all from the KPI payload) ─────────────────────────
  const byStatus = kpi?.customers_by_status || {};
  const totalCustomers = Number(kpi?.total_customers) || 0;
  const activeCustomers = Number(byStatus.active ?? kpi?.active_customers) || 0;
  const statusData = STATUS_META.map((s) => ({ ...s, name: s.label, value: Number(byStatus[s.key]) || 0 })).filter((s) => s.value > 0);
  const revenue = Number(hasRange ? kpi?.period_revenue : kpi?.total_revenue) || 0;
  const outstanding = Number(kpi?.outstanding_balance) || 0;
  const overdueAmount = Number(kpi?.overdue_amount) || 0;
  const paidCount = Number(hasRange ? kpi?.period_paid_invoices ?? kpi?.paid_invoices : kpi?.paid_invoices) || 0;
  const openCount = Number(kpi?.open_invoices) || 0;
  const overdueCount = Number(kpi?.overdue_invoices) || 0;
  const notDueCount = Math.max(0, openCount - overdueCount);
  const invoiceTotal = paidCount + openCount;
  const newByMonth = (kpi?.new_customers_by_month || []).map((p) => ({ ...p, label: monthLabel(p.month) }));
  const newIn12 = newByMonth.reduce((s, p) => s + (Number(p.count) || 0), 0);
  const newThisMonth = Number(newByMonth[newByMonth.length - 1]?.count) || 0;
  const spark = newByMonth.map((p) => Number(p.count) || 0);
  const overCredit = Number(kpi?.customers_over_credit_limit) || 0;

  const topCustomers = (kpi?.revenue_by_customer || []).map((r) => ({
    id: r.customer_id, name: r.customer_name || `Customer #${r.customer_id}`, revenue: Number(r.revenue) || 0,
    count: Number(r.invoice_count) || 0, status: r.customer_status,
  }));
  const topTotal = topCustomers.reduce((s, c) => s + c.revenue, 0);
  const topInvoices = topCustomers.reduce((s, c) => s + c.count, 0);
  const top5Share = pct(topCustomers.slice(0, 5).reduce((s, c) => s + c.revenue, 0), revenue);

  const owing = [...(kpi?.outstanding_by_customer || [])]
    .map((r) => ({ id: r.customer_id, name: r.customer_name || `Customer #${r.customer_id}`, outstanding: Number(r.outstanding) || 0 }))
    .sort((a, b) => b.outstanding - a.outstanding);
  const buckets = (aging?.buckets || []).map((b) => ({ ...b, amount: Number(b.amount ?? b.total_amount) || 0, color: AGING_COLORS[b.key] || "#94a3b8" }));
  const agingTotal = Number(aging?.total_outstanding) || buckets.reduce((s, b) => s + b.amount, 0);

  // ── export (current tab) ──────────────────────────────────────────────
  const exportRows = () => {
    if (tab === "top") {
      return { name: "top-customers", headers: ["Rank", "Customer", "Billed revenue", "Invoices", "Average invoice", "Share of revenue %"],
        rows: topCustomers.map((c, i) => [i + 1, c.name, c.revenue, c.count, c.count ? +(c.revenue / c.count).toFixed(2) : 0, +pct(c.revenue, revenue).toFixed(1)]) };
    }
    if (tab === "receivables") {
      return { name: "customer-receivables", headers: ["Customer", "Outstanding", "Share %"],
        rows: owing.map((c) => [c.name, c.outstanding, +pct(c.outstanding, outstanding).toFixed(1)]) };
    }
    return { name: "customer-overview", headers: ["Metric", "Value"], rows: [
      ["Total customers", totalCustomers], ...STATUS_META.map((s) => [`${s.label} customers`, Number(byStatus[s.key]) || 0]),
      [hasRange ? "Billed revenue (period)" : "Billed revenue", revenue], ["Outstanding", outstanding], ["Overdue amount", overdueAmount],
      ["Paid invoices", paidCount], ["Open invoices", openCount], ["Overdue invoices", overdueCount],
      ...newByMonth.map((p) => [`New customers ${p.month}`, p.count]),
    ] };
  };
  const doExport = async (format) => {
    const { name, headers, rows } = exportRows();
    if (format === "excel") await downloadExcel(rows, headers, `${name}.xlsx`);
    else if (format === "json") await downloadJSON(rows.map((r) => Object.fromEntries(headers.map((h, i) => [h, r[i]]))), `${name}.json`);
    else await downloadCSV(rows, headers, `${name}.csv`);
  };

  // ── views ─────────────────────────────────────────────────────────────
  const overview = (
    <div className="space-y-6">
      <KpiGrid count={8} label="Customer overview figures">
        <KpiCard label="Total Customers" value={totalCustomers} hint="Active, inactive and suspended" icon={Users} tone="indigo"
          onClick={() => scrollTo(statusRef)} tooltip="Every customer that has not been deleted. Click for the status breakdown." spark={spark} />
        <KpiCard label="Active" value={activeCustomers} hint={`${pct(activeCustomers, totalCustomers).toFixed(1)}% of all customers`} icon={UserCheck} tone="emerald"
          to="/billing/customers?status=active" progress={pct(activeCustomers, totalCustomers)} tooltip="Customers with status Active. Opens the filtered customer list." />
        <KpiCard label="New (12 months)" value={newIn12} hint={`${newThisMonth} this month`} icon={UserPlus} tone="violet"
          onClick={() => scrollTo(newCustomersRef)} spark={spark} tooltip="Customers created in the last 12 months, by month of creation." />
        <KpiCard label="Over credit limit" value={overCredit} hint={overCredit ? "Balance above their limit" : "Everyone within limit"} icon={Target} tone="orange"
          to="/billing/customers?over_credit_limit=1" tooltip="Customers whose open balance is higher than their credit limit." />
        <KpiCard label="Billed Revenue" value={money(revenue)} hint={hasRange ? "Issued in the selected period" : "All issued invoices"} icon={DollarSign} tone="sky"
          onClick={() => setTab("top")} tooltip="Issued invoices, tax included; drafts and cancelled excluded. Click to see who it comes from." />
        <KpiCard label="Outstanding" value={money(outstanding)} hint={overdueAmount > 0 ? `${money(overdueAmount)} overdue` : "Nothing overdue"} icon={Clock} tone="amber"
          valueClassName={overdueAmount > 0 ? "text-amber-700" : "text-slate-900"} progress={pct(overdueAmount, outstanding)}
          onClick={() => setTab("receivables")} tooltip="Unpaid balance on open invoices as of today. The bar shows the overdue share. Click for aging." />
        <KpiCard label="Overdue invoices" value={overdueCount} hint={`of ${openCount} open ${openCount === 1 ? "invoice" : "invoices"}`} icon={AlertTriangle} tone="rose"
          progress={pct(overdueCount, openCount)} to="/billing/invoices?status=overdue" tooltip="Open invoices past their due date. Opens the overdue invoice list." />
        <KpiCard label="Paid rate" value={`${pct(paidCount, invoiceTotal).toFixed(0)}%`} hint={`${paidCount} paid of ${invoiceTotal}`} icon={CheckCircle} tone="cyan"
          progress={pct(paidCount, invoiceTotal)} to="/billing/invoices?status=paid" tooltip="Paid invoices as a share of paid plus open invoices." />
      </KpiGrid>

      <div className="grid gap-6 xl:grid-cols-5">
        <Panel title="Customer status" subtitle="Every customer that has not been deleted" className="xl:col-span-2" icon={PieIcon} sectionRef={statusRef}>
          {statusData.length === 0 ? <Empty icon={Users} title="No customers yet" /> : (
            // Side by side only when this card is wide enough for both: the
            // screen width says nothing about a card that shares its row (BUG-44).
            <div className="@container">
            <div className="flex flex-col items-center gap-6 @md:flex-row">
              <div className="relative h-48 w-48 shrink-0">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={statusData} dataKey="value" nameKey="name" innerRadius={58} outerRadius={84} paddingAngle={2} stroke="none">
                      {statusData.map((s) => <Cell key={s.key} fill={s.color} />)}
                    </Pie>
                    <Tooltip content={<ChartTooltip />} />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-2xl font-bold tabular-nums text-slate-900">{totalCustomers}</span>
                  <span className="text-[11px] uppercase tracking-wider text-slate-400">customers</span>
                </div>
              </div>
              <ul className="w-full min-w-0 space-y-1 @md:flex-1">
                {STATUS_META.map((s) => {
                  const n = Number(byStatus[s.key]) || 0;
                  return (
                    <li key={s.key}>
                      <Link to={`/billing/customers?status=${s.key}`}
                        className="group flex items-center gap-3 rounded-xl px-3 py-2 transition-colors hover:bg-slate-50">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-full ring-4 ring-transparent transition-all group-hover:ring-slate-100" style={{ background: s.color }} />
                        <span className="min-w-0 flex-1 truncate text-sm text-slate-700 group-hover:text-slate-900">{s.label}</span>
                        <span className="text-sm font-semibold tabular-nums text-slate-900">{n}</span>
                        <span className="w-10 shrink-0 text-right text-xs tabular-nums text-slate-500">{pct(n, totalCustomers).toFixed(0)}%</span>
                        <ChevronRight size={14} className="shrink-0 text-slate-300 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100" />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
            </div>
          )}
        </Panel>

        <Panel title="New customers" subtitle={`Per month, last 12 months · ${newIn12} added`} className="xl:col-span-3" icon={BarChart3} sectionRef={newCustomersRef}>
          {newByMonth.length === 0 || newIn12 === 0 ? <Empty icon={Users} title="No new customers in the last 12 months" /> : (
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={newByMonth} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="newCustGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#8b5cf6" stopOpacity={0.95} />
                      <stop offset="100%" stopColor="#6366f1" stopOpacity={0.6} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid vertical={false} stroke="#f1f5f9" />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#64748b" }} axisLine={false} tickLine={false} interval={0} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "#94a3b8" }} axisLine={false} tickLine={false} />
                  <Tooltip cursor={{ fill: "rgba(148,163,184,0.12)" }} content={<ChartTooltip />} />
                  <Bar dataKey="count" name="New customers" fill="url(#newCustGrad)" radius={[6, 6, 0, 0]} maxBarSize={32} activeBar={{ fill: "#7c3aed" }} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Panel>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Invoice health" subtitle={hasRange ? "Paid in the period; open and overdue as of today" : "Paid, open and overdue invoices"} icon={Receipt}>
          {invoiceTotal === 0 ? <Empty icon={FileText} title="No invoices yet" /> : (
            <div className="space-y-4">
              <div className="flex h-3 overflow-hidden rounded-full bg-slate-100" role="img" aria-label={`${paidCount} paid, ${notDueCount} not yet due, ${overdueCount} overdue`}>
                <div className="bg-emerald-500 transition-all" style={{ width: `${pct(paidCount, invoiceTotal)}%` }} />
                <div className="bg-sky-400 transition-all" style={{ width: `${pct(notDueCount, invoiceTotal)}%` }} />
                <div className="bg-red-500 transition-all" style={{ width: `${pct(overdueCount, invoiceTotal)}%` }} />
              </div>
              <div className="grid grid-cols-3 gap-3">
                {[
                  { label: "Paid", n: paidCount, cls: "bg-emerald-50 text-emerald-700 ring-emerald-100 hover:bg-emerald-100", Icon: CheckCircle, to: "/billing/invoices?status=paid" },
                  { label: "Not yet due", n: notDueCount, cls: "bg-sky-50 text-sky-700 ring-sky-100 hover:bg-sky-100", Icon: Clock, to: "/billing/invoices?status=sent" },
                  { label: "Overdue", n: overdueCount, cls: "bg-red-50 text-red-700 ring-red-100 hover:bg-red-100", Icon: AlertTriangle, to: "/billing/invoices?status=overdue" },
                ].map(({ label, n, cls, Icon, to }) => (
                  <Link key={label} to={to} className={`group rounded-2xl p-4 text-center ring-1 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md ${cls}`}>
                    <Icon size={16} className="mx-auto mb-1 opacity-70 transition-transform group-hover:scale-110" />
                    <p className="text-2xl font-bold tabular-nums">{n}</p>
                    <p className="text-xs font-medium">{label}</p>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </Panel>

        <Panel title="Revenue concentration" subtitle="How much of billed revenue the biggest customers account for" icon={Crown}
          action={topCustomers.length > 0 && <button type="button" onClick={() => setTab("top")} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-brand-600 transition-colors hover:bg-brand-50">All top customers <ChevronRight size={13} /></button>}>
          {topCustomers.length === 0 || revenue <= 0 ? <Empty icon={Trophy} title="No billed revenue yet" /> : (
            <div className="space-y-4">
              <div className="flex items-end gap-3">
                <p className="text-4xl font-bold tabular-nums text-slate-900">{top5Share.toFixed(0)}%</p>
                <p className="pb-1.5 text-sm text-slate-500">of revenue from the top {Math.min(5, topCustomers.length)} {topCustomers.length === 1 ? "customer" : "customers"}</p>
              </div>
              <ul className="space-y-2.5">
                {topCustomers.slice(0, 5).map((c) => (
                  <li key={c.id}>
                    <Link to={`/billing/customers/${c.id}`} className="group block rounded-lg px-1 py-0.5 transition-colors hover:bg-slate-50">
                      <div className="mb-1 flex items-center justify-between gap-3 text-sm">
                        <span className="truncate text-slate-700 group-hover:text-brand-600">{c.name}</span>
                        <span className="shrink-0 tabular-nums text-slate-500">{pct(c.revenue, revenue).toFixed(1)}%</span>
                      </div>
                      <ShareBar value={pct(c.revenue, revenue)} />
                    </Link>
                  </li>
                ))}
              </ul>
              {top5Share >= 60 && (
                <p className="flex items-start gap-2 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-800"><Info size={14} className="mt-0.5 shrink-0" /> Revenue is concentrated: losing one of these customers would have a large impact.</p>
              )}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );

  const leader = topCustomers[0];
  const top = (
    <div className="space-y-6">
      {leader && (
        <KpiGrid count={4} label="Top customer figures">
          <KpiCard label="Top customer" value={leader.name} exact={leader.name} hint={money(leader.revenue)} icon={Trophy} tone="amber"
            onClick={() => navigate(`/billing/customers/${leader.id}`)} tooltip="Highest billed revenue in the range. Click to open the customer." />
          <KpiCard label="Top 5 share" value={`${top5Share.toFixed(0)}%`} hint={`of ${money(revenue)} billed`} icon={Crown} tone="violet"
            progress={top5Share} tooltip="Share of billed revenue from the five biggest customers. Above 60% means revenue depends on a few customers." />
          <KpiCard label="Ranked customers" value={topCustomers.length} hint={`${pct(topTotal, revenue).toFixed(0)}% of revenue`} icon={Users} tone="indigo"
            progress={pct(topTotal, revenue)} tooltip="Customers listed below and their combined share of billed revenue." />
          <KpiCard label="Average invoice" value={money(topInvoices ? topTotal / topInvoices : 0)} hint={`${topInvoices} ${topInvoices === 1 ? "invoice" : "invoices"} from these customers`} icon={FileText} tone="sky"
            to="/billing/invoices" tooltip="Billed revenue of the ranked customers divided by their invoice count." />
        </KpiGrid>
      )}
    <Panel title="Top customers by billed revenue" icon={Trophy} subtitle={`${hasRange ? "Invoices issued in the selected period" : "All issued invoices"} · drafts and cancelled excluded · top ${topCustomers.length || 10}`}>
      {topCustomers.length === 0 ? <Empty icon={Trophy} title="No billed revenue yet" message="Customers appear here once they have issued invoices." /> : (
        <ol className="divide-y divide-slate-100">
          {topCustomers.map((c, i) => (
            <li key={c.id}>
              <Link to={`/billing/customers/${c.id}`}
                className="group -mx-3 grid grid-cols-[2rem_1fr_auto] items-center gap-x-4 gap-y-1 rounded-xl px-3 py-3.5 transition-all duration-150 hover:bg-gradient-to-r hover:from-brand-50/70 hover:to-transparent sm:grid-cols-[2rem_minmax(0,1fr)_7rem_6rem_7rem_1rem]">
                <RankBadge i={i} />
                <span className="min-w-0">
                  <span className="flex items-center gap-2">
                    <span className="truncate font-medium text-slate-900 group-hover:text-brand-600">{c.name}</span>
                    {c.status && c.status !== "active" && <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-slate-500">{c.status}</span>}
                  </span>
                  <span className="mt-1.5 block max-w-xs"><ShareBar value={pct(c.revenue, topCustomers[0].revenue)} color={i < 3 ? "bg-brand-500" : "bg-brand-300"} /></span>
                </span>
                <span className="text-right">
                  <span className="block font-semibold tabular-nums text-slate-900">{money(c.revenue)}</span>
                  <span className="block text-[11px] tabular-nums text-slate-400">{pct(c.revenue, revenue).toFixed(1)}% share</span>
                </span>
                <span className="hidden text-right text-sm tabular-nums text-slate-500 sm:block">{c.count} {c.count === 1 ? "invoice" : "invoices"}</span>
                <span className="hidden text-right text-sm tabular-nums text-slate-500 sm:block" title="Average invoice">{money(c.count ? c.revenue / c.count : 0)}</span>
                <ChevronRight size={16} className="hidden text-slate-300 transition-all group-hover:translate-x-0.5 group-hover:text-brand-500 sm:block" />
              </Link>
            </li>
          ))}
        </ol>
      )}
      {topCustomers.length > 0 && revenue > 0 && (
        <p className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-500">
          These {topCustomers.length} customers account for <span className="font-semibold text-slate-700">{pct(topTotal, revenue).toFixed(1)}%</span> of {money(revenue)} billed revenue.
        </p>
      )}
    </Panel>
    </div>
  );

  const receivables = agingLoading && !aging ? <Skeleton rows={1} /> : (
    <div className="space-y-6">
      <KpiGrid count={4} label="Receivables figures">
        <KpiCard label="Outstanding" value={money(outstanding)} hint={`${openCount} open ${openCount === 1 ? "invoice" : "invoices"}`} icon={Wallet} tone="amber"
          onClick={() => scrollTo(agingRef)} tooltip="Unpaid balance on open invoices as of today. Click for the aging breakdown." />
        <KpiCard label="Overdue" value={money(overdueAmount)} hint={`${overdueCount} ${overdueCount === 1 ? "invoice" : "invoices"} past due`} icon={AlertTriangle} tone="rose"
          valueClassName={overdueAmount > 0 ? "text-rose-700" : "text-slate-900"} progress={pct(overdueAmount, outstanding)}
          to="/billing/invoices?status=overdue" tooltip="Balance on invoices past their due date. The bar shows its share of everything outstanding." />
        <KpiCard label="Customers owing" value={owing.length} hint={`${pct(owing.length, totalCustomers).toFixed(0)}% of customers`} icon={Users} tone="sky"
          progress={pct(owing.length, totalCustomers)} onClick={() => scrollTo(owingRef)} tooltip="Customers with at least one open invoice balance. Click for the list." />
        <KpiCard label="Over credit limit" value={overCredit} hint="Balance above their limit" icon={Target} tone="violet"
          valueClassName={overCredit ? "text-violet-700" : "text-slate-900"} to="/billing/customers?over_credit_limit=1" tooltip="Customers whose open balance is higher than their credit limit." />
      </KpiGrid>

      <Panel title="Aging of open invoices" subtitle="Balance by days past the due date" icon={Clock} sectionRef={agingRef}>
        {agingError ? <ErrorState message={agingError} onRetry={fetchAging} /> : agingTotal <= 0 ? <Empty icon={CheckCircle} title="Nothing outstanding" message="Every invoice is paid." /> : (
          <div className="space-y-5">
            <div className="flex h-4 overflow-hidden rounded-full bg-slate-100">
              {buckets.filter((b) => b.amount > 0).map((b) => (
                <div key={b.key} title={`${b.bucket}: ${money(b.amount)}`} className="h-full transition-opacity hover:opacity-80" style={{ width: `${pct(b.amount, agingTotal)}%`, background: b.color }} />
              ))}
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              {buckets.map((b) => (
                <div key={b.key} className="group relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md">
                  <span aria-hidden="true" className="absolute inset-x-0 bottom-0 h-1 origin-left scale-x-0 transition-transform duration-300 group-hover:scale-x-100" style={{ background: b.color }} />
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full transition-transform group-hover:scale-125" style={{ background: b.color }} />
                    <span className="text-xs font-medium text-slate-500">{b.bucket}</span>
                  </div>
                  <p className="mt-2 truncate text-lg font-bold tabular-nums text-slate-900" title={money(b.amount)}>{money(b.amount)}</p>
                  <p className="text-xs text-slate-400">{b.count} {b.count === 1 ? "invoice" : "invoices"} · {pct(b.amount, agingTotal).toFixed(0)}%</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </Panel>

      <Panel title="Customers with a balance" subtitle="Open invoice balance per customer, largest first" icon={Wallet} sectionRef={owingRef}>
        {owing.length === 0 ? <Empty icon={CheckCircle} title="No customer owes anything" /> : (
          <ul className="divide-y divide-slate-100">
            {owing.slice(0, 15).map((c) => (
              <li key={c.id}>
                <Link to={`/billing/customers/${c.id}`} className="group -mx-3 flex items-center gap-4 rounded-xl px-3 py-3 transition-colors hover:bg-slate-50">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-slate-800 group-hover:text-brand-600">{c.name}</span>
                    <span className="mt-1.5 block max-w-sm"><ShareBar value={pct(c.outstanding, owing[0].outstanding)} color="bg-amber-400" /></span>
                  </span>
                  <span className="text-right">
                    <span className="block font-semibold tabular-nums text-slate-900">{money(c.outstanding)}</span>
                    <span className="block text-xs tabular-nums text-slate-400">{pct(c.outstanding, outstanding).toFixed(1)}% of total</span>
                  </span>
                  <ChevronRight size={16} className="text-slate-300 transition-all group-hover:translate-x-0.5 group-hover:text-brand-500" />
                </Link>
              </li>
            ))}
          </ul>
        )}
        {owing.length > 15 && (
          <Link to="/billing/customers/billing-history" className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-700 hover:underline">
            {owing.length - 15} more in Billing History <ChevronRight size={13} />
          </Link>
        )}
      </Panel>
    </div>
  );

  return (
    <HRPage title="Customer Reports" subtitle="Customer base, revenue and receivables">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label="Report" className="inline-flex flex-wrap gap-1 rounded-2xl border border-slate-200 bg-slate-50 p-1">
          {TABS.map(({ key, label, icon: Icon, hint }) => {
            const count = key === "top" ? topCustomers.length : key === "receivables" ? owing.length : null;
            const on = tab === key;
            return (
              <button key={key} type="button" role="tab" aria-selected={on} title={hint} onClick={() => setTab(key)}
                className={`group relative inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition-all duration-150 ${on ? "bg-white text-slate-900 shadow-sm ring-1 ring-slate-200" : "text-slate-500 hover:bg-white/70 hover:text-slate-800"}`}>
                <Icon size={16} className={`transition-all duration-150 ${on ? "text-brand-600" : "text-slate-400 group-hover:scale-110 group-hover:text-slate-600"}`} /> {label}
                {kpi && count > 0 && (
                  <span aria-label={`${count} ${key === "top" ? "ranked" : "owing"}`} className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums transition-colors ${on ? "bg-brand-50 text-brand-700" : "bg-slate-200/70 text-slate-500 group-hover:bg-slate-200"}`}>{count}</span>
                )}
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {tab !== "receivables" && (
            <DateRangeFilter value={range} onChange={setRange} customStart={customStart} customEnd={customEnd}
              onCustomStartChange={setCustomStart} onCustomEndChange={setCustomEnd} />
          )}
          <ExportMenu onExportExcel={() => doExport("excel")} onExportCSV={() => doExport("csv")} onExportJSON={() => doExport("json")} />
          <button type="button" onClick={refreshAll} disabled={refreshing} aria-label="Refresh"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-600 transition-all hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm disabled:opacity-50">
            <RefreshCw size={15} className={refreshing ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </div>

      {kpiLoading && !kpi ? <Skeleton /> : kpiError && !kpi ? <ErrorState message={kpiError} onRetry={fetchKpi} /> : (
        <>
          {tab === "overview" && overview}
          {tab === "top" && top}
          {tab === "receivables" && receivables}
        </>
      )}
    </HRPage>
  );
}
