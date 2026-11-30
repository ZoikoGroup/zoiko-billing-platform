import { useState, useEffect, useCallback } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Users, Search, Filter, X, RefreshCw, Download,
  CheckCircle, AlertCircle, Clock, UserCheck, UserX, Plus, ArrowUpDown,
  FileText, Mail, Phone,
  Columns, Upload, Trash2 } from "lucide-react"
import HRPage from "../../../components/HRPage";
import { customerApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { isEntitlementLimitError } from "../../../service/api";
import CustomerImportWizard from "./customer-import-wizard";
import { formatDisplayDate, formatDisplayCurrency } from "../../../utils/billing-helpers";
import { getCurrencySelectOptions, getCurrencyForCountry } from "../../../utils/currency";
import { useCurrency, getOrgBaseCurrency } from "../utils/CurrencyContext";
import { useTerminology } from "../utils/TerminologyContext";
import useLatestRequest from "../utils/useLatestRequest";
import { useConfirmationDialog, PageSkeleton, ErrorState, Pagination, StatusBadge as SharedStatusBadge } from "../../../components/billing-shared";
import CustomerFormDialog from "./customer-form-dialog";
import useMediaQuery, { BELOW_SM } from "../../../hooks/useMediaQuery";
import { useDropUrlParam } from "../utils/useListUrlFilters";
import ActiveUrlFilterChips from "../utils/ActiveUrlFilterChips";

const ITEMS_PER_PAGE = 15;

const STATUS_OPTIONS = [
  { value: "active", label: "Active", color: "bg-emerald-100 text-emerald-700" },
  { value: "inactive", label: "Inactive", color: "bg-slate-100 text-slate-700" },
  { value: "suspended", label: "Suspended", color: "bg-amber-100 text-amber-700" },
  { value: "closed", label: "Closed", color: "bg-red-100 text-red-700" },
];

const STATUS_ICONS = { active: CheckCircle, suspended: AlertCircle, inactive: Clock, closed: Clock };

const PAYMENT_TERMS_OPTIONS = [
  { value: "", label: "All Terms" },
  { value: "due_on_receipt", label: "Due on Receipt" },
  { value: "net_7", label: "Net 7" },
  { value: "net_10", label: "Net 10" },
  { value: "net_15", label: "Net 15" },
  { value: "net_30", label: "Net 30" },
  { value: "net_45", label: "Net 45" },
  { value: "net_60", label: "Net 60" },
  { value: "net_90", label: "Net 90" },
];

// Tax identifiers a customer can carry; "Require Tax ID" is met by any one.
const TAX_ID_FIELDS = ["gst_number", "vat_number", "pan", "tin", "tax_id"];

const PAYMENT_TERMS_CREDIT_DAYS = {
  due_on_receipt: 0, net_7: 7, net_10: 10, net_15: 15, net_30: 30, net_45: 45, net_60: 60, net_90: 90,
};

const CUSTOMER_TYPES = [
  { value: "", label: "All Types" },
  { value: "business", label: "Business" },
  { value: "individual", label: "Individual" },
  { value: "non_profit", label: "Non-Profit" },
  { value: "government", label: "Government" },
];

const ALL_COLUMNS = [
  { key: "name", label: "Name", default: true },
  { key: "contact", label: "Contact", default: true },
  { key: "company", label: "Company", default: true },
  { key: "status", label: "Status", default: true },
  { key: "customer_type", label: "Type", default: false },
  { key: "currency", label: "Currency", default: false },
  { key: "payment_terms", label: "Payment Terms", default: false },
  { key: "credit_limit", label: "Credit Limit", default: false },
  { key: "outstanding", label: "Outstanding", default: false },
  { key: "revenue", label: "Revenue", default: false },
  { key: "created_at", label: "Created", default: true },
];

/**
 * An empty create-customer form pre-filled with the org's Customer
 * Settings defaults (payment terms, credit limit, credit days) and base
 * currency. cfg is null until the billing configuration has loaded; the
 * server applies the same defaults to anything left blank.
 */
export function blankCustomer(cfg) {
  const extra = cfg?.customer_extra_settings || {};
  const terms = cfg?.default_payment_terms || "";
  const days = extra.default_credit_days ?? (terms in PAYMENT_TERMS_CREDIT_DAYS ? PAYMENT_TERMS_CREDIT_DAYS[terms] : "");
  return {
    company_name: "", display_name: "", legal_name: "", email: "", phone: "", website: "",
    customer_type: null, status: "active",
    gst_number: "", vat_number: "", pan: "", tin: "", tax_id: "",
    billing_address: "", shipping_address: "", billing_country: "", shipping_country: "",
    shipping_same_as_billing: false,
    currency: cfg ? (cfg.base_currency || cfg.default_currency || getOrgBaseCurrency()) : "",
    payment_terms: terms,
    credit_limit: cfg?.credit_limit != null && Number(cfg.credit_limit) > 0 ? String(cfg.credit_limit) : "",
    credit_days: days === "" || days == null ? "" : Number(days),
    price_list: "",
    notes: "",
  };
}

export default function CustomerListPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const { baseCurrency } = useCurrency();
  const { singular, plural, getLabel } = useTerminology();

  const [customers, setCustomers] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  // Seeded from ?status= so the FIRST request is already filtered (a KPI link
  // like ?status=active used to fire an unfiltered request first).
  const [statusFilter, setStatusFilter] = useState(() => searchParams.get("status") || "");
  const dropUrlParam = useDropUrlParam();
  // User-driven status changes supersede a ?status= deep link.
  const chooseStatus = (value) => { dropUrlParam("status"); setStatusFilter(value); };
  // ?over_credit_limit=1 (Customer Dashboard "Over Credit Limit" card): the
  // server applies the same rule as the KPI (incl. deactivated customers).
  const overCreditLimit = searchParams.get("over_credit_limit") === "1";
  const clearOverCreditLimit = () => { dropUrlParam("over_credit_limit"); setCurrentPage(1); };
  const [typeFilter, setTypeFilter] = useState("");
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [paymentTermsFilter, setPaymentTermsFilter] = useState("");
  const [industryFilter, setIndustryFilter] = useState("");
  const [creditLimitMin, setCreditLimitMin] = useState("");
  const [creditLimitMax, setCreditLimitMax] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [showColumnSelector, setShowColumnSelector] = useState(false);

  const [visibleColumns, setVisibleColumns] = useState(ALL_COLUMNS.filter((c) => c.default).map((c) => c.key));

  const [sortField, setSortField] = useState("company_name");
  const [sortDir, setSortDir] = useState("asc");
  const [currentPage, setCurrentPage] = useState(1);

  const [selectedIds, setSelectedIds] = useState(new Set());
  const [selectAll, setSelectAll] = useState(false);
  const isPhone = useMediaQuery(BELOW_SM);

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [editCustomer, setEditCustomer] = useState(null);
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState(null);
  const [limitError, setLimitError] = useState(null);

  const [bulkActionLoading, setBulkActionLoading] = useState(false);

  const [kpiData, setKpiData] = useState(null);
  const [orgConfig, setOrgConfig] = useState(null);
  // Customer Settings (BUG-13): default type for new customers and the
  // creation-time requirements, read from the organization's configuration.
  const defaultCustomerType = orgConfig?.default_customer_type || "business";
  const requireBillingAddress = Boolean(orgConfig?.require_billing_address ?? orgConfig?.customer_extra_settings?.require_billing_address);
  const requireTaxId = Boolean(orgConfig?.require_tax_id ?? orgConfig?.customer_extra_settings?.require_tax_id);

  const [newCustomer, setNewCustomer] = useState(() => blankCustomer(null));

  const fetchKPI = useCallback(() => {
    customerApi.getKPI().then(setKpiData).catch((err) => {
      console.error("[CustomerList] Failed to load KPI data:", err);
      setError(err?.detail || err?.message || "Failed to load KPI data");
    });
  }, []);

  useEffect(() => {
    fetchKPI();
    loadGlobalBillingConfig().then((cfg) => {
      setOrgConfig(cfg);
      const orgCurrency = cfg?.base_currency || cfg?.default_currency || getOrgBaseCurrency();
      // Apply the Customer Settings defaults to a still-untouched form.
      const defaults = blankCustomer(cfg);
      setNewCustomer((prev) => ({
        ...prev,
        currency: prev.currency || orgCurrency,
        payment_terms: prev.payment_terms || defaults.payment_terms,
        credit_limit: prev.credit_limit === "" ? defaults.credit_limit : prev.credit_limit,
        credit_days: prev.credit_days === "" ? defaults.credit_days : prev.credit_days,
      }));
    }).catch((err) => {
      console.error("[CustomerList] Failed to load config:", err);
      // Don't set main error state here, config is non-fatal for listing
    });
  }, [fetchKPI]);

  useEffect(() => {
    const requestedStatus = searchParams.get("status");
    if (requestedStatus) setStatusFilter(requestedStatus);
  }, [searchParams]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  const hasActiveFilters = statusFilter || typeFilter || currencyFilter || paymentTermsFilter || industryFilter || creditLimitMin || creditLimitMax || dateFrom || dateTo || overCreditLimit;

  const clearFilters = () => {
    // One URL update for both deep-link params (two setSearchParams calls in
    // the same tick would overwrite each other).
    if (searchParams.has("status") || searchParams.has("over_credit_limit")) {
      setSearchParams((prev) => { const next = new URLSearchParams(prev); next.delete("status"); next.delete("over_credit_limit"); return next; }, { replace: true });
    }
    setStatusFilter(""); setTypeFilter(""); setCurrencyFilter(""); setPaymentTermsFilter("");
    setIndustryFilter(""); setCreditLimitMin(""); setCreditLimitMax("");
    setDateFrom(""); setDateTo(""); setCurrentPage(1);
  };

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchCustomers = useCallback(async () => {
    const isCurrent = beginRequest();
    try {
      setError(null);
      setRefreshing(true);

      const params = {
        page: safePage,
        per_page: ITEMS_PER_PAGE,
        search_term: debouncedSearch || undefined,
        status: statusFilter || undefined,
        // The Customers page lists All by default (inactive and suspended
        // included); pickers elsewhere keep the API's active-only default.
        include_inactive: true,
        customer_type: typeFilter || undefined,
        currency: currencyFilter || undefined,
        payment_terms: paymentTermsFilter || undefined,
        industry: industryFilter || undefined,
        credit_limit_min: creditLimitMin || undefined,
        credit_limit_max: creditLimitMax || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        over_credit_limit: overCreditLimit || undefined,
        sort_by: sortField,
        sort_order: sortDir,
      };

      const data = await customerApi.list(params);
      if (!isCurrent()) return;
      const items = data.items || data.data || data || [];
      setCustomers(Array.isArray(items) ? items : []);
      setTotal(data.total || items.length || 0);
      setSelectedIds(new Set());
      setSelectAll(false);
    } catch (err) {
      if (!isCurrent()) return;
      setError(err.message || "Failed to load customers");
      setCustomers([]);
      setTotal(0);
    } finally {
      if (isCurrent()) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [beginRequest, safePage, debouncedSearch, statusFilter, typeFilter, currencyFilter, paymentTermsFilter, industryFilter, creditLimitMin, creditLimitMax, dateFrom, dateTo, overCreditLimit, sortField, sortDir]);

  useEffect(() => { fetchCustomers(); }, [fetchCustomers]);

  useEffect(() => {
    if (currentPage > totalPages && totalPages > 0) setCurrentPage(totalPages);
  }, [totalPages, currentPage]);

  const handleRefresh = () => { setRefreshing(true); fetchCustomers(); };

  const handleSort = (field) => {
    if (sortField === field) { setSortDir((d) => (d === "asc" ? "desc" : "asc")); }
    else { setSortField(field); setSortDir("asc"); }
    setCurrentPage(1);
  };

  const handleSelectAll = (checked) => {
    if (checked) setSelectedIds(new Set(customers.map((c) => c.id)));
    else setSelectedIds(new Set());
    setSelectAll(checked);
  };

  const handleSelectOne = (id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      setSelectAll(next.size === customers.length && customers.length > 0);
      return next;
    });
  };

  const handleBulkAction = async (action) => {
    if (selectedIds.size === 0) return;
    setBulkActionLoading(true);
    try {
      const ids = Array.from(selectedIds);
      const results = await Promise.allSettled(ids.map((id) => {
        if (action === "activate") return customerApi.activate(id);
        if (action === "deactivate") return customerApi.deactivate(id);
        if (action === "suspend") return customerApi.suspend(id);
        return Promise.resolve();
      }));
      setSelectedIds(new Set());
      setSelectAll(false);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      setError(err.message || "Bulk action failed");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    const ok = await confirm({
      title: `Delete selected ${plural.toLowerCase()}`,
      message: `Delete ${selectedIds.size} selected ${selectedIds.size === 1 ? singular.toLowerCase() : plural.toLowerCase()}? This cannot be undone.`,
      confirmLabel: "Delete",
    });
    if (!ok) return;
    setBulkActionLoading(true);
    try {
      await customerApi.bulkDelete(Array.from(selectedIds));
      setSelectedIds(new Set());
      setSelectAll(false);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      setError(err.message || "Bulk delete failed");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleExport = async (format) => {
    try {
      const allData = await customerApi.exportData(format);
      const items = allData.items || allData.data || allData || [];
      const rows = Array.isArray(items) ? items : [];

      if (format === "json") {
        const blob = new Blob([JSON.stringify(rows, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `customers-${new Date().toISOString().split("T")[0]}.json`;
        a.click();
        URL.revokeObjectURL(url);
      } else {
        const headers = ["Name", "Email", "Phone", "Company", "Type", "Status", "Currency", "Payment Terms", "Credit Limit", "Created"];
        const csv = [headers.join(","), ...rows.map((r) => [
          `"${(r.display_name || r.company_name || "").replace(/"/g, '""')}"`,
          r.email || "", r.phone || "", r.company_name || "", r.customer_type || "",
          r.status || "", r.currency || "", r.payment_terms || "", r.credit_limit || "", r.created_at || ""
        ].join(","))].join("\n");
        const blob = new Blob([csv], { type: "text/csv" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `customers-${new Date().toISOString().split("T")[0]}.csv`;
        a.click();
        URL.revokeObjectURL(url);
      }
    } catch (err) {
      setError(err.message || "Export failed");
    }
  };

  // Customer Settings -> Require Billing Address / Require Tax ID. Returns an
  // error message, or null when the form satisfies the org's rules. Read from
  // the dedicated BillingConfiguration columns first, falling back to the
  // legacy customer_extra_settings blob (mirrors the server's enforcement).
  const requiredFieldError = (c, { isEdit = false } = {}) => {
    const prefs = {
      ...(orgConfig?.customer_extra_settings || {}),
      require_billing_address: orgConfig?.require_billing_address ?? orgConfig?.customer_extra_settings?.require_billing_address,
      require_tax_id: orgConfig?.require_tax_id ?? orgConfig?.customer_extra_settings?.require_tax_id,
    };
    const blank = (v) => !String(v ?? "").trim();
    if (prefs.require_billing_address && blank(c.billing_address)) return "Billing address is required by your Customer Settings.";
    if (prefs.require_tax_id && ["tax_id", "gst_number", "vat_number", "pan", "tin"].every((f) => blank(c[f]))) {
      return "Tax ID is required by your Customer Settings. Enter a Tax ID, GST, VAT, PAN or TIN.";
    }
    return null;
  };

  const handleCreate = async () => {
    setFormLoading(true);
    setFormError(null);
    setLimitError(null);
    if (!newCustomer.company_name?.trim()) { setFormError("Company name is required"); setFormLoading(false); return; }
    if (!newCustomer.email?.trim()) { setFormError("Email is required"); setFormLoading(false); return; }
    const emailRe = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRe.test(newCustomer.email.trim())) { setFormError("Please enter a valid email address"); setFormLoading(false); return; }
    // Customer Settings requirements (also enforced by the server on create).
    if (requireBillingAddress && !newCustomer.billing_address?.trim()) {
      setFormError("Billing address is required for new customers (Customer Settings)."); setFormLoading(false); return;
    }
    if (requireTaxId && !TAX_ID_FIELDS.some((f) => String(newCustomer[f] || "").trim())) {
      setFormError(newCustomer.billing_country
        ? "A tax ID is required for new customers (Customer Settings)."
        : "A tax ID is required for new customers (Customer Settings). Choose a billing country to show its tax ID fields.");
      setFormLoading(false); return;
    }
    try {
      const payload = {
        ...newCustomer,
        // Left out, the server assigns the next number from Customer Settings
        // (prefix + format); a hardcoded type is not sent either, so the
        // organization's Default Customer Type applies.
        customer_code: newCustomer.customer_code?.trim() || undefined,
        customer_type: newCustomer.customer_type || defaultCustomerType,
        display_name: newCustomer.display_name?.trim() || newCustomer.company_name.trim(),
        credit_days: newCustomer.credit_days === "" || newCustomer.credit_days == null ? PAYMENT_TERMS_CREDIT_DAYS[newCustomer.payment_terms] : Math.max(0, parseInt(newCustomer.credit_days, 10) || 0),
        credit_limit: newCustomer.credit_limit === "" || newCustomer.credit_limit == null ? undefined : Math.max(0, parseFloat(newCustomer.credit_limit) || 0),
      };
      if (payload.credit_limit === undefined) delete payload.credit_limit;
      if (payload.customer_code === undefined) delete payload.customer_code;
      // Blank -> the server applies the Customer Settings default terms.
      if (!payload.payment_terms) delete payload.payment_terms;
      if (payload.credit_days === undefined) delete payload.credit_days;
      delete payload.shipping_same_as_billing;
      await customerApi.create(payload);
      setShowCreateModal(false);
      setNewCustomer(blankCustomer(orgConfig));
      setCurrentPage(1);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      // Form data is deliberately left in place (no clearForm()/setShowCreateModal(false)
      // here) so the user doesn't lose what they typed while resolving the limit.
      if (isEntitlementLimitError(err)) {
        setLimitError(err);
      } else {
        setFormError(err.message || "Failed to create customer");
      }
    } finally {
      setFormLoading(false);
    }
  };

  const handleUpdate = async () => {
    if (!editCustomer) return;
    setFormLoading(true);
    setFormError(null);
    if (!editCustomer.company_name?.trim()) { setFormError("Company name is required"); setFormLoading(false); return; }
    const missingRequired = requiredFieldError(editCustomer, { isEdit: true });
    if (missingRequired) { setFormError(missingRequired); setFormLoading(false); return; }
    try {
      const payload = { ...editCustomer };
      payload.display_name = editCustomer.display_name?.trim() || editCustomer.company_name.trim();
      payload.credit_days = editCustomer.credit_days === "" || editCustomer.credit_days == null ? undefined : Math.max(0, parseInt(editCustomer.credit_days, 10) || 0);
      payload.credit_limit = editCustomer.credit_limit === "" || editCustomer.credit_limit == null ? undefined : Math.max(0, parseFloat(editCustomer.credit_limit) || 0);
      if (payload.credit_days === undefined) delete payload.credit_days;
      if (payload.credit_limit === undefined) delete payload.credit_limit;
      await customerApi.update(editCustomer.id, payload);
      setShowEditModal(false);
      setEditCustomer(null);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      setFormError(err.message || "Failed to update customer");
    } finally {
      setFormLoading(false);
    }
  };

  const handleImportImported = useCallback(() => {
    setShowImportModal(false);
    fetchCustomers();
    fetchKPI();
  }, [fetchCustomers, fetchKPI]);

  const SortHeader = ({ field, label }) => (
    <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider cursor-pointer select-none hover:text-slate-700 ${!visibleColumns.includes(field) ? "hidden" : ""}`} onClick={() => handleSort(field)}>
      <div className="flex items-center gap-1">{label}<ArrowUpDown size={12} className={`${sortField === field ? "text-brand-600" : "text-slate-300"}`} /></div>
    </th>
  );

  const clearForm = () => setNewCustomer(blankCustomer(orgConfig));

  // Billing-country change: offer to switch currency to the country's
  // currency (create also keeps a "same as billing" shipping country in sync).
  // Moved out of the old inline JSX unchanged.
  const handleCreateBillingCountry = (e) => {
    const country = e.target.value;
    const curInfo = getCurrencyForCountry(country);
    const newCurrency = curInfo ? curInfo.code : newCustomer.currency;

    const updateCountry = (confirmCurrencyUpdate) => {
      setNewCustomer((p) => ({
        ...p,
        billing_country: country,
        shipping_country: p.shipping_same_as_billing ? country : p.shipping_country,
        currency: confirmCurrencyUpdate ? newCurrency : p.currency
      }));
    };

    if (newCustomer.currency && newCustomer.currency !== newCurrency && newCurrency) {
      if (window.confirm(`Update currency to ${newCurrency} based on selected country?`)) {
        updateCountry(true);
      } else {
        updateCountry(false);
      }
    } else {
      updateCountry(true);
    }
  };

  const handleEditBillingCountry = (e) => {
    const country = e.target.value;
    const curInfo = getCurrencyForCountry(country);
    const newCurrency = curInfo ? curInfo.code : editCustomer.currency;

    const updateCountry = (confirmCurrencyUpdate) => {
      setEditCustomer((p) => ({
        ...p,
        billing_country: country,
        currency: confirmCurrencyUpdate ? newCurrency : p.currency
      }));
    };

    if (editCustomer.currency && editCustomer.currency !== newCurrency && newCurrency) {
      if (window.confirm(`Update currency to ${newCurrency} based on selected country?`)) {
        updateCountry(true);
      } else {
        updateCountry(false);
      }
    } else {
      updateCountry(true);
    }
  };

  const formDialogProps = {
    confirm,
    loading: formLoading,
    singular,
    plural,
    defaultCustomerType,
    requireBillingAddress,
    requireTaxId,
    paymentTermsCreditDays: PAYMENT_TERMS_CREDIT_DAYS,
  };

  const renderCreateModal = () => (
    <CustomerFormDialog
      {...formDialogProps}
      mode="create"
      values={newCustomer}
      setValues={setNewCustomer}
      onSubmit={handleCreate}
      onCancel={() => { setShowCreateModal(false); clearForm(); }}
      error={formError}
      limitError={limitError}
      onDismissLimit={() => setLimitError(null)}
      onBillingCountryChange={handleCreateBillingCountry}
    />
  );

  const renderEditModal = () => {
    if (!editCustomer) return null;
    return (
      <CustomerFormDialog
        {...formDialogProps}
        mode="edit"
        values={editCustomer}
        setValues={setEditCustomer}
        onSubmit={handleUpdate}
        onCancel={() => setShowEditModal(false)}
        error={formError}
        onBillingCountryChange={handleEditBillingCountry}
      />
    );
  };

  if (loading) {
    return <HRPage title={plural} subtitle={`Manage your ${getLabel("pluralLower")}`}><PageSkeleton rows={6} /></HRPage>;
  }

  if (error && customers.length === 0) {
    return <HRPage title={plural} subtitle={`Manage your ${getLabel("pluralLower")}`}><ErrorState message={error} onRetry={handleRefresh} /></HRPage>;
  }

  return (
    <HRPage title={plural} subtitle={`Manage your ${getLabel("pluralLower")}`}>
      {kpiData && (
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-7 gap-3 mb-6">
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Total</p><p className="text-xl font-bold text-slate-800 mt-1 whitespace-nowrap">{kpiData.total_customers || 0}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Active</p><p className="text-xl font-bold text-emerald-700 mt-1 whitespace-nowrap">{kpiData.active_customers || 0}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Inactive</p><p className="text-xl font-bold text-slate-500 mt-1 whitespace-nowrap">{kpiData.inactive_customers || 0}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">New (30d)</p><p className="text-xl font-bold text-brand-600 mt-1 whitespace-nowrap">{kpiData.new_customers_30d || 0}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Revenue</p><p className="text-xl font-bold text-slate-800 mt-1 truncate" title={formatDisplayCurrency(kpiData.total_revenue || 0, baseCurrency)}>{formatDisplayCurrency(kpiData.total_revenue || 0, baseCurrency)}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Outstanding</p><p className="text-xl font-bold text-amber-600 mt-1 truncate" title={formatDisplayCurrency(kpiData.outstanding_balance || 0, baseCurrency)}>{formatDisplayCurrency(kpiData.outstanding_balance || 0, baseCurrency)}</p></div>
          <div className="bg-white rounded-3xl border border-slate-200 p-4"><p className="text-xs font-medium text-slate-500 uppercase tracking-wider truncate">Avg Collection</p><p className="text-xl font-bold text-slate-800 mt-1 whitespace-nowrap">{kpiData.avg_collection_time_days || 0}d</p></div>
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-3xl shadow-[0_4px_20px_rgba(0,0,0,0.02)] overflow-hidden">
        <div className="p-6 border-b border-slate-100">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
              <div className="relative flex-1 max-w-md max-sm:basis-full max-sm:max-w-none">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input type="text" placeholder={getLabel("searchPlaceholder")} aria-label={getLabel("searchPlaceholder")} value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full pl-9 pr-8 py-2.5 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {search && <button onClick={() => setSearch("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-600" aria-label="Clear search"><X size={16} /></button>}
              </div>
              <button onClick={() => setShowFilters(!showFilters)}
                className={`p-2.5 max-sm:p-3 rounded-xl border transition-colors ${showFilters || hasActiveFilters ? "bg-brand-50 border-brand-200 text-brand-600" : "border-slate-200 text-slate-500 hover:bg-slate-50"}`}
                aria-label="Toggle filters" aria-pressed={showFilters}>
                <Filter size={18} />
              </button>
              <div className="relative">
                <button onClick={() => setShowColumnSelector(!showColumnSelector)}
                  className="p-2.5 max-sm:p-3 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50"
                  aria-label="Choose visible columns" aria-pressed={showColumnSelector}>
                  <Columns size={18} />
                </button>
                {showColumnSelector && (
                  <div className="absolute top-full right-0 mt-1 bg-white border border-slate-200 rounded-xl shadow-lg p-3 z-50 w-48" onClick={(e) => e.stopPropagation()}>
                    <p className="text-xs font-semibold text-slate-500 uppercase mb-2">Columns</p>
                    {ALL_COLUMNS.map((col) => (
                      <label key={col.key} className="flex items-center gap-2 py-1.5 text-sm text-slate-700 cursor-pointer hover:bg-slate-50 px-2 rounded-lg">
                        <input type="checkbox" checked={visibleColumns.includes(col.key)}
                          onChange={() => setVisibleColumns((prev) => prev.includes(col.key) ? prev.filter((k) => k !== col.key) : [...prev, col.key])}
                          className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                        {col.label}
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <button onClick={handleRefresh} disabled={refreshing} className="p-2.5 max-sm:p-3 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50" aria-label="Refresh list">
                <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button onClick={() => setShowImportModal(true)} className="flex items-center gap-2 px-3 py-2.5 border border-slate-200 rounded-xl text-sm font-medium text-slate-600 hover:bg-slate-50"><Upload size={16} /> Import</button>
              <div className="relative group">
                <button className="flex items-center gap-2 px-3 py-2.5 border border-slate-200 rounded-xl text-sm font-medium text-slate-600 hover:bg-slate-50"><Download size={16} /> Export</button>
                <div className="absolute right-0 top-full mt-1 bg-white border border-slate-200 rounded-xl shadow-lg p-1 hidden group-hover:block z-50 min-w-[140px]">
                  <button onClick={() => handleExport("csv")} className="block w-full text-left px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 rounded-lg">Export CSV</button>
                  <button onClick={() => handleExport("json")} className="block w-full text-left px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 rounded-lg">Export JSON</button>
                </div>
              </div>
              <button onClick={() => setShowCreateModal(true)} className="flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-medium hover:shadow-lg max-sm:min-h-11"><Plus size={18} /> {getLabel("newButton")}</button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 mt-4" role="group" aria-label="Filter by status">
            {[{ value: "", label: "All" }, ...STATUS_OPTIONS.filter((o) => o.value !== "closed")].map((o) => (
              <button key={o.value || "all"} type="button" aria-pressed={statusFilter === o.value}
                onClick={() => { chooseStatus(o.value); setCurrentPage(1); }}
                className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${statusFilter === o.value ? "bg-brand-600 text-white border-brand-600" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>
                {o.label}
              </button>
            ))}
          </div>

          {showFilters && (
            <div className="flex flex-wrap items-center gap-3 mt-4 pt-4 border-t border-slate-100">
              <div>
                <select value={statusFilter} onChange={(e) => { chooseStatus(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Statuses</option>
                  {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div>
                <select value={typeFilter} onChange={(e) => { setTypeFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {CUSTOMER_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div>
                <select value={currencyFilter} onChange={(e) => { setCurrencyFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Currencies</option>
                  {getCurrencySelectOptions().map((c) => <option key={c.value} value={c.value}>{c.value}</option>)}
                </select>
              </div>
              <div>
                <select value={paymentTermsFilter} onChange={(e) => { setPaymentTermsFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {PAYMENT_TERMS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div>
                <input type="number" placeholder="Min credit limit" value={creditLimitMin} onChange={(e) => { setCreditLimitMin(e.target.value); setCurrentPage(1); }}
                  className="w-28 px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <input type="number" placeholder="Max credit limit" value={creditLimitMax} onChange={(e) => { setCreditLimitMax(e.target.value); setCurrentPage(1); }}
                  className="w-28 px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <input type="date" value={dateFrom} onChange={(e) => { setDateFrom(e.target.value); setCurrentPage(1); }}
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <span className="text-slate-500 text-sm">-</span>
              <div>
                <input type="date" value={dateTo} onChange={(e) => { setDateTo(e.target.value); setCurrentPage(1); }}
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              {hasActiveFilters && (
                <button onClick={clearFilters} className="flex items-center gap-1 px-3 py-2 text-sm text-red-600 hover:bg-red-50 rounded-xl">
                  <X size={14} /> Clear
                </button>
              )}
            </div>
          )}
          {overCreditLimit && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <ActiveUrlFilterChips overCreditLimit onClearOverCreditLimit={clearOverCreditLimit} />
              <button onClick={clearFilters} className="text-xs font-medium text-brand-600 hover:text-brand-700">Clear filters</button>
            </div>
          )}
        </div>

        {selectedIds.size > 0 && (
          <div className="flex items-center gap-3 px-6 py-3 bg-brand-50 border-b border-brand-100">
            <span className="text-sm font-medium text-brand-700">{selectedIds.size} selected</span>
            <div className="h-4 w-px bg-brand-200" />
            <button onClick={() => handleBulkAction("activate")} disabled={bulkActionLoading} className="flex items-center gap-1 px-3 py-1.5 bg-green-600 text-white rounded-lg text-xs font-medium hover:bg-green-700 disabled:opacity-50"><UserCheck size={14} /> Activate</button>
            <button onClick={() => handleBulkAction("deactivate")} disabled={bulkActionLoading} className="flex items-center gap-1 px-3 py-1.5 bg-slate-600 text-white rounded-lg text-xs font-medium hover:bg-slate-700 disabled:opacity-50"><UserX size={14} /> Deactivate</button>
            <button onClick={() => handleBulkAction("suspend")} disabled={bulkActionLoading} className="flex items-center gap-1 px-3 py-1.5 bg-amber-600 text-white rounded-lg text-xs font-medium hover:bg-amber-700 disabled:opacity-50"><AlertCircle size={14} /> Suspend</button>
            <button onClick={handleBulkDelete} disabled={bulkActionLoading} className="flex items-center gap-1 px-3 py-1.5 bg-red-600 text-white rounded-lg text-xs font-medium hover:bg-red-700 disabled:opacity-50"><Trash2 size={14} /> Delete</button>
          </div>
        )}

        {/* Phones: one card per customer instead of a 13-column table swiped
            sideways. Same selection, open, edit and sort handlers; optional
            fields follow the column picker. Desktop / tablet keep the table. */}
        {isPhone ? (
          <div>
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-2">
              <label className="flex min-h-11 items-center gap-2 text-sm text-slate-600">
                <input type="checkbox" checked={selectAll} onChange={(e) => handleSelectAll(e.target.checked)} className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" aria-label={`Select all ${plural.toLowerCase()}`} />
                Select all
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-500">
                <span>Sort</span>
                <select
                  value={`${sortField}:${sortDir}`}
                  onChange={(e) => { const [field, dir] = e.target.value.split(":"); setSortField(field); setSortDir(dir); setCurrentPage(1); }}
                  className="min-h-11 rounded-lg border border-slate-200 bg-white px-2 text-sm text-slate-700"
                  aria-label="Sort by"
                >
                  {![["name", "asc"], ["name", "desc"], ["status", "asc"], ["status", "desc"], ["created_at", "desc"], ["created_at", "asc"]].some(([f, d]) => f === sortField && d === sortDir) && (
                    <option value={`${sortField}:${sortDir}`}>Default</option>
                  )}
                  <option value="name:asc">Name A–Z</option>
                  <option value="name:desc">Name Z–A</option>
                  <option value="status:asc">Status A–Z</option>
                  <option value="status:desc">Status Z–A</option>
                  <option value="created_at:desc">Newest first</option>
                  <option value="created_at:asc">Oldest first</option>
                </select>
              </label>
            </div>
            {customers.length === 0 ? (
              <div className="px-4 py-16 text-center">
                <div className="flex flex-col items-center"><Users size={40} className="text-slate-300 mb-3" /><p className="text-slate-500 font-medium">{getLabel("emptyState")}</p><p className="text-slate-500 text-sm mt-1">{search || hasActiveFilters ? "Try adjusting your search or filters" : `Add your first ${getLabel("singularLower")} to get started`}</p></div>
              </div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {customers.map((customer) => (
                  <li key={customer.id} className={`px-4 py-3 ${selectedIds.has(customer.id) ? "bg-brand-50/50" : ""}`}>
                    <div className="flex items-start gap-3">
                      <label className="-ml-3 flex h-11 w-11 shrink-0 items-center justify-center"><input type="checkbox" checked={selectedIds.has(customer.id)} onChange={() => handleSelectOne(customer.id)} className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" aria-label={`Select ${customer.display_name || customer.company_name || singular.toLowerCase()}`} /></label>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <button onClick={() => navigate(`/billing/customers/${customer.id}`)} className="flex min-h-11 min-w-0 items-center gap-3 text-left group">
                            <div className="h-8 w-8 rounded-full bg-gradient-to-br from-brand to-brand-hover text-white flex items-center justify-center text-sm font-bold flex-shrink-0">
                              {(customer.display_name || customer.company_name || "?").charAt(0).toUpperCase()}
                            </div>
                            <div className="min-w-0">
                              <p className="font-medium text-slate-800 group-hover:text-brand-600 transition-colors truncate">{customer.display_name || customer.company_name || "Unnamed"}</p>
                              <p className="text-xs text-slate-500">{customer.customer_code || customer.id}</p>
                            </div>
                          </button>
                          <div className="shrink-0 pt-2"><SharedStatusBadge status={customer.status} options={STATUS_OPTIONS} icon={STATUS_ICONS[customer.status] || Clock} /></div>
                        </div>
                        {visibleColumns.includes("contact") && (customer.email || customer.phone) && (
                          <div className="mt-1 flex flex-col gap-0.5">
                            {customer.email && <span className="flex min-w-0 items-center gap-1 text-xs text-slate-500"><Mail size={12} className="shrink-0" /><span className="truncate">{customer.email}</span></span>}
                            {customer.phone && <span className="flex items-center gap-1 text-xs text-slate-500"><Phone size={12} />{customer.phone}</span>}
                          </div>
                        )}
                        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                          {visibleColumns.includes("outstanding") && (
                            <div><dt className="text-slate-500">Outstanding</dt><dd className={`font-medium ${parseFloat(customer.outstanding_balance || 0) > 0 ? "text-amber-600" : "text-slate-800"}`}>{formatDisplayCurrency(customer.outstanding_balance || 0, baseCurrency)}</dd></div>
                          )}
                          {visibleColumns.includes("revenue") && (
                            <div><dt className="text-slate-500">Revenue</dt><dd className="font-medium text-slate-800">{formatDisplayCurrency(customer.total_revenue || 0, baseCurrency)}</dd></div>
                          )}
                          {visibleColumns.includes("credit_limit") && (
                            <div><dt className="text-slate-500">Credit Limit</dt><dd className="font-medium text-slate-800">{formatDisplayCurrency(customer.credit_limit || 0, baseCurrency)}</dd></div>
                          )}
                          {visibleColumns.includes("company") && (
                            <div className="min-w-0"><dt className="text-slate-500">Company</dt><dd className="truncate text-slate-600">{customer.company_name || "—"}</dd></div>
                          )}
                          {visibleColumns.includes("customer_type") && (
                            <div><dt className="text-slate-500">Type</dt><dd className="capitalize text-slate-600">{customer.customer_type?.replace(/_/g, " ") || "—"}</dd></div>
                          )}
                          {visibleColumns.includes("currency") && (
                            <div><dt className="text-slate-500">Currency</dt><dd className="text-slate-600">{customer.currency || "—"}</dd></div>
                          )}
                          {visibleColumns.includes("payment_terms") && (
                            <div><dt className="text-slate-500">Terms</dt><dd className="capitalize text-slate-600">{customer.payment_terms?.replace(/_/g, " ") || "—"}</dd></div>
                          )}
                          <div><dt className="text-slate-500">Created</dt><dd className="text-slate-600">{formatDisplayDate(customer.created_at)}</dd></div>
                        </dl>
                        <div className="mt-2 flex items-center justify-end gap-2">
                          <button onClick={() => navigate(`/billing/customers/${customer.id}`)} className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-brand-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30" title="View" aria-label={`View ${customer.display_name || customer.company_name || singular.toLowerCase()}`}><FileText size={16} /></button>
                          <button onClick={() => { setEditCustomer({ ...customer }); setShowEditModal(true); }} className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit" aria-label={`Edit ${customer.display_name || customer.company_name || singular.toLowerCase()}`}>
                            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>
                          </button>
                        </div>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-100">
                <th scope="col" className="px-3 py-3 w-10"><input type="checkbox" checked={selectAll} onChange={(e) => handleSelectAll(e.target.checked)} className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" aria-label={`Select all ${plural.toLowerCase()}`} /></th>
                <SortHeader field="name" label="Name" />
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("contact") ? "hidden" : ""}`}>Contact</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("company") ? "hidden" : ""}`}>Company</th>
                <SortHeader field="status" label="Status" />
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("customer_type") ? "hidden" : ""}`}>Type</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("currency") ? "hidden" : ""}`}>Currency</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("payment_terms") ? "hidden" : ""}`}>Terms</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("credit_limit") ? "hidden" : ""}`}>Credit Limit</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("outstanding") ? "hidden" : ""}`}>Outstanding</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!visibleColumns.includes("revenue") ? "hidden" : ""}`}>Revenue</th>
                <SortHeader field="created_at" label="Created" />
                <th scope="col" className="px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-50">
              {customers.length === 0 ? (
                <tr><td colSpan={13} className="px-4 py-16 text-center">
                  <div className="flex flex-col items-center"><Users size={40} className="text-slate-300 mb-3" /><p className="text-slate-500 font-medium">{getLabel("emptyState")}</p><p className="text-slate-500 text-sm mt-1">{search || hasActiveFilters ? "Try adjusting your search or filters" : `Add your first ${getLabel("singularLower")} to get started`}</p></div>
                </td></tr>
              ) : customers.map((customer) => (
                <tr key={customer.id} tabIndex={0} role="row"
                  className={`hover:bg-slate-50 transition-colors focus:outline-2 focus:outline-brand-400 focus:outline-offset-[-2px] ${selectedIds.has(customer.id) ? "bg-brand-50/50" : ""}`}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") { e.preventDefault(); navigate(`/billing/customers/${customer.id}`); }
                    if (e.key === "Escape") { e.preventDefault(); setSelectedIds(new Set()); setSelectAll(false); }
                  }}>
                  <td className="px-3 py-3"><input type="checkbox" checked={selectedIds.has(customer.id)} onChange={() => handleSelectOne(customer.id)} className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" aria-label={`Select ${customer.display_name || customer.company_name || singular.toLowerCase()}`} /></td>
                  <td className="px-3 py-3">
                    <button onClick={() => navigate(`/billing/customers/${customer.id}`)} className="flex items-center gap-3 group">
                      <div className="h-8 w-8 rounded-full bg-gradient-to-br from-brand to-brand-hover text-white flex items-center justify-center text-sm font-bold flex-shrink-0">
                        {(customer.display_name || customer.company_name || "?").charAt(0).toUpperCase()}
                      </div>
                      <div className="text-left">
                        <p className="font-medium text-slate-800 group-hover:text-brand-600 transition-colors truncate max-w-[180px]">{customer.display_name || customer.company_name || "Unnamed"}</p>
                        <p className="text-xs text-slate-500">{customer.customer_code || customer.id}</p>
                      </div>
                    </button>
                  </td>
                  <td className={`px-3 py-3 ${!visibleColumns.includes("contact") ? "hidden" : ""}`}>
                    <div className="flex flex-col gap-0.5">
                      {customer.email && <span className="flex items-center gap-1 text-xs text-slate-500"><Mail size={12} />{customer.email}</span>}
                      {customer.phone && <span className="flex items-center gap-1 text-xs text-slate-500"><Phone size={12} />{customer.phone}</span>}
                    </div>
                  </td>
                  <td className={`px-3 py-3 text-sm text-slate-600 ${!visibleColumns.includes("company") ? "hidden" : ""}`}>{customer.company_name || "—"}</td>
                  <td className="px-3 py-3"><SharedStatusBadge status={customer.status} options={STATUS_OPTIONS} icon={STATUS_ICONS[customer.status] || Clock} /></td>
                  <td className={`px-3 py-3 text-xs text-slate-500 capitalize ${!visibleColumns.includes("customer_type") ? "hidden" : ""}`}>{customer.customer_type?.replace(/_/g, " ") || "—"}</td>
                  <td className={`px-3 py-3 text-xs text-slate-500 ${!visibleColumns.includes("currency") ? "hidden" : ""}`}>{customer.currency || "—"}</td>
                  <td className={`px-3 py-3 text-xs text-slate-500 capitalize ${!visibleColumns.includes("payment_terms") ? "hidden" : ""}`}>{customer.payment_terms?.replace(/_/g, " ") || "—"}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium text-slate-800 ${!visibleColumns.includes("credit_limit") ? "hidden" : ""} whitespace-nowrap`}>{formatDisplayCurrency(customer.credit_limit || 0, baseCurrency)}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium ${!visibleColumns.includes("outstanding") ? "hidden" : ""} ${parseFloat(customer.outstanding_balance || 0) > 0 ? "text-amber-600" : "text-slate-800"} whitespace-nowrap`}>{formatDisplayCurrency(customer.outstanding_balance || 0, baseCurrency)}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium text-slate-800 ${!visibleColumns.includes("revenue") ? "hidden" : ""} whitespace-nowrap`}>{formatDisplayCurrency(customer.total_revenue || 0, baseCurrency)}</td>
                  <td className="px-3 py-3 text-xs text-slate-500">{formatDisplayDate(customer.created_at)}</td>
                  <td className="px-3 py-3 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <button onClick={() => navigate(`/billing/customers/${customer.id}`)} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-brand-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30" title="View" aria-label={`View ${customer.display_name || customer.company_name || singular.toLowerCase()}`}><FileText size={15} /></button>
                      <button onClick={() => { setEditCustomer({ ...customer }); setShowEditModal(true); }} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit" aria-label={`Edit ${customer.display_name || customer.company_name || singular.toLowerCase()}`}>
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}

        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {total} total {singular.toLowerCase()}(s)
        </Pagination>
      </div>

      {showCreateModal && renderCreateModal()}
      {showEditModal && renderEditModal()}
      {showImportModal && (
        <CustomerImportWizard
          onClose={() => setShowImportModal(false)}
          onImported={handleImportImported}
        />
      )}
      {ConfirmationDialog}
    </HRPage>
  );
}
