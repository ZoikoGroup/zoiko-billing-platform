import { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { Receipt, Search, Filter, X, RefreshCw,
  CheckCircle, XCircle, Clock, FileText, Loader2, Send } from "lucide-react"
import HRPage from "../../../components/HRPage";
import { DataTable, Button, Modal } from "../../../components/billing-ui";
import DecisionReasonDialog from "../../../components/DecisionReasonDialog";
import { creditNoteApi } from "../../../service/billingService";
import { formatDisplayDate, formatDisplayCurrency, extractArray } from "../../../utils/billing-helpers";
import useLatestRequest from "../utils/useLatestRequest";
import { sumInBaseCurrency } from "../../../utils/currency-conversion";
import { useCurrency } from "../utils/CurrencyContext";
import { ErrorState } from "../../../components/billing-shared";
import { useAuth } from "../../../context/AuthContext";

const ITEMS_PER_PAGE = 10;

const STATUS_OPTIONS = [
  { value: "", label: "All Statuses" },
  { value: "draft", label: "Draft" },
  { value: "approved", label: "Approved" },
  { value: "issued", label: "Issued" },
  { value: "partially_applied", label: "Partially Applied" },
  { value: "fully_applied", label: "Fully Applied" },
  { value: "voided", label: "Voided" },
];

const TYPE_OPTIONS = [
  { value: "", label: "All Types" },
  { value: "full_credit", label: "Full Credit" },
  { value: "partial_credit", label: "Partial Credit" },
  { value: "item_credit", label: "Item Credit" },
  { value: "service_credit", label: "Service Credit" },
  { value: "pricing_adjustment", label: "Pricing Adjustment" },
  { value: "tax_adjustment", label: "Tax Adjustment" },
  { value: "goodwill", label: "Goodwill" },
  { value: "refund", label: "Refund (legacy)" },
  { value: "write_off", label: "Write Off (legacy)" },
  { value: "adjustment", label: "Adjustment (legacy)" },
  { value: "promotional", label: "Promotional (legacy)" },
  { value: "cancellation", label: "Cancellation (legacy)" },
];

function getStatusStyle(status) {
  const map = {
    draft: "bg-slate-100 text-slate-600",
    approved: "bg-indigo-100 text-indigo-700",
    issued: "bg-blue-100 text-blue-700",
    partially_applied: "bg-amber-100 text-amber-700",
    fully_applied: "bg-emerald-100 text-emerald-700",
    voided: "bg-red-100 text-red-700",
  };
  return map[status] || "bg-slate-100 text-slate-600";
}

// Credit-note approval is Finance Approver only (P0-9: Super Admins no longer approve tenant finance actions) only -- maker-
// checker, enforced by the backend's get_current_finance_approver. Other
// roles are not offered an Approve button that would only 403.
const CAN_APPROVE_CREDIT_NOTE_ROLES = ["finance_approver"];

export default function CreditsPage() {
  const navigate = useNavigate();
  const { role } = useAuth();
  const canApprove = CAN_APPROVE_CREDIT_NOTE_ROLES.includes(role);
  const { baseCurrency } = useCurrency();

  const [credits, setCredits] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [showFilters, setShowFilters] = useState(false);

  const [currentPage, setCurrentPage] = useState(1);
  const [actionLoading, setActionLoading] = useState(null);
  const [approving, setApproving] = useState(null);   // the credit note whose approval asks for a reason
  const [voidModal, setVoidModal] = useState({ open: false, creditId: null, reason: "" });

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchCredits = useCallback(async (pageOverride) => {
    const isCurrent = beginRequest();
    try {
      setLoading(true);
      setError(null);
      const page = pageOverride ?? safePage;
      const params = { page, per_page: ITEMS_PER_PAGE };
      if (debouncedSearch) params.search_term = debouncedSearch;
      if (statusFilter) params.status = statusFilter;
      if (typeFilter) params.credit_note_type = typeFilter;
      const data = await creditNoteApi.list(params);
      if (!isCurrent()) return;
      const items = extractArray(data);
      setCredits(items);
      setTotal(data?.total || data?.total_count || items.length);
    } catch (err) {
      if (!isCurrent()) return;
      setError(err?.detail || err?.message || "Failed to load credits");
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [beginRequest, safePage, debouncedSearch, statusFilter, typeFilter]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    await fetchCredits();
    setRefreshing(false);
  }, [fetchCredits]);

  useEffect(() => { fetchCredits(); }, [fetchCredits]);

  const handleApprove = async (creditId, reason) => {
    setActionLoading(`approve-${creditId}`);
    try {
      await creditNoteApi.approve(creditId, reason);
      await fetchCredits();
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to approve credit note");
    } finally { setActionLoading(null); }
  };

  const handleIssue = async (creditId, apply) => {
    setActionLoading(`issue-${creditId}`);
    try {
      await creditNoteApi.issue(creditId, { apply });
      await fetchCredits();
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to issue credit note");
    } finally { setActionLoading(null); }
  };

  const handleVoid = async () => {
    if (!voidModal.creditId) return;
    setActionLoading("void");
    try {
      await creditNoteApi.void(voidModal.creditId, voidModal.reason || undefined);
      setVoidModal({ open: false, creditId: null, reason: "" });
      await fetchCredits();
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to void credit note");
    } finally { setActionLoading(null); }
  };

  // Available = the unapplied remainder of issued / partially applied notes
  // (drafts and approvals are not usable credit yet). MTD = issued this
  // calendar month by issue_date. All three cover the notes on this page.
  const monthStart = (() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`; })();
  const remainder = (c) => ({ ...c, amount: c.remaining_amount ?? c.total_amount, total_amount: c.remaining_amount ?? c.total_amount });
  const availableCredits = credits.filter((c) => c.status === "issued" || c.status === "partially_applied");
  const availableTotal = sumInBaseCurrency(availableCredits.map(remainder), baseCurrency).total;
  const thisMonth = (c) => String(c.issue_date || c.created_at || "").slice(0, 10) >= monthStart;
  const issuedMtd = credits.filter((c) => ["issued", "partially_applied", "fully_applied"].includes(c.status) && thisMonth(c));
  const issuedMtdTotal = sumInBaseCurrency(issuedMtd, baseCurrency).total;
  const appliedMtd = credits.filter((c) => (c.status === "partially_applied" || c.status === "fully_applied") && thisMonth(c));
  const appliedMtdTotal = sumInBaseCurrency(
    appliedMtd.map((c) => ({ ...c, amount: Number(c.total_amount || 0) - Number(c.remaining_amount || 0), total_amount: Number(c.total_amount || 0) - Number(c.remaining_amount || 0) })),
    baseCurrency,
  ).total;

  function clearFilters() {
    setSearch("");
    setStatusFilter("");
    setTypeFilter("");
    setCurrentPage(1);
  }

  const hasActiveFilters = debouncedSearch || statusFilter || typeFilter;

  return (
    <>
    <HRPage title="Credits" subtitle="Manage customer credits and credit notes">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
            <input type="text" placeholder="Search credits..." aria-label="Search credits" value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 w-64" />
          </div>
          <button onClick={() => setShowFilters(!showFilters)}
            className={`inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium rounded-lg border transition-colors ${
              showFilters || hasActiveFilters
                ? "border-brand-200 bg-brand-50 text-brand-700"
                : "border-slate-300 text-slate-600 hover:bg-slate-50"
            }`}>
            <Filter className="h-4 w-4" /> Filters {hasActiveFilters && <span className="w-2 h-2 rounded-full bg-brand-500" />}
          </button>
          {hasActiveFilters && (
            <button onClick={clearFilters}
              className="inline-flex items-center gap-1 px-3 py-2 text-sm font-medium text-slate-600 hover:text-slate-800">
              <X className="h-4 w-4" /> Clear
            </button>
          )}
        </div>
        <button onClick={refreshAll} disabled={refreshing}
          className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-slate-700 bg-slate-100 rounded-lg hover:bg-slate-200 disabled:opacity-50">
          <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>

      {showFilters && (
        <div className="mb-6 p-4 bg-white rounded-3xl border border-slate-200 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1.5">Status</label>
              <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }}
                className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1.5">Type</label>
              <select value={typeFilter} onChange={(e) => { setTypeFilter(e.target.value); setCurrentPage(1); }}
                className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                {TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
        <div className="kpi-card kpi-edge group p-5">
          <div className="mb-1 flex items-start justify-between gap-2">
            <p className="kpi-label text-xs font-semibold uppercase tracking-wider">Available Credits</p>
            <span className="kpi-icon"><Receipt size={18} /></span>
          </div>
          <p className="text-2xl font-bold text-slate-900">{formatDisplayCurrency(availableTotal, baseCurrency)}</p>
          <p className="text-xs text-slate-500 mt-1">{availableCredits.length} credit(s) on this page, unapplied remainder</p>
        </div>
        <div className="kpi-card kpi-edge group p-5">
          <div className="mb-1 flex items-start justify-between gap-2">
            <p className="kpi-label text-xs font-semibold uppercase tracking-wider">Issued (MTD)</p>
            <span className="kpi-icon"><CheckCircle size={18} /></span>
          </div>
          <p className="text-2xl font-bold text-blue-600">{formatDisplayCurrency(issuedMtdTotal, baseCurrency)}</p>
          <p className="text-xs text-slate-500 mt-1">{issuedMtd.length} credit(s)</p>
        </div>
        <div className="kpi-card kpi-edge group p-5">
          <div className="mb-1 flex items-start justify-between gap-2">
            <p className="kpi-label text-xs font-semibold uppercase tracking-wider">Applied (MTD)</p>
            <span className="kpi-icon"><Clock size={18} /></span>
          </div>
          <p className="text-2xl font-bold text-amber-600">{formatDisplayCurrency(appliedMtdTotal, baseCurrency)}</p>
          <p className="text-xs text-slate-500 mt-1">{appliedMtd.length} credit(s)</p>
        </div>
      </div>

      <div className="bg-white rounded-3xl border border-slate-200">
        {loading ? (
          <div className="flex items-center justify-center py-12">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600" />
          </div>
        ) : error ? (
          <ErrorState message={error} onRetry={() => fetchCredits()} />
        ) : credits.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <Receipt className="h-10 w-10 text-slate-300 mb-3" />
            <p className="text-sm font-medium text-slate-500 mb-1">No credits found</p>
            <p className="text-xs text-slate-500">{hasActiveFilters ? "Try adjusting your filters." : "No credit notes have been issued yet."}</p>
          </div>
        ) : (
          <DataTable
            stickyHeader={false}
            data={credits}
            rowKey={(c) => c.id}
            columns={[
              { key: "credit_note", label: "Credit Note", render: (c) => <span className="font-medium text-slate-900">{c.credit_note_number || `#${c.id}`}</span> },
              { key: "customer", label: "Customer", render: (c) => <span className="text-slate-600">{c.customer_name || `Customer #${c.customer_id}`}</span> },
              { key: "type", label: "Type", render: (c) => <><span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600">
                        {c.credit_note_type ? c.credit_note_type.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase()) : "—"}
                      </span></> },
              { key: "total", label: "Total", align: "right", render: (c) => <span className="font-medium text-slate-900">{formatDisplayCurrency(c.total_amount, c.currency)}</span> },
              { key: "remaining", label: "Remaining", align: "right", render: (c) => <span className="font-medium text-slate-900">{formatDisplayCurrency(c.remaining_amount || 0, c.currency)}</span> },
              { key: "status", label: "Status", render: (c) => <><span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${getStatusStyle(c.status)}`}>
                        {c.status === "issued" ? <CheckCircle size={10} /> : c.status === "voided" ? <XCircle size={10} /> : <Clock size={10} />}
                        {c.status ? c.status.charAt(0).toUpperCase() + c.status.slice(1) : "Unknown"}
                      </span></> },
              { key: "date", label: "Date", render: (c) => <span className="text-slate-500 whitespace-nowrap">{formatDisplayDate(c.issue_date || c.created_at)}</span> },
              { key: "actions", label: "Actions", mobileRole: "actions", render: (c) => <><div className="flex items-center gap-1">
                        <button onClick={() => navigate(`/billing/credit-notes/${c.id}`)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium text-brand-600 bg-brand-50 rounded-lg hover:bg-brand-100">
                          <FileText className="h-3.5 w-3.5" /> View
                        </button>
                        {c.status === "draft" && canApprove && (
                          <button onClick={() => setApproving(c)} disabled={!!actionLoading}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 disabled:opacity-50">
                            {actionLoading === `approve-${c.id}` ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCircle className="h-3 w-3" />} Approve
                          </button>
                        )}
                        {c.status === "approved" && (
                          <button onClick={() => handleIssue(c.id, Boolean(c.governed_tax))} disabled={!!actionLoading}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-emerald-700 bg-emerald-50 rounded-lg hover:bg-emerald-100 disabled:opacity-50">
                            {actionLoading === `issue-${c.id}` ? <Loader2 className="h-3 w-3 animate-spin" /> : <Send className="h-3 w-3" />} Issue
                          </button>
                        )}
                        {(c.status === "issued" || c.status === "partially_applied") && (
                          <button onClick={() => setVoidModal({ open: true, creditId: c.id, reason: "" })} disabled={!!actionLoading}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-red-700 bg-red-50 rounded-lg hover:bg-red-100 disabled:opacity-50">
                            <XCircle className="h-3 w-3" /> Void
                          </button>
                        )}
                      </div></> },
            ]}
          />
        )}

        {!loading && !error && totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100">
            <p className="text-xs text-slate-500">
              Showing {Math.min((safePage - 1) * ITEMS_PER_PAGE + 1, total)}–{Math.min(safePage * ITEMS_PER_PAGE, total)} of {total}
            </p>
            <div className="flex items-center gap-1">
              <button onClick={() => setCurrentPage((p) => Math.max(1, p - 1))} disabled={safePage <= 1}
                className="px-3 py-1.5 text-xs font-medium text-slate-600 bg-slate-100 rounded-lg hover:bg-slate-200 disabled:opacity-40">
                Previous
              </button>
              {Array.from({ length: Math.min(totalPages, 5) }, (_, i) => {
                const start = Math.max(1, Math.min(safePage - 2, totalPages - 4));
                const page = start + i;
                if (page > totalPages) return null;
                return (
                  <button key={page} onClick={() => setCurrentPage(page)}
                    className={`px-3 py-1.5 text-xs font-medium rounded-lg ${
                      page === safePage ? "bg-brand-600 text-white" : "text-slate-600 bg-slate-100 hover:bg-slate-200"
                    }`}>
                    {page}
                  </button>
                );
              })}
              <button onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))} disabled={safePage >= totalPages}
                className="px-3 py-1.5 text-xs font-medium text-slate-600 bg-slate-100 rounded-lg hover:bg-slate-200 disabled:opacity-40">
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </HRPage>
    {approving && (
      <DecisionReasonDialog title={`Approve ${approving.credit_note_number || "this credit note"}?`} confirmLabel="Approve"
        message="Approving confirms the amounts and tax have been checked. It can then be issued."
        onClose={() => setApproving(null)}
        onConfirm={(reason) => { const id = approving.id; setApproving(null); handleApprove(id, reason); }} />
    )}
    {voidModal.open && (
      <Modal
        open
        dense
        onClose={() => { if (actionLoading !== "void") setVoidModal({ open: false, creditId: null, reason: "" }); }}
        title="Void Credit Note"
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setVoidModal({ open: false, creditId: null, reason: "" })} disabled={actionLoading === "void"}>Cancel</Button>
            <Button variant="destructive" onClick={handleVoid} disabled={actionLoading === "void"}>
              {actionLoading === "void" ? <Loader2 className="h-4 w-4 animate-spin" /> : <XCircle className="h-4 w-4" />}
              Void
            </Button>
          </>
        }
      >
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Reason (optional)</label>
            <textarea value={voidModal.reason} onChange={(e) => setVoidModal((p) => ({ ...p, reason: e.target.value }))} rows={3}
              placeholder="Enter reason for voiding..."
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
      </Modal>
    )}
    </>
  );
}
