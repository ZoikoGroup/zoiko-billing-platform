import FullLabelSelect from "../../../components/FullLabelSelect";
import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback, useMemo } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  Search, Filter, X, RefreshCw, Download, FileText, CreditCard, AlertCircle, CheckCircle, Clock,
  Folder, FolderOpen, ChevronRight, ArrowLeft, LayoutGrid, List, ExternalLink, Users, Info,
  DollarSign, Wallet, AlertTriangle, BadgeCheck,
} from "lucide-react";
import HRPage from "../../../components/HRPage";
import { customerApi, invoiceApi, paymentApi } from "../../../service/billingService";
import { formatDisplayCurrency, formatDisplayDate } from "../../../utils/billing-helpers";
import { Pagination } from "../../../components/billing-shared";
import { DataTable } from "../../../components/billing-ui";
import useLatestRequest from "../utils/useLatestRequest";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";

// Billing History: one folder per customer organization (invoices, payments
// and balances grouped by customer), opening into that customer's
// transactions; "All transactions" keeps the flat list. Columns with no value
// on the current page are left out.

const ITEMS_PER_PAGE = 10;
const FOLDERS_PER_PAGE = 12;
const EXPORT_LIMIT = 1000;

const INVOICE_STATUS_OPTIONS = ["draft", "sent", "partially_paid", "paid", "overdue", "cancelled", "refunded", "written_off"];
const PAYMENT_STATUS_OPTIONS = ["pending", "processing", "cleared", "failed", "cancelled", "refunded"];

const STATUS_STYLES = {
  draft: ["bg-slate-100 text-slate-700", FileText],
  sent: ["bg-blue-50 text-blue-700 ring-1 ring-blue-100", Clock],
  paid: ["bg-emerald-50 text-emerald-700 ring-1 ring-emerald-100", CheckCircle],
  cleared: ["bg-emerald-50 text-emerald-700 ring-1 ring-emerald-100", CheckCircle],
  overdue: ["bg-red-50 text-red-700 ring-1 ring-red-100", AlertCircle],
  failed: ["bg-red-50 text-red-700 ring-1 ring-red-100", AlertCircle],
  partially_paid: ["bg-amber-50 text-amber-700 ring-1 ring-amber-100", Clock],
  pending: ["bg-amber-50 text-amber-700 ring-1 ring-amber-100", Clock],
  processing: ["bg-blue-50 text-blue-700 ring-1 ring-blue-100", Clock],
  cancelled: ["bg-slate-100 text-slate-500", X],
  refunded: ["bg-violet-50 text-violet-700 ring-1 ring-violet-100", CreditCard],
  written_off: ["bg-slate-100 text-slate-600", FileText],
};

export const statusLabel = (s) => String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) || "—";

function StatusPill({ status }) {
  const key = String(status || "").toLowerCase();
  const [cls, Icon] = STATUS_STYLES[key] || ["bg-slate-100 text-slate-600", null];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium ${cls}`}>
      {Icon && <Icon size={12} aria-hidden="true" />}
      {statusLabel(key)}
    </span>
  );
}

/** Drops columns whose value is empty on every row of the page. */
export function nonEmptyColumns(columns, rows) {
  if (!rows.length) return columns;
  return columns.filter((col) => !col.hasData || rows.some(col.hasData));
}

const csvCell = (v) => {
  const s = String(v ?? "");
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
const downloadCsv = (name, headers, rows) => {
  const csv = [headers.map(csvCell).join(","), ...rows.map((r) => r.map(csvCell).join(","))].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${name}-${new Date().toISOString().split("T")[0]}.csv`;
  a.click();
  URL.revokeObjectURL(url);
};

const initials = (name) => {
  const words = String(name || "").replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean);
  if (!words.length) return "?";
  return (words.length === 1 ? words[0].slice(0, 2) : words[0][0] + words[1][0]).toUpperCase();
};

const FOLDER_SORTS = {
  recent: { label: "Recent activity", fn: (a, b) => String(b.last_activity || "").localeCompare(String(a.last_activity || "")) },
  name: { label: "Name A–Z", fn: (a, b) => a.name.localeCompare(b.name) },
  outstanding: { label: "Outstanding", fn: (a, b) => b.outstanding - a.outstanding },
  billed: { label: "Billed", fn: (a, b) => b.billed - a.billed },
};

const inputCls = "rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30";
const iconBtn = "inline-flex items-center justify-center rounded-xl border bg-white p-2.5 transition-all duration-150 max-sm:p-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30";
const iconIdle = "border-slate-200 text-slate-500 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-800 hover:shadow-sm";

