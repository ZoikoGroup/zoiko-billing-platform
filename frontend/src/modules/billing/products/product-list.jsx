import TaxCodeDialog from "./tax-code-dialog";
import PriceIncludesTaxDialog from "./price-includes-tax-dialog";
import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import {
  Package, Search, Filter, X, ChevronDown, ArrowUpDown, RefreshCw, Download, Plus, AlertCircle, CheckCircle, Clock, Archive, Image, Eye, Copy, RotateCcw, CreditCard, Upload, Sparkles, Trash2, Loader2, Pencil,
  Boxes, Gauge, Layers, Tag, Percent } from "lucide-react";

import HRPage from "../../../components/HRPage";
import { Button, Modal } from "../../../components/billing-ui";
import { productApi } from "../../../service/billingService";
import { formatDisplayDate, formatDisplayCurrency } from "../../../utils/billing-helpers";
import { CurrencyPicker } from "../../../components/OptionPicker";
import { getCurrencySelectOptions, amountInputProps, amountDecimalsError } from "../../../utils/currency";

// R3-3: default, list and cost price are money in the product's currency: at most that currency's decimals.
function productAmountError(p, fallbackCurrency) {
  const cur = p.currency || fallbackCurrency;
  return amountDecimalsError(p.default_price, cur, "Default price") || amountDecimalsError(p.original_price, cur, "Original price")
    || amountDecimalsError(p.cost_price, cur, "Cost price");
}
import { useCurrency } from "../utils/CurrencyContext";
import useLatestRequest from "../utils/useLatestRequest";
import useMediaQuery, { BELOW_SM } from "../../../hooks/useMediaQuery";
import ImportWizardModal from "./import-wizard";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";
import { useConfirmationDialog, PageSkeleton, SuccessMessage, ErrorState, Pagination, StatusBadge } from "../../../components/billing-shared";
import { productNameError, PRODUCT_NAME_MAX } from "./product-name";
import { productPriceError } from "./product-price";
import { taxRateProblem } from "../tax/tax-helpers";
import { useSellerEntities } from "../tax/seller-entity-picker";
import { CompanyField, ManualTaxHeading, TaxCodeField, TaxCodeNotice, manualTaxHidden, requestTaxCode, taxNameFor, useProductTaxSetup, withSeller } from "./ProductTaxFields";

const PRODUCT_STATUS_BADGE_OPTIONS = [
  { value: "active", label: "active", color: "bg-green-100 text-green-700" },
  { value: "inactive", label: "inactive", color: "bg-slate-100 text-slate-700" },
  { value: "archived", label: "archived", color: "bg-slate-100 text-slate-600" },
];

const ITEMS_PER_PAGE = 10;
const MOST_PER_REQUEST = 200;             // the server never returns more in one page, nor takes more tax codes in one request

// A large selection goes in portions, and the answers are added up.
async function inPortions(ids, send) {
  const all = { updated: [], failed: [] };
  for (let i = 0; i < ids.length; i += MOST_PER_REQUEST) {
    const answer = await send(ids.slice(i, i + MOST_PER_REQUEST));
    all.updated.push(...(answer?.updated || []));
    all.failed.push(...(answer?.failed || []));
  }
  return all;
}

const IMAGE_FALLBACK_SRC = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2394a3b8' stroke-width='1.5'%3E%3Crect x='3' y='3' width='18' height='18' rx='2'/%3E%3Ccircle cx='8.5' cy='8.5' r='1.5'/%3E%3Cpath d='M21 15l-5-5L5 21'/%3E%3C/svg%3E";

function initialUrlFilter(key, options) {
  if (typeof window === "undefined") return "";
  const v = new URLSearchParams(window.location.search).get(key) || "";
  return options.some((o) => o.value === v) ? v : "";
}

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "archived", label: "Archived (Deleted)" },
];

const TYPE_OPTIONS = [
  { value: "service", label: "Service" },
  { value: "good", label: "Good" },
  { value: "subscription", label: "Subscription" },
  { value: "usage", label: "Usage-Based" },
  { value: "retainer", label: "Retainer" },
  { value: "other", label: "Other" },
];

// Light colour per product type: the avatar and the Type chip share it so a
// row's type reads at a glance.
const TYPE_STYLES = {
  service: { chip: "bg-sky-50 text-sky-700 ring-sky-100", avatar: "from-sky-400 to-sky-600" },
  good: { chip: "bg-emerald-50 text-emerald-700 ring-emerald-100", avatar: "from-emerald-400 to-emerald-600" },
  subscription: { chip: "bg-violet-50 text-violet-700 ring-violet-100", avatar: "from-violet-400 to-violet-600" },
  usage: { chip: "bg-amber-50 text-amber-700 ring-amber-100", avatar: "from-amber-400 to-orange-500" },
  retainer: { chip: "bg-cyan-50 text-cyan-700 ring-cyan-100", avatar: "from-cyan-400 to-cyan-600" },
  other: { chip: "bg-slate-100 text-slate-600 ring-slate-200", avatar: "from-slate-400 to-slate-600" },
};
const typeStyle = (t) => TYPE_STYLES[t] || TYPE_STYLES.other;

const BILLING_FREQUENCY_OPTIONS = [
  { value: "one_time", label: "One Time" },
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "yearly", label: "Yearly" },
  { value: "usage_based", label: "Usage Based" },
  { value: "recurring", label: "Recurring" },
];

const SORT_FIELDS = [
  { key: "name", label: "Name" },
  { key: "code", label: "Code" },
  { key: "default_price", label: "Price" },
  { key: "created_at", label: "Created" },
];

const COLUMN_OPTIONS = [
  { key: "name", label: "Product" },
  { key: "code", label: "Code" },
  { key: "default_price", label: "Price" },
  { key: "product_type", label: "Type" },
  { key: "status", label: "Status" },
  { key: "created_at", label: "Created" },
  { key: "image", label: "Image" },
];

