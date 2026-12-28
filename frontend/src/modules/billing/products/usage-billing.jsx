import FullLabelSelect from "../../../components/FullLabelSelect";
import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { BarChart3, RefreshCw, Zap, Calendar, Search, Plus, X, AlertCircle, CheckCircle, Settings2, FlaskConical, Download, Gauge, PauseCircle, Layers } from "lucide-react";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";
import HRPage from "../../../components/HRPage";
import { DataTable, Button, Modal } from "../../../components/billing-ui";
import { productApi } from "../../../service/billingService";
import { formatDisplayDate, formatDisplayCurrency, extractArray, parseInstant } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { amountInputProps, amountDecimalsError } from "../../../utils/currency";
import { ErrorState, EmptyState, SuccessMessage, useConfirmationDialog } from "../../../components/billing-shared";
import { downloadCSV } from "../../../utils/export-helpers";

const METER_TYPES = [
  { value: "sum", label: "Usage based" },
  { value: "max", label: "Monthly" },
  { value: "unique", label: "Quarterly" },
  { value: "last", label: "One time" },
];

const UNIT_OPTIONS = [
  { value: "unit", label: "Units" },
  { value: "hour", label: "Hours" },
  { value: "day", label: "Days" },
  { value: "mb", label: "MB" },
  { value: "gb", label: "GB" },
  { value: "api_call", label: "API Calls" },
  { value: "user", label: "Users" },
  { value: "license", label: "Licenses" },
];