export default function BillingHistoryPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const folderId = Number(searchParams.get("customer")) || null;
  const wantsAll = searchParams.get("view") === "all";

  // Folder summary (GET /customers/billing-history). `missing` means the
  // backend predates the endpoint: the page falls back to the flat list.
  const [summary, setSummary] = useState(null);
  const [summaryState, setSummaryState] = useState("loading"); // loading | ready | missing | error
  const [summaryError, setSummaryError] = useState(null);

  const view = folderId ? "folder" : wantsAll || summaryState === "missing" ? "all" : "folders";

  const [tab, setTab] = useState("invoices");
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [dateStart, setDateStart] = useState("");
  const [dateEnd, setDateEnd] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [folderPage, setFolderPage] = useState(1);
  const [folderSort, setFolderSort] = useState("recent");
  const [exporting, setExporting] = useState(false);

  const hasActiveFilters = Boolean(search || statusFilter || dateStart || dateEnd);
  const clearFilters = () => {
    setSearch(""); setDebouncedSearch(""); setStatusFilter("");
    setDateStart(""); setDateEnd(""); setCurrentPage(1); setFolderPage(1);
  };

  useEffect(() => {
    const t = setTimeout(() => { setDebouncedSearch(search); setCurrentPage(1); setFolderPage(1); }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const go = (params) => {
    setSearchParams(params, { replace: false });
    setCurrentPage(1); setStatusFilter(""); setTab("invoices");
  };
  const openFolder = (id) => { setSearch(""); setDebouncedSearch(""); go({ customer: String(id) }); };
  const showFolders = () => go({});
  const showAll = () => go({ view: "all" });

  // ── folder summary (dates only; search is applied in the browser so the
  //    customer-name map stays complete for the transaction lists) ─────────
  const beginSummary = useLatestRequest();
  useEffect(() => {
    const isCurrent = beginSummary();
    setSummaryState((s) => (s === "missing" ? s : "loading"));
    Promise.resolve()
      .then(() => customerApi.billingHistory({ date_from: dateStart || undefined, date_to: dateEnd || undefined }))
      .then((data) => {
        if (!isCurrent()) return;
        setSummary(data && Array.isArray(data.items) ? data : { items: [], totals: null });
        setSummaryState("ready");
      })
      .catch((err) => {
        if (!isCurrent()) return;
        const code = err?.status;
        if (code == null || code === 404 || code === 405) setSummaryState("missing");
        else { setSummaryState("error"); setSummaryError(err?.message || "Could not load customer folders"); }
      });
  }, [beginSummary, dateStart, dateEnd, refreshKey]);

  const folders = summary?.items || [];
  const reportingCurrency = summary?.reporting_currency;
  const nameById = useMemo(() => new Map(folders.map((f) => [f.customer_id, f.name])), [folders]);
  const currentFolder = folderId ? folders.find((f) => f.customer_id === folderId) : null;

  const visibleFolders = useMemo(() => {
    const q = debouncedSearch.trim().toLowerCase();
    const list = q
      ? folders.filter((f) => [f.name, f.company_name, f.customer_code, f.email].some((v) => v && String(v).toLowerCase().includes(q)))
      : folders;
    return [...list].sort(FOLDER_SORTS[folderSort].fn);
  }, [folders, debouncedSearch, folderSort]);
  const folderPages = Math.max(1, Math.ceil(visibleFolders.length / FOLDERS_PER_PAGE));
  const safeFolderPage = Math.min(folderPage, folderPages);
  const pageFolders = visibleFolders.slice((safeFolderPage - 1) * FOLDERS_PER_PAGE, safeFolderPage * FOLDERS_PER_PAGE);

  // ── transactions (All transactions, or one folder) ─────────────────────
  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);
  const listParams = useCallback((page, perPage) => ({
    page,
    per_page: perPage,
    search_term: debouncedSearch || undefined,
    status: statusFilter || undefined,
    date_from: dateStart || undefined,
    date_to: dateEnd || undefined,
    customer_id: folderId || undefined,
  }), [debouncedSearch, statusFilter, dateStart, dateEnd, folderId]);

  const beginList = useLatestRequest();
  useEffect(() => {
    if (view === "folders") return;
    const isCurrent = beginList();
    setListLoading(true);
    setListError(null);
    (tab === "invoices" ? invoiceApi : paymentApi).list(listParams(safePage, ITEMS_PER_PAGE))
      .then((data) => {
        if (!isCurrent()) return;
        const items = data?.items || data?.data || (Array.isArray(data) ? data : []);
        setRows(Array.isArray(items) ? items : []);
        setTotal(data?.total ?? items.length ?? 0);
      })
      .catch((err) => {
        if (!isCurrent()) return;
        setRows([]); setTotal(0);
        setListError(err?.message || "Failed to load billing data");
      })
      .finally(() => { if (isCurrent()) setListLoading(false); });
  }, [beginList, view, tab, safePage, listParams, refreshKey]);

  useEffect(() => { if (currentPage > totalPages) setCurrentPage(totalPages); }, [currentPage, totalPages]);

  const refresh = () => setRefreshKey((k) => k + 1);
  const customerLabel = (r) => r.customer_name || nameById.get(r.customer_id) || (r.customer_id ? `Customer #${r.customer_id}` : "");

  const customerCell = (r) => {
    const label = customerLabel(r);
    if (!label) return "—";
    return r.customer_id && summaryState === "ready" ? (
      <button type="button" onClick={(e) => { e.stopPropagation(); openFolder(r.customer_id); }}
        className="inline-flex max-w-[220px] items-center gap-1.5 truncate rounded-md text-left text-slate-700 transition-colors hover:text-brand-600 hover:underline hover:underline-offset-2"
        title={`Open ${label}'s folder`}>
        <Folder size={13} className="shrink-0 text-slate-400" />
        <span className="truncate">{label}</span>
      </button>
    ) : <span className="text-slate-700">{label}</span>;
  };

  const invoiceColumns = [
    { key: "invoice_number", label: "Invoice", mobileRole: "title", render: (r) => <span className="font-medium text-slate-900 whitespace-nowrap">{r.invoice_number || `#${r.id}`}</span> },
    ...(view === "folder" ? [] : [{ key: "customer", label: "Customer", hasData: (r) => Boolean(customerLabel(r)), render: customerCell }]),
    { key: "issue_date", label: "Issued", hasData: (r) => Boolean(r.issue_date), render: (r) => <span className="whitespace-nowrap text-slate-500">{formatDisplayDate(r.issue_date)}</span> },
    { key: "due_date", label: "Due", hasData: (r) => Boolean(r.due_date), render: (r) => <span className="whitespace-nowrap text-slate-500">{r.due_date ? formatDisplayDate(r.due_date) : "—"}</span> },
    { key: "status", label: "Status", mobileRole: "badge", render: (r) => <StatusPill status={r.status} /> },
    { key: "amount", label: "Amount", numeric: true, mobileRole: "amount", render: (r) => <span className="font-semibold text-slate-900 whitespace-nowrap">{formatDisplayCurrency(r.total_amount ?? r.total ?? 0, r.currency)}</span> },
    { key: "balance_due", label: "Balance", numeric: true, hasData: (r) => Number(r.balance_due) > 0, render: (r) => <span className={`whitespace-nowrap ${Number(r.balance_due) > 0 ? "font-medium text-amber-600" : "text-slate-400"}`}>{Number(r.balance_due) > 0 ? formatDisplayCurrency(r.balance_due, r.currency) : "—"}</span> },
    { key: "paid_at", label: "Paid", hasData: (r) => Boolean(r.paid_at), render: (r) => <span className="whitespace-nowrap text-slate-500">{r.paid_at ? formatDisplayDate(r.paid_at) : "—"}</span> },
  ];
  const paymentColumns = [
    { key: "payment_number", label: "Receipt", mobileRole: "title", render: (r) => <span className="font-medium text-slate-900 whitespace-nowrap">{r.payment_number || `#${r.id}`}</span> },
    ...(view === "folder" ? [] : [{ key: "customer", label: "Customer", hasData: (r) => Boolean(customerLabel(r)), render: customerCell }]),
    { key: "payment_date", label: "Date", hasData: (r) => Boolean(r.payment_date || r.created_at), render: (r) => <span className="whitespace-nowrap text-slate-500">{formatDisplayDate(r.payment_date || r.created_at)}</span> },
    { key: "type", label: "Type", hasData: (r) => Boolean(r.gateway || r.payment_type), render: (r) => <span className="capitalize text-slate-600">{statusLabel(r.gateway || r.payment_type)}</span> },
    { key: "reference", label: "Reference", hasData: (r) => Boolean(r.transaction_id), render: (r) => <span className="font-mono text-xs text-slate-500">{r.transaction_id || "—"}</span> },
    { key: "status", label: "Status", mobileRole: "badge", render: (r) => <StatusPill status={r.status} /> },
    { key: "amount", label: "Amount", numeric: true, mobileRole: "amount", render: (r) => <span className="font-semibold text-slate-900 whitespace-nowrap">{formatDisplayCurrency(r.amount ?? 0, r.currency)}</span> },
  ];
  const columns = nonEmptyColumns(tab === "invoices" ? invoiceColumns : paymentColumns, rows);

  // ── export ─────────────────────────────────────────────────────────────
  const handleExport = async () => {
    if (view === "folders") {
      downloadCsv("billing-history-by-customer",
        ["Customer", "Company", "Code", "Invoices", "Payments", `Billed (${reportingCurrency || "base"})`, `Collected (${reportingCurrency || "base"})`, `Outstanding (${reportingCurrency || "base"})`, "Overdue invoices", "Last activity"],
        visibleFolders.map((f) => [f.name, f.company_name, f.customer_code, f.invoice_count, f.payment_count, f.billed, f.collected, f.outstanding, f.overdue_count, f.last_activity]));
      return;
    }
    setExporting(true);
    try {
      const data = await (tab === "invoices" ? invoiceApi : paymentApi).list(listParams(1, EXPORT_LIMIT));
      const items = data?.items || data?.data || (Array.isArray(data) ? data : []);
      const prefix = currentFolder ? `${currentFolder.name.replace(/[^\w-]+/g, "-")}-` : "";
      if (tab === "invoices") {
        downloadCsv(`${prefix}invoices`, ["Invoice", "Customer", "Issued", "Due", "Status", "Currency", "Amount", "Balance", "Paid"],
          items.map((r) => [r.invoice_number, customerLabel(r), r.issue_date, r.due_date, statusLabel(r.status), r.currency, r.total_amount, r.balance_due, r.paid_at]));
      } else {
        downloadCsv(`${prefix}payments`, ["Receipt", "Customer", "Date", "Type", "Reference", "Status", "Currency", "Amount"],
          items.map((r) => [r.payment_number, customerLabel(r), r.payment_date || r.created_at, statusLabel(r.gateway || r.payment_type), r.transaction_id, statusLabel(r.status), r.currency, r.amount]));
      }
    } catch (err) {
      setListError(err?.message || "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const money = (v) => formatDisplayCurrency(v || 0, reportingCurrency);
  const totals = summary?.totals;

  // ── render ─────────────────────────────────────────────────────────────
  const pctOf = (part, whole) => (Number(whole) > 0 ? Math.min(100, (Number(part) / Number(whole)) * 100) : 0);
  const chooseTab = (id) => { setTab(id); setStatusFilter(""); setCurrentPage(1); };

  const viewSwitch = summaryState !== "missing" && view !== "folder" && (
    <div role="tablist" aria-label="Billing history view" className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-1">
      {[{ id: "folders", label: "By customer", Icon: LayoutGrid, onClick: showFolders }, { id: "all", label: "All transactions", Icon: List, onClick: showAll }].map(({ id, label, Icon, onClick }) => (
        <button key={id} type="button" role="tab" aria-selected={view === id} onClick={onClick}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-all ${view === id ? "bg-white text-slate-900 shadow-sm ring-1 ring-slate-200" : "text-slate-500 hover:bg-white/60 hover:text-slate-800"}`}>
          <Icon size={15} /> {label}
        </button>
      ))}
    </div>
  );

  const toolbar = (
    <div className="border-b border-slate-100 bg-gradient-to-b from-slate-50/60 to-white p-6 max-sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-1 flex-wrap items-center gap-3 max-sm:basis-full">
          <div className="group/search relative max-w-md flex-1 max-sm:max-w-none max-sm:basis-full">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 transition-colors group-focus-within/search:text-brand-600" />
            <input type="text" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search billing history"
              placeholder={view === "folders" ? "Search customers by name, code or email…" : "Search by invoice, receipt or customer…"}
              className={`w-full py-2.5 pl-9 pr-8 ${inputCls}`} />
            {search && (
              <button onClick={() => setSearch("")} aria-label="Clear search" className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"><X size={14} /></button>
            )}
          </div>
          <button onClick={() => setShowFilters((s) => !s)} aria-label="Toggle filters" aria-pressed={showFilters} title="Filters"
            className={`${iconBtn} relative ${showFilters || statusFilter || dateStart || dateEnd ? "border-brand-200 bg-brand-50 text-brand-600 hover:bg-brand-100" : iconIdle}`}>
            <Filter size={18} />
            {(statusFilter || dateStart || dateEnd) && <span aria-hidden="true" className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-brand-600 ring-2 ring-white" />}
          </button>
          <button onClick={refresh} aria-label="Refresh" title="Refresh" className={`${iconBtn} ${iconIdle}`}>
            <RefreshCw size={18} className={listLoading && view !== "folders" ? "animate-spin" : ""} />
          </button>
          <button onClick={clearFilters} disabled={!hasActiveFilters}
            title={hasActiveFilters ? "Reset search, status and date filters" : "No filters applied"}
            className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-brand-600 transition-colors hover:bg-brand-50 hover:text-brand-700 disabled:cursor-not-allowed disabled:text-slate-400 disabled:hover:bg-transparent">
            <X size={14} /> Clear filters
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {viewSwitch}
          <button onClick={handleExport} disabled={exporting || (view === "folders" ? visibleFolders.length === 0 : rows.length === 0)}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-600 transition-all hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm disabled:cursor-not-allowed disabled:opacity-50">
            <Download size={16} /> {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </div>
      </div>

      {showFilters && (
        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4">
          {view !== "folders" && (
            <FullLabelSelect value={statusFilter} aria-label="Filter by status" onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }} className={inputCls}>
              <option value="">All statuses</option>
              {(tab === "invoices" ? INVOICE_STATUS_OPTIONS : PAYMENT_STATUS_OPTIONS).map((s) => <option key={s} value={s}>{statusLabel(s)}</option>)}
            </FullLabelSelect>
          )}
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-500">{view === "folders" ? "Activity" : tab === "invoices" ? "Issued" : "Paid"}</span>
            <DateInput compact value={dateStart} max={dateEnd || undefined} aria-label="Filter from date" onChange={(e) => { setDateStart(e.target.value); setCurrentPage(1); setFolderPage(1); }} className={inputCls} />
            <span className="text-sm text-slate-400">to</span>
            <DateInput compact value={dateEnd} min={dateStart || undefined} aria-label="Filter to date" onChange={(e) => { setDateEnd(e.target.value); setCurrentPage(1); setFolderPage(1); }} className={inputCls} />
          </span>
        </div>
      )}
    </div>
  );

  const tabs = (
    <div role="tablist" aria-label="Record type" className="flex border-b border-slate-100 px-2">
      {[{ id: "invoices", label: "Invoices", Icon: FileText, count: currentFolder?.invoice_count }, { id: "payments", label: "Payments", Icon: CreditCard, count: currentFolder?.payment_count }].map(({ id, label, Icon, count }) => (
        <button key={id} type="button" role="tab" aria-selected={tab === id}
          onClick={() => chooseTab(id)}
          className={`relative inline-flex items-center gap-2 px-4 py-3 text-sm font-medium transition-colors ${tab === id ? "text-brand-600 after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full after:bg-brand-600" : "text-slate-500 hover:text-slate-800"}`}>
          <Icon size={16} /> {label}
          {count != null && <span className={`rounded-full px-1.5 py-0.5 text-[11px] font-semibold tabular-nums ${tab === id ? "bg-brand-50 text-brand-700" : "bg-slate-100 text-slate-500"}`}>{count}</span>}
        </button>
      ))}
    </div>
  );

  const transactions = (
    <>
      {tabs}
      {listError && rows.length === 0 && !listLoading ? (
        <div className="flex flex-col items-center px-6 py-16 text-center">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-red-50 text-red-600"><AlertCircle size={24} /></div>
          <p className="font-semibold text-slate-800">Something went wrong</p>
          <p className="mt-1 max-w-md text-sm text-slate-500">{listError}</p>
          <button onClick={refresh} className="mt-4 inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-brand to-brand-hover px-4 py-2 text-sm font-medium text-white transition-shadow hover:shadow-lg"><RefreshCw size={16} /> Try Again</button>
        </div>
      ) : (
        <DataTable
          stickyHeader={false}
          loading={listLoading}
          loadingRows={6}
          data={rows}
          rowKey={(r) => r.id}
          onRowClick={(r) => navigate(tab === "invoices" ? `/billing/invoices/${r.id}` : `/billing/payments/${r.id}`)}
          emptyIcon={tab === "invoices" ? FileText : CreditCard}
          emptyTitle={tab === "invoices" ? "No invoices found" : "No payments found"}
          emptyMessage={hasActiveFilters
            ? `No ${tab} match your filters`
            : currentFolder ? `${currentFolder.name} has no ${tab} yet` : tab === "invoices" ? "No invoices have been created yet" : "No payments have been recorded yet"}
          emptyAction={hasActiveFilters ? <button onClick={clearFilters} className="mt-3 text-sm font-medium text-brand-600 hover:text-brand-700 hover:underline">Clear filters</button> : null}
          columns={columns}
        />
      )}
      <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
        {total} {total === 1 ? tab.replace(/s$/, "") : tab}
      </Pagination>
    </>
  );

  const folderGrid = (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-3 max-sm:px-4">
        <p className="text-sm text-slate-500">
          <span className="font-semibold text-slate-800">{visibleFolders.length}</span> customer {visibleFolders.length === 1 ? "folder" : "folders"}
        </p>
        <label className="flex items-center gap-2 text-sm text-slate-500">
          Sort
          <FullLabelSelect value={folderSort} onChange={(e) => setFolderSort(e.target.value)} aria-label="Sort folders" className={`${inputCls} py-1.5`}>
            {Object.entries(FOLDER_SORTS).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
          </FullLabelSelect>
        </label>
      </div>
      {summaryState === "loading" && !summary ? (
        <div aria-busy="true" aria-label="Loading folders" className="grid gap-4 p-6 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <div key={i} className="h-44 animate-pulse rounded-2xl bg-slate-100" />)}
        </div>
      ) : summaryState === "error" ? (
        <div className="flex flex-col items-center px-6 py-16 text-center">
          <AlertCircle size={32} className="mb-3 text-red-500" />
          <p className="font-semibold text-slate-800">Could not load customer folders</p>
          <p className="mt-1 text-sm text-slate-500">{summaryError}</p>
          <button onClick={refresh} className="mt-4 inline-flex items-center gap-2 rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50"><RefreshCw size={16} /> Try again</button>
        </div>
      ) : visibleFolders.length === 0 ? (
        <div className="flex flex-col items-center px-6 py-16 text-center">
          <span className="mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-50 to-indigo-50 ring-1 ring-brand-100"><Folder size={28} className="text-brand-500" /></span>
          <p className="font-semibold text-slate-700">{hasActiveFilters ? "No customers match your filters" : "No billing history yet"}</p>
          <p className="mt-1 max-w-sm text-sm text-slate-500">{hasActiveFilters ? "Try a different name or date range." : "A folder appears here for each customer as soon as they have an invoice or payment."}</p>
          {hasActiveFilters && <button onClick={clearFilters} className="mt-3 text-sm font-medium text-brand-600 hover:text-brand-700 hover:underline">Clear filters</button>}
        </div>
      ) : (
        <ul className="grid gap-4 p-6 max-sm:p-4 sm:grid-cols-2 xl:grid-cols-3">
          {pageFolders.map((f) => (
            <li key={f.customer_id}>
              <button type="button" onClick={() => openFolder(f.customer_id)} aria-label={`Open ${f.name} folder`}
                className="group relative flex h-full w-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-gradient-to-b from-white to-slate-50/40 p-5 text-left transition-all duration-200 hover:-translate-y-1 hover:border-brand-200 hover:shadow-xl hover:shadow-slate-200/70 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
                <span aria-hidden="true" className={`absolute inset-x-0 top-0 h-1 origin-left scale-x-0 transition-transform duration-300 group-hover:scale-x-100 ${f.overdue_count > 0 ? "bg-gradient-to-r from-rose-400 to-amber-400" : "bg-gradient-to-r from-brand to-indigo-400"}`} />
                <div className="flex items-start gap-3">
                  <span className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600 ring-1 ring-brand-100 transition-all duration-200 group-hover:scale-105 group-hover:bg-brand-600 group-hover:text-white group-hover:shadow-md group-hover:shadow-brand/30">
                    <Folder size={20} className="transition-opacity group-hover:opacity-0" aria-hidden="true" />
                    <FolderOpen size={20} className="absolute opacity-0 transition-opacity group-hover:opacity-100" aria-hidden="true" />
                    <span aria-hidden="true" className="absolute -bottom-1.5 -right-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-white px-1 text-[9px] font-bold text-slate-600 shadow-sm ring-1 ring-slate-200">{initials(f.name)}</span>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-semibold text-slate-900 transition-colors group-hover:text-brand-700">{f.name}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {[f.company_name, f.customer_code].filter(Boolean).join(" · ") || f.email || " "}
                    </span>
                  </span>
                  <ChevronRight size={18} className="mt-1 shrink-0 text-slate-300 transition-all group-hover:translate-x-0.5 group-hover:text-brand-500" aria-hidden="true" />
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="inline-flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 text-slate-600 ring-1 ring-slate-100"><FileText size={12} /> {f.invoice_count} {f.invoice_count === 1 ? "invoice" : "invoices"}</span>
                  <span className="inline-flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 text-slate-600 ring-1 ring-slate-100"><CreditCard size={12} /> {f.payment_count} {f.payment_count === 1 ? "payment" : "payments"}</span>
                  {f.overdue_count > 0 && <span className="inline-flex items-center gap-1 rounded-md bg-red-50 px-2 py-1 font-medium text-red-700 ring-1 ring-red-100"><AlertCircle size={12} /> {f.overdue_count} overdue</span>}
                  {f.overdue_count === 0 && f.outstanding <= 0 && f.invoice_count > 0 && <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-1 font-medium text-emerald-700 ring-1 ring-emerald-100"><BadgeCheck size={12} /> Paid up</span>}
                </div>
                {f.billed > 0 && (
                  <div className="mt-4" title={`${pctOf(f.collected, f.billed).toFixed(0)}% of billed collected`}>
                    <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                      <span className="h-full bg-emerald-500 transition-all duration-500" style={{ width: `${pctOf(f.collected, f.billed)}%` }} />
                      <span className="h-full bg-amber-400 transition-all duration-500" style={{ width: `${Math.min(100 - pctOf(f.collected, f.billed), pctOf(f.outstanding, f.billed))}%` }} />
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">{pctOf(f.collected, f.billed).toFixed(0)}% collected</p>
                  </div>
                )}
                <dl className="mt-3 grid grid-cols-3 gap-2 border-t border-slate-100 pt-3 text-xs">
                  <div className="min-w-0"><dt className="text-slate-400">Billed</dt><dd className="truncate font-semibold tabular-nums text-slate-900" title={money(f.billed)}>{money(f.billed)}</dd></div>
                  <div className="min-w-0"><dt className="text-slate-400">Collected</dt><dd className="truncate font-semibold tabular-nums text-emerald-700" title={money(f.collected)}>{money(f.collected)}</dd></div>
                  <div className="min-w-0"><dt className="text-slate-400">Outstanding</dt><dd className={`truncate font-semibold tabular-nums ${f.outstanding > 0 ? "text-amber-600" : "text-slate-400"}`} title={money(f.outstanding)}>{money(f.outstanding)}</dd></div>
                </dl>
                {f.last_activity && <p className="mt-3 flex items-center gap-1 text-[11px] text-slate-400"><Clock size={11} aria-hidden="true" /> Last activity {formatDisplayDate(f.last_activity)}</p>}
              </button>
            </li>
          ))}
        </ul>
      )}
      {visibleFolders.length > FOLDERS_PER_PAGE && (
        <Pagination page={safeFolderPage} totalPages={folderPages} onPageChange={setFolderPage}>
          {visibleFolders.length} folders
        </Pagination>
      )}
    </>
  );

  const folderHeader = (
    <div className="mb-4 space-y-4">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-sm">
        <button type="button" onClick={showFolders} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900">
          <ArrowLeft size={15} /> All customers
        </button>
        <ChevronRight size={14} className="text-slate-300" aria-hidden="true" />
        <span className="truncate font-semibold text-slate-800" aria-current="page">{currentFolder?.name || `Customer #${folderId}`}</span>
      </nav>
      <div className="relative flex flex-wrap items-center gap-4 overflow-hidden rounded-2xl border border-slate-200 bg-gradient-to-r from-white via-white to-brand-50/60 p-5 shadow-sm">
        <span aria-hidden="true" className="pointer-events-none absolute -right-10 -top-10 h-32 w-32 rounded-full bg-brand-100/60 blur-2xl" />
        <span aria-hidden="true" className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand to-brand-hover text-sm font-bold text-white shadow-sm">
          {initials(currentFolder?.name)}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-lg font-semibold text-slate-900">{currentFolder?.name || `Customer #${folderId}`}</h2>
          <p className="truncate text-sm text-slate-500">{[currentFolder?.company_name, currentFolder?.customer_code, currentFolder?.email].filter(Boolean).join(" · ")}</p>
        </div>
        <Link to={`/billing/customers/${folderId}`} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-sm font-medium text-slate-600 transition-all hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm">
          Customer profile <ExternalLink size={14} />
        </Link>
      </div>
      {currentFolder && (
        <KpiGrid count={4} label="Folder totals">
          <KpiCard label="Billed" value={money(currentFolder.billed)} icon={FileText} tone="violet"
            hint={`${currentFolder.invoice_count} ${currentFolder.invoice_count === 1 ? "invoice" : "invoices"}`}
            onClick={() => chooseTab("invoices")} active={tab === "invoices" && !statusFilter} tooltip="Shows this customer's invoices" />
          <KpiCard label="Collected" value={money(currentFolder.collected)} icon={CreditCard} tone="emerald"
            progress={pctOf(currentFolder.collected, currentFolder.billed)}
            hint={`${currentFolder.payment_count} ${currentFolder.payment_count === 1 ? "payment" : "payments"} · ${pctOf(currentFolder.collected, currentFolder.billed).toFixed(0)}% of billed`}
            onClick={() => chooseTab("payments")} active={tab === "payments"} tooltip="Shows this customer's payments" />
          <KpiCard label="Outstanding" value={money(currentFolder.outstanding)} icon={Wallet}
            tone={currentFolder.outstanding > 0 ? "amber" : "emerald"}
            progress={currentFolder.outstanding > 0 ? pctOf(currentFolder.outstanding, currentFolder.billed) : undefined}
            hint={currentFolder.outstanding > 0 ? `${pctOf(currentFolder.outstanding, currentFolder.billed).toFixed(0)}% of billed still open` : "Fully paid up"} />
          <KpiCard label="Overdue invoices" value={currentFolder.overdue_count} icon={AlertTriangle}
            tone={currentFolder.overdue_count > 0 ? "rose" : "slate"}
            hint={currentFolder.last_activity ? `Last activity ${formatDisplayDate(currentFolder.last_activity)}` : "No activity yet"}
            onClick={() => { setTab("invoices"); setStatusFilter("overdue"); setCurrentPage(1); }}
            active={tab === "invoices" && statusFilter === "overdue"} tooltip="Shows only overdue invoices" />
        </KpiGrid>
      )}
    </div>
  );

  return (
    <HRPage title="Billing History" subtitle="Invoices and payments, organized by customer">
      {view === "folder" ? folderHeader : summaryState === "loading" && !summary ? (
        <KpiGrid count={4} className="mb-4">{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
      ) : totals && summaryState === "ready" && (
        <KpiGrid count={4} className="mb-4" label="Billing totals">
          <KpiCard label="Customers" value={totals.customers} icon={Users} tone="indigo"
            hint={`${totals.invoices} invoices · ${totals.payments} payments`}
            onClick={() => { setFolderSort("recent"); showFolders(); }} active={view === "folders" && folderSort !== "outstanding"}
            tooltip="One folder per customer with billing activity" />
          <KpiCard label="Billed" value={money(totals.billed)} icon={DollarSign} tone="violet"
            hint="Excludes drafts and cancelled"
            onClick={() => showAll()} active={view === "all" && tab === "invoices"} tooltip="Lists every invoice" />
          <KpiCard label="Collected" value={money(totals.collected)} icon={CreditCard} tone="emerald"
            progress={pctOf(totals.collected, totals.billed)} hint={`${pctOf(totals.collected, totals.billed).toFixed(0)}% of billed collected`}
            onClick={() => { showAll(); setTab("payments"); }} active={view === "all" && tab === "payments"} tooltip="Lists every payment" />
          <KpiCard label="Outstanding" value={money(totals.outstanding)} icon={Wallet}
            tone={totals.outstanding > 0 ? "amber" : "emerald"}
            hint={`${folders.filter((f) => f.outstanding > 0).length} customers owe`}
            progress={totals.outstanding > 0 ? pctOf(totals.outstanding, totals.billed) : undefined}
            onClick={() => { setFolderSort("outstanding"); showFolders(); }} active={view === "folders" && folderSort === "outstanding"}
            tooltip="Shows folders with the largest balance first" />
        </KpiGrid>
      )}

      {summaryState === "missing" && !folderId && (
        <div role="status" className="mb-4 flex items-start gap-3 rounded-2xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
          <Info size={18} className="mt-0.5 shrink-0" />
          <p>Customer folders need the latest API server. Restart the backend to group billing history by customer; all transactions are shown below meanwhile.</p>
        </div>
      )}

      <div className="overflow-hidden rounded-3xl border border-slate-200 bg-white card-shadow transition-shadow hover:shadow-[0_8px_30px_rgba(15,23,42,0.06)]">
        {toolbar}
        {view === "folders" ? folderGrid : transactions}
      </div>
      {view === "folders" && folders.length > 0 && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-slate-400">
          <Users size={12} /> Amounts are converted to {reportingCurrency || "your base currency"}. Billed excludes drafts and cancelled invoices; collected counts cleared payments.
        </p>
      )}
    </HRPage>
  );
}