export default function ProductListPage() {
  const { baseCurrency } = useCurrency();
  const navigate = useNavigate();
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const [products, setProducts] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const searchInputRef = useRef(null);
  // Deep links from the products dashboard/reports (?status=active, ?type=good)
  // start the list filtered; anything unknown is ignored.
  const [statusFilter, setStatusFilter] = useState(() => initialUrlFilter("status", STATUS_OPTIONS));
  const [typeFilter, setTypeFilter] = useState(() => initialUrlFilter("type", TYPE_OPTIONS));
  const [categoryFilter, setCategoryFilter] = useState("");
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [showFilters, setShowFilters] = useState(false);

  const [sortField, setSortField] = useState("name");
  const [sortDir, setSortDir] = useState("asc");
  const [currentPage, setCurrentPage] = useState(1);

  const [selectedIds, setSelectedIds] = useState(new Set());
  const [selectingAll, setSelectingAll] = useState(false);
  const selectAll = products.length > 0 && products.every((p) => selectedIds.has(p.id));       // this page
  const isPhone = useMediaQuery(BELOW_SM);

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [editProduct, setEditProduct] = useState(null);
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState(null);
  const [showAdvancedCreate, setShowAdvancedCreate] = useState(false);
  const [showAdvancedEdit, setShowAdvancedEdit] = useState(false);
  const [duplicatingId, setDuplicatingId] = useState(null);

  const [categories, setCategories] = useState([]);
  // GET /products/catalog-summary: one query for the KPI cards (active /
  // inactive / archived / goods, meters, plans). Optional: the page works
  // without it (older backends, tests that don't mock it).
  const [summary, setSummary] = useState(null);
  const [summaryLoading, setSummaryLoading] = useState(true);

  const [taxCodesFor, setTaxCodesFor] = useState(null);         // item 247: the product ids under review
  const [settingIncludesTax, setSettingIncludesTax] = useState(false);       // item 321
  const [bulkActionLoading, setBulkActionLoading] = useState(false);
  const [successMessage, setSuccessMessage] = useState(null);
  const { entities: companies } = useSellerEntities();
  const taxSetup = useProductTaxSetup(companies);
  const [taxCodeNotice, setTaxCodeNotice] = useState(null);

  const [visibleColumns, setVisibleColumns] = useState(new Set(COLUMN_OPTIONS.map((c) => c.key)));
  const [showColumnMenu, setShowColumnMenu] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [exportLoading, setExportLoading] = useState(false);

  const [newProduct, setNewProduct] = useState({
    name: "", code: "", default_price: "", description: "", product_type: "service", is_active: true, image_url: "",
    category_id: "", brand: "", billing_frequency: "one_time", default_discount: "", invoice_description: "",
    currency: baseCurrency, original_price: "", country: "", gst_vat_group: "",
  });

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    const handler = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      }
      if (e.key === "Escape" && document.activeElement === searchInputRef.current) {
        searchInputRef.current.blur();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // pageOverride lets a caller that just reset currentPage to 1 (e.g. after
  // create/duplicate/import) fetch page 1 immediately, instead of racing
  // React's async state update: setCurrentPage(1) followed by fetchProducts()
  // in the same synchronous block would otherwise still read the OLD
  // currentPage/safePage from this closure, briefly (or, on out-of-order
  // network responses, persistently) showing the wrong page.
  //
  // clearFilters is the same fix applied to search/status/type/category/
  // currency: a bulk import's success callback calls the matching
  // setXFilter("") setters for the visible dropdowns, but -- same stale-
  // closure problem -- an immediately-following fetchProducts() call would
  // still read the OLD filter values from THIS closure, not the ones just
  // set. A leftover filter (e.g. "Active" status, or a search term) then
  // hides the very rows the import just created, making a fully successful
  // import look like it silently did nothing.
  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  // Item 385: with no status chosen the list is the "Catalog" card: active and inactive. (Without a status the server returns
  // only active ones, which is what the product pickers on invoices need.)
  const listFilters = useMemo(() => ({
    search_term: debouncedSearch || undefined, product_type: typeFilter || undefined, status: statusFilter || "not_archived",
    category_id: categoryFilter || undefined, currency: currencyFilter || undefined,
  }), [debouncedSearch, typeFilter, statusFilter, categoryFilter, currencyFilter]);
  const fetchProducts = useCallback(async (isInitial = false, pageOverride = null, clearFilters = false) => {
    const isCurrent = beginRequest();
    try {
      setError(null);
      if (!isInitial) setRefreshing(true);

      const data = await productApi.list({ ...(clearFilters ? { status: "not_archived" } : listFilters), page: pageOverride ?? safePage,
        per_page: ITEMS_PER_PAGE, sort_by: sortField, sort_order: sortDir });
      if (!isCurrent()) return;
      const items = data?.items || data?.data || data || [];
      setProducts(Array.isArray(items) ? items : []);
      setTotal(data?.total || items.length || 0);
      setSelectedIds(new Set());
    } catch (err) {
      if (!isCurrent()) return;
      setError(err.message || "Failed to load products");
      setProducts([]);
      setTotal(0);
    } finally {
      if (isCurrent()) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [beginRequest, safePage, listFilters, sortField, sortDir]);

  useEffect(() => { fetchProducts(true); }, [fetchProducts]);
  useEffect(() => { fetchCategories(); }, []);
  useEffect(() => {
    if (currentPage > totalPages && totalPages > 0) setCurrentPage(totalPages);
  }, [totalPages, currentPage]);

  const fetchCategories = useCallback(async () => {
    try {
      const data = await productApi.listCategories({ root_only: true });
      const items = data?.items || data?.data || data || [];
      setCategories(Array.isArray(items) ? items : []);
    } catch (err) {
      // Non-fatal: the page still works without categories (filter/form
      // dropdowns just show no options), but a silent failure gave no way
      // to tell "no categories exist" apart from "the request failed".
      console.error("[ProductList] Failed to load categories:", err);
    }
  }, []);

  const loadSummary = useCallback(async () => {
    if (typeof productApi.getCatalogSummary !== "function") { setSummaryLoading(false); return; }
    try {
      setSummary((await productApi.getCatalogSummary()) || null);
    } catch {
      setSummary(null);
    } finally {
      setSummaryLoading(false);
    }
  }, []);
  useEffect(() => { loadSummary(); }, [loadSummary]);
  // Every create / edit / archive / restore / import ends with a success
  // message, so refresh the counts then rather than on every list fetch.
  useEffect(() => { if (successMessage) loadSummary(); }, [successMessage, loadSummary]);

  const handleRefresh = () => { setRefreshing(true); fetchProducts(); loadSummary(); };

  const handleSort = (field) => {
    if (sortField === field) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSortField(field); setSortDir("asc"); }
    setCurrentPage(1);
  };

  const handleSelectAll = (checked) => {
    if (checked) setSelectedIds(new Set(products.map((p) => p.id)));
    else setSelectedIds(new Set());
  };

  // Every product the list is showing, on all its pages, for the bulk actions (item 385).
  const selectEveryPage = async () => {
    setSelectingAll(true);
    try {
      const ids = [];
      for (let page = 1; ; page += 1) {
        const data = await productApi.list({ ...listFilters, page, per_page: MOST_PER_REQUEST, sort_by: "name", sort_order: "asc" });
        const items = data?.items || [];
        ids.push(...items.map((p) => p.id));
        if (!items.length || ids.length >= (data?.total || 0)) break;
      }
      setSelectedIds(new Set(ids));
    } catch (err) {
      setError(err.message || "The products could not be selected.");
    } finally {
      setSelectingAll(false);
    }
  };

  const handleSelectOne = (id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBulkAction = async (action) => {
    if (selectedIds.size === 0) return;
    setBulkActionLoading(true);
    try {
      const ids = Array.from(selectedIds);
      const statusByAction = { activate: "active", deactivate: "inactive", archive: "archived", restore: "restored" };
      const result = await inPortions(ids, (part) => productApi.bulkStatus(part, statusByAction[action]));
      const failed = result?.failed || [];
      setSelectedIds(new Set());
      fetchProducts();
      const done = ids.length - failed.length;
      if (done) { setSuccessMessage(`${done} product(s) ${action}d successfully`); setTimeout(() => setSuccessMessage(null), 4000); }
      if (failed.length > 0) setError(`${failed.length} selected product(s) could not be updated.`);
    } catch (err) {
      setError(err.message || "Bulk action failed");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleBulkIncludesTax = async (value) => {
    setBulkActionLoading(true);
    try {
      const result = await inPortions(Array.from(selectedIds), (part) => productApi.bulkTaxInclusive(part, value));
      const done = result?.updated?.length || 0, failed = result?.failed?.length || 0;
      setSettingIncludesTax(false);
      setSelectedIds(new Set());
      fetchProducts();
      if (done) { setSuccessMessage(`Price includes tax is now ${value ? "Yes" : "No"} for ${done} product(s)`); setTimeout(() => setSuccessMessage(null), 4000); }
      if (failed) setError(`${failed} selected product(s) could not be updated.`);
    } catch (err) {
      setSettingIncludesTax(false);
      setError(err.message || "The products could not be updated");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    const ok = await confirm({ title: "Delete products", message: `Delete ${selectedIds.size} selected product(s)? This action cannot be undone.`, confirmLabel: "Delete" });
    if (!ok) return;
    setBulkActionLoading(true);
    try {
      const ids = Array.from(selectedIds);
      await inPortions(ids, (part) => productApi.bulkDelete(part));
      setSelectedIds(new Set());
      fetchProducts();
      setSuccessMessage(`${ids.length} product(s) deleted`);
      setTimeout(() => setSuccessMessage(null), 4000);
    } catch (err) {
      setError(err.message || "Failed to delete products");
    } finally {
      setBulkActionLoading(false);
    }
  };

  const handleDeleteProduct = async (id, name) => {
    const ok = await confirm({ title: "Delete product", message: `Delete product "${name}"? This action cannot be undone.`, confirmLabel: "Delete" });
    if (!ok) return;
    try {
      await productApi.delete(id);
      fetchProducts();
      setSuccessMessage(`Product "${name}" deleted`);
      setTimeout(() => setSuccessMessage(null), 4000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to delete product");
    }
  };

  const handleRestoreProduct = async (id) => {
    try {
      await productApi.restore(id);
      fetchProducts();
      setSuccessMessage("Product restored successfully");
      setTimeout(() => setSuccessMessage(null), 4000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to restore product");
    }
  };

  const hasActiveFilters = Boolean(search || statusFilter || typeFilter || categoryFilter || currencyFilter);
  // Resetting the applied filters/page re-creates fetchProducts, and the
  // fetch effect above then loads the unfiltered list from fresh state -- an
  // explicit fetch here as well sent the same request twice (BUG-12.2). If
  // nothing applied changed (only an un-debounced search was typed), the list
  // already shows the unfiltered result and no request is needed.
  const clearAllFilters = () => {
    setSearch(""); setDebouncedSearch("");
    setStatusFilter(""); setTypeFilter(""); setCategoryFilter(""); setCurrencyFilter("");
    setCurrentPage(1);
  };

  const handleDuplicateProduct = async (id) => {
    if (duplicatingId) return;
    setDuplicatingId(id);
    try {
      await productApi.duplicate(id);
      setSearch(""); setDebouncedSearch("");
      setStatusFilter(""); setTypeFilter(""); setCategoryFilter(""); setCurrencyFilter("");
      setCurrentPage(1);
      fetchProducts(false, 1, true);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to duplicate product");
    } finally {
      setDuplicatingId(null);
    }
  };

  const handleExport = async (scope = "all", format = "csv") => {
    setExportLoading(true);
    setShowExportMenu(false);
    try {
      const ids = scope === "selected" ? Array.from(selectedIds) : null;
      const filters = scope === "filtered" ? {
        search_term: debouncedSearch || undefined,
        product_type: typeFilter || undefined,
        status: statusFilter || undefined,
        category_id: categoryFilter || undefined,
        currency: currencyFilter || undefined,
      } : null;
      await productApi.exportCatalog({ format, scope, ids, filters });
    } catch (err) {
      setError(err.message || "Export failed");
    } finally {
      setExportLoading(false);
    }
  };

  const handleCreate = async () => {
    setFormLoading(true);
    setFormError(null);

    const nameError = productNameError(newProduct.name);
    if (nameError) { setFormError(nameError); setFormLoading(false); return; }
    const taxError = taxRateProblem(newProduct.tax_percentage, { required: false });
    if (taxError) { setFormError(taxError); setFormLoading(false); return; }
    const price = parseFloat(newProduct.default_price || 0);
    const discount = parseFloat(newProduct.default_discount || 0);
    const priceError = productPriceError(newProduct);
    if (priceError) { setFormError(priceError); setFormLoading(false); return; }
    if (discount < 0 || discount > 100) { setFormError("Default discount must be between 0 and 100."); setFormLoading(false); return; }
    const amountError = productAmountError(newProduct, baseCurrency);
    if (amountError) { setFormError(amountError); setFormLoading(false); return; }

    try {
      const { tax_code_choice: taxCode, currency_picked: _picked, ...fields } = newProduct;
      const created = await productApi.create({
        ...fields,
        category_id: newProduct.category_id ? parseInt(newProduct.category_id) : undefined,
        default_price: price,
        default_discount: discount,
        original_price: newProduct.original_price ? parseFloat(newProduct.original_price) : undefined,
        country: newProduct.country || undefined,
        gst_vat_group: newProduct.gst_vat_group || undefined,
        image_url: newProduct.image_url || undefined,
        brand: newProduct.brand || undefined,
        invoice_description: newProduct.invoice_description || undefined,
      });
      setTaxCodeNotice(await requestTaxCode(created?.id, taxCode));
      setShowCreateModal(false);
      setNewProduct({ name: "", code: "", default_price: "", description: "", product_type: "service", is_active: true, image_url: "", category_id: "", brand: "", billing_frequency: "one_time", default_discount: "", invoice_description: "", currency: baseCurrency, original_price: "", country: "", gst_vat_group: "" });
      setSearch(""); setDebouncedSearch("");
      setStatusFilter(""); setTypeFilter(""); setCategoryFilter(""); setCurrencyFilter("");
      setCurrentPage(1);
      fetchProducts(false, 1, true);
    } catch (err) {
      setFormError(err.message || "Failed to create product");
    } finally {
      setFormLoading(false);
    }
  };

  const handleUpdate = async () => {
    if (!editProduct) return;
    setFormLoading(true);
    setFormError(null);

    const nameError = productNameError(editProduct.name);
    if (nameError) { setFormError(nameError); setFormLoading(false); return; }
    const taxError = taxRateProblem(editProduct.tax_percentage, { required: false });
    if (taxError) { setFormError(taxError); setFormLoading(false); return; }
    const price = parseFloat(editProduct.default_price || 0);
    const discount = parseFloat(editProduct.default_discount || 0);
    const priceError = productPriceError(editProduct);
    if (priceError) { setFormError(priceError); setFormLoading(false); return; }
    if (discount < 0 || discount > 100) { setFormError("Default discount must be between 0 and 100."); setFormLoading(false); return; }
    const amountError = productAmountError(editProduct, baseCurrency);
    if (amountError) { setFormError(amountError); setFormLoading(false); return; }

    try {
      const { tax_code_choice: taxCode, currency_picked: _picked, ...fields } = editProduct;
      await productApi.update(editProduct.id, {
        ...fields,
        category_id: editProduct.category_id ? parseInt(editProduct.category_id) : null,
        default_price: price,
        default_discount: discount,
        original_price: editProduct.original_price ? parseFloat(editProduct.original_price) : null,
        country: editProduct.country || null,
        gst_vat_group: editProduct.gst_vat_group || null,
        image_url: editProduct.image_url || null,
        brand: editProduct.brand || null,
        invoice_description: editProduct.invoice_description || null,
      });
      setTaxCodeNotice(await requestTaxCode(editProduct.id, taxCode));
      setShowEditModal(false);
      setEditProduct(null);
      fetchProducts();
    } catch (err) {
      setFormError(err.message || "Failed to update product");
    } finally {
      setFormLoading(false);
    }
  };

  const toggleColumn = (key) => {
    setVisibleColumns((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const SortHeader = ({ field, label }) => (
    <th scope="col" className="px-4 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">
      <div
        role="button"
        tabIndex={0}
        className="flex items-center gap-1 cursor-pointer select-none hover:text-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 rounded"
        onClick={() => handleSort(field)}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleSort(field); } }}
      >
        {label}
        <ArrowUpDown size={12} className={`${sortField === field ? "text-brand-600" : "text-slate-300"}`} />
      </div>
    </th>
  );

  const isSubscriptionType = (data) => data.product_type === "subscription";
  const isUsageType = (data) => data.product_type === "usage";
  const isPhysicalType = (data) => data.product_type === "good";
  const isServiceType = (data) => data.product_type === "service";

  const pricingModelFor = (data) => {
    const freq = data.billing_frequency || "";
    if (data.product_type === "usage" || freq === "usage_based") return { label: "Usage Based", cls: "bg-amber-100 text-amber-700" };
    if (freq === "one_time") return { label: "One-Time", cls: "bg-slate-100 text-slate-600" };
    if (["monthly", "quarterly", "yearly", "semi_annual"].includes(freq)) return { label: "Subscription", cls: "bg-emerald-100 text-emerald-700" };
    if (freq === "recurring") return { label: "Recurring", cls: "bg-violet-100 text-violet-700" };
    return { label: "One-Time", cls: "bg-slate-100 text-slate-600" };
  };

  const getFrequencyForType = (productType) => {
    const map = {
      good: "one_time",
      service: "one_time",
      subscription: "monthly",
      usage: "usage_based",
      retainer: "monthly",
    };
    return map[productType] || "one_time";
  };

  const handleTypeChange = (value, data, setData) => {
    // Every type gets an explicit is_subscribable/is_usage_billable pair --
    // "retainer" and "other" used to fall through with neither branch
    // matching, silently carrying over whatever flags were set by a
    // PREVIOUSLY selected type (e.g. switching Subscription -> Retainer kept
    // is_subscribable: true).
    const updates = {
      product_type: value,
      billing_frequency: getFrequencyForType(value),
      is_subscribable: value === "subscription",
      is_usage_billable: value === "usage",
    };
    setData((p) => ({ ...p, ...updates }));
  };

  // formError is shared by the Create and Edit modals; without clearing it on
  // open/cancel, a failed Create attempt's message would still be showing the
  // next time the (unrelated) Edit modal opens.
  // Next auto-generated code (preview, nothing reserved) and the SKU rule,
  // shown under the code field of the CREATE form.
  const [codeInfo, setCodeInfo] = useState(null);
  const loadCodeInfo = () => {
    Promise.resolve().then(() => productApi.nextCode()).then((r) => setCodeInfo(r || null)).catch(() => setCodeInfo(null));
  };
  const openCreateModal = () => { setFormError(null); fetchCategories(); loadCodeInfo(); setShowCreateModal(true); };
  const closeCreateModal = () => { setShowCreateModal(false); setFormError(null); };
  const openEditModal = (product) => { setFormError(null); fetchCategories(); setEditProduct({ ...product }); setShowEditModal(true); };
  const closeEditModal = () => { setShowEditModal(false); setFormError(null); };

  const renderFormFields = (data, setData, showAdvanced, setShowAdvanced, includeImage = true) => (
    <div className="space-y-6">
      {/* ── Basic Information ── */}
      <div>
        <h4 className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3 flex items-center gap-1.5">
          <Package size={14} className="text-brand-500" /> Basic Information
        </h4>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="product-name" className="block text-sm font-medium text-slate-700 mb-1">Product Name *</label>
            {(() => {
              // Validate as the user types, but don't shout "required" at an
              // untouched empty field in a fresh form.
              const nameErr = data.name ? productNameError(data.name) : null;
              return (
                <>
                  <input id="product-name" type="text" value={data.name || ""} maxLength={PRODUCT_NAME_MAX}
                    onChange={(e) => setData((p) => ({ ...p, name: e.target.value }))}
                    aria-invalid={nameErr ? true : undefined}
                    aria-describedby={nameErr ? "product-name-error" : undefined}
                    className={`w-full px-4 py-2.5 border rounded-xl text-sm focus:outline-none focus:ring-2 ${nameErr ? "border-red-300 focus:ring-red-200" : "border-slate-300 focus:ring-brand/30"}`} />
                  {nameErr && (
                    <p id="product-name-error" role="alert" className="mt-1 text-xs text-red-600">{nameErr}</p>
                  )}
                </>
              );
            })()}
          </div>
          <div>
            <label htmlFor="product-code" className="block text-sm font-medium text-slate-700 mb-1">
              SKU / Code{!data.id && codeInfo?.require_sku ? " *" : ""}
            </label>
            <input maxLength={50} id="product-code" type="text" value={data.code || ""}
              placeholder={!data.id && !codeInfo?.require_sku && codeInfo?.next_code ? codeInfo.next_code : undefined}
              onChange={(e) => setData((p) => ({ ...p, code: e.target.value }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            {!data.id && (
              <p className="mt-1 text-xs text-slate-500" data-testid="product-code-hint">
                {codeInfo?.require_sku
                  ? "A SKU / code is required (Product Settings)."
                  : `Leave empty to auto-generate${codeInfo?.next_code ? ` (next: ${codeInfo.next_code})` : " (e.g. PROD-00001)"}.`}
              </p>
            )}
          </div>
        </div>
        <div className="mt-4">
          <label htmlFor="product-f-description" className="block text-sm font-medium text-slate-700 mb-1">Description (internal, not shown to customers)</label>
          <textarea id="product-f-description" value={data.description || ""} rows={3}
            onChange={(e) => setData((p) => ({ ...p, description: e.target.value }))}
            className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-4">
          <div>
            <label htmlFor="product-f-category" className="block text-sm font-medium text-slate-700 mb-1">Category</label>
            <FullLabelSelect id="product-f-category" value={data.category_id || ""}
              onChange={(e) => setData((p) => ({ ...p, category_id: e.target.value }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
              <option value="">No Category</option>
              {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </FullLabelSelect>
          </div>
          <div>
            <label htmlFor="product-f-brand" className="block text-sm font-medium text-slate-700 mb-1">Brand</label>
            <input id="product-f-brand" type="text" maxLength={255} value={data.brand || ""} placeholder="e.g. Zoiko, Partner X"
              onChange={(e) => setData((p) => ({ ...p, brand: e.target.value }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
        </div>
      </div>

      {/* ── Product Type & Status ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div>
          <label htmlFor="product-f-product-type" className="block text-sm font-medium text-slate-700 mb-1">Product Type *</label>
          <FullLabelSelect id="product-f-product-type" value={data.product_type || "service"}
            onChange={(e) => handleTypeChange(e.target.value, data, setData)}
            className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
            {TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </FullLabelSelect>
          {isSubscriptionType(data) && (
            <p className="text-xs text-blue-600 mt-1 flex items-center gap-1">
              <CheckCircle size={12} /> Automatically subscribable
            </p>
          )}
          {isUsageType(data) && (
            <p className="text-xs text-amber-600 mt-1 flex items-center gap-1">
              <Clock size={12} /> Usage-based billing enabled
            </p>
          )}
        </div>
        <div>
          <label htmlFor="product-f-status" className="block text-sm font-medium text-slate-700 mb-1">Status</label>
          <FullLabelSelect id="product-f-status" value={data.is_active ? "active" : "inactive"}
            onChange={(e) => setData((p) => ({ ...p, is_active: e.target.value === "active" }))}
            className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </FullLabelSelect>
        </div>
      </div>

      {/* ── Billing Profile ── */}
      <div className="border-t border-slate-100 pt-5">
        <h4 className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3 flex items-center gap-1.5">
          <CreditCard size={14} className="text-brand-500" /> Billing Profile
        </h4>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="product-default-price" className="block text-sm font-medium text-slate-700 mb-1">Default Price{isSubscriptionType(data) || isUsageType(data) ? "" : " *"}</label>
            {(() => {
              // Quiet until something is typed; the save buttons check it too.
              const typed = data.default_price !== "" && data.default_price !== null && data.default_price !== undefined;
              const priceErr = typed ? productPriceError(data) : null;
              return (
                <>
                  <input id="product-default-price" type="number" {...amountInputProps(data.currency || baseCurrency)} value={data.default_price ?? ""}
                    onChange={(e) => setData((p) => ({ ...p, default_price: e.target.value }))}
                    aria-invalid={priceErr ? true : undefined} aria-describedby={priceErr ? "product-default-price-error" : undefined}
                    className={`w-full px-4 py-2.5 border rounded-xl text-sm focus:outline-none focus:ring-2 ${priceErr ? "border-red-300 focus:ring-red-200" : "border-slate-300 focus:ring-brand/30"}`} />
                  {priceErr && <p id="product-default-price-error" role="alert" className="mt-1 text-xs text-red-600">{priceErr}</p>}
                  {(isSubscriptionType(data) || isUsageType(data)) && (
                    <p className="mt-1 text-xs text-slate-500">Can stay empty when a pricing plan sets the price.</p>
                  )}
                </>
              );
            })()}
            {/* Item 322: a new product starts with the organization's setting; untouched, the server applies it */}
            <label className="mt-2 flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
              <input type="checkbox" checked={data.tax_inclusive ?? (data.id ? false : codeInfo?.price_includes_tax_default) ?? false} aria-describedby="product-f-tax-inclusive-hint"
                onChange={(e) => setData((p) => ({ ...p, tax_inclusive: e.target.checked }))}
                className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
              Tax inclusive
            </label>
            <p id="product-f-tax-inclusive-hint" className="mt-1 text-xs text-slate-500">
              Tick it when the price above already includes tax.{!data.id && data.tax_inclusive === undefined ? ' Starts from your setting "New items include tax".' : ""}
            </p>
          </div>
          <div>
            <label htmlFor="product-f-preferred-currency" className="block text-sm font-medium text-slate-700 mb-1">Preferred Currency</label>
            <CurrencyPicker id="product-f-preferred-currency" value={data.currency || baseCurrency} base={baseCurrency}
              onChange={(currency) => setData((p) => ({ ...p, currency, currency_picked: true }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-4">
          <div>
            <label htmlFor="product-f-billing-frequency" className="block text-sm font-medium text-slate-700 mb-1">Billing Frequency</label>
            <FullLabelSelect id="product-f-billing-frequency" value={data.billing_frequency || "one_time"}
              onChange={(e) => setData((p) => ({ ...p, billing_frequency: e.target.value }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
              {BILLING_FREQUENCY_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </FullLabelSelect>
          </div>
          <div>
            <label htmlFor="product-f-default-discount" className="block text-sm font-medium text-slate-700 mb-1">Default Discount (%)</label>
            <input id="product-f-default-discount" type="number" step="0.01" min="0" max="100" value={data.default_discount || ""}
              onChange={(e) => setData((p) => ({ ...p, default_discount: e.target.value }))}
              className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </div>
        </div>
        <div className="mt-4">
          <label htmlFor="product-f-invoice-description" className="block text-sm font-medium text-slate-700 mb-1">Invoice description (printed on invoices)</label>
          <textarea id="product-f-invoice-description" value={data.invoice_description || ""} rows={2} aria-describedby="product-f-invoice-description-hint" placeholder="What the customer reads on the invoice"
            onChange={(e) => setData((p) => ({ ...p, invoice_description: e.target.value }))}
            className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
          <p id="product-f-invoice-description-hint" className="mt-1 text-xs text-slate-600">Left empty, the description above is printed instead.</p>
        </div>
      </div>

      {(taxSetup.codes.length > 0 || companies.length > 1) && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <TaxCodeField data={data} setData={setData} codes={taxSetup.codes} taxName={taxNameFor(companies, data.sold_by_entity_id)} />
          <CompanyField id="product-f-sold-by" label="Sold by" entities={companies} value={data.sold_by_entity_id}
            onChange={(id) => setData((p) => withSeller(p, companies, id))}
            hint={`New invoices with this product start on this company. You can change it on the invoice.${data.id ? "" : " The currency follows the company until you choose one."}`} />
        </div>
      )}

      {/* ── Advanced Fields (CEO UX: hidden by default) ── */}
      <div className="border-t border-slate-100 pt-4">
        <button type="button" onClick={() => setShowAdvanced(!showAdvanced)}
          className="flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-slate-700 transition-colors">
          <ChevronDown size={14} className={`transition-transform ${showAdvanced ? "rotate-180" : ""}`} />
          {showAdvanced ? "Hide Advanced Fields" : "Show Advanced Fields"}
        </button>
        {showAdvanced && (
          <div className="mt-4 space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="product-f-unit-meter" className="block text-sm font-medium text-slate-700 mb-1">Unit / Meter</label>
                <input id="product-f-unit-meter" type="text" maxLength={50} value={data.unit_label || ""} placeholder="e.g. hours, licenses, seats"
                  onChange={(e) => setData((p) => ({ ...p, unit_label: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label htmlFor="product-f-original-price" className="block text-sm font-medium text-slate-700 mb-1">Original Price</label>
                <input id="product-f-original-price" type="number" {...amountInputProps(data.currency || baseCurrency)} value={data.original_price || ""} placeholder="List price before discount"
                  onChange={(e) => setData((p) => ({ ...p, original_price: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="product-f-cost-price" className="block text-sm font-medium text-slate-700 mb-1">Cost Price</label>
                <input id="product-f-cost-price" type="number" {...amountInputProps(data.currency || baseCurrency)} value={data.cost_price || ""}
                  onChange={(e) => setData((p) => ({ ...p, cost_price: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label htmlFor="product-f-country" className="block text-sm font-medium text-slate-700 mb-1">Country</label>
                <input id="product-f-country" type="text" maxLength={100} value={data.country || ""} placeholder="e.g. US, IN, GB"
                  onChange={(e) => setData((p) => ({ ...p, country: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            {!manualTaxHidden(companies, data.sold_by_entity_id) && (
              <div className={taxSetup.anyGoverned ? "space-y-4 rounded-xl border border-slate-200 p-3" : "space-y-4"}>
                {taxSetup.anyGoverned && <ManualTaxHeading taxName={taxNameFor(companies, data.sold_by_entity_id)} />}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label htmlFor="product-tax-rate" className="block text-sm font-medium text-slate-700 mb-1">Tax Rate (%)</label>
                    {(() => {
                      const taxErr = taxRateProblem(data.tax_percentage, { required: false });
                      return (
                        <>
                          <input id="product-tax-rate" type="number" step="0.000001" min="0" max="100" value={data.tax_percentage || ""}
                            onChange={(e) => setData((p) => ({ ...p, tax_percentage: e.target.value }))}
                            aria-invalid={taxErr ? true : undefined} aria-describedby={taxErr ? "product-tax-rate-error" : undefined}
                            className={`w-full px-4 py-2.5 border rounded-xl text-sm focus:outline-none focus:ring-2 ${taxErr ? "border-red-300 focus:ring-red-200" : "border-slate-300 focus:ring-brand/30"}`} />
                          {taxErr && <p id="product-tax-rate-error" role="alert" className="mt-1 text-xs text-red-600">{taxErr}</p>}
                        </>
                      );
                    })()}
                  </div>
                  <div>
                    <label htmlFor="product-f-gst-vat-group" className="block text-sm font-medium text-slate-700 mb-1">GST / VAT Group</label>
                    <input id="product-f-gst-vat-group" type="text" maxLength={50} value={data.gst_vat_group || ""} placeholder="e.g. STANDARD, or an HSN/SAC code"
                      onChange={(e) => setData((p) => ({ ...p, gst_vat_group: e.target.value }))}
                      className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                  </div>
                </div>
              </div>
            )}
            {isPhysicalType(data) && (
              <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 text-xs text-amber-700">
                <strong>Inventory Tracking:</strong> This is a physical product. Manage stock levels from the Inventory module.
              </div>
            )}
            {isServiceType(data) && (
              <div className="bg-blue-50 border border-blue-200 rounded-xl p-3 text-xs text-blue-700">
                <strong>Service Product:</strong> No inventory tracking needed. Configure delivery from the Service Delivery module.
              </div>
            )}
            {isSubscriptionType(data) && (
              <div className="bg-brand-50 border border-brand-200 rounded-xl p-3 text-xs text-brand-700">
                <strong>Subscription Product:</strong> Configure recurring pricing plans from the Pricing Plans module.
              </div>
            )}
            {includeImage && (
              <div>
                <label htmlFor="product-f-image-url" className="block text-sm font-medium text-slate-700 mb-1">Image URL</label>
                <input id="product-f-image-url" type="text" maxLength={2048} value={data.image_url || ""} placeholder="https://example.com/image.jpg"
                  onChange={(e) => setData((p) => ({ ...p, image_url: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {data.image_url && (
                  <div className="mt-2 flex items-center gap-2">
                    <img src={data.image_url} alt="Preview"
                      onError={(e) => { e.currentTarget.onerror = null; e.currentTarget.src = IMAGE_FALLBACK_SRC; }}
                      className="h-10 w-10 rounded-lg object-cover border border-slate-200" />
                    <button onClick={() => setData((p) => ({ ...p, image_url: "" }))} className="text-xs text-red-600 hover:text-red-800">Remove</button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );

  const renderCreateModal = () => (
    <Modal
      open
      dense
      onClose={closeCreateModal}
      closeOnBackdrop={false}
      title="New Product"
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={closeCreateModal}>Cancel</Button>
          <Button variant="primary" onClick={handleCreate} disabled={formLoading || Boolean(productNameError(newProduct.name))}>{formLoading ? "Creating..." : "Create Product"}</Button>
        </>
      }
    >
      {formError && (
        <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
          <AlertCircle size={16} />{formError}
        </div>
      )}
      {renderFormFields(newProduct, (updater) => { setNewProduct(updater(newProduct)); }, showAdvancedCreate, setShowAdvancedCreate)}
    </Modal>
  );

  const renderEditModal = () => {
    if (!editProduct) return null;
    return (
      <Modal
        open
        dense
        onClose={closeEditModal}
        closeOnBackdrop={false}
        title="Edit Product"
        size="md"
        footer={
          <>
            <Button variant="secondary" onClick={closeEditModal}>Cancel</Button>
            <Button variant="primary" onClick={handleUpdate} disabled={formLoading || Boolean(productNameError(editProduct?.name))}>{formLoading ? "Saving..." : "Save Changes"}</Button>
          </>
        }
      >
        {formError && (
          <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
            <AlertCircle size={16} />{formError}
          </div>
        )}
        {renderFormFields(editProduct, setEditProduct, showAdvancedEdit, setShowAdvancedEdit)}
      </Modal>
    );
  };

  if (loading) {
    return (
      <HRPage title="Products" subtitle="Manage your products">
        <PageSkeleton rows={6} />
      </HRPage>
    );
  }

  if (error && products.length === 0) {
    return (
      <HRPage title="Products" subtitle="Manage your products">
        <ErrorState message={error} onRetry={handleRefresh} />
      </HRPage>
    );
  }

  // ── KPI cards ──────────────────────────────────────────────────────────
  const counts = summary?.products;
  const meters = summary?.meters;
  const plans = summary?.plans;
  const liveCatalog = counts ? (counts.active || 0) + (counts.inactive || 0) : 0;
  const pctOf = (part, whole) => (whole ? Math.round(((part || 0) / whole) * 100) : 0);
  const showingGoods = typeFilter === "good" && statusFilter === "active";          // the card counts active goods
  const chooseStatus = (value) => { setStatusFilter((cur) => (cur === value ? "" : value)); setCurrentPage(1); };
  const kpiCards = counts ? [
    { key: "all", label: "Catalog", value: liveCatalog, icon: Package, tone: "indigo",
      hint: `${counts.archived || 0} archived`, active: !statusFilter && !typeFilter,
      onClick: () => { setStatusFilter(""); setTypeFilter(""); setCurrentPage(1); }, ariaLabel: "Show all products",
      tooltip: "Active and inactive products. Archived (deleted) products are counted separately." },
    { key: "active", label: "Active", value: counts.active || 0, icon: CheckCircle, tone: "emerald",
      hint: `${pctOf(counts.active, liveCatalog)}% of the catalog`, progress: pctOf(counts.active, liveCatalog),
      active: statusFilter === "active" && !typeFilter, onClick: () => chooseStatus("active"), ariaLabel: "Show active products",
      tooltip: "Available on new invoices, quotations and subscriptions." },
    { key: "inactive", label: "Inactive", value: counts.inactive || 0, icon: Clock, tone: "slate",
      hint: `${pctOf(counts.inactive, liveCatalog)}% of the catalog`, progress: pctOf(counts.inactive, liveCatalog),
      active: statusFilter === "inactive", onClick: () => chooseStatus("inactive"), ariaLabel: "Show inactive products",
      tooltip: "Hidden from new documents; existing documents keep them." },
    { key: "archived", label: "Archived", value: counts.archived || 0, icon: Archive, tone: counts.archived ? "rose" : "slate",
      hint: counts.archived ? "Can be restored" : "Nothing archived",
      active: statusFilter === "archived", onClick: () => chooseStatus("archived"), ariaLabel: "Show archived products",
      tooltip: "Deleted products. Open this view to restore one." },
    { key: "goods", label: "Physical goods", value: counts.goods_active || 0, icon: Boxes, tone: "cyan",
      hint: "Active goods for sale", active: showingGoods,
      onClick: () => { setTypeFilter(showingGoods ? "" : "good"); setStatusFilter(showingGoods ? "" : "active"); setCurrentPage(1); }, ariaLabel: "Show physical goods",
      tooltip: "Active products of type Good. Stock levels are not tracked." },
    { key: "meters", label: "Usage meters", value: meters?.total || 0, icon: Gauge, tone: "amber",
      hint: `${meters?.active || 0} active`, to: "/billing/usage-billing",
      tooltip: "Usage-billable products, billed from recorded usage." },
    { key: "plans", label: "Live pricing plans", value: plans?.live || 0, icon: Tag, tone: "violet",
      hint: `${plans?.total || 0} total${plans?.scheduled ? ` · ${plans.scheduled} scheduled` : ""}`,
      progress: pctOf(plans?.live, plans?.total), to: "/billing/products/pricing-plans",
      tooltip: "Pricing plans in effect today, out of all plans." },
    { key: "categories", label: "Categories", value: categories.length, icon: Layers, tone: "sky",
      hint: categoryFilter ? "Filtered by category" : "Top-level categories", to: "/billing/products/categories",
      tooltip: "Top-level categories used to organise the catalog." },
  ] : [];

  // Applied-filter chips: each removable on its own.
  const filterChips = [
    debouncedSearch && { key: "search", label: `Search: "${debouncedSearch}"`, clear: () => setSearch("") },
    statusFilter && { key: "status", label: `Status: ${STATUS_OPTIONS.find((o) => o.value === statusFilter)?.label || statusFilter}`, clear: () => setStatusFilter("") },
    typeFilter && { key: "type", label: `Type: ${TYPE_OPTIONS.find((o) => o.value === typeFilter)?.label || typeFilter}`, clear: () => setTypeFilter("") },
    categoryFilter && { key: "category", label: `Category: ${categories.find((c) => String(c.id) === String(categoryFilter))?.name || categoryFilter}`, clear: () => setCategoryFilter("") },
    currencyFilter && { key: "currency", label: `Currency: ${currencyFilter}`, clear: () => setCurrencyFilter("") },
  ].filter(Boolean);

  const iconBtn = "p-2.5 max-sm:p-3 rounded-xl border bg-white transition-all duration-150 hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30";

  // Empty list (shared by the table and the phone cards).
  const productsEmptyState = (
    <div className="flex flex-col items-center justify-center py-20 gap-5">
      <div className="relative">
        <div className="w-24 h-24 rounded-3xl bg-gradient-to-br from-brand-50 via-sky-50 to-indigo-100 ring-1 ring-brand-100 flex items-center justify-center shadow-inner">
          <Package size={40} className="text-brand-400" />
        </div>
        <div className="absolute -top-2 -right-2 w-8 h-8 rounded-full bg-amber-400 flex items-center justify-center shadow">
          <Sparkles size={14} className="text-white" />
        </div>
      </div>
      <div className="text-center">
        <h3 className="text-lg font-bold text-slate-800 mb-1">
          {search || statusFilter || typeFilter || categoryFilter || currencyFilter ? "No products match your filters" : "No products or services yet"}
        </h3>
        <p className="text-sm text-slate-500 max-w-sm">
          {search || statusFilter || typeFilter || categoryFilter || currencyFilter
            ? (statusFilter === "archived" ? "Nothing is archived with these filters. Deleted products appear here and can be restored." : "Try adjusting your search or filter criteria.")
            : "Add your first product or service to start creating invoices, quotations, and subscriptions."}
        </p>
      </div>
      {hasActiveFilters && (
        <button onClick={clearAllFilters} className="rounded-xl border border-brand-200 bg-brand-50 px-4 py-2 text-sm font-medium text-brand-700 transition-all hover:-translate-y-0.5 hover:bg-brand-100 hover:shadow-sm">Clear filters</button>
      )}
      {!search && !statusFilter && !typeFilter && !categoryFilter && !currencyFilter && (
        <div className="flex gap-3">
          <button
            onClick={openCreateModal}
            className="flex items-center gap-2 px-5 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-semibold hover:shadow-lg hover:shadow-brand-200 transition-all"
          >
            <Plus size={16} /> Add Product / Service
          </button>
          <button
            onClick={() => setShowImportModal(true)}
            className="flex items-center gap-2 px-5 py-2.5 border-2 border-brand-200 text-brand-700 rounded-xl text-sm font-semibold hover:bg-brand-50 transition-colors"
          >
            <Upload size={16} /> Import Catalog
          </button>
        </div>
      )}
    </div>
  );

  return (
    <HRPage title="Products" subtitle="Manage your products">
      <nav className="mb-5 flex items-center gap-1.5 text-xs text-slate-500" aria-label="Breadcrumb">
        <span className="font-medium text-slate-500">Products</span>
        <span>/</span>
        <span className="font-semibold text-brand-700">Product List</span>
        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-brand-50 px-2 py-0.5 text-[11px] font-semibold text-brand-700">
          <Package size={11} /> {total} catalog {total === 1 ? "item" : "items"}
        </span>
      </nav>
      {successMessage && <SuccessMessage message={successMessage} onDismiss={() => setSuccessMessage(null)} />}
      <TaxCodeNotice notice={taxCodeNotice} onDismiss={() => setTaxCodeNotice(null)} />
      {error && products.length > 0 && (
        <div role="alert" className="mb-4 flex items-center gap-2 p-3 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
          <AlertCircle size={16} className="flex-shrink-0" />
          <span className="flex-1">{error}</span>
          <button onClick={() => setError(null)} aria-label="Dismiss error" className="text-red-600 hover:text-red-800"><X size={14} /></button>
        </div>
      )}

      {summaryLoading ? (
        <KpiGrid count={8} className="mb-6">{Array.from({ length: 8 }).map((_, i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
      ) : kpiCards.length > 0 && (
        <KpiGrid count={8} className="mb-6" label="Catalog overview">
          {kpiCards.map(({ key, ...card }) => <KpiCard key={key} {...card} value={Number(card.value || 0).toLocaleString()} />)}
        </KpiGrid>
      )}

      <div className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden transition-shadow duration-300 hover:shadow-[0_10px_40px_rgba(15,23,42,0.06)]">
        <div className="p-6 border-b border-slate-100 bg-gradient-to-b from-slate-50/70 to-white">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
              <div className="relative flex-1 max-w-md max-sm:basis-full max-sm:max-w-none">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input ref={searchInputRef} type="text" placeholder="Search by name, code..." aria-label="Search by name, code" value={search}
                  aria-keyshortcuts="Control+K Meta+K"
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full pl-9 pr-14 py-2.5 border border-slate-200 bg-white rounded-xl text-sm shadow-sm transition-colors hover:border-slate-300 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {search ? (
                  <button onClick={() => setSearch("")} aria-label="Clear search"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 rounded-lg">
                    <X size={16} />
                  </button>
                ) : null}
              </div>
              <button onClick={() => setShowFilters(!showFilters)} aria-label="Toggle filters" aria-expanded={showFilters}
                className={`relative ${iconBtn} ${showFilters ? "bg-brand-50 border-brand-200 text-brand-600" : "border-slate-200 text-slate-500 hover:border-slate-300 hover:text-slate-800"}`}>
                <Filter size={18} />
                {filterChips.length > 0 && (
                  <span aria-hidden="true" className="absolute -right-1.5 -top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-brand-600 px-1 text-[10px] font-bold text-white">{filterChips.length}</span>
                )}
              </button>
              {hasActiveFilters && (
                <button onClick={clearAllFilters} className="whitespace-nowrap text-xs font-medium text-brand-600 hover:text-brand-700">
                  Clear filters
                </button>
              )}
              <div className="relative">
                <button onClick={() => setShowColumnMenu(!showColumnMenu)} aria-label="Choose visible columns" aria-expanded={showColumnMenu}
                  className={`${iconBtn} ${showColumnMenu ? "border-brand-200 bg-brand-50 text-brand-600" : "border-slate-200 text-slate-500 hover:border-slate-300 hover:text-slate-800"}`}>
                  <Eye size={18} />
                </button>
                {showColumnMenu && (
                  <div className="absolute left-0 top-full mt-1 z-20 w-48 bg-white border border-slate-200 rounded-xl shadow-lg py-2">
                    <p className="px-3 py-1 text-xs font-semibold text-slate-500 uppercase tracking-wider">Columns</p>
                    {COLUMN_OPTIONS.map((col) => (
                      <label key={col.key} className="flex items-center gap-2 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 cursor-pointer">
                        <input type="checkbox" checked={visibleColumns.has(col.key)}
                          onChange={() => toggleColumn(col.key)}
                          className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                        {col.label}
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <button onClick={handleRefresh} disabled={refreshing} aria-label="Refresh products"
                className={`${iconBtn} border-slate-200 text-slate-500 hover:border-slate-300 hover:text-slate-800 disabled:opacity-50`}>
                <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {/* Enhanced Export Dropdown */}
              <div className="relative">
                <button
                  onClick={() => setShowExportMenu(!showExportMenu)}
                  disabled={exportLoading}
                  className="flex items-center gap-2 px-4 py-2.5 border border-slate-200 bg-white rounded-xl text-sm font-medium text-slate-600 transition-all hover:border-slate-300 hover:text-slate-900 hover:shadow-sm disabled:opacity-50"
                >
                  {exportLoading ? <RefreshCw size={16} className="animate-spin" /> : <Download size={16} />}
                  Export
                  <ChevronDown size={14} />
                </button>
                {showExportMenu && (
                  <div className="absolute right-0 top-full mt-1 z-30 w-56 bg-white border border-slate-200 rounded-2xl shadow-xl py-2">
                    <p className="px-3 py-1 text-xs font-semibold text-slate-500 uppercase tracking-wider">Format</p>
                    <button onClick={() => handleExport("all", "csv")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 text-left">
                      <Download size={14} className="text-slate-500" /> Export Entire Catalog (CSV)
                    </button>
                    <button onClick={() => handleExport("all", "xlsx")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 text-left">
                      <Download size={14} className="text-slate-500" /> Export Entire Catalog (Excel)
                    </button>
                    {selectedIds.size > 0 && (
                      <>
                        <div className="my-1 border-t border-slate-100" />
                        <p className="px-3 py-1 text-xs font-semibold text-slate-500 uppercase tracking-wider">Selected Rows</p>
                        <button onClick={() => handleExport("selected", "csv")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-brand-700 hover:bg-brand-50 text-left">
                          <CheckCircle size={14} className="text-brand-300" /> Export {selectedIds.size} Selected (CSV)
                        </button>
                        <button onClick={() => handleExport("selected", "xlsx")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-brand-700 hover:bg-brand-50 text-left">
                          <CheckCircle size={14} className="text-brand-300" /> Export {selectedIds.size} Selected (Excel)
                        </button>
                      </>
                    )}
                    {(debouncedSearch || statusFilter || typeFilter || categoryFilter || currencyFilter) && (
                      <>
                        <div className="my-1 border-t border-slate-100" />
                        <p className="px-3 py-1 text-xs font-semibold text-slate-500 uppercase tracking-wider">Current Filter</p>
                        <button onClick={() => handleExport("filtered", "csv")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-amber-700 hover:bg-amber-50 text-left">
                          <Filter size={14} className="text-amber-400" /> Export Filtered (CSV)
                        </button>
                        <button onClick={() => handleExport("filtered", "xlsx")} className="flex items-center gap-2 w-full px-3 py-2 text-sm text-amber-700 hover:bg-amber-50 text-left">
                          <Filter size={14} className="text-amber-400" /> Export Filtered (Excel)
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
              {/* Import button */}
              <button
                onClick={() => setShowImportModal(true)}
                className="flex items-center gap-2 px-4 py-2.5 border border-brand-200 bg-brand-50 text-brand-700 rounded-xl text-sm font-medium transition-all hover:bg-brand-100 hover:shadow-sm"
              >
                <Upload size={16} /> Import
              </button>
              <button onClick={openCreateModal}
                className="flex items-center gap-2 px-5 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-medium shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-lg hover:shadow-brand-200">
                <Plus size={18} /> Add Product
              </button>
            </div>
          </div>

          {showFilters && (
            <div className="flex flex-wrap items-center gap-3 mt-4 pt-4 border-t border-slate-100">
              <div className="relative">
                <FullLabelSelect value={statusFilter}
                  onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Statuses</option>
                  {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </FullLabelSelect>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <div className="relative">
                <FullLabelSelect value={typeFilter}
                  onChange={(e) => { setTypeFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Types</option>
                  {TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </FullLabelSelect>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <div className="relative">
                <FullLabelSelect value={categoryFilter}
                  onChange={(e) => { setCategoryFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Categories</option>
                  {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </FullLabelSelect>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <div className="relative">
                <FullLabelSelect value={currencyFilter}
                  onChange={(e) => { setCurrencyFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Currencies</option>
                  {getCurrencySelectOptions().map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </FullLabelSelect>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <div className="relative">
                <FullLabelSelect value={sortField}
                  onChange={(e) => setSortField(e.target.value)}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {SORT_FIELDS.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                </FullLabelSelect>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <button onClick={() => setSortDir((d) => (d === "asc" ? "desc" : "asc"))}
                className="flex items-center gap-1 px-3 py-2 border border-slate-200 rounded-xl text-sm text-slate-600 hover:bg-slate-50">
                <ArrowUpDown size={14} /> {sortDir === "asc" ? "A-Z" : "Z-A"}
              </button>
            </div>
          )}

          {filterChips.length > 0 && (
            <div className="mt-4 flex flex-wrap items-center gap-2" aria-label="Applied filters">
              <span className="text-xs font-medium text-slate-500">Showing {total.toLocaleString()} {total === 1 ? "product" : "products"} for</span>
              {filterChips.map((chip) => (
                <span key={chip.key} className="inline-flex items-center gap-1 rounded-full border border-brand-100 bg-brand-50 py-1 pl-3 pr-1 text-xs font-medium text-brand-700 transition-colors hover:border-brand-200 hover:bg-brand-100">
                  {chip.label}
                  <button type="button" onClick={() => { chip.clear(); setCurrentPage(1); }} aria-label={`Remove ${chip.label}`}
                    className="rounded-full p-0.5 text-brand-500 transition-colors hover:bg-white hover:text-brand-800">
                    <X size={12} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {taxCodesFor && <TaxCodeDialog productIds={taxCodesFor} onClose={() => setTaxCodesFor(null)} />}
        {settingIncludesTax && <PriceIncludesTaxDialog count={selectedIds.size} busy={bulkActionLoading} onApply={handleBulkIncludesTax} onClose={() => setSettingIncludesTax(false)} />}
        {selectedIds.size > 0 && (
          <div className="flex flex-wrap items-center gap-3 px-6 py-3 bg-gradient-to-r from-brand-50 to-sky-50 border-b border-brand-100">
            <span className="text-sm font-medium text-brand-700" role="status">{selectedIds.size >= total ? `All ${total} selected` : `${selectedIds.size} selected`}</span>
            {selectAll && selectedIds.size < total && (
              <button type="button" onClick={selectEveryPage} disabled={selectingAll}
                className="rounded text-sm font-semibold text-brand-700 underline underline-offset-2 hover:text-brand-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60">
                {selectingAll ? "Selecting…" : `Select all ${total} products`}
              </button>
            )}
            <button type="button" onClick={() => setSelectedIds(new Set())}
              className="rounded text-sm font-medium text-slate-700 underline underline-offset-2 hover:text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">Clear selection</button>
            <div className="h-4 w-px bg-brand-200" />
            <button onClick={() => handleBulkAction("activate")} disabled={bulkActionLoading}
              className="flex items-center gap-1 px-3 py-1.5 bg-green-600 text-white rounded-lg text-xs font-medium hover:bg-green-700 disabled:opacity-50">
              <CheckCircle size={14} /> Activate
            </button>
            <button onClick={() => handleBulkAction("deactivate")} disabled={bulkActionLoading}
              className="flex items-center gap-1 px-3 py-1.5 bg-slate-600 text-white rounded-lg text-xs font-medium hover:bg-slate-700 disabled:opacity-50">
              <Clock size={14} /> Deactivate
            </button>
            <button onClick={() => handleBulkAction("archive")} disabled={bulkActionLoading}
              className="flex items-center gap-1 px-3 py-1.5 bg-slate-600 text-white rounded-lg text-xs font-medium hover:bg-slate-700 disabled:opacity-50">
              <Archive size={14} /> Archive
            </button>
            {statusFilter === "archived" && (
              <button onClick={() => handleBulkAction("restore")} disabled={bulkActionLoading}
                className="flex items-center gap-1 px-3 py-1.5 bg-blue-600 text-white rounded-lg text-xs font-medium hover:bg-blue-700 disabled:opacity-50">
                <RotateCcw size={14} /> Restore
              </button>
            )}
            <button onClick={() => setTaxCodesFor(Array.from(selectedIds))} disabled={selectedIds.size > MOST_PER_REQUEST}
              title={selectedIds.size > MOST_PER_REQUEST ? `Up to ${MOST_PER_REQUEST} products at a time` : undefined}
              className="flex items-center gap-1 px-3 py-1.5 bg-brand-700 text-white rounded-lg text-xs font-medium hover:bg-brand-800 disabled:opacity-50">
              <Percent size={14} /> Suggest tax codes
            </button>
            <button onClick={() => setSettingIncludesTax(true)} disabled={bulkActionLoading}
              className="flex items-center gap-1 px-3 py-1.5 bg-brand-700 text-white rounded-lg text-xs font-medium hover:bg-brand-800 disabled:opacity-50">
              <Tag size={14} /> Set price includes tax
            </button>
            <button onClick={handleBulkDelete} disabled={bulkActionLoading}
              className="flex items-center gap-1 px-3 py-1.5 bg-red-600 text-white rounded-lg text-xs font-medium hover:bg-red-700 disabled:opacity-50">
              <Trash2 size={14} /> Delete
            </button>
          </div>
        )}

        {/* Phones: one card per product instead of a 10-column table swiped
            sideways. Same selection, open, edit, duplicate, delete and restore
            handlers; archived products don't open (as in the table). */}
        {isPhone ? (
          <div>
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-2">
              <label className="flex min-h-11 items-center gap-2 text-sm text-slate-600">
                <input type="checkbox" checked={selectAll}
                  onChange={(e) => handleSelectAll(e.target.checked)}
                  aria-label="Select all products on this page"
                  className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                Select this page
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-500">
                <span>Sort</span>
                <FullLabelSelect
                  value={`${sortField}:${sortDir}`}
                  onChange={(e) => { const [field, dir] = e.target.value.split(":"); setSortField(field); setSortDir(dir); setCurrentPage(1); }}
                  className="min-h-11 rounded-lg border border-slate-200 bg-white px-2 text-sm text-slate-700"
                  aria-label="Sort by"
                >
                  {![["name", "asc"], ["name", "desc"], ["default_price", "asc"], ["default_price", "desc"], ["created_at", "desc"], ["created_at", "asc"]].some(([f, d]) => f === sortField && d === sortDir) && (
                    <option value={`${sortField}:${sortDir}`}>Default</option>
                  )}
                  <option value="name:asc">Name A–Z</option>
                  <option value="name:desc">Name Z–A</option>
                  <option value="default_price:asc">Price low–high</option>
                  <option value="default_price:desc">Price high–low</option>
                  <option value="created_at:desc">Newest first</option>
                  <option value="created_at:asc">Oldest first</option>
                </FullLabelSelect>
              </label>
            </div>
            {products.length === 0 ? (
              <div className="px-4">{productsEmptyState}</div>
            ) : (
              <ul className="divide-y divide-slate-100">
                {products.map((product) => (
                  <li key={product.id} className={`px-4 py-3 ${selectedIds.has(product.id) ? "bg-brand-50/50" : ""}`}>
                    <div className="flex items-start gap-3">
                      <label className="-ml-3 flex h-11 w-11 shrink-0 items-center justify-center"><input type="checkbox" checked={selectedIds.has(product.id)}
                        onChange={() => handleSelectOne(product.id)}
                        aria-label={`Select ${product.name || "product"}`}
                        className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" /></label>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => { if (product.status !== "archived") navigate(`/billing/products/${product.id}`); }}
                            disabled={product.status === "archived"}
                            className="flex min-h-11 min-w-0 items-center gap-3 text-left disabled:cursor-default"
                          >
                            {visibleColumns.has("image") && product.image_url ? (
                              <img src={product.image_url} alt={product.name ? `${product.name} thumbnail` : "Product thumbnail"}
                                onError={(e) => { e.currentTarget.onerror = null; e.currentTarget.src = IMAGE_FALLBACK_SRC; }}
                                className="h-10 w-10 shrink-0 rounded-lg object-cover border" />
                            ) : (
                              <div className={`h-9 w-9 shrink-0 rounded-xl bg-gradient-to-br ${typeStyle(product.product_type).avatar} text-white flex items-center justify-center text-sm font-bold`}>
                                {(product.name || "?").charAt(0).toUpperCase()}
                              </div>
                            )}
                            <div className="min-w-0">
                              <p className="truncate font-medium text-slate-800">{product.name || "Unnamed"}</p>
                              {product.description && <p className="text-xs text-slate-500 line-clamp-1">{product.description}</p>}
                            </div>
                          </button>
                          {visibleColumns.has("status") && <div className="shrink-0 pt-2.5"><StatusBadge status={product.status} options={PRODUCT_STATUS_BADGE_OPTIONS} /></div>}
                        </div>
                        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                          {visibleColumns.has("default_price") && (
                            <div><dt className="text-slate-500">Price</dt><dd className="font-medium text-slate-800 text-sm">{formatDisplayCurrency(product.default_price || 0, product.currency || baseCurrency)}</dd></div>
                          )}
                          {visibleColumns.has("code") && (
                            <div className="min-w-0"><dt className="text-slate-500">Code</dt><dd className="truncate font-mono text-slate-600">{product.code || "—"}</dd></div>
                          )}
                          {visibleColumns.has("product_type") && (
                            <div><dt className="text-slate-500">Type</dt><dd className="capitalize text-slate-600">{product.product_type ? product.product_type.replace("_", " ") : "—"}</dd></div>
                          )}
                          {visibleColumns.has("product_type") && (
                            <div><dt className="text-slate-500">Pricing Model</dt><dd><span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium capitalize ${pricingModelFor(product).cls}`}>{pricingModelFor(product).label}</span></dd></div>
                          )}
                          {visibleColumns.has("created_at") && (
                            <div><dt className="text-slate-500">Created</dt><dd className="text-slate-600">{formatDisplayDate(product.created_at)}</dd></div>
                          )}
                        </dl>
                        <div className="mt-1 flex justify-end gap-1">
                          {product.status === "archived" ? (
                            <button onClick={() => handleRestoreProduct(product.id)} aria-label={`Restore ${product.name || "product"}`}
                              className="inline-flex h-11 w-11 items-center justify-center rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Restore">
                              <RotateCcw size={16} />
                            </button>
                          ) : (
                            <>
                              <button onClick={() => openEditModal(product)} aria-label={`Edit ${product.name || "product"}`}
                                className="inline-flex h-11 w-11 items-center justify-center rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit">
                                <Pencil size={16} />
                              </button>
                              <button onClick={() => handleDuplicateProduct(product.id)} disabled={duplicatingId === product.id} aria-label={`Duplicate ${product.name || "product"}`}
                                className="inline-flex h-11 w-11 items-center justify-center rounded-lg hover:bg-slate-100 text-slate-500 hover:text-brand-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 disabled:opacity-50 disabled:cursor-not-allowed" title="Duplicate">
                                {duplicatingId === product.id ? <Loader2 size={16} className="animate-spin" /> : <Copy size={16} />}
                              </button>
                              <button onClick={() => handleDeleteProduct(product.id, product.name)} aria-label={`Delete ${product.name || "product"}`}
                                className="inline-flex h-11 w-11 items-center justify-center rounded-lg hover:bg-slate-100 text-slate-500 hover:text-red-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500" title="Delete">
                                <Trash2 size={16} />
                              </button>
                            </>
                          )}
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
              <tr className="bg-slate-50/80 border-b border-slate-200">
                <th scope="col" className="px-4 py-3 w-10">
                  <input type="checkbox" checked={selectAll}
                    onChange={(e) => handleSelectAll(e.target.checked)}
                    aria-label="Select all products on this page"
                    className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                </th>
                {visibleColumns.has("image") && (
                  <th scope="col" className="px-4 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider w-14">Image</th>
                )}
                {visibleColumns.has("name") && <SortHeader field="name" label="Product" />}
                {visibleColumns.has("code") && <SortHeader field="code" label="Code" />}
                {visibleColumns.has("default_price") && <SortHeader field="default_price" label="Price" />}
                {visibleColumns.has("product_type") && (
                  <th scope="col" className="px-4 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">Type</th>
                )}
                {visibleColumns.has("product_type") && (
                  <th scope="col" className="px-4 py-3 text-left text-xs font-semibold text-slate-500 uppercase tracking-wider">Pricing Model</th>
                )}
                {visibleColumns.has("status") && <SortHeader field="status" label="Status" />}
                {visibleColumns.has("created_at") && <SortHeader field="created_at" label="Created" />}
                {/* Pinned to the right edge so the row actions stay visible however wide
                    the other columns get (long product names used to push them out of view). */}
                <th scope="col" className="sticky right-0 z-10 bg-slate-50 px-4 py-3 text-right text-xs font-semibold text-slate-500 uppercase tracking-wider shadow-[-8px_0_8px_-8px_rgba(15,23,42,0.15)]">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-50">
              {products.length === 0 ? (
                <tr>
                  <td colSpan={visibleColumns.size + 2 + (visibleColumns.has("product_type") ? 1 : 0)} className="px-4 py-0">
                    {productsEmptyState}
                  </td>
                </tr>
              ) : products.map((product) => (
                <tr key={product.id} tabIndex={0} role="row"
                  className={`group transition-colors hover:bg-brand-50/40 ${product.status === "archived" ? "opacity-75" : "cursor-pointer"} focus:outline-2 focus:outline-brand-400 focus:outline-offset-[-2px] ${selectedIds.has(product.id) ? "bg-brand-50/60" : ""}`}
                  // Archived products are soft-deleted: GET /products/{id} 404s
                  // for them (only the dedicated Restore action reaches them),
                  // so navigating to the detail page from here would just show
                  // a "failed to load" error for a row the user can plainly see.
                  onClick={() => { if (product.status !== "archived") navigate(`/billing/products/${product.id}`); }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && product.status !== "archived") { e.preventDefault(); navigate(`/billing/products/${product.id}`); }
                    if (e.key === "Escape") { e.preventDefault(); setSelectedIds(new Set()); }
                  }}>
                  <td className="px-4 py-4" onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={selectedIds.has(product.id)}
                      onChange={() => handleSelectOne(product.id)}
                      aria-label={`Select ${product.name || "product"}`}
                      className="rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
                  </td>
                  {visibleColumns.has("image") && (
                    <td className="px-4 py-4">
                      {product.image_url ? (
                        <img src={product.image_url} alt={product.name ? `${product.name} thumbnail` : "Product thumbnail"}
                          onError={(e) => { e.currentTarget.onerror = null; e.currentTarget.src = IMAGE_FALLBACK_SRC; }}
                          className="h-10 w-10 rounded-lg object-cover border border-slate-200" />
                      ) : (
                        <div className="h-10 w-10 rounded-lg bg-slate-100 flex items-center justify-center">
                          <Image size={16} className="text-slate-500" />
                        </div>
                      )}
                    </td>
                  )}
                  {visibleColumns.has("name") && (
                    <td className="px-4 py-4 min-w-[200px] max-w-[300px]">
                      <div className="flex items-center gap-3">
                        <div className={`h-9 w-9 shrink-0 rounded-xl bg-gradient-to-br ${typeStyle(product.product_type).avatar} text-white flex items-center justify-center text-sm font-bold shadow-sm transition-transform duration-200 group-hover:scale-105`}>
                          {(product.name || "?").charAt(0).toUpperCase()}
                        </div>
                        <div className="min-w-0">
                          <p className="font-medium text-slate-800 transition-colors group-hover:text-brand-700 line-clamp-2 break-words" title={product.name || undefined}>{product.name || "Unnamed"}</p>
                          {product.description && <p className="text-xs text-slate-500 line-clamp-1">{product.description}</p>}
                        </div>
                      </div>
                    </td>
                  )}
                  {visibleColumns.has("code") && <td className="px-4 py-4 text-sm text-slate-600 font-mono whitespace-nowrap">{product.code || "—"}</td>}
                  {visibleColumns.has("default_price") && <td className="px-4 py-4 text-sm font-medium text-slate-800 whitespace-nowrap">{formatDisplayCurrency(product.default_price || 0, product.currency || baseCurrency)}</td>}
                  {visibleColumns.has("product_type") && (
                    <td className="px-4 py-4">
                      <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium capitalize ring-1 ring-inset ${typeStyle(product.product_type).chip}`}>
                        {product.product_type ? product.product_type.replace("_", " ") : "—"}
                      </span>
                    </td>
                  )}
                  {visibleColumns.has("product_type") && (
                    <td className="px-4 py-4">
                      <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium capitalize ${pricingModelFor(product).cls}`}>
                        {pricingModelFor(product).label}
                      </span>
                    </td>
                  )}
                  {visibleColumns.has("status") && <td className="px-4 py-4"><StatusBadge status={product.status} options={PRODUCT_STATUS_BADGE_OPTIONS} /></td>}
                  {visibleColumns.has("created_at") && <td className="px-4 py-4 text-sm text-slate-500 whitespace-nowrap">{formatDisplayDate(product.created_at)}</td>}
                  <td className={`sticky right-0 z-[1] px-4 py-4 text-right whitespace-nowrap shadow-[-8px_0_8px_-8px_rgba(15,23,42,0.15)] transition-colors group-hover:bg-brand-50 ${selectedIds.has(product.id) ? "bg-brand-50" : "bg-white"}`} onClick={(e) => e.stopPropagation()}>
                    {product.status === "archived" ? (
                      <button onClick={() => handleRestoreProduct(product.id)} aria-label={`Restore ${product.name || "product"}`}
                        className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Restore">
                        <RotateCcw size={16} />
                      </button>
                    ) : (
                      <>
                        <button onClick={() => openEditModal(product)} aria-label={`Edit ${product.name || "product"}`}
                          className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" title="Edit">
                          <Pencil size={16} />
                        </button>
                        <button onClick={() => handleDuplicateProduct(product.id)} disabled={duplicatingId === product.id} aria-label={`Duplicate ${product.name || "product"}`}
                          className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-brand-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 disabled:opacity-50 disabled:cursor-not-allowed" title="Duplicate">
                          {duplicatingId === product.id ? <Loader2 size={16} className="animate-spin" /> : <Copy size={16} />}
                        </button>
                        <button onClick={() => handleDeleteProduct(product.id, product.name)} aria-label={`Delete ${product.name || "product"}`}
                          className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-red-600 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500" title="Delete">
                          <Trash2 size={16} />
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}

        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {total} total product(s)
        </Pagination>
      </div>

      {showCreateModal && renderCreateModal()}
      {showEditModal && renderEditModal()}
      {showImportModal && (
        <ImportWizardModal
          onClose={() => setShowImportModal(false)}
          onImported={() => {
            // The wizard stays open on its result: what was imported, and the rows that were not (item 385).
            // Clear every filter/search that could hide the just-imported
            // rows -- both the visible dropdown state and (via clearFilters,
            // since these setters won't have taken effect yet on the next
            // line) the fetch itself.
            setSearch(""); setDebouncedSearch("");
            setStatusFilter(""); setTypeFilter(""); setCategoryFilter(""); setCurrencyFilter("");
            setCurrentPage(1);
            fetchProducts(false, 1, true);
            loadSummary();
          }}
        />
      )}
      {showExportMenu && (
        <div className="fixed inset-0 z-20" onClick={() => setShowExportMenu(false)} />
      )}
      {showColumnMenu && (
        <div className="fixed inset-0 z-10" onClick={() => setShowColumnMenu(false)} />
      )}
      {ConfirmationDialog}
    </HRPage>
  );
}
