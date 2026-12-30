import FullLabelSelect from "../../../components/FullLabelSelect";
import DateInput from "../../../components/DateInput";
import useCapabilities from "../../../hooks/useCapabilities";
import { useState, useEffect, useCallback, useRef } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Users, Search, Filter, X, RefreshCw, Download,
  CheckCircle, AlertCircle, Clock, UserCheck, UserX, Plus, ArrowUpDown, ArrowUp, ArrowDown,
  Eye, Pencil, Mail, Phone, ChevronDown, FileSpreadsheet, FileJson, AlertTriangle, Info,
  Columns, Upload, Trash2, UserPlus, DollarSign, Wallet, Target } from "lucide-react"
import CustomerRowActions from "./customer-row-actions";
import { customerName, secondaryName, customerInitials, isTemplateRow } from "./customer-name";
import HRPage from "../../../components/HRPage";
import { customerApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { isEntitlementLimitError } from "../../../service/api";
import CustomerImportWizard from "./customer-import-wizard";
import { formatDisplayDate, formatDisplayCurrency } from "../../../utils/billing-helpers";
import { getCountrySelectOptions, getCurrencySelectOptions, getCurrencyForCountry, amountDecimalsError } from "../../../utils/currency";
import { useCurrency, getOrgBaseCurrency } from "../utils/CurrencyContext";
import { useTerminology } from "../utils/TerminologyContext";
import useLatestRequest from "../utils/useLatestRequest";
import { useConfirmationDialog, PageSkeleton, ErrorState, Pagination, StatusBadge as SharedStatusBadge, SubscriptionLimitReached } from "../../../components/billing-shared";
import { Modal } from "../../../components/billing-ui";
import { SUBSCRIPTION_PAGE } from "../../../components/useSubscriptionLock";
import { useCustomerLimit, CustomerLimitBanner, customerLimitError } from "./customer-limit";
import CustomerFormDialog from "./customer-form-dialog";
import { nameFieldError } from "../../../utils/text-validation";
import { phoneProblem } from "../../../utils/phone-rules";
import useMediaQuery, { BELOW_SM } from "../../../hooks/useMediaQuery";
import { useDropUrlParam } from "../utils/useListUrlFilters";
import ActiveUrlFilterChips from "../utils/ActiveUrlFilterChips";
import { KpiGrid, KpiCard } from "../utils/KpiGrid";

// BUG-14: the form shows these inline and disables Save; this is the backstop.
const customerFieldError = (c) =>
  nameFieldError("Company name", c?.company_name) || nameFieldError("Display name", c?.display_name)
  || phoneProblem(c?.phone);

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

// Optional text columns are shown only when some row has a value.
const COLUMN_HAS_DATA = {
  contact: (c) => Boolean(c.email || c.phone),
  company: (c) => Boolean(secondaryName(c)),
  customer_type: (c) => Boolean(c.customer_type),
  currency: (c) => Boolean(c.currency),
  payment_terms: (c) => Boolean(c.payment_terms),
};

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
  const { can: canDo } = useCapabilities();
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

  // A column the user turned on is still left out when no customer on this
  // page has a value for it, so the table never shows a column of dashes.
  // Company counts as empty when it only repeats the customer's name.
  const showCol = (key) => {
    if (!visibleColumns.includes(key)) return false;
    const has = COLUMN_HAS_DATA[key];
    return !has || customers.length === 0 || customers.some(has);
  };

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
  // BUG-05: the plan's customer cap, read up front so "New Customer" and
  // "Import" say the limit is reached instead of failing after the form.
  const [customerLimit, refreshCustomerLimit] = useCustomerLimit();
  const [limitPrompt, setLimitPrompt] = useState(null); // "create" | "import" | null
  const [openedByLink, setOpenedByLink] = useState(false);
  const openCreate = () => { if (customerLimit?.reached) { setLimitPrompt("create"); return; } setShowCreateModal(true); };
  const openImport = () => { if (customerLimit?.reached) { setLimitPrompt("import"); return; } setShowImportModal(true); };

  const [bulkActionLoading, setBulkActionLoading] = useState(false);
  // Result of an action taken once the list is on screen (the page-level
  // error state only renders while the list is empty, so action failures
  // used to vanish). { tone: "success"|"error"|"info", text, action? }
  const [notice, setNotice] = useState(null);
  const noticeTimer = useRef(null);
  const notify = useCallback((tone, text, action) => {
    clearTimeout(noticeTimer.current);
    setNotice({ tone, text, action });
    if (tone === "success") noticeTimer.current = setTimeout(() => setNotice(null), 5000);
  }, []);
  useEffect(() => () => clearTimeout(noticeTimer.current), []);
  // Customers saved from import-template instruction lines (admins only; the
  // preview request fails quietly for everyone else).
  const [templateRows, setTemplateRows] = useState(null);
  const [cleaningTemplateRows, setCleaningTemplateRows] = useState(false);
  const [templateApiMissing, setTemplateApiMissing] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const exportRef = useRef(null);
  const columnsRef = useRef(null);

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

  // Item 216: "Add a customer in Australia" in Set up a country opens the form with that country, currency and company.
  useEffect(() => {
    if (searchParams.get("new") !== "1") return;
    const country = getCountrySelectOptions().find((c) => c.code === (searchParams.get("country") || "").toUpperCase());
    const company = Number(searchParams.get("company")) || null;
    setNewCustomer((p) => ({ ...p, billing_country: country?.value || p.billing_country,
      shipping_country: p.shipping_same_as_billing ? country?.value || p.shipping_country : p.shipping_country,
      currency: searchParams.get("currency") || country?.currency || p.currency, billed_by_entity_id: company || p.billed_by_entity_id }));
    openCreate();
    setOpenedByLink(true);
    setSearchParams((p) => { const next = new URLSearchParams(p); ["new", "country", "currency", "company"].forEach((k) => next.delete(k)); return next; }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per link
  }, [searchParams]);
  // the link can be faster than the plan's limit: once it is known to be reached, say so instead of showing the form
  useEffect(() => {
    if (!openedByLink || !customerLimit) return;
    setOpenedByLink(false);
    if (customerLimit.reached) { setShowCreateModal(false); setLimitPrompt("create"); }
  }, [openedByLink, customerLimit]);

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

  const loadTemplateRows = useCallback(() => {
    // Wrapped so a missing helper (older API module, test mocks) is a quiet no-op.
    Promise.resolve()
      .then(() => (canDo("customer_import.use") ? customerApi.templateRows() : null))
      .then((r) => { setTemplateApiMissing(false); setTemplateRows(r && r.found > 0 ? r : null); })
      .catch((err) => {
        setTemplateRows(null);
        // 404/405: a backend older than the cleanup endpoint. The page still
        // offers removal through the per-customer delete endpoint.
        const code = err?.status ?? err?.response?.status;
        setTemplateApiMissing(code == null || code === 404 || code === 405);
      });
  }, []);

  // Every template-row customer in the org (not just this page), via search.
  const findAllTemplateCustomers = async () => {
    const out = [];
    for (let page = 1; page <= 25; page += 1) {
      const d = await customerApi.list({ page, per_page: 200, include_inactive: true, search_term: "#" });
      const items = d?.items || d?.data || (Array.isArray(d) ? d : []);
      out.push(...items.filter(isTemplateRow));
      if (items.length < 200) break;
    }
    return out;
  };

  // Fallback when the cleanup endpoint isn't available: delete each template
  // row on its own, so a row the server refuses (it has billing documents)
  // doesn't roll back the rest.
  const removeTemplateRowsOneByOne = async () => {
    const rows = await findAllTemplateCustomers();
    const results = await Promise.allSettled(rows.map((c) => customerApi.hardDelete(c.id)));
    const kept = results.filter((r) => r.status === "rejected").length;
    return { removable: rows.length - kept, skipped: kept };
  };
  useEffect(() => { loadTemplateRows(); }, [loadTemplateRows]);

  const refreshAll = () => { fetchCustomers(); fetchKPI(); loadTemplateRows(); };

  const handleCleanupTemplateRows = async () => {
    const viaApi = Boolean(templateRows?.removable);
    if (!viaApi && !templateApiMissing) return;
    const n = templateRows?.removable;
    const what = n ? `${n} ${n === 1 ? "record" : "records"}` : "all records";
    const ok = await confirm({
      title: "Remove import-template rows",
      message: `Remove ${what} created from the import template's instruction lines (for example "# Billing Address: Optional.")? ${viaApi ? "They are archived, not erased, and" : "They are deleted, and"} no ${singular.toLowerCase()} with invoices, quotes or payments is touched.`,
      confirmLabel: n ? `Remove ${n}` : "Remove all",
    });
    if (!ok) return;
    setCleaningTemplateRows(true);
    try {
      const r = viaApi ? await customerApi.cleanupTemplateRows() : await removeTemplateRowsOneByOne();
      const removed = r?.removable ?? n ?? 0;
      notify(removed > 0 || !r?.skipped ? "success" : "error", `Removed ${removed} import-template ${removed === 1 ? "record" : "records"}.${r?.skipped ? ` ${r.skipped} kept because ${r.skipped === 1 ? "it has" : "they have"} billing documents; deactivate ${r.skipped === 1 ? "it" : "them"} from the row menu.` : ""}`);
      refreshAll();
    } catch (err) {
      notify("error", err?.message || "Could not remove the import-template records.");
    } finally {
      setCleaningTemplateRows(false);
    }
  };

  const STATUS_CALLS = { activate: "activate", deactivate: "deactivate", suspend: "suspend" };
  const STATUS_PAST = { activate: "activated", deactivate: "deactivated", suspend: "suspended" };

  const handleRowStatus = async (customer, action) => {
    const name = customerName(customer);
    if (action === "suspend" || action === "deactivate") {
      const ok = await confirm({
        title: `${action === "suspend" ? "Suspend" : "Deactivate"} ${name}?`,
        message: action === "suspend"
          ? `${name} will be marked suspended. Existing documents are kept; you can reactivate at any time.`
          : `${name} will no longer appear in pickers for new documents. You can reactivate at any time.`,
        confirmLabel: action === "suspend" ? "Suspend" : "Deactivate",
      });
      if (!ok) return;
    }
    try {
      await customerApi[STATUS_CALLS[action]](customer.id);
      notify("success", `${name} ${STATUS_PAST[action]}.`);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      notify("error", `Could not update ${name}: ${err?.message || "request failed"}`);
    }
  };

  const handleRowDelete = async (customer) => {
    const name = customerName(customer);
    const ok = await confirm({
      title: `Delete ${name}?`,
      message: `This permanently deletes ${name}. A ${singular.toLowerCase()} with invoices, quotes, payments or tax records can't be deleted; deactivate it instead.`,
      confirmLabel: "Delete",
    });
    if (!ok) return;
    try {
      await customerApi.hardDelete(customer.id);
      notify("success", `${name} deleted.`);
      setSelectedIds((prev) => { const next = new Set(prev); next.delete(customer.id); return next; });
      refreshAll();
    } catch (err) {
      const canDeactivate = String(customer.status || "").toLowerCase() !== "inactive";
      notify(
        "error",
        `${name} could not be deleted. ${err?.message || ""}`.trim(),
        canDeactivate ? { label: "Deactivate instead", run: () => handleRowStatus(customer, "deactivate") } : undefined,
      );
    }
  };

  const copyEmail = async (customer) => {
    try {
      await navigator.clipboard.writeText(customer.email);
      notify("success", `Copied ${customer.email}`);
    } catch {
      notify("error", "Could not copy to the clipboard.");
    }
  };

  const handleBulkAction = async (action) => {
    if (selectedIds.size === 0) return;
    setBulkActionLoading(true);
    try {
      const ids = Array.from(selectedIds);
      const results = await Promise.allSettled(ids.map((id) => {
        if (STATUS_CALLS[action]) return customerApi[STATUS_CALLS[action]](id);
        return Promise.resolve();
      }));
      const failed = results.filter((r) => r.status === "rejected");
      const done = ids.length - failed.length;
      if (failed.length === 0) {
        notify("success", `${done} ${done === 1 ? singular.toLowerCase() : plural.toLowerCase()} ${STATUS_PAST[action]}.`);
      } else {
        notify("error", `${done} of ${ids.length} ${STATUS_PAST[action]}; ${failed.length} failed${failed[0].reason?.message ? `: ${failed[0].reason.message}` : "."}`);
      }
      setSelectedIds(new Set());
      setSelectAll(false);
      fetchCustomers();
      fetchKPI();
    } catch (err) {
      notify("error", err.message || "Bulk action failed");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    const n = selectedIds.size;
    const ok = await confirm({
      title: `Delete selected ${plural.toLowerCase()}`,
      message: `Permanently delete ${n} selected ${n === 1 ? singular.toLowerCase() : plural.toLowerCase()}? This cannot be undone. If any of them has invoices, quotes, payments or tax records, nothing is deleted.`,
      confirmLabel: "Delete",
    });
    if (!ok) return;
    setBulkActionLoading(true);
    try {
      await customerApi.bulkDelete(Array.from(selectedIds));
      notify("success", `${n} ${n === 1 ? singular.toLowerCase() : plural.toLowerCase()} deleted.`);
      setSelectedIds(new Set());
      setSelectAll(false);
      refreshAll();
    } catch (err) {
      notify("error", `Nothing was deleted. ${err.message || "Bulk delete failed"}`, {
        label: "Deactivate selected instead", run: () => handleBulkAction("deactivate"),
      });
    } finally {
      setBulkActionLoading(false);
    }
  };

  // Close the Export and Columns popovers on an outside click or Escape.
  useEffect(() => {
    if (!exportOpen && !showColumnSelector) return undefined;
    const onDown = (e) => {
      if (exportOpen && !exportRef.current?.contains(e.target)) setExportOpen(false);
      if (showColumnSelector && !columnsRef.current?.contains(e.target)) setShowColumnSelector(false);
    };
    const onKey = (e) => { if (e.key === "Escape") { setExportOpen(false); setShowColumnSelector(false); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [exportOpen, showColumnSelector]);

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
        const cell = (v) => {
          const s = String(v ?? "");
          return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
        };
        const headers = ["Code", "Name", "Email", "Phone", "Company", "Type", "Status", "Currency", "Payment Terms", "Credit Limit", "Created"];
        const csv = [headers.join(","), ...rows.map((r) => [
          r.customer_code, customerName(r), r.email, r.phone, r.company_name, r.customer_type,
          r.status, r.currency, r.payment_terms, r.credit_limit, r.created_at,
        ].map(cell).join(","))].join("\n");
        const blob = new Blob([csv], { type: "text/csv" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `customers-${new Date().toISOString().split("T")[0]}.csv`;
        a.click();
        URL.revokeObjectURL(url);
      }
      notify("success", `Exported ${rows.length} ${rows.length === 1 ? singular.toLowerCase() : plural.toLowerCase()} as ${format.toUpperCase()}.`);
    } catch (err) {
      notify("error", err.message || "Export failed");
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
    const newNameError = customerFieldError(newCustomer);
    if (newNameError) { setFormError(newNameError); setFormLoading(false); return; }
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
    const newLimitError = amountDecimalsError(newCustomer.credit_limit, newCustomer.currency || baseCurrency, "Credit limit");
    if (newLimitError) { setFormError(newLimitError); setFormLoading(false); return; }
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
      refreshCustomerLimit();
    } catch (err) {
      // Form data is deliberately left in place (no clearForm()/setShowCreateModal(false)
      // here) so the user doesn't lose what they typed while resolving the limit.
      if (isEntitlementLimitError(err)) {
        setLimitError(err);
        refreshCustomerLimit();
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
    const editNameError = customerFieldError(editCustomer);
    if (editNameError) { setFormError(editNameError); setFormLoading(false); return; }
    const missingRequired = requiredFieldError(editCustomer, { isEdit: true });
    if (missingRequired) { setFormError(missingRequired); setFormLoading(false); return; }
    const editLimitError = amountDecimalsError(editCustomer.credit_limit, editCustomer.currency || baseCurrency, "Credit limit");
    if (editLimitError) { setFormError(editLimitError); setFormLoading(false); return; }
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

  // The wizard stays open on its result step (imported / failed rows, incl.
  // rows refused by the plan's customer limit); it used to be closed here the
  // moment the import finished, so that summary was never seen (BUG-05).
  const handleImportImported = useCallback(() => {
    fetchCustomers();
    fetchKPI();
    loadTemplateRows();
    refreshCustomerLimit();
  }, [fetchCustomers, fetchKPI, loadTemplateRows, refreshCustomerLimit]);

  const SortHeader = ({ field, label }) => {
    const active = sortField === field;
    const Icon = !active ? ArrowUpDown : sortDir === "asc" ? ArrowUp : ArrowDown;
    return (
      <th scope="col" aria-sort={active ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
        className={`px-3 py-3 text-left text-xs font-semibold uppercase tracking-wider ${field !== "name" && !showCol(field) ? "hidden" : ""}`}>
        <button type="button" onClick={() => handleSort(field)}
          className={`group/sort -mx-1.5 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 uppercase tracking-wider transition-colors hover:bg-slate-200/60 hover:text-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 ${active ? "text-slate-800" : "text-slate-500"}`}>
          {label}
          <Icon size={12} className={`transition-opacity ${active ? "text-brand-600" : "text-slate-400 opacity-40 group-hover/sort:opacity-100"}`} />
        </button>
      </th>
    );
  };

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

  // Item 63 (28 Dec 2026): an invoice cannot be emailed to a customer without an email, so whoever may edit gets a way to add it.
  const canEdit = canDo("billing_document.write");
  const renderAddEmail = (customer) => (canEdit ? (
    <Link to={`/billing/customers/${customer.id}?edit=email`} onClick={(e) => e.stopPropagation()} aria-label={`Add email for ${customerName(customer)}`}
      className="inline-flex w-fit items-center gap-1 text-xs font-semibold text-brand-700 underline underline-offset-2"><Mail size={12} className="shrink-0" aria-hidden="true" /> Add email</Link>
  ) : null);
  const viewCustomer = (customer) => navigate(`/billing/customers/${customer.id}`);
  const editRow = (customer) => { setFormError(null); setEditCustomer({ ...customer }); setShowEditModal(true); };
  const rowActionProps = (customer) => ({
    customer,
    name: customerName(customer),
    onView: () => viewCustomer(customer),
    onEdit: () => editRow(customer),
    onStatus: (action) => handleRowStatus(customer, action),
    onDelete: () => handleRowDelete(customer),
    onCopyEmail: () => copyEmail(customer),
  });

  const renderName = (customer, phone = false) => {
    const name = customerName(customer);
    const company = secondaryName(customer);
    const template = isTemplateRow(customer);
    return (
      <button type="button" onClick={() => viewCustomer(customer)}
        className={`group/name flex min-w-0 items-center gap-3 rounded-lg text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 ${phone ? "min-h-11" : ""}`}
        title={template ? `Created from an import-template instruction line: ${customer.company_name}` : name}>
        <span aria-hidden="true" className={`flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full text-xs font-semibold tracking-wide ring-2 ring-white transition-transform duration-200 group-hover/name:scale-105 ${template ? "bg-amber-100 text-amber-700" : "bg-gradient-to-br from-brand to-brand-hover text-white shadow-sm"}`}>
          {customerInitials(customer)}
        </span>
        <span className="min-w-0">
          <span className={`flex items-center gap-1.5 ${phone ? "" : "max-w-[240px]"}`}>
            <span className={`truncate font-medium transition-colors group-hover/name:text-brand-600 group-hover/name:underline group-hover/name:decoration-brand-300 group-hover/name:underline-offset-2 ${template ? "text-slate-600" : "text-slate-800"}`}>{name}</span>
          </span>
          <span className="flex min-w-0 items-center gap-1.5 text-xs text-slate-500">
            <span className="font-mono text-[11px] text-slate-600">{customer.customer_code || `#${customer.id}`}</span>
            {company && !showCol("company") && <><span aria-hidden="true">·</span><span className="truncate">{company}</span></>}
          </span>
        </span>
      </button>
    );
  };

  // KPI cards: the four customer-base cards filter the list below (the active
  // one shows a check); the money cards open the report behind the number.
  const kpi = kpiData || {};
  const kpiTotal = Number(kpi.total_customers) || 0;
  const share = (n) => (kpiTotal ? Math.round(((Number(n) || 0) / kpiTotal) * 100) : 0);
  const toggleOverCredit = () => {
    if (overCreditLimit) { clearOverCreditLimit(); return; }
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set("over_credit_limit", "1"); return next; }, { replace: true });
    setCurrentPage(1);
  };
  const newByMonth = Array.isArray(kpi.new_customers_by_month) ? kpi.new_customers_by_month.slice(-6).map((m) => Number(m.count) || 0) : [];
  const pluralLower = plural.toLowerCase();
  // BUG-3: each tab and card counts exactly the status it lists. "Inactive"
  // used to be total minus active, so a suspended customer was counted under
  // Inactive as well as Suspended, and the Inactive tab then listed nobody.
  const byStatus = kpi.customers_by_status;
  const countOf = (key) => (byStatus ? Number(byStatus[key]) || 0
    : key === "active" ? Number(kpi.active_customers) || 0 : key === "inactive" ? Number(kpi.inactive_customers) || 0 : 0);
  const statusCount = (key) => (key === "" ? kpiTotal : countOf(key));
  const activeCount = countOf("active");
  const inactiveCount = countOf("inactive");

  const renderEmpty = () => {
    const filtered = Boolean(search || hasActiveFilters);
    return (
      <div className="flex flex-col items-center">
        <span className="relative mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-50 to-indigo-50 ring-1 ring-brand-100">
          {filtered ? <Search size={26} className="text-brand-500" /> : <Users size={28} className="text-brand-500" />}
          <span aria-hidden="true" className="absolute -right-1 -top-1 h-3 w-3 rounded-full bg-brand-300 ring-2 ring-white" />
        </span>
        <p className="text-slate-700 font-semibold">{getLabel("emptyState")}</p>
        <p className="text-slate-500 text-sm mt-1">{filtered ? "Try adjusting your search or filters" : !canEdit ? "Nothing has been added yet" : `Add your first ${getLabel("singularLower")} to get started`}</p>
        {filtered ? (
          <button type="button" onClick={() => { setSearch(""); clearFilters(); }} className="mt-4 inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 transition-all hover:-translate-y-px hover:border-slate-300 hover:shadow-sm"><X size={14} /> Reset search and filters</button>
        ) : canEdit && (
          <button type="button" onClick={openCreate} className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-brand to-brand-hover px-3.5 py-2 text-sm font-medium text-white shadow-sm transition-all hover:-translate-y-px hover:shadow-lg hover:shadow-brand/25"><Plus size={15} /> Create a {getLabel("singularLower")}</button>
        )}
      </div>
    );
  };

  const iconBtn = "inline-flex items-center justify-center p-2.5 max-sm:p-3 rounded-xl border bg-white transition-all duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30";
  const iconBtnIdle = "border-slate-200 text-slate-500 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-800 hover:shadow-sm";
  const textBtn = "inline-flex items-center gap-2 px-3 py-2.5 border border-slate-200 bg-white rounded-xl text-sm font-medium text-slate-600 transition-all duration-150 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30";
  const NOTICE_STYLES = {
    success: { box: "border-emerald-200 bg-emerald-50 text-emerald-800", icon: CheckCircle },
    error: { box: "border-red-200 bg-red-50 text-red-800", icon: AlertCircle },
    info: { box: "border-sky-200 bg-sky-50 text-sky-800", icon: Info },
  };

  return (
    <HRPage title={plural} subtitle={`Manage your ${getLabel("pluralLower")}`}>
      {kpiData && (
        <KpiGrid count={8} className="mb-6" label={`${plural} at a glance`}>
          <KpiCard label={`All ${pluralLower}`} value={kpiTotal.toLocaleString()} icon={Users} tone="indigo"
            hint={`${Number(kpi.new_this_month) || 0} joined this month`}
            onClick={() => { chooseStatus(""); setCurrentPage(1); }} active={statusFilter === "" && !overCreditLimit}
            ariaLabel={`Show total ${pluralLower}`} />
          <KpiCard label="Active" value={activeCount.toLocaleString()} icon={UserCheck} tone="emerald"
            progress={share(activeCount)} hint={`${share(activeCount)}% of all ${pluralLower}`}
            onClick={() => { chooseStatus("active"); setCurrentPage(1); }} active={statusFilter === "active"}
            ariaLabel={`Show active ${pluralLower}`} />
          <KpiCard label="Inactive" value={inactiveCount.toLocaleString()} icon={UserX} tone="slate"
            progress={share(inactiveCount)} hint={`${share(inactiveCount)}% of all ${pluralLower}`}
            onClick={() => { chooseStatus("inactive"); setCurrentPage(1); }} active={statusFilter === "inactive"}
            ariaLabel={`Show inactive ${pluralLower}`} />
          <KpiCard label="Over credit limit" value={(Number(kpi.customers_over_credit_limit) || 0).toLocaleString()} icon={Target}
            tone={kpi.customers_over_credit_limit ? "rose" : "slate"}
            hint={kpi.customers_over_credit_limit ? "Balance above their limit" : "Everyone is within limit"}
            tooltip="Outstanding balance is higher than the credit limit on the record"
            onClick={toggleOverCredit} active={overCreditLimit}
            ariaLabel={`Show over credit limit ${pluralLower}`} />
          <KpiCard label="New (30 days)" value={(Number(kpi.new_customers_30d) || 0).toLocaleString()} icon={UserPlus} tone="sky"
            spark={newByMonth} hint="Sign-ups, last 6 months"
            onClick={() => { setSortField("created_at"); setSortDir("desc"); setCurrentPage(1); }}
            ariaLabel={`Sort ${pluralLower} newest first`} tooltip="Sorts the list newest first" />
          <KpiCard label="Revenue" value={formatDisplayCurrency(kpi.total_revenue || 0, baseCurrency)} icon={DollarSign} tone="violet"
            hint="Billed, all time" to="/billing/customers/reports?tab=top" tooltip="Opens the top customers report" />
          <KpiCard label="Outstanding" value={formatDisplayCurrency(kpi.outstanding_balance || 0, baseCurrency)} icon={Wallet}
            tone={Number(kpi.outstanding_balance) > 0 ? "amber" : "emerald"}
            hint={`${Number(kpi.customers_with_outstanding_balance) || 0} ${(kpi.customers_with_outstanding_balance === 1 ? singular : plural).toLowerCase()} ${kpi.customers_with_outstanding_balance === 1 ? "owes" : "owe"}`}
            progress={Number(kpi.outstanding_balance) > 0 ? Math.min(100, ((Number(kpi.overdue_amount) || 0) / Number(kpi.outstanding_balance)) * 100) : undefined}
            to="/billing/customers/reports?tab=receivables" tooltip="Bar shows the overdue share. Opens receivables" />
          <KpiCard label="Avg collection" value={`${Math.round(Number(kpi.avg_collection_time_days) || 0)} days`} icon={Clock} tone="cyan"
            hint="Invoice to payment" to="/billing/payments?status=cleared" tooltip="Average days from invoice date to cleared payment" />
        </KpiGrid>
      )}

      {notice && (() => {
        const s = NOTICE_STYLES[notice.tone] || NOTICE_STYLES.info;
        return (
          <div role={notice.tone === "error" ? "alert" : "status"} className={`mb-4 flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm ${s.box}`}>
            <s.icon size={18} className="mt-0.5 shrink-0" />
            <p className="flex-1">{notice.text}</p>
            {notice.action && (
              <button type="button" onClick={() => { const run = notice.action.run; setNotice(null); run(); }}
                className="shrink-0 rounded-lg bg-white/70 px-3 py-1 text-xs font-semibold ring-1 ring-current/20 transition-colors hover:bg-white">
                {notice.action.label}
              </button>
            )}
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss message" className="shrink-0 rounded-md p-0.5 opacity-70 transition-opacity hover:opacity-100"><X size={16} /></button>
          </div>
        );
      })()}

      <CustomerLimitBanner customerLimit={customerLimit} plural={plural} />

      {(templateRows || (templateApiMissing && customers.some(isTemplateRow))) && (
        <div className="mb-4 flex flex-wrap items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-sm text-amber-900">
          <AlertTriangle size={18} className="mt-0.5 shrink-0 text-amber-600" />
          <div className="min-w-0 flex-1">
            <p className="font-semibold">
              {templateRows
                ? `${templateRows.found} ${templateRows.found === 1 ? "record was" : "records were"} created from import-template instruction lines`
                : "Some records were created from import-template instruction lines"}
            </p>
            <p className="mt-0.5 text-amber-800/90">
              Rows such as "# Billing Address: Optional." from an earlier import were saved as {plural.toLowerCase()}. They are shown with a <span className="font-semibold">#</span> avatar below. New imports skip these lines.
              {templateRows?.skipped > 0 && ` ${templateRows.skipped} ${templateRows.skipped === 1 ? "has" : "have"} billing documents and will be kept; deactivate ${templateRows.skipped === 1 ? "it" : "them"} from the row menu.`}
            </p>
          </div>
          {(templateRows ? templateRows.removable > 0 : true) && (
            <button type="button" onClick={handleCleanupTemplateRows} disabled={cleaningTemplateRows}
              className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:bg-amber-700 hover:shadow-md disabled:opacity-60">
              <Trash2 size={14} /> {cleaningTemplateRows ? "Removing…" : templateRows ? `Remove ${templateRows.removable}` : "Remove all"}
            </button>
          )}
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden transition-shadow hover:shadow-[0_8px_30px_rgba(15,23,42,0.06)]">
        <div className="p-6 max-sm:p-4 border-b border-slate-100 bg-gradient-to-b from-slate-50/60 to-white">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
              <div className="relative flex-1 max-w-md max-sm:basis-full max-sm:max-w-none group/search">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 transition-colors group-focus-within/search:text-brand-600" />
                <input type="text" placeholder={getLabel("searchPlaceholder")} aria-label={getLabel("searchPlaceholder")} value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full pl-9 pr-8 py-2.5 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {search && <button onClick={() => setSearch("")} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700" aria-label="Clear search"><X size={14} /></button>}
              </div>
              <button onClick={() => setShowFilters(!showFilters)} title="Filters"
                className={`${iconBtn} relative ${showFilters || hasActiveFilters ? "bg-brand-50 border-brand-200 text-brand-600 hover:bg-brand-100" : iconBtnIdle}`}
                aria-label="Toggle filters" aria-pressed={showFilters}>
                <Filter size={18} />
                {hasActiveFilters && <span aria-hidden="true" className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-brand-600 ring-2 ring-white" />}
              </button>
              <div className="relative" ref={columnsRef}>
                <button onClick={() => setShowColumnSelector(!showColumnSelector)} title="Columns"
                  className={`${iconBtn} ${showColumnSelector ? "border-slate-300 bg-slate-50 text-slate-800" : iconBtnIdle}`}
                  aria-label="Choose visible columns" aria-pressed={showColumnSelector}>
                  <Columns size={18} />
                </button>
                {showColumnSelector && (
                  <div className="absolute top-full left-0 sm:left-auto sm:right-0 mt-2 bg-white border border-slate-200 rounded-xl shadow-xl shadow-slate-900/10 p-2 z-50 w-52">
                    <p className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider px-2 pt-1 pb-1.5">Visible columns</p>
                    {ALL_COLUMNS.map((col) => (
                      <label key={col.key} className={`flex items-center gap-2 py-1.5 text-sm px-2 rounded-lg transition-colors ${col.key === "name" ? "text-slate-400 cursor-not-allowed" : "text-slate-700 cursor-pointer hover:bg-slate-50"}`}>
                        <input type="checkbox" checked={col.key === "name" || visibleColumns.includes(col.key)} disabled={col.key === "name"}
                          onChange={() => setVisibleColumns((prev) => prev.includes(col.key) ? prev.filter((k) => k !== col.key) : [...prev, col.key])}
                          className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                        {col.label}
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <button onClick={handleRefresh} disabled={refreshing} title="Refresh" className={`${iconBtn} ${iconBtnIdle} disabled:opacity-50`} aria-label="Refresh list">
                <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {canEdit && <button onClick={openImport} className={textBtn}><Upload size={16} /> Import</button>}
              <div className="relative" ref={exportRef}>
                <button type="button" onClick={() => setExportOpen((o) => !o)} aria-haspopup="menu" aria-expanded={exportOpen}
                  className={`${textBtn} ${exportOpen ? "border-slate-300 bg-slate-50 text-slate-900" : ""}`}>
                  <Download size={16} /> Export <ChevronDown size={14} className={`transition-transform ${exportOpen ? "rotate-180" : ""}`} />
                </button>
                {exportOpen && (
                  <div role="menu" className="absolute right-0 top-full mt-2 bg-white border border-slate-200 rounded-xl shadow-xl shadow-slate-900/10 p-1.5 z-50 w-48">
                    {[{ f: "csv", label: "Export CSV", hint: "Spreadsheet", Icon: FileSpreadsheet }, { f: "json", label: "Export JSON", hint: "For integrations", Icon: FileJson }].map(({ f, label, hint, Icon }) => (
                      <button key={f} role="menuitem" type="button" onClick={() => { setExportOpen(false); handleExport(f); }}
                        className="group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-slate-50">
                        <Icon size={16} className="text-slate-400 transition-colors group-hover:text-brand-600" />
                        <span><span className="block text-sm text-slate-700 group-hover:text-slate-900">{label}</span><span className="block text-[11px] text-slate-400">{hint}</span></span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              {canEdit && <button onClick={openCreate} className="inline-flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-medium shadow-sm transition-all duration-150 hover:-translate-y-px hover:shadow-lg hover:shadow-brand/25 active:translate-y-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 max-sm:min-h-11"><Plus size={18} /> {getLabel("newButton")}</button>}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 mt-4" role="group" aria-label="Filter by status">
            {[{ value: "", label: "All" }, ...STATUS_OPTIONS.filter((o) => o.value !== "closed")].map((o) => (
              <button key={o.value || "all"} type="button" aria-pressed={statusFilter === o.value}
                onClick={() => { chooseStatus(o.value); setCurrentPage(1); }}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-all duration-150 ${statusFilter === o.value ? "bg-brand-600 text-white border-brand-600 shadow-sm shadow-brand/20" : "bg-white text-slate-600 border-slate-200 hover:-translate-y-px hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 hover:shadow-sm"}`}>
                {o.label}
                {kpiData && statusCount(o.value) != null && (
                  <span aria-hidden="true" className={`rounded-full px-1.5 text-[10px] font-semibold tabular-nums ${statusFilter === o.value ? "bg-white/20 text-white" : "bg-slate-100 text-slate-500"}`}>{statusCount(o.value)}</span>
                )}
              </button>
            ))}
          </div>

          {showFilters && (
            <div className="flex flex-wrap items-center gap-3 mt-4 pt-4 border-t border-slate-100">
              <FullLabelSelect value={statusFilter} onChange={(e) => { chooseStatus(e.target.value); setCurrentPage(1); }} aria-label="Status"
                className="px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="">All Statuses</option>
                {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </FullLabelSelect>
              <FullLabelSelect value={typeFilter} onChange={(e) => { setTypeFilter(e.target.value); setCurrentPage(1); }} aria-label="Type"
                className="px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                {CUSTOMER_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </FullLabelSelect>
              <FullLabelSelect value={currencyFilter} onChange={(e) => { setCurrencyFilter(e.target.value); setCurrentPage(1); }} aria-label="Currency"
                className="px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="">All Currencies</option>
                {getCurrencySelectOptions().map((c) => <option key={c.value} value={c.value}>{c.value}</option>)}
              </FullLabelSelect>
              <FullLabelSelect value={paymentTermsFilter} onChange={(e) => { setPaymentTermsFilter(e.target.value); setCurrentPage(1); }} aria-label="Payment terms"
                className="px-3 py-2 pr-7 border border-slate-200 rounded-xl text-sm bg-white transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                {PAYMENT_TERMS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </FullLabelSelect>
              <input type="number" min="0" placeholder="Min credit" aria-label="Minimum credit limit" value={creditLimitMin} onChange={(e) => { setCreditLimitMin(e.target.value); setCurrentPage(1); }}
                className="w-32 px-3 py-2 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              <input type="number" min="0" placeholder="Max credit" aria-label="Maximum credit limit" value={creditLimitMax} onChange={(e) => { setCreditLimitMax(e.target.value); setCurrentPage(1); }}
                className="w-32 px-3 py-2 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              <span className="flex items-center gap-2">
                <span className="text-xs font-medium text-slate-500">Created</span>
                <DateInput compact value={dateFrom} aria-label="Created from" onChange={(e) => { setDateFrom(e.target.value); setCurrentPage(1); }}
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                <span className="text-slate-400 text-sm">–</span>
                <DateInput compact value={dateTo} aria-label="Created to" min={dateFrom || undefined} onChange={(e) => { setDateTo(e.target.value); setCurrentPage(1); }}
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </span>
              {hasActiveFilters && (
                <button onClick={clearFilters} className="flex items-center gap-1 px-3 py-2 text-sm font-medium text-red-600 transition-colors hover:bg-red-50 rounded-xl">
                  <X size={14} /> Clear
                </button>
              )}
            </div>
          )}
          {overCreditLimit && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <ActiveUrlFilterChips overCreditLimit onClearOverCreditLimit={clearOverCreditLimit} />
              <button onClick={clearFilters} className="text-xs font-medium text-brand-600 hover:text-brand-700 hover:underline">Clear filters</button>
            </div>
          )}
        </div>

        {canEdit && selectedIds.size > 0 && (
          <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 px-6 max-sm:px-4 py-3 bg-brand-50/95 backdrop-blur border-b border-brand-100">
            <span className="text-sm font-semibold text-brand-700">{selectedIds.size} selected</span>
            <button type="button" onClick={() => { setSelectedIds(new Set()); setSelectAll(false); }} className="text-xs font-medium text-brand-600 transition-colors hover:text-brand-800 hover:underline">Clear</button>
            <div className="h-4 w-px bg-brand-200 mx-1" />
            <button onClick={() => handleBulkAction("activate")} disabled={bulkActionLoading} className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white text-emerald-700 ring-1 ring-emerald-200 rounded-lg text-xs font-medium transition-all hover:bg-emerald-600 hover:text-white hover:ring-emerald-600 hover:shadow-sm disabled:opacity-50"><UserCheck size={14} /> Activate</button>
            <button onClick={() => handleBulkAction("deactivate")} disabled={bulkActionLoading} className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white text-slate-700 ring-1 ring-slate-200 rounded-lg text-xs font-medium transition-all hover:bg-slate-700 hover:text-white hover:ring-slate-700 hover:shadow-sm disabled:opacity-50"><UserX size={14} /> Deactivate</button>
            <button onClick={() => handleBulkAction("suspend")} disabled={bulkActionLoading} className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white text-amber-700 ring-1 ring-amber-200 rounded-lg text-xs font-medium transition-all hover:bg-amber-600 hover:text-white hover:ring-amber-600 hover:shadow-sm disabled:opacity-50"><AlertCircle size={14} /> Suspend</button>
            <button onClick={handleBulkDelete} disabled={bulkActionLoading} className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white text-red-600 ring-1 ring-red-200 rounded-lg text-xs font-medium transition-all hover:bg-red-600 hover:text-white hover:ring-red-600 hover:shadow-sm disabled:opacity-50"><Trash2 size={14} /> Delete</button>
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
                <FullLabelSelect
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
                </FullLabelSelect>
              </label>
            </div>
            {customers.length === 0 ? (
              <div className="px-4 py-16 text-center">
                {renderEmpty()}
              </div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {customers.map((customer) => (
                  <li key={customer.id} className={`px-4 py-3 transition-colors ${selectedIds.has(customer.id) ? "bg-brand-50/60" : "active:bg-slate-50"}`}>
                    <div className="flex items-start gap-3">
                      <label className="-ml-3 flex h-11 w-11 shrink-0 items-center justify-center"><input type="checkbox" checked={selectedIds.has(customer.id)} onChange={() => handleSelectOne(customer.id)} className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" aria-label={`Select ${customerName(customer)}`} /></label>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          {renderName(customer, true)}
                          <div className="shrink-0 pt-2"><SharedStatusBadge status={customer.status} options={STATUS_OPTIONS} icon={STATUS_ICONS[customer.status] || Clock} /></div>
                        </div>
                        {showCol("contact") && (customer.email || customer.phone || canEdit) && (
                          <div className="mt-1 flex flex-col gap-0.5">
                            {customer.email && <a href={`mailto:${customer.email}`} className="flex min-w-0 items-center gap-1 text-xs text-slate-500 hover:text-brand-600"><Mail size={12} className="shrink-0" /><span className="truncate">{customer.email}</span></a>}
                            {!customer.email && renderAddEmail(customer)}
                            {customer.phone && <a href={`tel:${customer.phone}`} className="flex items-center gap-1 text-xs text-slate-500 hover:text-brand-600"><Phone size={12} />{customer.phone}</a>}
                          </div>
                        )}
                        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                          {showCol("outstanding") && (
                            <div><dt className="text-slate-500">Outstanding</dt><dd className={`font-medium ${parseFloat(customer.outstanding_balance || 0) > 0 ? "text-amber-600" : "text-slate-800"}`}>{formatDisplayCurrency(customer.outstanding_balance || 0, baseCurrency)}</dd></div>
                          )}
                          {showCol("revenue") && (
                            <div><dt className="text-slate-500">Revenue</dt><dd className="font-medium text-slate-800">{formatDisplayCurrency(customer.total_revenue || 0, baseCurrency)}</dd></div>
                          )}
                          {showCol("credit_limit") && (
                            <div><dt className="text-slate-500">Credit Limit</dt><dd className="font-medium text-slate-800">{formatDisplayCurrency(customer.credit_limit || 0, baseCurrency)}</dd></div>
                          )}
                          {showCol("company") && (
                            <div className="min-w-0"><dt className="text-slate-500">Company</dt><dd className="truncate text-slate-600">{isTemplateRow(customer) ? "—" : customer.company_name || "—"}</dd></div>
                          )}
                          {showCol("customer_type") && (
                            <div><dt className="text-slate-500">Type</dt><dd className="capitalize text-slate-600">{customer.customer_type?.replace(/_/g, " ") || "—"}</dd></div>
                          )}
                          {showCol("currency") && (
                            <div><dt className="text-slate-500">Currency</dt><dd className="text-slate-600">{customer.currency || "—"}</dd></div>
                          )}
                          {showCol("payment_terms") && (
                            <div><dt className="text-slate-500">Terms</dt><dd className="capitalize text-slate-600">{customer.payment_terms?.replace(/_/g, " ") || "—"}</dd></div>
                          )}
                          {showCol("created_at") && (
                            <div><dt className="text-slate-500">Created</dt><dd className="text-slate-600">{formatDisplayDate(customer.created_at)}</dd></div>
                          )}
                        </dl>
                        <div className="mt-2 flex items-center justify-end gap-1">
                          <button onClick={() => viewCustomer(customer)} className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-brand-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30" title="View" aria-label={`View ${customerName(customer)}`}><Eye size={16} /></button>
                          {canEdit && <button onClick={() => editRow(customer)} className="inline-flex h-11 w-11 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit" aria-label={`Edit ${customerName(customer)}`}><Pencil size={16} /></button>}
                          {canEdit && <CustomerRowActions {...rowActionProps(customer)} size="lg" />}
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
              <tr className="sticky top-0 z-[1] bg-slate-50/95 backdrop-blur border-b border-slate-200">
                <th scope="col" className="pl-6 pr-3 py-3 w-10"><input type="checkbox" checked={selectAll} onChange={(e) => handleSelectAll(e.target.checked)} className="rounded border-slate-300 text-brand-600 focus:ring-brand/30 cursor-pointer" aria-label={`Select all ${plural.toLowerCase()}`} /></th>
                <SortHeader field="name" label="Name" />
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("contact") ? "hidden" : ""}`}>Contact</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("company") ? "hidden" : ""}`}>Company</th>
                <SortHeader field="status" label="Status" />
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("customer_type") ? "hidden" : ""}`}>Type</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("currency") ? "hidden" : ""}`}>Currency</th>
                <th scope="col" className={`px-3 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("payment_terms") ? "hidden" : ""}`}>Terms</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("credit_limit") ? "hidden" : ""}`}>Credit Limit</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("outstanding") ? "hidden" : ""}`}>Outstanding</th>
                <th scope="col" className={`px-3 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider ${!showCol("revenue") ? "hidden" : ""}`}>Revenue</th>
                <SortHeader field="created_at" label="Created" />
                <th scope="col" className="pl-3 pr-6 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider"><span className="sr-only sm:not-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {customers.length === 0 ? (
                <tr><td colSpan={13} className="px-4 py-16 text-center">
                  {renderEmpty()}
                </td></tr>
              ) : customers.map((customer) => {
                const selected = selectedIds.has(customer.id);
                const name = customerName(customer);
                return (
                <tr key={customer.id} tabIndex={0}
                  className={`group/row relative transition-colors duration-150 focus:outline-2 focus:outline-brand-400 focus:outline-offset-[-2px] ${selected ? "bg-brand-50/60 hover:bg-brand-50" : "hover:bg-slate-50/80"}`}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === "Enter") { e.preventDefault(); viewCustomer(customer); }
                    if (e.key === "Escape") { e.preventDefault(); setSelectedIds(new Set()); setSelectAll(false); }
                  }}>
                  <td className="relative pl-6 pr-3 py-3">
                    <span aria-hidden="true" className={`absolute inset-y-0 left-0 w-0.5 transition-colors ${selected ? "bg-brand-500" : "bg-transparent group-hover/row:bg-brand-300"}`} />
                    <input type="checkbox" checked={selected} onChange={() => handleSelectOne(customer.id)} className="rounded border-slate-300 text-brand-600 focus:ring-brand/30 cursor-pointer" aria-label={`Select ${name}`} />
                  </td>
                  <td className="px-3 py-3">{renderName(customer)}</td>
                  <td className={`px-3 py-3 ${!showCol("contact") ? "hidden" : ""}`}>
                    <div className="flex flex-col gap-0.5">
                      {customer.email && <a href={`mailto:${customer.email}`} className="flex items-center gap-1 text-xs text-slate-500 transition-colors hover:text-brand-600" title={`Email ${customer.email}`}><Mail size={12} className="shrink-0" /><span className="truncate max-w-[200px]">{customer.email}</span></a>}
                      {customer.phone && <a href={`tel:${customer.phone}`} className="flex items-center gap-1 text-xs text-slate-500 transition-colors hover:text-brand-600"><Phone size={12} className="shrink-0" />{customer.phone}</a>}
                      {!customer.email && renderAddEmail(customer)}
                      {!customer.email && !customer.phone && !canEdit && <span className="text-xs text-slate-400">—</span>}
                    </div>
                  </td>
                  <td className={`px-3 py-3 text-sm text-slate-600 ${!showCol("company") ? "hidden" : ""}`}><span className="block truncate max-w-[200px]" title={customer.company_name || ""}>{isTemplateRow(customer) ? "—" : customer.company_name || "—"}</span></td>
                  <td className={`px-3 py-3 ${!showCol("status") ? "hidden" : ""}`}><SharedStatusBadge status={customer.status} options={STATUS_OPTIONS} icon={STATUS_ICONS[customer.status] || Clock} /></td>
                  <td className={`px-3 py-3 text-xs text-slate-500 capitalize ${!showCol("customer_type") ? "hidden" : ""}`}>{customer.customer_type?.replace(/_/g, " ") || "—"}</td>
                  <td className={`px-3 py-3 text-xs text-slate-500 ${!showCol("currency") ? "hidden" : ""}`}>{customer.currency || "—"}</td>
                  <td className={`px-3 py-3 text-xs text-slate-500 capitalize ${!showCol("payment_terms") ? "hidden" : ""}`}>{customer.payment_terms?.replace(/_/g, " ") || "—"}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium tabular-nums text-slate-800 ${!showCol("credit_limit") ? "hidden" : ""} whitespace-nowrap`}>{formatDisplayCurrency(customer.credit_limit || 0, baseCurrency)}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium tabular-nums ${!showCol("outstanding") ? "hidden" : ""} ${parseFloat(customer.outstanding_balance || 0) > 0 ? "text-amber-600" : "text-slate-800"} whitespace-nowrap`}>{formatDisplayCurrency(customer.outstanding_balance || 0, baseCurrency)}</td>
                  <td className={`px-3 py-3 text-right text-sm font-medium tabular-nums text-slate-800 ${!showCol("revenue") ? "hidden" : ""} whitespace-nowrap`}>{formatDisplayCurrency(customer.total_revenue || 0, baseCurrency)}</td>
                  <td className={`px-3 py-3 text-xs text-slate-500 whitespace-nowrap ${!showCol("created_at") ? "hidden" : ""}`}>{formatDisplayDate(customer.created_at)}</td>
                  <td className="pl-3 pr-6 py-3 text-right">
                    <div className="flex items-center justify-end gap-0.5">
                      <button onClick={() => viewCustomer(customer)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 opacity-70 transition-all group-hover/row:opacity-100 hover:bg-white hover:text-brand-600 hover:shadow-sm hover:ring-1 hover:ring-slate-200 focus:opacity-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30" title="View" aria-label={`View ${name}`}><Eye size={15} /></button>
                      {canEdit && <button onClick={() => editRow(customer)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 opacity-70 transition-all group-hover/row:opacity-100 hover:bg-white hover:text-blue-600 hover:shadow-sm hover:ring-1 hover:ring-slate-200 focus:opacity-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit" aria-label={`Edit ${name}`}><Pencil size={15} /></button>}
                      {canEdit && <CustomerRowActions {...rowActionProps(customer)} />}
                    </div>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        )}

        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {total} total {total === 1 ? singular.toLowerCase() : plural.toLowerCase()}
        </Pagination>
      </div>

      {showCreateModal && renderCreateModal()}
      {showEditModal && renderEditModal()}
      {showImportModal && (
        <CustomerImportWizard
          onClose={() => setShowImportModal(false)}
          onImported={handleImportImported}
          customerLimit={customerLimit}
          terminology={{ singular, plural }}
          onViewSubscription={() => { setShowImportModal(false); navigate(SUBSCRIPTION_PAGE); }}
        />
      )}
      {limitPrompt && (
        <Modal open onClose={() => setLimitPrompt(null)} size="md" tone="warning"
          title={limitPrompt === "import" ? `Can't import ${plural.toLowerCase()}` : `Can't add a new ${singular.toLowerCase()}`}>
          <SubscriptionLimitReached
            error={customerLimitError(customerLimit)}
            terminology={{ singular, plural }}
            onClose={() => setLimitPrompt(null)}
            onPrimaryAction={() => { setLimitPrompt(null); navigate(SUBSCRIPTION_PAGE); }}
            primaryActionLabel="Upgrade plan"
          />
        </Modal>
      )}
      {ConfirmationDialog}
    </HRPage>
  );
}
