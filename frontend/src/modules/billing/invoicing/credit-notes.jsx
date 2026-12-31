import SmartReason from "../../../components/SmartReason";
import FullLabelSelect from "../../../components/FullLabelSelect";
import DateInput from "../../../components/DateInput";
import GovernedCreditNoteModal from "../tax/governed-credit-note";
import { ReasonMismatch, ReasonTemplates } from "./reason-help";
import { useState, useEffect, useCallback } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useListUrlFilters } from "../utils/useListUrlFilters";
import {
  Receipt, Filter, X, RefreshCw, Download,
  Plus, AlertCircle, CheckCircle, FileText, Ban, Send, Eye, Edit, Wallet,
} from "lucide-react";
import { creditNoteApi, customerApi, invoiceApi } from "../../../service/billingService";
import { formatDisplayDate, formatDisplayCurrency, extractArray } from "../../../utils/billing-helpers";
import { PageSkeleton, ErrorState, Pagination } from "../../../components/billing-shared";
import { useCurrency } from "../utils/CurrencyContext";
import { useTerminology } from "../utils/TerminologyContext";
import { useAuth } from "../../../context/AuthContext";
import useLatestRequest from "../utils/useLatestRequest";
import { PageHeader, Button, DataTable, OverflowMenu, SearchInput, Select, Modal } from "../../../components/billing-ui";
import ConfirmDialog from "../../../components/ConfirmDialog";
import ApplyCreditModal from "./apply-credit-modal";
import { CREDIT_STATUS_FILTERS, CreditStatusBadge, issuedDate, mayWorkOnCredits, noteHint, reasonHint } from "./credit-note-ui";

import { currencyStep } from "../../../utils/currency";
const ITEMS_PER_PAGE = 10;

const TYPE_OPTIONS = [
  { value: "full_credit", label: "Full Credit" },
  { value: "partial_credit", label: "Partial Credit" },
  { value: "item_credit", label: "Item Credit" },
  { value: "service_credit", label: "Service Credit" },
  { value: "pricing_adjustment", label: "Pricing Adjustment" },
  { value: "tax_adjustment", label: "Tax Adjustment" },
  { value: "goodwill", label: "Goodwill" },
  { value: "refund", label: "Refund (legacy)" },
  { value: "adjustment", label: "Adjustment (legacy)" },
  { value: "promotional", label: "Promotional (legacy)" },
  { value: "write_off", label: "Write Off (legacy)" },
  { value: "cancellation", label: "Cancellation (legacy)" },
];

const inputClass = "block w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30";

