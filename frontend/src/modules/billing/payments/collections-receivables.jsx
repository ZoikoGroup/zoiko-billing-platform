import { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import {
  BarChart3, RefreshCw, Users, TrendingUp, Clock, FileText, DollarSign, Wallet, AlertTriangle,
} from "lucide-react";
import { collectionApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate, extractArray } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import {
  ErrorState, DashboardHeader, DashboardStatCard, DashboardStatCardSkeleton,
  DASHBOARD_KPI_GRID, StatusBadge, DOMAIN_ACCENTS,
} from "../../../components/billing-shared";
import { Button, DataTable } from "../../../components/billing-ui";

export default function CollectionsReceivablesPage() {
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();

  const [activeTab, setActiveTab] = useState("overview");
  const [cases, setCases] = useState([]);
  const [agingData, setAgingData] = useState(null);
  const [queueData, setQueueData] = useState(null);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(new Date());

  const fetchData = useCallback(async () => {
    try {
      setError(null);
      // Was `if (!loading) setRefreshing(true)`, but fetchData is a stable
      // useCallback with an empty dependency array, so it permanently
      // captured loading's initial value (true) -- !loading was always
      // false, so setRefreshing(true) never actually ran on a manual
      // refresh and neither Refresh button ever showed its spinner, even
      // though the underlying re-fetch itself worked correctly.
      setRefreshing(true);
      const [caseData, aging, queue, statData] = await Promise.all([
        collectionApi.listCases({ per_page: 50 }),
        collectionApi.getAgingBuckets().catch(() => null),
        collectionApi.getCollectionsQueue().catch(() => undefined),
        collectionApi.getDashboardStats().catch(() => null),
      ]);
      setStats(statData);
      setCases(extractArray(caseData));
      // The backend returns aging as a dict (legacy "0_30"/"31_60"/... keys
      // for API consumers that pre-date this report) plus a `buckets` array
      // shaped for this exact table — use that directly rather than running
      // the whole dict through extractArray (which can't coerce a
      // dict-of-dicts into the array this UI needs).
      setAgingData(aging?.buckets && Array.isArray(aging.buckets) ? aging.buckets : null);
      // undefined sentinel = endpoint failed (→ "not available");
      // empty array = endpoint succeeded but queue is genuinely empty.
      setQueueData(queue === undefined ? null : extractArray(queue));
      setLastUpdated(new Date());
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load data");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { fetchData(); }, [fetchData]);

  /* BUG-61: every card is an org-wide server total (collections
     dashboard-stats), so "Collected" here is the same number as the Payments
     page's "Collected" card that links to this page -- cleared payments, all
     time -- and Outstanding/Overdue come from the invoices themselves, not
     from collection cases (which exist only once an overdue invoice has been
     escalated). Case counts and the recovery rate cover every case, not the
     latest 50 loaded for the table. */
  const num = (v) => Number(v) || 0;
  const openCaseCount = num(stats?.open_count) + num(stats?.in_progress_count) + num(stats?.escalated_count);
  const resolvedCount = num(stats?.resolved_count);
  const caseCount = num(stats?.total_count);
  const recoveryRate = caseCount > 0 ? Math.round((resolvedCount / caseCount) * 100) : null;
  const overdueCount = num(stats?.overdue_invoice_count);
  const openInvoiceCount = num(stats?.open_invoice_count);
  const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

  const tabs = [
    { key: "overview", label: "Overview" },
    { key: "queue", label: "Collections Queue" },
    { key: "aging", label: "Aging Summary" },
  ];

  const activeCases = cases.filter((c) => c.status !== "resolved" && c.status !== "closed");

  const caseColumns = [
    {
      key: "case_number",
      label: "Case",
      render: (c) => <span className="font-medium text-slate-900">{c.case_number || `#${c.id}`}</span>,
    },
    {
      key: "customer_name",
      label: "Customer",
      render: (c) => <span>{c.customer_name || `#${c.customer_id}`}</span>,
    },
    {
      key: "total_outstanding",
      label: "Outstanding",
      align: "right",
      render: (c) => <span className="font-medium whitespace-nowrap">{formatDisplayCurrency(c.total_outstanding, c.currency)}</span>,
    },
    {
      key: "status",
      label: "Status",
      render: (c) => <StatusBadge status={c.status} />,
    },
    {
      key: "actions",
      label: "Actions",
      align: "right",
      render: (c) => (
        <button type="button" onClick={() => navigate(`/billing/collections/${c.id}`)} aria-label={`View collections case ${c.case_number || c.id}`}
          className="inline-flex items-center gap-1 rounded-lg bg-brand-50 px-3 py-1.5 text-xs font-medium text-brand-600 transition-colors hover:bg-brand-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          <FileText className="h-3.5 w-3.5" /> View
        </button>
      ),
    },
  ];

  // The queue lists overdue invoices (invoice_number, balance_due,
  // due_date, has_open_case/case_id), not cases.
  const queueColumns = [
    {
      key: "invoice_number",
      label: "Invoice",
      render: (item) => (
        <button type="button" onClick={() => navigate(`/billing/invoices/${item.invoice_id}`)}
          className="font-medium text-slate-900 hover:text-brand-600 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          {item.invoice_number || `Invoice ${item.invoice_id}`}
        </button>
      ),
    },
    {
      key: "customer_name",
      label: "Customer",
      render: (item) => <span>{item.customer_name || "—"}</span>,
    },
    {
      key: "balance_due",
      label: "Balance Due",
      align: "right",
      render: (item) => <span className="font-medium whitespace-nowrap">{formatDisplayCurrency(item.balance_due, item.currency)}</span>,
    },
    {
      key: "due_date",
      label: "Due Date",
      render: (item) => <span className="whitespace-nowrap">{formatDisplayDate(item.due_date)}</span>,
    },
    {
      key: "days_overdue",
      label: "Days Overdue",
      align: "right",
      render: (item) => (
        <span className={`font-medium ${item.days_overdue > 60 ? "text-red-600" : item.days_overdue > 30 ? "text-amber-600" : "text-slate-700"}`}>
          {item.days_overdue || 0}d
        </span>
      ),
    },
    {
      key: "case",
      label: "Case",
      align: "right",
      render: (item) => (item.has_open_case ? (
        <button type="button" onClick={() => navigate(`/billing/collections/${item.case_id}`)}
          className="inline-flex items-center gap-1 rounded-lg bg-brand-50 px-3 py-1.5 text-xs font-medium text-brand-600 transition-colors hover:bg-brand-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          <FileText className="h-3.5 w-3.5" /> View case
        </button>
      ) : <span className="text-xs text-slate-500">No case yet</span>),
    },
  ];

  const agingColumns = [
    {
      key: "bucket",
      label: "Bucket",
      render: (bucket, i) => (
        <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
          bucket.name === "Current" ? "bg-emerald-100 text-emerald-700" :
          bucket.name?.includes("31") || bucket.name?.includes("61") ? "bg-amber-100 text-amber-700" :
          "bg-red-100 text-red-700"
        }`}>
          {bucket.name || bucket.bucket || `Bucket ${i + 1}`}
        </span>
      ),
    },
    {
      key: "count",
      label: "Count",
      align: "right",
      render: (bucket) => <span className="font-medium">{bucket.count || 0}</span>,
    },
    {
      key: "total_amount",
      label: "Total Amount",
      align: "right",
      render: (bucket) => <span className="font-medium whitespace-nowrap">{formatDisplayCurrency(bucket.total_amount || bucket.amount || 0)}</span>,
    },
    {
      key: "percentage",
      label: "Percentage",
      align: "right",
      render: (bucket) => <span>{bucket.percentage || 0}%</span>,
    },
  ];

  if (error && !loading && cases.length === 0) {
    return (
      <div className="space-y-8">
        <DashboardHeader
          title="Collections & Receivables"
          subtitle="Combined collections and receivables management"
          icon={BarChart3}
          iconGradient={DOMAIN_ACCENTS.collections.chip}
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Collections", href: "/billing/collections/dashboard" }, {}]}
          lastUpdated={lastUpdated}
          onRefresh={fetchData}
          refreshing={refreshing}
        />
        <ErrorState message={error} onRetry={fetchData} />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <DashboardHeader
        title="Collections & Receivables"
        subtitle="Monitor and manage collections activities"
        icon={BarChart3}
        iconGradient={DOMAIN_ACCENTS.collections.chip}
        crumbs={[{ label: "Billing", href: "/billing" }, { label: "Collections", href: "/billing/collections/dashboard" }, {}]}
        lastUpdated={lastUpdated}
        onRefresh={fetchData}
        refreshing={refreshing}
      />

      {/* Server-backed KPIs */}
      <div>
        <div className={DASHBOARD_KPI_GRID}>
          {loading ? (
            Array.from({ length: 6 }).map((_, i) => <DashboardStatCardSkeleton key={i} />)
          ) : (
            <>
              <DashboardStatCard featured title="Collected" value={stats ? num(stats.total_collected) : null} currency={baseCurrency}
                subtitle="Cleared payments, all time" icon={DollarSign} color="from-brand to-brand-hover" href="/billing/payments" />
              <DashboardStatCard title="Outstanding" value={stats ? num(stats.real_total_outstanding) : null} currency={baseCurrency}
                subtitle={`${plural(openInvoiceCount, "open invoice")}`} icon={Wallet} color="from-sky-500 to-blue-600"
                onClick={() => setActiveTab("aging")} />
              <DashboardStatCard title="Overdue" value={stats ? num(stats.real_overdue_amount) : null} currency={baseCurrency}
                subtitle={`${plural(overdueCount, "invoice")} past due`} icon={AlertTriangle} color="from-rose-500 to-red-600"
                onClick={() => setActiveTab("queue")} />
              <DashboardStatCard title="In Collections" value={stats ? openCaseCount : null}
                subtitle={`${formatDisplayCurrency(stats?.case_total_outstanding || 0, baseCurrency)} in open cases`} icon={Users}
                color={DOMAIN_ACCENTS.collections.chip} onClick={() => setActiveTab("overview")} />
              <DashboardStatCard title="Recovery Rate" value={recoveryRate === null ? "—" : `${recoveryRate}%`}
                subtitle={caseCount ? `${resolvedCount} of ${plural(caseCount, "case")} resolved` : "No collection cases yet"}
                icon={TrendingUp} color="from-emerald-500 to-teal-500" />
              <DashboardStatCard title="Avg Days Overdue" value={stats ? `${num(stats.avg_days_overdue)}d` : null}
                subtitle={overdueCount ? "Across overdue invoices" : "Nothing overdue"} icon={Clock} color="from-amber-500 to-orange-500" />
            </>
          )}
        </div>
        {!loading && (
          <p className="mt-2 text-xs text-slate-400">
            Org-wide totals in {baseCurrency || "your base currency"}. A collection case is opened when an overdue invoice is escalated.
          </p>
        )}
      </div>

      <div className="-mt-4 flex items-center gap-2">
        <Button variant="secondary" onClick={() => navigate("/billing/promise-to-pay")}>Promise to Pay</Button>
        <Button variant="secondary" onClick={() => navigate("/billing/collections/dashboard")}>Dashboard</Button>
        <Button variant="ghost" onClick={fetchData} loading={refreshing} icon={RefreshCw}>Refresh</Button>
      </div>

      <div className="overflow-hidden rounded-3xl border border-slate-200 bg-white card-shadow">
        <div className="border-b border-slate-200">
          <div className="flex" role="tablist" aria-label="Collections and receivables views">
            {tabs.map((tab) => (
              <button key={tab.key} onClick={() => setActiveTab(tab.key)} role="tab"
                aria-selected={activeTab === tab.key}
                className={`border-b-2 px-5 py-3 text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${
                  activeTab === tab.key
                    ? "border-brand-600 text-brand-700"
                    : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700"
                }`}>
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="p-6">
          {activeTab === "overview" && (
            <DataTable
              columns={caseColumns}
              data={activeCases}
              loading={loading}
              minWidth={720}
              stickyHeader={false}
              emptyIcon={BarChart3}
              emptyTitle="No active collections cases"
              emptyMessage={overdueCount
                ? `${plural(overdueCount, "overdue invoice")} not escalated yet; see the Collections Queue tab.`
                : "Escalated dunning cases will appear here."}
            />
          )}

          {activeTab === "queue" && (
            !queueData ? (
              <div className="flex flex-col items-center justify-center py-8 text-center">
                <BarChart3 className="mb-2 h-8 w-8 text-slate-300" />
                <p className="text-sm text-slate-500">Queue data not available</p>
              </div>
            ) : (
              <DataTable
                columns={queueColumns}
                data={Array.isArray(queueData) ? queueData : []}
                loading={loading}
                minWidth={720}
                stickyHeader={false}
                emptyIcon={BarChart3}
                emptyTitle="Queue is empty"
                emptyMessage="No receivables are currently prioritized for collections."
              />
            )
          )}

          {activeTab === "aging" && (
            !agingData ? (
              <div className="flex flex-col items-center justify-center py-8 text-center">
                <BarChart3 className="mb-2 h-8 w-8 text-slate-300" />
                <p className="text-sm text-slate-500">Aging data not available</p>
              </div>
            ) : (
              <DataTable
                columns={agingColumns}
                data={agingData}
                minWidth={640}
                stickyHeader={false}
                rowKey={(b, i) => `${b.name || b.bucket || i}`}
                emptyIcon={BarChart3}
                emptyTitle="No aging data available"
              />
            )
          )}
        </div>
      </div>
    </div>
  );
}
