import { useState, useEffect, useCallback, useRef } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Receipt, Filter, X, RefreshCw,
  AlertCircle, CheckCircle, Clock, Plus,
  Calendar, DollarSign, Send, Ban, Download,
  Wallet, BarChart3
} from "lucide-react";
import { invoiceApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { formatDisplayDate, formatDisplayCurrency } from "../../../utils/billing-helpers";
import { PageSkeleton, ErrorState, StatusBadge as SharedStatusBadge, Pagination } from "../../../components/billing-shared";
import { toIso } from "../utils/DateRangeContext";
import { useTerminology } from "../utils/TerminologyContext";
import { PageHeader, Button, DataTable, SearchInput, Select } from "../../../components/billing-ui";
import { useDropUrlParam } from "../utils/useListUrlFilters";
import OnlinePaymentBanner from "../payments/OnlinePaymentBanner";


const ITEMS_PER_PAGE = 15;

// Open and past its due date but not yet flagged OVERDUE (that flag is only set
// by an off-by-default scheduler). Mirrors the backend's shared overdue rule
// (InvoiceRepository.effectively_overdue_clause), which the "Overdue" filter
// uses, so these rows explain why they appear under it. Local business date.
const OPEN_STATUSES = new Set(["sent", "partially_paid"]);
function isPastDueUnflagged(inv) {
  if (!inv?.due_date || !OPEN_STATUSES.has(inv.status)) return false;
  return String(inv.due_date).slice(0, 10) < toIso(new Date());
}

const STATUS_OPTIONS = [
  { value: "draft", label: "Draft", color: "bg-slate-100 text-slate-700" },
  { value: "sent", label: "Sent", color: "bg-blue-100 text-blue-700" },
  { value: "paid", label: "Paid", color: "bg-green-100 text-green-700" },
  { value: "overdue", label: "Overdue", color: "bg-red-100 text-red-700" },
  { value: "cancelled", label: "Cancelled", color: "bg-amber-100 text-amber-700" },
  { value: "partially_paid", label: "Partially Paid", color: "bg-brand-100 text-brand-700" },
  { value: "refunded", label: "Refunded", color: "bg-pink-100 text-pink-700" },
  { value: "written_off", label: "Written Off", color: "bg-slate-100 text-slate-600" },
];

const CURRENCY_OPTIONS = getCurrencySelectOptions();

const STATUS_ICONS = {
  draft: Clock, sent: Send, paid: CheckCircle, overdue: AlertCircle,
  cancelled: Ban, partially_paid: Wallet, refunded: Receipt,
};

export default function InvoicingPage() {
  const { singular, plural, getLabel } = useTerminology();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [invoices, setInvoices] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  // Seeded from ?status= so the FIRST request is already filtered. Starting
  // from "" fired an unfiltered request and then a filtered one; whichever
  // response arrived last won, so a KPI link like ?status=overdue could show
  // every invoice under an active "Overdue" filter.
  const [statusFilter, setStatusFilter] = useState(() => searchParams.get("status") || "");
  const dropUrlParam = useDropUrlParam();
  // User-driven status changes supersede a ?status= deep link.
  const chooseStatus = (value) => { dropUrlParam("status"); setStatusFilter(value); };
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [minAmount, setMinAmount] = useState("");
  const [maxAmount, setMaxAmount] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [sortField, setSortField] = useState("created_at");
  const [sortDir, setSortDir] = useState("desc");
  const [selectedInvoices, setSelectedInvoices] = useState([]);

  const [currentPage, setCurrentPage] = useState(1);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // The "Recent Invoices" widget below needs the same top-N-by-created_at-desc
  // set the very first (unfiltered, page 1, default-sorted) fetchInvoices()
  // call already returns — captured once here instead of firing a second,
  // near-identical GET /billing/invoices request on mount.
  const recentCapturedRef = useRef(false);
  const [recentInvoices, setRecentInvoices] = useState([]);
  const tableSectionRef = useRef(null);

  // Only the latest request may update the list (stale responses are dropped).
  const fetchSeqRef = useRef(0);
  const fetchAbortRef = useRef(null);
  useEffect(() => () => { fetchSeqRef.current += 1; fetchAbortRef.current?.abort(); }, []);
  const fetchInvoices = useCallback(async () => {
    const seq = ++fetchSeqRef.current;
    // Cancel the superseded request on the wire (response is ignored anyway).
    fetchAbortRef.current?.abort();
    const abortController = new AbortController();
    fetchAbortRef.current = abortController;
    try {
      setError(null);
      setRefreshing(true);
      const data = await invoiceApi.list({
        page: safePage,
        per_page: ITEMS_PER_PAGE,
        search_term: debouncedSearch || undefined,
        status: statusFilter || undefined,
        currency: currencyFilter || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        min_amount: minAmount || undefined,
        max_amount: maxAmount || undefined,
        sort_by: sortField,
        sort_order: sortDir,
      }, { signal: abortController.signal });
      if (seq !== fetchSeqRef.current) return;
      const items = data.items || data.data || data || [];
      setInvoices(Array.isArray(items) ? items : []);
      setTotal(data.total || items.length || 0);
      if (!recentCapturedRef.current) {
        recentCapturedRef.current = true;
        setRecentInvoices(Array.isArray(items) ? items.slice(0, 3) : []);
      }
    } catch (err) {
      if (seq !== fetchSeqRef.current) return;
      setError(err.message || "Failed to load invoices");
      setInvoices([]);
      setTotal(0);
    } finally {
      if (seq === fetchSeqRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [safePage, debouncedSearch, statusFilter, currencyFilter, dateFrom, dateTo, minAmount, maxAmount, sortField, sortDir]);

  useEffect(() => { fetchInvoices(); }, [fetchInvoices]);

  useEffect(() => {
    if (currentPage > totalPages && totalPages > 0) setCurrentPage(totalPages);
  }, [totalPages, currentPage]);

  useEffect(() => {
    const requestedStatus = searchParams.get("status");
    if (requestedStatus) setStatusFilter(requestedStatus);
    if (searchParams.get("create") === "1") {
      const customerId = searchParams.get("customer_id");
      navigate(`/billing/invoices/create${customerId ? `?customer_id=${customerId}` : ""}`, { replace: true });
    }
  }, [searchParams]);

  const handleRefresh = () => { setRefreshing(true); fetchInvoices(); };

  // "Recently Created" only ever shows the same top-N-by-created_at-desc
  // set that the main table already shows on its default (no filters, page
  // 1, created_at desc) view -- so if the user is already looking at that
  // default view (the common case: they just landed on this page), clearing
  // only statusFilter was a no-op with no visible or perceptible effect.
  // "View all" now clears every filter/search/sort override back to that
  // default and scrolls the table into view so the click always does
  // something the user can see.
  const handleViewAllRecent = () => {
    setSearch("");
    setDebouncedSearch("");
    chooseStatus("");
    setCurrencyFilter("");
    setDateFrom("");
    setDateTo("");
    setMinAmount("");
    setMaxAmount("");
    setSortField("created_at");
    setSortDir("desc");
    setCurrentPage(1);
    if (typeof tableSectionRef.current?.scrollIntoView === "function") {
      tableSectionRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const StatusBadge = ({ status }) => (
    <SharedStatusBadge status={status} icon={STATUS_ICONS[status] || Clock} />
  );

  const columns = [
    { key: "invoice_number", label: "Invoice", sortable: true, render: (r) => (
      <span className="font-semibold text-slate-800 hover:text-brand-600 transition-colors whitespace-nowrap cursor-pointer">{r.invoice_number || `#${r.id}`}</span>
    )},
    { key: "customer_name", label: singular, sortable: true, render: (r) => r.customer_name || r.customer?.name || "—" },
    { key: "issue_date", label: "Invoice Date", sortable: true, render: (r) => <span className="text-xs text-slate-500 whitespace-nowrap">{formatDisplayDate(r.issue_date)}</span> },
    { key: "due_date", label: "Due Date", sortable: true, render: (r) => <span className="text-xs text-slate-500 whitespace-nowrap">{formatDisplayDate(r.due_date)}</span> },
    { key: "total_amount", label: "Amount", sortable: true, align: "right", render: (r) => <span className="font-semibold text-slate-800 whitespace-nowrap">{formatDisplayCurrency(r.total || r.total_amount, "—", r.currency)}</span> },
    { key: "paid_amount", label: "Paid", align: "right", render: (r) => <span className="text-sm text-emerald-700 whitespace-nowrap">{formatDisplayCurrency(r.paid_amount, "—", r.currency)}</span> },
    { key: "balance_due", label: "Balance", align: "right", render: (r) => <span className="text-sm text-red-600 whitespace-nowrap">{formatDisplayCurrency(r.balance_due, "—", r.currency)}</span> },
    { key: "currency", label: "Currency", align: "center", render: (r) => <span className="text-xs font-medium text-slate-500 whitespace-nowrap">{r.currency}</span> },
    { key: "status", label: "Status", sortable: true, render: (r) => (
      <span className="inline-flex flex-wrap items-center gap-1">
        <StatusBadge status={r.status} />
        {isPastDueUnflagged(r) && (
          <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700" title="Past its due date; included in Overdue">Past due</span>
        )}
      </span>
    ) },
    { key: "updated_at", label: "Last Updated", render: (r) => <span className="text-xs text-slate-500">{r.updated_at ? formatDisplayDate(r.updated_at) : "—"}</span> },
  ];

  const toggleSort = (field) => {
    setSortField(field);
    setSortDir((d) => (field === sortField ? (d === "asc" ? "desc" : "asc") : "asc"));
  };

  const runBulkInvoiceAction = async (action) => {
    if (selectedInvoices.length === 0) return;
    try {
      setRefreshing(true);
      if (action === "export") {
        const selectedData = invoices.filter((inv) => selectedInvoices.includes(inv.id));
        const blob = new Blob([JSON.stringify(selectedData, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a"); a.href = url; a.download = `invoices-export-${new Date().toISOString().split("T")[0]}.json`; a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        setSelectedInvoices([]);
        return;
      }
      if (action === "delete") {
        await invoiceApi.bulkDelete(selectedInvoices);
        setSelectedInvoices([]);
        await fetchInvoices();
        return;
      }
      
      const calls = selectedInvoices.map((id) => {
        // ARCH-09-API: send the revision so an invoice changed since it was loaded is refused (409), not issued unseen.
        if (action === "finalize") {
          return invoiceApi.get(id).then((inv) => invoiceApi.finalize(id, { expectedRevision: inv?.revision }));
        }
        // "Send" must actually email the customer -- invoiceApi.markSent() only
        // flips the status flag with no delivery, which is what the single-invoice
        // detail page correctly avoids by calling sendEmail() instead. Bulk "Send"
        // used to silently do the status-only version, so customers picked for a
        // bulk send never received anything despite the invoice showing as "Sent".
        if (action === "send") return invoiceApi.sendEmail(id);
        if (action === "cancel") return invoiceApi.cancel(id, "Cancelled from invoice list");
        return Promise.resolve();
      });
      await Promise.allSettled(calls);
      setSelectedInvoices([]);
      await fetchInvoices();
    } catch (err) {
      setError(err?.detail || err?.message || "Bulk action failed");
    } finally {
      setRefreshing(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices" }]}
          title="Invoices"
          description={`Manage, send, and track ${getLabel("singularLower")} invoices`}
          icon={Receipt}
        />
        <PageSkeleton rows={8} />
      </div>
    );
  }

  if (error && invoices.length === 0) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices" }]}
          title="Invoices"
          description={`Manage, send, and track ${getLabel("singularLower")} invoices`}
          icon={Receipt}
        />
        <div role="alert" aria-live="assertive"><ErrorState message={error} onRetry={handleRefresh} /></div>
      </div>
    );
  }

  return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices" }]}
          title="Invoices"
          description={`Manage, send, and track ${getLabel("singularLower")} invoices`}
          icon={Receipt}
          actions={
            <>
              <Button variant="secondary" icon={BarChart3} onClick={() => navigate("/billing/invoices/dashboard")}>
                Dashboard
              </Button>
              <Button variant="primary" icon={Plus} onClick={() => navigate("/billing/invoices/create")}>
                Create Invoice
              </Button>
            </>
          }
        />

        <OnlinePaymentBanner />

        {recentInvoices.length > 0 && (
          <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-[0_4px_20px_rgba(0,0,0,0.02)]">
            <div className="mb-2 flex items-center justify-between">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Recently Created</p>
              <button onClick={handleViewAllRecent} className="text-xs font-medium text-brand-600 hover:text-brand-hover" aria-label="View all invoices">View all</button>
            </div>
            <div className="grid gap-2 md:grid-cols-3">
              {recentInvoices.map((inv) => (
                <button key={inv.id} onClick={() => navigate(`/billing/invoices/${inv.id}`)}
                  className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-left transition-colors hover:border-brand-200 hover:bg-brand-50/40">
                  <span className="block text-sm font-semibold text-slate-800">{inv.invoice_number || `#${inv.id}`}</span>
                  <span className="mt-0.5 block text-xs text-slate-500">{inv.customer_name || `${singular} #${inv.customer_id || "—"}`} · {formatDisplayCurrency(inv.total || inv.total_amount, "—", inv.currency)}</span>
                </button>
              ))}
            </div>
          </div>
        )}

      <div ref={tableSectionRef} className="bg-white border border-slate-200 rounded-3xl shadow-[0_4px_20px_rgba(0,0,0,0.02)] overflow-hidden">
        <div className="p-6 border-b border-slate-100">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
              <SearchInput
                value={search}
                onChange={setSearch}
                debounceMs={0}
                placeholder={`Search by invoice number, ${getLabel("singularLower")}, PO...`}
                className="flex-1 max-w-md max-sm:basis-full max-sm:max-w-none"
                aria-label="Search invoices"
              />
              <button onClick={() => setShowFilters(!showFilters)}
                className={`p-2.5 max-sm:p-3 rounded-xl border transition-colors ${showFilters ? "bg-brand-50 border-brand-200 text-brand-600" : "border-slate-200 text-slate-500 hover:bg-slate-50"}`}
                aria-label="Toggle filters">
                <Filter size={18} />
              </button>
              <button onClick={handleRefresh} disabled={refreshing} className="p-2.5 max-sm:p-3 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50" aria-label="Refresh">
                <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
              </button>
            </div>
            <span className="text-xs font-medium text-slate-500">{total} invoice(s)</span>
          </div>

          {showFilters && (
            <div className="mt-4 pt-4 border-t border-slate-100 space-y-3">
              <div className="flex flex-wrap items-center gap-3">
                <Select
                  value={statusFilter}
                  onChange={(v) => { chooseStatus(v); setCurrentPage(1); }}
                  options={STATUS_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
                  placeholder="All Statuses"
                  className="w-44"
                />
                <Select
                  value={currencyFilter}
                  onChange={(v) => { setCurrencyFilter(v); setCurrentPage(1); }}
                  options={CURRENCY_OPTIONS.map((c) => ({ value: c.value, label: c.value }))}
                  placeholder="All Currencies"
                  className="w-44"
                />
                <div className="flex items-center gap-2">
                  <Calendar size={14} className="text-slate-500" />
                  <input type="date" value={dateFrom} onChange={(e) => { setDateFrom(e.target.value); setCurrentPage(1); }}
                    className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30 focus:border-brand-300" aria-label="Date from" />
                  <span className="text-slate-500">to</span>
                  <input type="date" value={dateTo} onChange={(e) => { setDateTo(e.target.value); setCurrentPage(1); }}
                    className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30 focus:border-brand-300" aria-label="Date to" />
                </div>
                <div className="flex items-center gap-2">
                  <DollarSign size={14} className="text-slate-500" />
                  <input type="number" value={minAmount} onChange={(e) => { setMinAmount(e.target.value); setCurrentPage(1); }}
                    placeholder="Min" className="w-24 sm:w-20 px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30 focus:border-brand-300" aria-label="Minimum amount" />
                  <span className="text-slate-500">-</span>
                  <input type="number" value={maxAmount} onChange={(e) => { setMaxAmount(e.target.value); setCurrentPage(1); }}
                    placeholder="Max" className="w-24 sm:w-20 px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30 focus:border-brand-300" aria-label="Maximum amount" />
                </div>
                {(statusFilter || currencyFilter || dateFrom || dateTo || minAmount || maxAmount) && (
                  <button onClick={() => { chooseStatus(""); setCurrencyFilter(""); setDateFrom(""); setDateTo(""); setMinAmount(""); setMaxAmount(""); setCurrentPage(1); }}
                    className="text-xs font-medium text-red-600 hover:text-red-700 flex items-center gap-1">
                    <X size={12} /> Clear all
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">Quick filters</span>
            {[{ value: "", label: "All" }, ...STATUS_OPTIONS].map((o) => (
              <button key={o.value || "all"} onClick={() => { chooseStatus(o.value); setCurrentPage(1); }}
                className={`rounded-full px-3 py-1.5 text-xs font-medium transition-colors ${statusFilter === o.value ? "bg-brand text-white shadow-sm" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}>
                {o.label}
              </button>
            ))}
          </div>
        </div>
        <div className="p-6">
          <DataTable
            columns={columns}
            data={invoices}
            rowKey={(row) => row.id}
            onRowClick={(row) => navigate(`/billing/invoices/${row.id}`)}
            selectedKeys={selectedInvoices}
            onSelectionChange={setSelectedInvoices}
            sortKey={sortField}
            sortDir={sortDir}
            onSort={toggleSort}
            bulkActions={[
              { label: "Finalize", icon: CheckCircle, onClick: () => runBulkInvoiceAction("finalize") },
              { label: "Send", icon: Send, onClick: () => runBulkInvoiceAction("send") },
              { label: "Cancel", icon: Ban, onClick: () => runBulkInvoiceAction("cancel") },
              { label: "Export (JSON)", icon: Download, onClick: () => runBulkInvoiceAction("export") },
              { label: "Delete", icon: Ban, onClick: () => runBulkInvoiceAction("delete") },
            ]}
            emptyTitle="No invoices found"
            emptyMessage={search || statusFilter || currencyFilter || dateFrom || dateTo ? "Try adjusting your search or filters" : "No invoices yet"}
            emptyIcon={Receipt}
            emptyAction={!search && !statusFilter && !currencyFilter ? (
              <Button variant="primary" icon={Plus} onClick={() => navigate("/billing/invoices/create")}>
                Create your first invoice
              </Button>
            ) : undefined}
            striped
          />
        </div>
        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {total} total invoice(s)
        </Pagination>
      </div>
      </div>
  );
}