export default function CreditNotesPage() {
  const { singular, getLabel } = useTerminology();
  const { role } = useAuth();
  const worker = mayWorkOnCredits(role);          // the server refuses everyone else, so they get no button
  const navigate = useNavigate();
  const { baseCurrency } = useCurrency();
  const [searchParams, setSearchParams] = useSearchParams();

  const [creditNotes, setCreditNotes] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  // Status (and the KPI-link flags) live in the URL: dashboard links such as
  // ?status=active used to be ignored by this page entirely.
  const urlFilters = useListUrlFilters([...CREDIT_STATUS_FILTERS.map((o) => o.value), "issued", "partially_applied"]);
  const statusFilter = urlFilters.status;
  const setStatusFilter = urlFilters.setStatus;
  const [typeFilter, setTypeFilter] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [applying, setApplying] = useState(null);     // the credit note being applied
  const [asking, setAsking] = useState(null);         // { cn, action }: issue or void, confirmed first
  const [notice, setNotice] = useState(null);
  const [selectedCN, setSelectedCN] = useState(null);
  const [customers, setCustomers] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [outstanding, setOutstanding] = useState([]);     // [{ currency, amount }]: never added up across currencies

  const [createForm, setCreateForm] = useState({
    customer_id: "", invoice_id: "", credit_note_type: "full_credit",
    reason: "", customer_note: "", total_amount: "", tax_amount: "0", subtotal: "", discount_amount: "0",
    currency: "USD", issue_date: new Date().toISOString().split("T")[0],
  });
  const [editForm, setEditForm] = useState({ reason: "", customer_note: "", total_amount: "", tax_amount: "", subtotal: "", discount_amount: "" });
  const [saving, setSaving] = useState(false);
  const [actionLoading, setActionLoading] = useState(null);
  const [formError, setFormError] = useState(null);
  const [prefillNotice, setPrefillNotice] = useState("");
  const [governed, setGoverned] = useState(null);     // { invoice_id, tax_line }: the invoice's own flow, amounts read-only
  const [needsInvoice, setNeedsInvoice] = useState(null);   // why a credit without an invoice is not possible here

  const [sortField, setSortField] = useState("created_at");
  const [sortDir, setSortDir] = useState("desc");

  useEffect(() => {
    const timer = setTimeout(() => { setDebouncedSearch(search); setCurrentPage(1); }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchCreditNotes = useCallback(async () => {
    const isCurrent = beginRequest();
    try {
      setError(null);
      setRefreshing(true);
      const data = await creditNoteApi.list({
        page: safePage, per_page: ITEMS_PER_PAGE,
        search_term: debouncedSearch || undefined,
        status: statusFilter || undefined,
        credit_note_type: typeFilter || undefined,
        sort_by: sortField, sort_order: sortDir,
      });
      if (!isCurrent()) return;
      setCreditNotes(extractArray(data));
      setTotal(data.total || 0);
    } catch (err) {
      if (!isCurrent()) return;
      setError(err.message || "Failed to load credit notes");
      setCreditNotes([]); setTotal(0);
    } finally {
      if (isCurrent()) { setLoading(false); setRefreshing(false); }
    }
  }, [beginRequest, safePage, debouncedSearch, statusFilter, typeFilter, sortField, sortDir]);

  useEffect(() => { fetchCreditNotes(); }, [fetchCreditNotes]);
  useEffect(() => { if (currentPage > totalPages && totalPages > 0) setCurrentPage(totalPages); }, [totalPages, currentPage]);

  const fetchCustomers = useCallback(async () => {
    try { const data = await customerApi.list({ per_page: 100 }); setCustomers(extractArray(data)); }
    catch (e) { /* silent */ }
  }, []);

  const fetchInvoices = useCallback(async () => {
    try { const data = await invoiceApi.list({ per_page: 100, status: "sent,paid,partially_paid,overdue" }); setInvoices(extractArray(data)); }
    catch (e) { /* silent */ }
  }, []);

  const fetchOutstanding = useCallback(async () => {
    try { const data = await creditNoteApi.getOutstanding(); setOutstanding(data.by_currency || []); }
    catch (e) { /* silent */ }
  }, []);

  useEffect(() => {
    if (showCreateModal) { fetchCustomers(); fetchInvoices(); }
  }, [showCreateModal, fetchCustomers, fetchInvoices]);

  useEffect(() => {
    fetchOutstanding();
  }, [fetchOutstanding]);

  const applyInvoiceToCreateForm = useCallback((inv) => {
    if (!inv) return;
    const total = Number(inv.balance_due || inv.total_amount || inv.total || inv.amount || 0);
    const tax = Number(inv.tax_amount || 0);
    setCreateForm((p) => ({
      ...p,
      customer_id: inv.customer_id ? String(inv.customer_id) : p.customer_id,
      invoice_id: inv.id ? String(inv.id) : p.invoice_id,
      total_amount: total ? String(total) : p.total_amount,
      subtotal: total ? String(Math.max(0, total - tax)) : p.subtotal,
      tax_amount: String(tax || 0),
      currency: inv.currency || p.currency,
      reason: p.reason || `Credit for ${inv.invoice_number || `invoice #${inv.id}`}`,
    }));
  }, []);

  useEffect(() => {
    const invoiceId = searchParams.get("invoice_id");
    if (!invoiceId) {
      if (searchParams.get("create") === "1" && worker) { openCreateModal(); setSearchParams({}, { replace: true }); }
      return;
    }
    if (showCreateModal || governed) return;
    let cancelled = false;
    async function prefillFromInvoice() {
      try {
        const flow = await creditNoteApi.flow({ invoice_id: invoiceId });
        if (cancelled) return;
        if (flow.flow === "governed") {
          setGoverned(flow);
          setSearchParams({}, { replace: true });
          return;
        }
        const inv = await invoiceApi.get(invoiceId);
        if (cancelled) return;
        applyInvoiceToCreateForm(inv);
        setInvoices((prev) => prev.some((item) => item.id === inv.id) ? prev : [inv, ...prev]);
        if (inv.customer_id) {
          customerApi.get(inv.customer_id).then((customer) => {
            setCustomers((prev) => prev.some((item) => item.id === customer.id) ? prev : [customer, ...prev]);
          }).catch((err) => console.error("[CreditNotes] Failed to load customer:", err));
        }
        setPrefillNotice(`Preselected ${inv.invoice_number || `invoice #${inv.id}`} for this credit note.`);
        setFormError(null);
        setShowCreateModal(true);
        setSearchParams({}, { replace: true });
      } catch (err) {
        setError(err?.detail || err?.message || "Failed to prefill credit note from invoice");
      }
    }
    prefillFromInvoice();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, showCreateModal, governed, applyInvoiceToCreateForm, setSearchParams]);

  // Without an invoice the server says whether this customer's company can credit a typed amount at all.
  useEffect(() => {
    if (!showCreateModal || createForm.invoice_id) { setNeedsInvoice(null); return undefined; }
    let live = true;
    creditNoteApi.flow(createForm.customer_id ? { customer_id: createForm.customer_id } : {})
      .then((f) => { if (live) setNeedsInvoice(f?.flow === "needs_invoice" ? f.message : null); })
      .catch(() => { if (live) setNeedsInvoice(null); });        // the server still refuses it, with the same words
    return () => { live = false; };
  }, [showCreateModal, createForm.customer_id, createForm.invoice_id]);

  // Does this company print the reason (an Australian adjustment note)? Asked for the open form; unknown reads as "no".
  const formInvoice = showCreateModal ? createForm.invoice_id : showEditModal ? selectedCN?.invoice_id : null;
  const formCustomer = showCreateModal ? createForm.customer_id : showEditModal ? selectedCN?.customer_id : null;
  const [printsReason, setPrintsReason] = useState(false);
  useEffect(() => {
    setPrintsReason(false);
    if (!formInvoice && !formCustomer) return undefined;
    let live = true;
    creditNoteApi.flow(formInvoice ? { invoice_id: formInvoice } : { customer_id: formCustomer })
      .then((f) => { if (live) setPrintsReason(Boolean(f?.reason_is_printed)); }).catch(() => {});
    return () => { live = false; };
  }, [formInvoice, formCustomer]);
  const createPrints = printsReason && Number(createForm.tax_amount) > 0, editPrints = printsReason && Number(editForm.tax_amount) > 0;

  const chooseInvoice = async (invoiceId) => {
    const inv = invoices.find((item) => String(item.id) === invoiceId);
    if (inv?.governed_tax) {
      try {
        setGoverned(await creditNoteApi.flow({ invoice_id: inv.id }));
        setShowCreateModal(false);
      } catch (err) { setFormError(err?.detail || err?.message || "Couldn't open this invoice's credit note."); }
      return;
    }
    if (inv) applyInvoiceToCreateForm(inv);
    else setCreateForm((p) => ({ ...p, invoice_id: invoiceId }));
  };

  const handleRefresh = () => { setRefreshing(true); fetchCreditNotes(); fetchOutstanding(); };
  const toggleSort = (field) => { setSortField(field); setSortDir((d) => (field === sortField ? (d === "asc" ? "desc" : "asc") : "asc")); };

  const openCreateModal = () => {
    setCreateForm({
      customer_id: "", invoice_id: "", credit_note_type: "full_credit",
      reason: "", customer_note: "", total_amount: "", tax_amount: "0", subtotal: "", discount_amount: "0",
      currency: baseCurrency, issue_date: new Date().toISOString().split("T")[0],
    });
    setPrefillNotice("");
    setFormError(null); setShowCreateModal(true);
  };

  const openEditModal = (cn) => {
    setSelectedCN(cn);
    setEditForm({
      reason: cn.reason || "", customer_note: cn.customer_note || "", total_amount: String(cn.total_amount || ""),
      tax_amount: String(cn.tax_amount || "0"), subtotal: String(cn.subtotal || ""),
      discount_amount: String(cn.discount_amount || "0"),
    });
    setFormError(null); setShowEditModal(true);
  };

  const handleCreate = async () => {
    try {
      setSaving(true); setFormError(null);
      await creditNoteApi.create({
        customer_id: Number(createForm.customer_id),
        invoice_id: createForm.invoice_id ? Number(createForm.invoice_id) : undefined,
        credit_note_number: "auto",
        credit_note_type: createForm.credit_note_type,
        reason: createForm.reason || undefined,
        customer_note: createForm.customer_note.trim() || undefined,
        total_amount: Number(createForm.total_amount),
        tax_amount: Number(createForm.tax_amount || 0),
        subtotal: Number(createForm.subtotal || createForm.total_amount),
        discount_amount: Number(createForm.discount_amount || 0),
        currency: createForm.currency,
        issue_date: createForm.issue_date,
      });
      setShowCreateModal(false);
      fetchCreditNotes(); fetchOutstanding();
    } catch (err) {
      setFormError(err?.detail || err?.message || "Failed to create credit note");
    } finally { setSaving(false); }
  };

  const handleEdit = async () => {
    if (!selectedCN) return;
    try {
      setSaving(true); setFormError(null);
      await creditNoteApi.update(selectedCN.id, {
        reason: editForm.reason || undefined,
        customer_note: editForm.customer_note.trim(),
        total_amount: editForm.total_amount ? Number(editForm.total_amount) : undefined,
        tax_amount: editForm.tax_amount ? Number(editForm.tax_amount) : undefined,
        subtotal: editForm.subtotal ? Number(editForm.subtotal) : undefined,
        discount_amount: editForm.discount_amount ? Number(editForm.discount_amount) : undefined,
      });
      setShowEditModal(false);
      fetchCreditNotes();
    } catch (err) {
      setFormError(err?.detail || err?.message || "Failed to update credit note");
    } finally { setSaving(false); }
  };

  const handleAction = async (action, actionFn) => {
    if (actionLoading) return;
    setActionLoading(action); setNotice(null); setError(null);
    try { setNotice(await actionFn()); fetchCreditNotes(); fetchOutstanding(); }
    catch (err) { setError(err?.detail || err?.message || `The credit note could not be ${action === "void" ? "voided" : "issued"}.`); }
    finally { setActionLoading(null); }
  };

  const handleExportJSON = () => {
    const blob = new Blob([JSON.stringify(creditNotes, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = "credit-notes.json"; a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportCSV = () => {
    const headers = ["ID", "Number", "Type", "Status", `${singular} ID`, "Invoice ID", "Total", "Remaining", "Currency", "Issue Date", "Reason"];
    const rows = creditNotes.map((cn) => [cn.id, cn.credit_note_number, cn.credit_note_type, cn.status, cn.customer_id, cn.invoice_id || "", cn.total_amount, cn.remaining_amount, cn.currency, cn.issue_date, cn.reason || ""]);
    const csv = [headers.join(","), ...rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(","))].join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = url; a.download = "credit-notes.csv"; a.click();
    URL.revokeObjectURL(url);
  };

  // One next step per row (the row itself opens the note); everything else is in the menu.
  const renderActions = (cn) => {
    const unapplied = ["issued", "partially_applied"].includes(cn.status) && Number(cn.remaining_amount) > 0;
    const go = () => navigate(`/billing/credit-notes/${cn.id}`);
    const next = cn.status === "draft" && role === "finance_approver" ? { label: "Review", icon: Eye, onClick: go }
      : worker && cn.status === "approved" ? { label: cn.governed_tax ? "Issue and apply" : "Issue", icon: Send, onClick: () => setAsking({ cn, action: "issue" }) }
        : worker && unapplied ? { label: "Apply", icon: Wallet, onClick: () => setApplying(cn) } : null;
    const items = [
      { key: "view", label: "Open", icon: Eye, onClick: go },
      ...(worker && cn.status === "draft" && !cn.governed_tax ? [{ key: "edit", label: "Edit", icon: Edit, onClick: () => openEditModal(cn) }] : []),
      ...(worker && !["voided", "fully_applied"].includes(cn.status) ? [{ key: "void", label: "Void", icon: Ban, danger: true, onClick: () => setAsking({ cn, action: "void" }) }] : []),
    ];
    return (
      <div className="inline-flex items-center justify-end gap-2" onClick={(e) => e.stopPropagation()} role="presentation">
        {next && <Button size="sm" variant="secondary" className="whitespace-nowrap" icon={next.icon} disabled={Boolean(actionLoading)} aria-label={`${next.label} ${cn.credit_note_number}`} onClick={next.onClick}>{next.label}</Button>}
        <OverflowMenu label={`More actions for ${cn.credit_note_number}`} items={items} />
      </div>
    );
  };
  const link = "font-medium text-brand-700 underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40";
  const toInvoice = (id, number) => <Link to={`/billing/invoices/${id}`} onClick={(e) => e.stopPropagation()} className={`${link} inline-flex min-h-6 items-center max-md:min-h-11`}>{number}</Link>;

  const columns = [
    { key: "credit_note_number", label: "Number", sortable: true, render: (cn) => <><Link to={`/billing/credit-notes/${cn.id}`} onClick={(e) => e.stopPropagation()} className="whitespace-nowrap font-semibold text-slate-900 hover:underline">{cn.credit_note_number || "Credit note"}</Link>
      {/* On a tablet the invoice and customer sit under the number, so the status and the next step fit without scrolling. */}
      <span className="hidden text-xs text-slate-600 md:block xl:hidden">{[cn.invoice_number, cn.customer_name].filter(Boolean).join(" · ")}</span></> },
    { key: "invoice_number", label: "Invoice", hideBelow: "xl", render: (cn) => (cn.invoice_id ? toInvoice(cn.invoice_id, cn.invoice_number) : "—") },
    { key: "customer_name", label: singular, hideBelow: "xl", render: (cn) => <span className="wrap-anywhere">{cn.customer_name || "—"}</span> },
    { key: "total_amount", label: "Total", sortable: true, align: "right", mobileRole: "amount", render: (cn) => <span className="whitespace-nowrap font-semibold text-slate-900">{formatDisplayCurrency(cn.total_amount, "—", cn.currency)}</span> },
    { key: "status", label: "Status", sortable: true, render: (cn) => <CreditStatusBadge note={cn} /> },
    { key: "issued_at", label: "Issued date", hideBelow: "xl", render: (cn) => <span className="whitespace-nowrap">{issuedDate(cn)}</span> },
    { key: "applied_to", label: "Applied to", hideBelow: "xl", render: (cn) => (cn.applied_to?.length
      ? <span className="flex flex-col">{cn.applied_to.map((a, i) => <span key={i}>{toInvoice(a.invoice_id, a.invoice_number)}</span>)}</span>
      : ["issued", "partially_applied"].includes(cn.status) ? <span className="text-amber-800">Not applied yet</span> : "—") },
    { key: "actions", label: "Actions", mobileRole: "actions", align: "right", render: renderActions },
  ];

  const createWhy = needsInvoice ? "Choose an invoice first." : !createForm.customer_id ? `Choose a ${getLabel("singularLower")} first.` : !createForm.total_amount ? "Enter the total amount." : null;
  const hasActiveFilters = Boolean(search || statusFilter || typeFilter);

  if (loading) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes" }]}
          title="Credit Notes"
          description="Every credit note: where it is, and which invoice it was taken off"
          icon={Receipt}
        />
        <PageSkeleton rows={8} />
      </div>
    );
  }

  if (error && creditNotes.length === 0) {
    return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes" }]}
          title="Credit Notes"
          description="Every credit note: where it is, and which invoice it was taken off"
          icon={Receipt}
        />
        <div role="alert" aria-live="assertive"><ErrorState message={error} onRetry={handleRefresh} title="Something went wrong" /></div>
      </div>
    );
  }

  return (
      <div className="space-y-6">
        <PageHeader
          crumbs={[{ label: "Billing", href: "/billing" }, { label: "Credit Notes" }]}
          title="Credit Notes"
          description="Every credit note: where it is, and which invoice it was taken off"
          icon={Receipt}
          actions={
            <>
              {worker && <Button variant="primary" icon={Plus} onClick={openCreateModal}>Create credit note</Button>}
              <OverflowMenu label="Export" items={[{ label: "Export CSV", icon: FileText, onClick: handleExportCSV }, { label: "Export JSON", icon: Download, onClick: handleExportJSON }]} />
            </>
          }
        />

        {notice && (
          <div role="status" className="flex items-start gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"><CheckCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><p className="flex-1">{notice}</p>
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss message"><X size={16} /></button></div>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-3 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><p className="flex-1">{error}</p>
            <button type="button" onClick={() => setError(null)} aria-label="Dismiss error"><X size={16} /></button></div>
        )}

        <div className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden">
          <div className="p-4 sm:p-6 border-b border-slate-100">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
                <SearchInput
                  value={search}
                  onChange={setSearch}
                  debounceMs={0}
                  placeholder="Search credit notes..."
                  className="flex-1 max-w-md max-sm:basis-full max-sm:max-w-none"
                  aria-label="Search credit notes"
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
              <div className="flex flex-wrap items-center gap-2">
                {outstanding.length > 0 && <span className="text-xs font-semibold text-brand-700 bg-brand-50 border border-brand-100 rounded-lg px-3 py-1.5">
                  Not applied yet: {outstanding.map((o) => formatDisplayCurrency(o.amount, "—", o.currency)).join(" + ")}
                </span>}
                <span className="text-xs font-medium text-slate-500">{total} credit note{total === 1 ? "" : "s"}</span>
              </div>
            </div>

            <div role="group" aria-label="Filter by status" className="mt-4 flex flex-wrap gap-2">
              {[{ value: "", label: "All" }, ...CREDIT_STATUS_FILTERS].map((o) => (
                <button key={o.value || "all"} type="button" aria-pressed={statusFilter === o.value} onClick={() => { setStatusFilter(o.value); setCurrentPage(1); }}
                  className={`min-h-8 rounded-full px-3 text-xs font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 max-md:min-h-11 ${statusFilter === o.value ? "bg-brand text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"}`}>{o.label}</button>
              ))}
            </div>

            {showFilters && (
              <div className="mt-4 pt-4 border-t border-slate-100 space-y-3">
                <div className="flex flex-wrap items-center gap-3">
                  <Select
                    value={typeFilter}
                    onChange={(v) => { setTypeFilter(v); setCurrentPage(1); }}
                    options={TYPE_OPTIONS}
                    placeholder="All Types"
                    className="w-48"
                  />
                  {hasActiveFilters && (
                    <button onClick={() => { setSearch(""); setStatusFilter(""); setTypeFilter(""); setCurrentPage(1); }}
                      className="text-xs font-medium text-red-600 hover:text-red-700 flex items-center gap-1">
                      <X size={12} /> Clear all
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="p-3 sm:p-6">
            <DataTable
              mobile="cards"
              caption="Credit notes"
              columns={columns}
              data={creditNotes}
              rowKey={(row) => row.id}
              onRowClick={(row) => navigate(`/billing/credit-notes/${row.id}`)}
              sortKey={sortField}
              sortDir={sortDir}
              onSort={toggleSort}
              emptyTitle="No credit notes found"
              emptyMessage={hasActiveFilters ? "Try adjusting your search or filters" : "No credit notes yet"}
              emptyIcon={Receipt}
              emptyAction={!hasActiveFilters && worker ? (
                <Button variant="secondary" icon={Plus} onClick={openCreateModal}>
                  Create your first credit note
                </Button>
              ) : undefined}
              striped
            />
          </div>
          <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
            {total} credit note{total === 1 ? "" : "s"}
          </Pagination>
        </div>

        <Modal
          open={showCreateModal}
          onClose={() => setShowCreateModal(false)}
          title="Create credit note"
          icon={Receipt}
          footer={
            <>
              <span id="credit-create-why" data-testid="disabled-reason" className="mr-auto text-xs font-medium text-slate-700 max-sm:!min-h-0 max-sm:basis-full">{createWhy}</span>
              <Button variant="secondary" onClick={() => setShowCreateModal(false)}>Cancel</Button>
              <Button variant="primary" icon={Plus} loading={saving} disabled={Boolean(createWhy)} title={createWhy || undefined} aria-describedby="credit-create-why" onClick={handleCreate}>
                {saving ? "Working…" : "Submit for approval"}
              </Button>
            </>
          }
        >
          {formError && <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2"><AlertCircle className="h-4 w-4 flex-shrink-0" /> {formError}</div>}
          {prefillNotice && <div className="mb-4 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-700 flex items-center gap-2"><CheckCircle className="h-4 w-4 flex-shrink-0" /> {prefillNotice}</div>}
          <div className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">{singular} *</label>
              <FullLabelSelect aria-label={singular} value={createForm.customer_id} onChange={(e) => setCreateForm((p) => ({ ...p, customer_id: e.target.value }))} className={inputClass}>
                <option value="">Select {getLabel("singularLower")}</option>
                {customers.map((c) => <option key={c.id} value={c.id}>{c.display_name || c.company_name || c.name || c.customer_name || `#${c.id}`}</option>)}
              </FullLabelSelect>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">{needsInvoice ? "Invoice *" : "Invoice (optional)"}</label>
              <FullLabelSelect aria-label="Invoice" value={createForm.invoice_id} onChange={(e) => chooseInvoice(e.target.value)} className={inputClass}>
                <option value="">{needsInvoice ? "Choose an invoice" : "No invoice"}</option>
                {invoices.filter((inv) => !createForm.customer_id || String(inv.customer_id) === String(createForm.customer_id)).map((inv) => <option key={inv.id} value={inv.id}>{inv.invoice_number || `#${inv.id}`} — {formatDisplayCurrency(inv.total_amount || inv.total, "—", inv.currency)}</option>)}
              </FullLabelSelect>
              {createForm.invoice_id && <p className="mt-1 text-xs text-slate-500">{singular}, amount, tax, and currency are filled from the selected invoice.</p>}
              {needsInvoice && <p role="note" data-testid="needs-invoice" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">{needsInvoice}</p>}
            </div>
            {!needsInvoice && (<>
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Type *</label>
                <FullLabelSelect value={createForm.credit_note_type} onChange={(e) => setCreateForm((p) => ({ ...p, credit_note_type: e.target.value }))} className={inputClass}>
                  {TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </FullLabelSelect>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Issue Date *</label>
                <DateInput value={createForm.issue_date} onChange={(e) => setCreateForm((p) => ({ ...p, issue_date: e.target.value }))} className={inputClass} />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Total Amount *</label>
              <input type="number" min="0" step={currencyStep(createForm.currency)} value={createForm.total_amount} onChange={(e) => setCreateForm((p) => ({ ...p, total_amount: e.target.value }))} placeholder="0.00" className={inputClass} />
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Subtotal</label>
                <input type="number" min="0" step={currencyStep(createForm.currency)} value={createForm.subtotal} onChange={(e) => setCreateForm((p) => ({ ...p, subtotal: e.target.value }))} placeholder="0.00" className={inputClass} />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Discount</label>
                <input type="number" min="0" step={currencyStep(createForm.currency)} value={createForm.discount_amount} onChange={(e) => setCreateForm((p) => ({ ...p, discount_amount: e.target.value }))} placeholder="0.00" className={inputClass} />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Tax Amount</label>
                <input type="number" min="0" step={currencyStep(createForm.currency)} value={createForm.tax_amount} onChange={(e) => setCreateForm((p) => ({ ...p, tax_amount: e.target.value }))} placeholder="0.00" className={inputClass} />
              </div>
            </div>
            <p className="text-xs text-slate-500">If Subtotal, Discount, or Tax are set, Total Amount must equal Subtotal − Discount + Tax.</p>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">{createPrints ? "Reason" : "Reason (internal)"}</label>
              <textarea value={createForm.reason} onChange={(e) => setCreateForm((p) => ({ ...p, reason: e.target.value }))} rows={2} placeholder="Reason for credit note" className={inputClass} />
              <p className="mt-1 text-xs text-slate-600">{reasonHint(createPrints, createForm.customer_note)}</p>
              <ReasonTemplates country={printsReason ? "AU" : null} number={null} value={createForm.reason} onPick={(reason) => setCreateForm((p) => ({ ...p, reason }))} />
              <SmartReason ask={{ action: "request", type: "credit_note" }} value={createForm.reason} onPick={(reason) => setCreateForm((p) => ({ ...p, reason }))} />
              <ReasonMismatch reason={createForm.reason} full={createForm.credit_note_type === "full_credit"} />
            </div>
            <div>
              <label htmlFor="credit-new-note" className="block text-xs font-medium text-slate-600 mb-1">Note to customer (optional)</label>
              <textarea id="credit-new-note" value={createForm.customer_note} maxLength={1000} onChange={(e) => setCreateForm((p) => ({ ...p, customer_note: e.target.value }))} rows={2} className={inputClass} />
              <p className="mt-1 text-xs text-slate-600">{noteHint(createPrints)}</p>
            </div>
            </>)}
          </div>
        </Modal>

        {governed && (
          <GovernedCreditNoteModal open invoiceId={governed.invoice_id} taxLine={governed.tax_line} reasonPrinted={governed.reason_is_printed} country={governed.seller_country}
            onClose={() => setGoverned(null)} onCreated={() => { fetchCreditNotes(); fetchOutstanding(); }} />
        )}
        {asking && (
          <ConfirmDialog tone={asking.action === "void" ? "danger" : "primary"} busy={Boolean(actionLoading)} onClose={() => setAsking(null)}
            title={asking.action === "void" ? `Void ${asking.cn.credit_note_number}?` : asking.cn.governed_tax ? `Issue ${asking.cn.credit_note_number} and apply it to ${asking.cn.invoice_number}?` : `Issue ${asking.cn.credit_note_number}?`}
            message={asking.action === "void" ? "Nothing is credited, and this cannot be undone." : "It is sent to the customer and cannot be edited afterwards."}
            confirmLabel={asking.action === "void" ? "Void credit note" : asking.cn.governed_tax ? "Issue and apply" : "Issue credit note"}
            onConfirm={() => {
              const { cn, action } = asking;
              setAsking(null);
              handleAction(action, async () => {
                if (action === "void") { await creditNoteApi.void(cn.id, "Voided by user"); return `${cn.credit_note_number} was voided.`; }
                const out = await creditNoteApi.issue(cn.id, { apply: Boolean(cn.governed_tax) });
                return `${cn.credit_note_number} issued${cn.governed_tax ? ` and applied to ${cn.invoice_number}` : ""}.${out?.email_delivered ? ` Email sent to ${out.email_sent_to}.` : ""}`;
              });
            }} />
        )}
        {applying && (
          <ApplyCreditModal note={applying} onClose={() => setApplying(null)} onApplied={(inv, amount) => {
            setNotice(`${formatDisplayCurrency(amount, "—", applying.currency)} of ${applying.credit_note_number} applied to ${inv.invoice_number}.`);
            setApplying(null); fetchCreditNotes(); fetchOutstanding();
          }} />
        )}

        <Modal
          open={showEditModal}
          onClose={() => setShowEditModal(false)}
          title={selectedCN ? `Edit ${selectedCN.credit_note_number}` : "Edit Credit Note"}
          icon={Edit}
          footer={
            <>
              <Button variant="secondary" onClick={() => setShowEditModal(false)}>Cancel</Button>
              <Button variant="primary" icon={CheckCircle} loading={saving} onClick={handleEdit}>Save</Button>
            </>
          }
        >
          {formError && <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2"><AlertCircle className="h-4 w-4 flex-shrink-0" /> {formError}</div>}
          <div className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Total Amount</label>
              <input type="number" min="0" step={currencyStep(editForm.currency)} value={editForm.total_amount} onChange={(e) => setEditForm((p) => ({ ...p, total_amount: e.target.value }))} className={inputClass} />
            </div>
            <div className="grid grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Subtotal</label>
                <input type="number" min="0" step={currencyStep(editForm.currency)} value={editForm.subtotal} onChange={(e) => setEditForm((p) => ({ ...p, subtotal: e.target.value }))} className={inputClass} />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Discount</label>
                <input type="number" min="0" step={currencyStep(editForm.currency)} value={editForm.discount_amount} onChange={(e) => setEditForm((p) => ({ ...p, discount_amount: e.target.value }))} className={inputClass} />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Tax Amount</label>
                <input type="number" min="0" step={currencyStep(editForm.currency)} value={editForm.tax_amount} onChange={(e) => setEditForm((p) => ({ ...p, tax_amount: e.target.value }))} className={inputClass} />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">{editPrints ? "Reason" : "Reason (internal)"}</label>
              <textarea value={editForm.reason} onChange={(e) => setEditForm((p) => ({ ...p, reason: e.target.value }))} rows={2} className={inputClass} />
              <SmartReason ask={{ action: "request", type: "credit_note" }} value={editForm.reason} onPick={(reason) => setEditForm((p) => ({ ...p, reason }))} />
              <p className="mt-1 text-xs text-slate-600">{reasonHint(editPrints, editForm.customer_note)}</p>
            </div>
            <div>
              <label htmlFor="credit-edit-note" className="block text-xs font-medium text-slate-600 mb-1">Note to customer (optional)</label>
              <textarea id="credit-edit-note" value={editForm.customer_note} maxLength={1000} onChange={(e) => setEditForm((p) => ({ ...p, customer_note: e.target.value }))} rows={2} className={inputClass} />
              <p className="mt-1 text-xs text-slate-600">{noteHint(editPrints)}</p>
            </div>
          </div>
        </Modal>

      </div>
  );
}