function StatusPill({ status }) {
  const styles = { active: "bg-emerald-100 text-emerald-700", inactive: "bg-slate-100 text-slate-600" };
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${styles[status] || "bg-slate-100 text-slate-600"}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${status === "active" ? "bg-emerald-500" : "bg-slate-400"}`} />
      {status || "unknown"}
    </span>
  );
}

// Product has no dedicated "meter type" column, so it's proxied through
// billing_frequency -- this map and meterTypeFor() must stay in sync (one is
// the write side, the other the read side of the same encoding) so a meter
// created with a given Meter Type displays as that same type afterward.
const METER_TYPE_TO_BILLING_FREQUENCY = { sum: "usage_based", max: "monthly", unique: "quarterly", last: "one_time" };

function meterTypeFor(product) {
  const freq = product?.billing_frequency || "usage_based";
  if (freq === "usage_based") return "Usage based";
  if (freq === "monthly" || freq === "recurring") return "Monthly";
  if (freq === "quarterly") return "Quarterly";
  return "One time";
}

export default function UsageBillingPage() {
  const { formatCurrency, baseCurrency } = useCurrency();
  const navigate = useNavigate();
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const [usageProducts, setUsageProducts] = useState([]);
  const [allProducts, setAllProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [search, setSearch] = useState("");
  const [dateRange, setDateRange] = useState({ from: "", to: "" });
  // KPI-card / chip filters on top of search + created date.
  const [statusFilter, setStatusFilter] = useState("");   // "" | active | inactive
  const [modelFilter, setModelFilter] = useState("");     // "" | subscribable
  const [typeFilter, setTypeFilter] = useState("");       // "" | Sum | Max | Unique Count | Last Value
  const [successMessage, setSuccessMessage] = useState(null);

  const [showCreate, setShowCreate] = useState(false);
  const [showTest, setShowTest] = useState(false);
  const [testProduct, setTestProduct] = useState(null);
  const [testQty, setTestQty] = useState("1");
  const [testEvent, setTestEvent] = useState(null);
  const [createForm, setCreateForm] = useState({
    name: "", code: "", unit_label: "unit", meter_type: "sum", unit_price: "", currency: baseCurrency,
    is_subscribable: false, description: "",
  });
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState(null);

  // isInitial=false (a manual refresh) must not flip `loading` -- the render
  // below blanks the whole page while `loading` is true, so refreshing used
  // to replace the entire table with a full-page spinner instead of just
  // animating the refresh icon.
  const fetchData = useCallback(async (isInitial = false) => {
    try {
      if (isInitial) setLoading(true);
      setError(null);
      // Fetch both active and inactive (but not archived) meters, from both
      // sources -- otherwise deactivating a meter made it vanish from this
      // page entirely instead of showing up with an "inactive" status pill.
      const [usageRes, usageInactiveRes, allRes, allInactiveRes] = await Promise.allSettled([
        productApi.listUsageBillable(),
        productApi.listUsageBillable({ is_active: false }),
        productApi.list({ per_page: 100, product_type: "usage" }),
        productApi.list({ per_page: 100, product_type: "usage", is_active: false }),
      ]);
      const usageItems = [
        ...(usageRes.status === "fulfilled" ? extractArray(usageRes.value) : []),
        ...(usageInactiveRes.status === "fulfilled" ? extractArray(usageInactiveRes.value) : []),
      ];
      const allItems = [
        ...(allRes.status === "fulfilled" ? extractArray(allRes.value) : []),
        ...(allInactiveRes.status === "fulfilled" ? extractArray(allInactiveRes.value) : []),
      ];
      setUsageProducts(usageItems);
      setAllProducts(allItems);
      if ([usageRes, usageInactiveRes, allRes, allInactiveRes].every((r) => r.status === "rejected")) {
        setError("Failed to load products");
      }
    } catch (err) {
      setError(err.message || "Failed to load products");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { fetchData(true); }, [fetchData]);

  // Search + created-date view; the KPI counts are taken from this so a card
  // always shows how many meters it would leave in the table.
  const baseProducts = useMemo(() => {
    const merged = [...new Map([...usageProducts, ...allProducts].map((p) => [p.id, p])).values()];
    return merged.filter((p) => {
      const matchesSearch = !search || p.name?.toLowerCase().includes(search.toLowerCase()) || (p.code || "").toLowerCase().includes(search.toLowerCase());
      const createdAt = p.created_at ? parseInstant(p.created_at) : null;
      const from = dateRange.from ? new Date(`${dateRange.from}T00:00:00`) : null;
      const to = dateRange.to ? new Date(`${dateRange.to}T23:59:59`) : null;
      const matchesDate = (!from && !to) || (createdAt && (!from || createdAt >= from) && (!to || createdAt <= to));
      return matchesSearch && matchesDate;
    });
  }, [usageProducts, allProducts, search, dateRange]);

  const mergedProducts = useMemo(() => baseProducts.filter((p) =>
    (!statusFilter || p.status === statusFilter)
    && (!modelFilter || Boolean(p.is_subscribable))
    && (!typeFilter || meterTypeFor(p) === typeFilter)), [baseProducts, statusFilter, modelFilter, typeFilter]);

  const activeMeters = mergedProducts.filter((p) => p.status === "active");
  const baseActive = baseProducts.filter((p) => p.status === "active").length;
  const baseInactive = baseProducts.length - baseActive;
  const baseSubscribable = baseProducts.filter((p) => p.is_subscribable).length;
  const typeCounts = METER_TYPES.map((t) => ({ ...t, count: baseProducts.filter((p) => meterTypeFor(p) === t.label).length }));
  const share = (n) => (baseProducts.length ? Math.round((n / baseProducts.length) * 100) : 0);

  // Refresh deliberately keeps the current search/date filter (it re-fetches
  // with the same view); Clear is the explicit way back to everything.
  const hasActiveFilters = Boolean(search || dateRange.from || dateRange.to || statusFilter || modelFilter || typeFilter);
  const clearFilters = () => { setSearch(""); setDateRange({ from: "", to: "" }); setStatusFilter(""); setModelFilter(""); setTypeFilter(""); };
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const presetFrom = (days) => { const from = new Date(); from.setDate(from.getDate() - (days - 1)); return iso(from); };
  const applyPreset = (days) => setDateRange({ from: presetFrom(days), to: iso(new Date()) });
  const presetActive = (days) => dateRange.from === presetFrom(days) && dateRange.to === iso(new Date());
  const invalidRange = Boolean(dateRange.from && dateRange.to && dateRange.from > dateRange.to);
  const handleCreateMeter = async () => {
    setFormLoading(true);
    setFormError(null);
    const price = parseFloat(createForm.unit_price || 0);
    if (!createForm.name) { setFormError("Meter name is required."); setFormLoading(false); return; }
    if (price < 0) { setFormError("Unit price cannot be negative."); setFormLoading(false); return; }
    // R3-3: the meter's price is stored as the product's default price (money in the meter's currency).
    const priceError = amountDecimalsError(createForm.unit_price, createForm.currency, "Unit price");
    if (priceError) { setFormError(priceError); setFormLoading(false); return; }
    try {
      await productApi.create({
        name: createForm.name,
        code: createForm.code || undefined,
        description: createForm.description || undefined,
        product_type: "usage",
        billing_frequency: METER_TYPE_TO_BILLING_FREQUENCY[createForm.meter_type] || "usage_based",
        unit_label: createForm.unit_label,
        default_price: price,
        currency: createForm.currency,
        is_usage_billable: true,
        is_subscribable: createForm.is_subscribable,
        is_active: true,
      });
      setShowCreate(false);
      setCreateForm({ name: "", code: "", unit_label: "unit", meter_type: "sum", unit_price: "", currency: baseCurrency, is_subscribable: false, description: "" });
      await fetchData();
      setSuccessMessage("Meter created successfully");
      setTimeout(() => setSuccessMessage(null), 4000);
    } catch (err) {
      setFormError(err.message || "Failed to create meter");
    } finally {
      setFormLoading(false);
    }
  };

  const openTest = (product) => {
    setTestProduct(product);
    setTestQty("1");
    setTestEvent(null);
    setShowTest(true);
  };

  const runTestEvent = () => {
    const qty = parseFloat(testQty || 0) || 0;
    const price = parseFloat(testProduct?.default_price || 0) || 0;
    const now = new Date().toISOString();
    setTestEvent({
      timestamp: now,
      product_id: testProduct?.id,
      product_name: testProduct?.name,
      meter: meterTypeFor(testProduct),
      unit: testProduct?.unit_label || "unit",
      quantity: qty,
      unit_price: price,
      amount: +(qty * price).toFixed(2),
    });
  };

  const handleDownloadLog = () => {
    const rows = mergedProducts.map((p) => [p.name, p.code || "—", meterTypeFor(p), p.unit_label || "unit", p.default_price || 0, p.status, p.is_subscribable ? "subscribable" : "pay-as-you-go"]);
    downloadCSV(rows, ["meter", "code", "meter_type", "unit", "unit_price", "status", "billing_model"], "per-unit-products.csv");
    setSuccessMessage("Products exported");
    setTimeout(() => setSuccessMessage(null), 4000);
  };

  const handleDeactivate = async (product) => {
    const ok = await confirm({ title: "Deactivate meter", message: `Deactivate meter "${product.name}"? This product will no longer be offered on new lines. Existing documents are unchanged.`, confirmLabel: "Deactivate", tone: "danger" });
    if (!ok) return;
    try {
      await productApi.bulkStatus([product.id], "inactive");
      await fetchData();
      setSuccessMessage("Meter deactivated");
      setTimeout(() => setSuccessMessage(null), 4000);
    } catch (err) {
      setError(err.message || "Failed to deactivate meter");
    }
  };

  if (loading) {
    return (
      <HRPage title="Per-unit products" subtitle="Products priced per unit (hours, units). You enter the quantity on the invoice or contract line. Usage is not collected automatically.">
        <KpiGrid count={4} className="mb-6">{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
        <div className="h-64 animate-pulse rounded-3xl border border-slate-100 bg-slate-50" aria-hidden="true" />
      </HRPage>
    );
  }

  if (error && mergedProducts.length === 0) {
    return (
      <HRPage title="Per-unit products" subtitle="Products priced per unit (hours, units). You enter the quantity on the invoice or contract line. Usage is not collected automatically.">
        <ErrorState message={error} onRetry={fetchData} />
      </HRPage>
    );
  }

  return (
    <HRPage
      title="Per-unit products"
      subtitle="Products priced per unit (hours, units). You enter the quantity on the invoice or contract line. Usage is not collected automatically."
      actions={
        <div className="flex items-center gap-2">
          <button onClick={() => { setShowCreate(true); setFormError(null); }}
            className="group inline-flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-semibold shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-lg hover:shadow-brand-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
            <Plus size={18} className="transition-transform duration-200 group-hover:rotate-90" /> New per-unit product
          </button>
        </div>
      }
    >
      {successMessage && <SuccessMessage message={successMessage} onDismiss={() => setSuccessMessage(null)} />}

      {/* ── Meters Summary: each card filters the table below ── */}
      <p className="mb-4 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
        Want "N included, then X per unit"? Use a graduated pricing plan: first tier at 0 (or a flat fee), next tier at the extra rate. Decimal quantities such as 2.5 hours are priced exactly.
      </p>
      <KpiGrid count={4} className="mb-4" label="Meter summary">
        <KpiCard label="All meters" value={baseProducts.length} hint={`${typeCounts.filter((t) => t.count > 0).length} meter types in use`}
          icon={Gauge} tone="amber" active={!statusFilter && !modelFilter && !typeFilter}
          onClick={() => { setStatusFilter(""); setModelFilter(""); setTypeFilter(""); }} ariaLabel="Show all meters"
          tooltip="Usage products (type Usage), active and inactive. Archived meters are not counted." />
        <KpiCard label="Active" value={baseActive} hint={`${share(baseActive)}% are offered on new lines`} icon={CheckCircle} tone="emerald"
          progress={share(baseActive)} active={statusFilter === "active"} ariaLabel="Show active meters"
          onClick={() => setStatusFilter((f) => (f === "active" ? "" : "active"))} tooltip="Products available for new lines." />
        <KpiCard label="Inactive" value={baseInactive} hint={baseInactive ? "Hidden from new lines" : "None paused"} icon={PauseCircle} tone="slate"
          progress={share(baseInactive)} active={statusFilter === "inactive"} ariaLabel="Show inactive meters"
          onClick={() => setStatusFilter((f) => (f === "inactive" ? "" : "inactive"))} tooltip="Deactivated products: hidden from new lines until reactivated." />
        <KpiCard label="Subscribable" value={baseSubscribable} hint={`${baseProducts.length - baseSubscribable} pay-as-you-go`} icon={Zap} tone="violet"
          progress={share(baseSubscribable)} active={modelFilter === "subscribable"} ariaLabel="Show subscribable meters"
          onClick={() => setModelFilter((f) => (f ? "" : "subscribable"))} tooltip="Meters included in recurring subscription invoices; the rest bill pay-as-you-go." />
      </KpiGrid>

      {baseProducts.length > 0 && (
        <div className="mb-6 flex flex-wrap items-center gap-2" role="group" aria-label="Filter by billing frequency">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600"><Layers size={14} /> Billing frequency</span>
          {typeCounts.map((t) => {
            const on = typeFilter === t.label;
            return (
              <button key={t.value} type="button" aria-pressed={on} disabled={!t.count && !on}
                onClick={() => setTypeFilter(on ? "" : t.label)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${on
                  ? "border-violet-300 bg-violet-100 text-violet-800 shadow-sm"
                  : "border-slate-200 bg-white text-slate-600 hover:-translate-y-0.5 hover:border-violet-200 hover:bg-violet-50 hover:text-violet-700 hover:shadow-sm"}`}>
                {t.label}
                <span className={`rounded-full px-1.5 text-[10px] font-semibold tabular-nums ${on ? "bg-white text-violet-700" : "bg-slate-100 text-slate-500"}`}>{t.count}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* ── Meter Config Table ── */}
      <div className="bg-white border border-slate-200 rounded-3xl card-shadow overflow-hidden transition-shadow duration-200 hover:shadow-md hover:shadow-slate-200/60">
        <div className="px-6 py-4 border-b border-slate-100 bg-gradient-to-b from-slate-50/80 to-white">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-50 text-amber-600 ring-1 ring-amber-100"><BarChart3 className="h-4 w-4" /></span>
              <div>
                <h3 className="text-base font-semibold text-slate-800">Meter Configuration</h3>
                <p className="text-xs text-slate-500">{mergedProducts.length} of {baseProducts.length} shown</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <div className="relative">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input type="text" placeholder="Search meters..." value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  aria-label="Search usage products"
                  className="w-44 pl-9 pr-3 py-2 border border-slate-200 rounded-xl text-sm transition-all hover:border-slate-300 focus:w-56 focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              {/* Was `hidden lg:flex` -- the date filter didn't exist below
                  laptop width. It filters meters by their CREATION date. */}
              <div className="flex flex-wrap items-center gap-2">
                <Calendar size={14} className="text-slate-500" aria-hidden="true" />
                <span className="text-xs text-slate-500">Created</span>
                <div className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-0.5" role="group" aria-label="Created date presets">
                  {[7, 30, 90].map((d) => (
                    <button key={d} type="button" onClick={() => applyPreset(d)} aria-pressed={presetActive(d)} title={`Created in the last ${d} days`}
                      className={`rounded-lg px-2.5 py-1 text-xs font-medium transition-colors ${presetActive(d) ? "bg-white text-brand-700 shadow-sm" : "text-slate-500 hover:bg-white hover:text-slate-800"}`}>
                      {d}d
                    </button>
                  ))}
                </div>
                <DateInput compact value={dateRange.from} max={dateRange.to || undefined} onChange={(e) => setDateRange((p) => ({ ...p, from: e.target.value }))}
                  aria-label="Created from date"
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                <span className="text-slate-500 text-sm" aria-hidden="true">—</span>
                <DateInput compact value={dateRange.to} min={dateRange.from || undefined} onChange={(e) => setDateRange((p) => ({ ...p, to: e.target.value }))}
                  aria-label="Created to date"
                  className="px-3 py-2 border border-slate-200 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
                <button onClick={clearFilters} disabled={!hasActiveFilters}
                  title={hasActiveFilters ? "Reset search and date filters" : "No filters applied"}
                  className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-brand-600 hover:bg-brand-50 hover:text-brand-700 disabled:cursor-not-allowed disabled:text-slate-400 disabled:hover:bg-transparent">
                  <X size={14} />
                  Clear filters
                </button>
              </div>
              <button onClick={handleDownloadLog}
                className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-slate-600 bg-slate-100 rounded-xl hover:bg-slate-200 hover:text-slate-900 transition-colors">
                <Download size={14} /> Export products
              </button>
              <button onClick={() => { setRefreshing(true); fetchData(); }} disabled={refreshing}
                className="inline-flex items-center justify-center px-3 py-2 text-sm font-medium text-slate-600 bg-slate-100 rounded-xl hover:bg-slate-200 transition-colors disabled:opacity-50" aria-label="Refresh">
                <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>
        </div>

        {invalidRange && (
          <p role="alert" className="mx-6 mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            The start date is after the end date, so no meters can match. Adjust the dates or clear the filter.
          </p>
        )}
        {error && mergedProducts.length > 0 && (
          <p role="alert" className="mx-6 mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
        )}
        {mergedProducts.length === 0 ? (
          <div className="p-6">
            {hasActiveFilters ? (
              <EmptyState icon={BarChart3} title="No meters match your filters" message="Try a different search or date range."
                actionLabel="Clear filters" onAction={clearFilters} />
            ) : (
              <EmptyState icon={BarChart3} title="No usage meters yet" message="Create a meter to start tracking usage-based revenue. Meters appear here once created with type 'Usage'."
                actionLabel="New per-unit product" onAction={() => { setShowCreate(true); setFormError(null); }} />
            )}
          </div>
        ) : (
          <DataTable
            stickyHeader={false}
            data={mergedProducts}
            rowKey={(product) => product.id}
            columns={[
              { key: "meter", label: "Meter", render: (product) => <><div className="flex items-center gap-3">
                        <div className={`h-9 w-9 rounded-xl flex items-center justify-center shrink-0 ring-1 transition-transform duration-200 hover:scale-110 ${product.status === "active" ? "bg-amber-50 text-amber-600 ring-amber-100" : "bg-slate-100 text-slate-400 ring-slate-200"}`}>
                          <Gauge className="h-4 w-4" />
                        </div>
                        <div className="min-w-0">
                          <button onClick={() => navigate(`/billing/products/${product.id}`)}
                            className="font-medium text-slate-800 hover:text-brand-700 hover:underline truncate block text-left">
                            {product.name || "Unnamed"}
                          </button>
                          {product.code && <p className="text-xs text-slate-500 font-mono">{product.code}</p>}
                        </div>
                      </div></> },
              { key: "meter_type", label: "Billing frequency", render: (product) => <><span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-violet-50 text-violet-700 ring-1 ring-inset ring-violet-100">
                        {meterTypeFor(product)}
                      </span></> },
              { key: "unit", label: "Unit", render: (product) => <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-600">{product.unit_label || "—"}</span> },
              { key: "unit_price", label: "Unit Price", align: "right", render: (product) => <span className="whitespace-nowrap"><span className="font-semibold tabular-nums text-slate-900">{formatCurrency(product.default_price || 0, product.currency || baseCurrency)}</span><span className="text-xs text-slate-400"> / {product.unit_label || "unit"}</span></span> },
              { key: "billing_model", label: "Billing Model", align: "center", render: (product) => <><span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${product.is_subscribable ? "bg-violet-50 text-violet-700" : "bg-sky-50 text-sky-700"}`}>
                        <Zap size={12} /> {product.is_subscribable ? "Subscribable" : "Pay-as-you-go"}
                      </span></> },
              { key: "status", label: "Status", align: "center", render: (product) => <><StatusPill status={product.status} /></> },
              { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (product) => <><div className="flex items-center justify-end gap-1">
                        <button onClick={() => openTest(product)} aria-label={`Test ${product.name}`}
                          className="p-2 rounded-lg hover:bg-violet-50 text-slate-500 hover:text-violet-600 transition-colors" title="Price preview">
                          <FlaskConical size={16} />
                        </button>
                        <button onClick={() => navigate(`/billing/products/${product.id}`)} aria-label={`Configure ${product.name}`}
                          className="p-2 rounded-lg hover:bg-brand-50 text-slate-500 hover:text-brand-700 transition-colors" title="Configure">
                          <Settings2 size={16} />
                        </button>
                        {product.status === "active" && (
                          <button onClick={() => handleDeactivate(product)} aria-label={`Deactivate ${product.name}`}
                            className="p-2 rounded-lg hover:bg-red-50 text-slate-500 hover:text-red-600 transition-colors" title="Deactivate">
                            <X size={16} />
                          </button>
                        )}
                      </div></> },
            ]}
          />
        )}

        <div className="px-6 py-3 border-t border-slate-100 bg-slate-50/50 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-slate-500">{mergedProducts.length} meter(s) · {activeMeters.length} active</p>
          {(dateRange.from || dateRange.to) && (
            <p className="text-xs text-slate-500">Created {dateRange.from ? `from ${formatDisplayDate(dateRange.from)}` : ""}{dateRange.from && dateRange.to ? " " : ""}{dateRange.to ? `to ${formatDisplayDate(dateRange.to)}` : ""}</p>
          )}
        </div>
      </div>

      {/* ── Create Meter Wizard ── */}
      {showCreate && (
        <Modal
          open
          dense
          onClose={() => setShowCreate(false)}
          title="New per-unit product"
          description="A product priced per unit. You enter the quantity on the invoice or contract line."
          size="md"
          footer={
            <>
              <Button variant="secondary" onClick={() => setShowCreate(false)}>Cancel</Button>
              <Button variant="primary" onClick={handleCreateMeter} disabled={formLoading || !createForm.name}>{formLoading ? "Creating..." : "New per-unit product"}</Button>
            </>
          }
        >
          {formError && (
            <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
              <AlertCircle size={16} /> {formError}
            </div>
          )}
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Meter Name *</label>
                <input type="text" value={createForm.name} placeholder="e.g. API Requests"
                  onChange={(e) => setCreateForm((p) => ({ ...p, name: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Code</label>
                <input type="text" value={createForm.code} placeholder="Auto-generated if blank"
                  onChange={(e) => setCreateForm((p) => ({ ...p, code: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Billing frequency</label>
                <FullLabelSelect value={createForm.meter_type} onChange={(e) => setCreateForm((p) => ({ ...p, meter_type: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {METER_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </FullLabelSelect>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Unit</label>
                <FullLabelSelect value={createForm.unit_label} onChange={(e) => setCreateForm((p) => ({ ...p, unit_label: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {UNIT_OPTIONS.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
                </FullLabelSelect>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Unit Price *</label>
                <input type="number" {...amountInputProps(createForm.currency)} value={createForm.unit_price}
                  onChange={(e) => setCreateForm((p) => ({ ...p, unit_price: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Currency</label>
                <FullLabelSelect value={createForm.currency} onChange={(e) => setCreateForm((p) => ({ ...p, currency: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {["USD", "EUR", "GBP", "INR", "AUD", "CAD", "SGD", "JPY", "KWD"].map((c) => <option key={c} value={c}>{c}</option>)}
                </FullLabelSelect>
              </div>
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Description</label>
              <textarea rows={2} value={createForm.description} placeholder="Describe what this meter measures"
                onChange={(e) => setCreateForm((p) => ({ ...p, description: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <label className="flex items-center justify-between p-4 bg-slate-50 rounded-xl border border-slate-200 cursor-pointer">
              <div>
                <p className="text-sm font-medium text-slate-700">Bill via subscription</p>
                <p className="text-xs text-slate-500 mt-0.5">Include this meter in recurring subscription invoices</p>
              </div>
              <input type="checkbox" checked={createForm.is_subscribable}
                onChange={(e) => setCreateForm((p) => ({ ...p, is_subscribable: e.target.checked }))}
                className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30" />
            </label>
          </div>
        </Modal>
      )}

      {/* ── Test API Event Tool ── */}
      {showTest && testProduct && (
        <Modal
          open
          dense
          onClose={() => setShowTest(false)}
          title="Price preview"
          description={`Quantity times unit price for ${testProduct.name}. Preview only. Nothing is recorded or billed.`}
          size="md"
          footer={
            <>
              <Button variant="secondary" onClick={() => setShowTest(false)}>Close</Button>
              <button onClick={runTestEvent}
                className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-violet-700">
                <FlaskConical size={16} /> Calculate
              </button>
            </>
          }
        >
          <div className="space-y-4">
            <div className="flex items-center gap-3 p-4 bg-slate-50 rounded-xl border border-slate-200">
              <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-amber-500 to-orange-500 flex items-center justify-center shrink-0">
                <Gauge className="h-4 w-4 text-white" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-800">{testProduct.name}</p>
                <p className="text-xs text-slate-500">{meterTypeFor(testProduct)} · {testProduct.unit_label || "unit"} · {formatDisplayCurrency(testProduct.default_price, testProduct.currency || baseCurrency)} / unit</p>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Quantity</label>
                <input type="number" step="0.01" min="0" value={testQty} onChange={(e) => setTestQty(e.target.value)}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            {testEvent && (
              <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">
                <p>
                  {testEvent.quantity} x {formatDisplayCurrency(testEvent.unit_price, testProduct.currency || baseCurrency)} = <strong>{formatDisplayCurrency(testEvent.amount, testProduct.currency || baseCurrency)}</strong>
                </p>
                <p className="mt-1 text-xs text-slate-500">Preview only. Nothing is recorded or billed.</p>
              </div>
            )}
          </div>
        </Modal>
      )}

      {ConfirmationDialog}
    </HRPage>
  );
}
