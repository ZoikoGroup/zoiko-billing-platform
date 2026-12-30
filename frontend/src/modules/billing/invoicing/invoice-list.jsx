import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback, useRef } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Receipt, Filter, X, RefreshCw,
  AlertCircle, CheckCircle, Clock, Plus,
  Calendar, DollarSign, Send, Ban, Download, Trash2,
  Wallet, BarChart3
} from "lucide-react";
import { invoiceApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { formatDisplayDate, formatDisplayCurrency } from "../../../utils/billing-helpers";
import { useConfirmationDialog, PageSkeleton, ErrorState, StatusBadge as SharedStatusBadge, Pagination } from "../../../components/billing-shared";
import { toIso } from "../utils/DateRangeContext";
import { useTerminology } from "../utils/TerminologyContext";
import { PageHeader, Button, DataTable, SearchInput, Select } from "../../../components/billing-ui";
import { useDropUrlParam } from "../utils/useListUrlFilters";
import useColumnChoice, { ColumnPicker } from "../utils/useColumnChoice";
import { InvoiceCreditCell } from "./credit-note-ui";
import OnlinePaymentBanner from "../payments/OnlinePaymentBanner";
import EditorOnly, { IfMayOpen, mayEditBilling } from "../../../components/EditorOnly";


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
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  // Outcome of a bulk action: { tone: "success" | "error" | "info", text }.
  // The page-level `error` only renders while the list is empty, so a failed
  // bulk action used to show nothing at all (BUG-16).
  const [notice, setNotice] = useState(null);
  // Every invoice loaded so far: a selection can span pages.
  const seenInvoicesRef = useRef(new Map());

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
      (Array.isArray(items) ? items : []).forEach((inv) => seenInvoicesRef.current.set(inv.id, inv));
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
    { key: "customer_name", label: singular, sortable: true, mobileRole: "meta", render: (r) => <span className="wrap-anywhere">{r.customer_name || r.customer?.name || "—"}</span> },
    { key: "issue_date", label: "Invoice Date", sortable: true, optional: true, render: (r) => <span className="text-xs text-slate-500 whitespace-nowrap">{formatDisplayDate(r.issue_date, r.seller_country)}</span> },
    { key: "due_date", label: "Due Date", sortable: true, optional: true, render: (r) => <span className="text-xs text-slate-500 whitespace-nowrap">{formatDisplayDate(r.due_date, r.seller_country)}</span> },
    { key: "total_amount", label: "Total", sortable: true, align: "right", mobileRole: "amount", render: (r) => <span className="font-semibold text-slate-800 whitespace-nowrap">{formatDisplayCurrency(r.total || r.total_amount, "—", r.currency)}</span> },
    { key: "paid_amount", label: "Paid", align: "right", optional: true, render: (r) => <span className="text-sm text-emerald-700 whitespace-nowrap">{formatDisplayCurrency(r.fully_credited ? 0 : r.paid_amount, "—", r.currency)}</span> },
    { key: "balance_due", label: "Balance", align: "right", render: (r) => <span className={`text-sm whitespace-nowrap ${Number(r.balance_due) > 0 ? "font-semibold text-slate-900" : "text-slate-600"}`}>{formatDisplayCurrency(r.balance_due, "—", r.currency)}</span> },
    { key: "currency", label: "Currency", align: "center", optional: true, mobileRole: "hidden", render: (r) => <span className="text-xs font-medium text-slate-500 whitespace-nowrap">{r.currency}</span> },
    { key: "status", label: "Status", sortable: true, render: (r) => (
      <span className="inline-flex flex-wrap items-center gap-1">
        <StatusBadge status={r.fully_credited ? "credited" : r.status} />
        {isPastDueUnflagged(r) && (
          <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700" title="Past its due date; included in Overdue">Past due</span>
        )}
      </span>
    ) },
    { key: "credit", label: "Credit notes", mobileRole: "actions", render: (r) => <InvoiceCreditCell invoice={r} onCreate={() => navigate(`/billing/credit-notes?invoice_id=${r.id}`)} /> },
    { key: "updated_at", label: "Last Updated", optional: true, mobileRole: "hidden", render: (r) => <span className="text-xs text-slate-500">{r.updated_at ? formatDisplayDate(r.updated_at, r.seller_country) : "—"}</span> },
  ];

  const { visible, picker } = useColumnChoice("zoiko_invoice_columns", columns, ["issue_date", "due_date"]);

  const toggleSort = (field) => {
    setSortField(field);
    setSortDir((d) => (field === sortField ? (d === "asc" ? "desc" : "asc") : "asc"));
  };

  const countLabel = (n) => `${n} invoice${n === 1 ? "" : "s"}`;

  // Only drafts can be deleted: an issued (even cancelled) invoice number has
  // to stay on record. A mixed selection deletes its drafts and says what was
  // left alone, instead of the server refusing the whole batch.
  const handleBulkDelete = async () => {
    setNotice(null);
    const drafts = selectedInvoices.filter((id) => seenInvoicesRef.current.get(id)?.status === "draft");
    const kept = selectedInvoices.length - drafts.length;
    if (drafts.length === 0) {
      setNotice({
        tone: "info",
        text: `${kept === 1 ? "This invoice" : `These ${kept} invoices`} can't be deleted. Only drafts can be deleted, because issued and cancelled invoices must stay on record. To void an unpaid invoice, use Cancel.`,
      });
      return;
    }
    const names = drafts.slice(0, 5).map((id) => seenInvoicesRef.current.get(id)?.invoice_number || `#${id}`).join(", ");
    const more = drafts.length > 5 ? ` and ${drafts.length - 5} more` : "";
    const keptText = kept === 1 ? " 1 selected invoice is not a draft and will be kept." : ` ${kept} selected invoices are not drafts and will be kept.`;
    const ok = await confirm({
      title: drafts.length === 1 ? "Delete draft invoice" : `Delete ${drafts.length} draft invoices`,
      message: `Permanently delete ${names}${more}? This cannot be undone.${kept > 0 ? keptText : ""}`,
      confirmLabel: "Delete",
    });
    if (!ok) return;
    try {
      setRefreshing(true);
      await invoiceApi.bulkDelete(drafts);
      drafts.forEach((id) => seenInvoicesRef.current.delete(id));
      setRecentInvoices((cur) => cur.filter((inv) => !drafts.includes(inv.id)));
      setSelectedInvoices([]);
      const keptNote = kept > 0 ? ` ${countLabel(kept)} kept because ${kept === 1 ? "it isn't a draft" : "they aren't drafts"}.` : "";
      setNotice({ tone: "success", text: `${countLabel(drafts.length)} deleted.${keptNote}` });
      await fetchInvoices();
    } catch (err) {
      setNotice({ tone: "error", text: err?.detail || err?.message || "The selected invoices could not be deleted. Please try again." });
    } finally {
      setRefreshing(false);
    }
  };

  const runBulkInvoiceAction = async (action) => {
    if (selectedInvoices.length === 0) return;
    if (action === "delete") { await handleBulkDelete(); return; }
    setNotice(null);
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
      const results = await Promise.allSettled(calls);
      const failed = results.filter((r) => r.status === "rejected");
      const done = results.length - failed.length;
      const past = { finalize: "finalized", send: "sent", cancel: "cancelled" }[action] || "updated";
      if (failed.length === 0) {
        setNotice({ tone: "success", text: `${countLabel(done)} ${past}.` });
      } else {
        const reason = failed[0].reason?.detail || failed[0].reason?.message;
        setNotice({ tone: "error", text: `${done} of ${countLabel(results.length)} ${past}; ${failed.length} failed${reason ? `: ${reason}` : "."}` });
      }
      setSelectedInvoices([]);
      await fetchInvoices();
    } catch (err) {
      setNotice({ tone: "error", text: err?.detail || err?.message || "Bulk action failed" });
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
              <IfMayOpen href="/billing/invoices/dashboard"><Button variant="secondary" icon={BarChart3} onClick={() => navigate("/billing/invoices/dashboard")}>
                Dashboard
              </Button></IfMayOpen>
              <EditorOnly><Button variant="primary" icon={Plus} onClick={() => navigate("/billing/invoices/create")}>
                Create Invoice
              </Button></EditorOnly>
            </>
          }
        />

        <OnlinePaymentBanner />

        {recentInvoices.length > 0 && (
          <div className="rounded-3xl border border-slate-200 bg-white p-5 card-shadow">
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

      <div ref={tableSectionRef} className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden">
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
            <div className="flex items-center gap-3"><span className="text-xs font-medium text-slate-600">{countLabel(total)}</span><ColumnPicker {...picker} /></div>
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
                  <DateInput compact value={dateFrom} onChange={(e) => { setDateFrom(e.target.value); setCurrentPage(1); }}
                    className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30 focus:border-brand-300" aria-label="Date from" />
                  <span className="text-slate-500">to</span>
                  <DateInput compact value={dateTo} onChange={(e) => { setDateTo(e.target.value); setCurrentPage(1); }}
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
        <div className="p-3 sm:p-6">
          {notice && (
            <div role={notice.tone === "error" ? "alert" : "status"}
              className={`mb-4 flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm ${
                { success: "border-emerald-200 bg-emerald-50 text-emerald-800", error: "border-red-200 bg-red-50 text-red-700" }[notice.tone]
                || "border-amber-200 bg-amber-50 text-amber-800"}`}>
              <p className="flex-1">{notice.text}</p>
              <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss message" className="shrink-0 opacity-70 hover:opacity-100"><X size={16} /></button>
            </div>
          )}
          {ConfirmationDialog}
          <DataTable
            columns={visible}
            mobile="cards"
            minWidth={640}
            caption="Invoices"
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
              { label: "Delete", icon: Trash2, onClick: () => runBulkInvoiceAction("delete") },
            ].filter((a) => mayEditBilling() || a.label.startsWith("Export"))}
            emptyTitle="No invoices found"
            emptyMessage={search || statusFilter || currencyFilter || dateFrom || dateTo ? "Try adjusting your search or filters" : "No invoices yet"}
            emptyIcon={Receipt}
            emptyAction={!search && !statusFilter && !currencyFilter ? (
              <EditorOnly><Button variant="primary" icon={Plus} onClick={() => navigate("/billing/invoices/create")}>
                Create your first invoice
              </Button></EditorOnly>
            ) : undefined}
            striped
          />
        </div>
        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {countLabel(total)}
        </Pagination>
      </div>
      </div>
  );
}
