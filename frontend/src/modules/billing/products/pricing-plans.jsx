import { useState, useEffect, useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { DollarSign, Search, Filter, X, RefreshCw, Plus, AlertCircle, CheckCircle, Clock, Layers, Trash2, Pencil, ChevronDown, LayoutGrid, List, Sparkles, Check, BadgeCheck, Gift, Zap, CalendarClock, PauseCircle } from "lucide-react";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";
import HRPage from "../../../components/HRPage";
import { DataTable, Button, Modal } from "../../../components/billing-ui";
import { pricingApi, productApi } from "../../../service/billingService";
import { formatDisplayDate, extractArray } from "../../../utils/billing-helpers";
import { useCurrency } from "../utils/CurrencyContext";
import { amountInputProps, unitRateInputProps, amountDecimalsError, unitRateDecimalsError } from "../../../utils/currency";
import useLatestRequest from "../utils/useLatestRequest";
import { Spinner, ErrorState, useConfirmationDialog, Pagination, ProductSelector, StatusBadge as SharedStatusBadge } from "../../../components/billing-shared";

const ITEMS_PER_PAGE = 10;

const PLAN_TYPE_OPTIONS = [
  { value: "flat", label: "Flat Rate" },
  { value: "per_unit", label: "Per Unit" },
  { value: "tiered", label: "Tiered" },
  { value: "volume", label: "Volume" },
  { value: "graduated", label: "Graduated" },
];

const BILLING_INTERVAL_OPTIONS = [
  { value: "one_time", label: "One-Time" },
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "semi_annual", label: "Semi-Annual" },
  { value: "annual", label: "Annual" },
];

// Light badge colour per pricing model.
const MODEL_TONE = {
  flat: "bg-sky-50 text-sky-700 ring-sky-100",
  per_unit: "bg-violet-50 text-violet-700 ring-violet-100",
  tiered: "bg-amber-50 text-amber-700 ring-amber-100",
  volume: "bg-emerald-50 text-emerald-700 ring-emerald-100",
  graduated: "bg-rose-50 text-rose-700 ring-rose-100",
};
const TIERED_MODELS = new Set(["tiered", "volume", "graduated"]);
function ModelBadge({ type, className = "" }) {
  const t = type || "flat";
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11px] font-semibold capitalize ring-1 ring-inset ${MODEL_TONE[t] || MODEL_TONE.flat} ${className}`}>
      {t.replace("_", " ")}
    </span>
  );
}

function StatusBadge({ status }) {
  return <SharedStatusBadge status={status || "unknown"} icon={status === "active" || status === "live" ? CheckCircle : Clock} />;
}

const localToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

export default function ProductPricingPlansPage() {
  const { formatCurrency, baseCurrency } = useCurrency();
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const [plans, setPlans] = useState([]);
  const [products, setProducts] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const [sortField, setSortField] = useState("name");
  const [sortDir, setSortDir] = useState("asc");
  const [currentPage, setCurrentPage] = useState(1);

  // Product Profile links here with ?product_id=<id>. That is route context,
  // not a filter this page owns: Clear filters leaves it (and any other query
  // params) alone; only the chip's own remove action drops it.
  const [searchParams, setSearchParams] = useSearchParams();
  const rawProductId = searchParams.get("product_id");
  const productContextId = /^[1-9]\d*$/.test(rawProductId || "") ? Number(rawProductId) : null;
  const clearProductContext = () => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("product_id");
      return next;
    });
  };
  useEffect(() => { setCurrentPage(1); }, [productContextId]);

  const hasActiveFilters = Boolean(search || typeFilter || statusFilter);
  const clearFilters = () => {
    setSearch(""); setDebouncedSearch(""); setTypeFilter(""); setStatusFilter(""); setCurrentPage(1);
  };
  const [view, setView] = useState("cards");
  // The old "Annual - Save 20%" toggle showed monthly prices at 80% "billed
  // annually"; billing never applies that discount, so it was removed.

  const [showForm, setShowForm] = useState(false);
  const [editPlan, setEditPlan] = useState(null);
  const [selectedProductLabel, setSelectedProductLabel] = useState("");
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState(null);
  const getDefaultFormData = () => ({
    name: "", plan_type: "flat", price: "",
    billing_interval: "monthly", status: "active", trial_days: "", setup_fee: "", product_id: "",
    effective_from: localToday(), effective_to: "",
  });
  const [formData, setFormData] = useState(getDefaultFormData());

  const [showTierModal, setShowTierModal] = useState(false);
  const [tierPlanId, setTierPlanId] = useState(null);
  const [tiers, setTiers] = useState([]);
  const [tierFormData, setTierFormData] = useState({ from: "", to: "", price: "", flat_fee: "" });
  const [tierFormLoading, setTierFormLoading] = useState(false);
  const [tierError, setTierError] = useState(null);

  useEffect(() => {
    const timer = setTimeout(() => { setDebouncedSearch(search); setCurrentPage(1); }, 400);
    return () => clearTimeout(timer);
  }, [search]);

  const totalPages = Math.max(1, Math.ceil(total / ITEMS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchPlans = useCallback(async (isInitial = false) => {
    const isCurrent = beginRequest();
    try {
      setError(null);
      if (!isInitial) setRefreshing(true);
      const sortBy = sortField === "price" ? "unit_price" : sortField === "status" ? "is_active" : sortField;
      const params = {
        page: safePage,
        per_page: ITEMS_PER_PAGE,
        product_id: productContextId || undefined,
        search_term: debouncedSearch || undefined,
        pricing_model: typeFilter || undefined,
        status: statusFilter || undefined,
        sort_by: sortBy,
        sort_order: sortDir,
      };
      const data = await pricingApi.list(params);
      if (!isCurrent()) return;
      const items = extractArray(data);
      setPlans(items);
      setTotal(data?.total || items.length || 0);
    } catch (err) {
      if (!isCurrent()) return;
      setError(err.message || "Failed to load pricing plans");
      setPlans([]); setTotal(0);
    } finally {
      if (isCurrent()) { setLoading(false); setRefreshing(false); }
    }
  }, [beginRequest, safePage, productContextId, debouncedSearch, typeFilter, statusFilter, sortField, sortDir]);

  useEffect(() => { fetchPlans(true); }, [fetchPlans]);

  // KPI counts: server totals per lifecycle status for the same product /
  // search / model scope as the list (one-row requests), so a card shows
  // exactly how many plans its filter would list.
  const [statusCounts, setStatusCounts] = useState(null);
  const [countsTick, setCountsTick] = useState(0);
  useEffect(() => {
    let alive = true;
    const scope = { page: 1, per_page: 1, product_id: productContextId || undefined, search_term: debouncedSearch || undefined, pricing_model: typeFilter || undefined };
    const keys = ["", "live", "scheduled", "expired", "inactive"];
    Promise.all(keys.map((k) => pricingApi.list({ ...scope, status: k || undefined })
      .then((d) => Number(d?.total ?? extractArray(d).length) || 0).catch(() => null)))
      .then((vals) => { if (alive) setStatusCounts(Object.fromEntries(keys.map((k, i) => [k || "all", vals[i]]))); });
    return () => { alive = false; };
  }, [productContextId, debouncedSearch, typeFilter, countsTick]);

  useEffect(() => {
    let mounted = true;
    productApi.list({ per_page: 100, status: "active" })
      .then((data) => { if (mounted) setProducts(extractArray(data)); })
      .catch(() => { if (mounted) setProducts([]); });
    return () => { mounted = false; };
  }, []);
  useEffect(() => { if (currentPage > totalPages && totalPages > 0) setCurrentPage(totalPages); }, [totalPages, currentPage]);

  const fetchTiers = useCallback(async (planId) => {
    try {
      const data = await pricingApi.listTiers(planId);
      const items = Array.isArray(data) ? data : data?.items || data?.data || [];
      setTiers(items);
    } catch { setTiers([]); }
  }, []);

  const openTierModal = async (planId) => {
    setTierPlanId(planId);
    setTiers([]);
    setTierFormData({ from: "", to: "", price: "", flat_fee: "" });
    setTierError(null);
    setShowTierModal(true);
    await fetchTiers(planId);
  };

  const addTier = async () => {
    if (!tierPlanId || !tierFormData.from || !tierFormData.price) return;
    // R3-3: the tier price is a rate (4 decimals); the flat fee is money in the plan's currency.
    const tierAmountError = unitRateDecimalsError(tierFormData.price, "Tier price")
      || amountDecimalsError(tierFormData.flat_fee, getPlanCurrency(plans.find((p) => p.id === tierPlanId)), "Tier flat fee");
    if (tierAmountError) { setTierError(tierAmountError); return; }
    setTierFormLoading(true);
    setTierError(null);
    try {
      await pricingApi.addTier(tierPlanId, {
        from_quantity: parseInt(tierFormData.from, 10),
        to_quantity: tierFormData.to ? parseInt(tierFormData.to, 10) : null,
        unit_price: parseFloat(tierFormData.price) || null,
        flat_fee: tierFormData.flat_fee ? parseFloat(tierFormData.flat_fee) : 0,
      });
      setTierFormData({ from: "", to: "", price: "", flat_fee: "" });
      await fetchTiers(tierPlanId);
    } catch (err) {
      setTierError(err?.message || "Failed to add tier");
    } finally { setTierFormLoading(false); }
  };

  const removeTier = async (tierId) => {
    if (!tierPlanId) return;
    try { await pricingApi.removeTier(tierPlanId, tierId); await fetchTiers(tierPlanId); }
    catch (err) { setTierError(err?.message || "Failed to remove tier"); };
  };

  const handleDeactivatePlan = async (plan) => {
    const ok = await confirm({ title: "Deactivate pricing plan", message: `Deactivate pricing plan "${plan.name}"?`, confirmLabel: "Deactivate" });
    if (!ok) return;
    try {
      await pricingApi.deactivate(plan.id);
      fetchPlans(); setCountsTick((n) => n + 1);
    } catch (err) {
      setError(err?.message || "Failed to deactivate pricing plan");
    }
  };

  const handleSort = (field) => {
    if (sortField === field) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSortField(field); setSortDir("asc"); }
    setCurrentPage(1);
  };

  const handleSubmit = async () => {
    setFormLoading(true); setFormError(null);
    try {
      if (!formData.product_id) {
        setFormError("Select a product before saving a pricing plan.");
        return;
      }
      const today = localToday();
      const originalFrom = editPlan?.effective_from || null;
      if (formData.effective_from && formData.effective_from < today && formData.effective_from !== originalFrom) {
        setFormError("Effective From cannot be in the past. Choose today or a future date.");
        return;
      }
      if (formData.effective_to && formData.effective_from && formData.effective_to < formData.effective_from) {
        setFormError("Effective To must be on or after Effective From.");
        return;
      }
      const amountError = unitRateDecimalsError(formData.price, "Price")
        || amountDecimalsError(formData.setup_fee, getPlanCurrency({ product_id: formData.product_id }), "Setup fee");
      if (amountError) {
        setFormError(amountError);
        return;
      }
      const payload = {
        ...formData,
        price: parseFloat(formData.price) || 0,
        trial_days: formData.trial_days ? parseInt(formData.trial_days) : undefined,
        setup_fee: formData.setup_fee ? parseFloat(formData.setup_fee) : undefined,
        effective_from: formData.effective_from || localToday(),
        effective_to: formData.effective_to || null,
      };
      if (editPlan) await pricingApi.update(editPlan.id, payload);
      else await pricingApi.create(payload);
      setShowForm(false); setEditPlan(null);
      setFormData(getDefaultFormData());
      setCurrentPage(1); fetchPlans(); setCountsTick((n) => n + 1);
    } catch (err) {
      setFormError(err.message || "Failed to save pricing plan");
    } finally { setFormLoading(false); }
  };

  const sortedPlans = [...plans].sort((a, b) => {
    const dir = sortDir === "asc" ? 1 : -1;
    if (sortField === "name") return (a.name || "").localeCompare(b.name || "") * dir;
    if (sortField === "price") return (parseFloat(a.price || 0) - parseFloat(b.price || 0)) * dir;
    if (sortField === "status") return (a.status || "").localeCompare(b.status || "") * dir;
    if (sortField === "created_at") return (new Date(a.created_at || 0) - new Date(b.created_at || 0)) * dir;
    return 0;
  });

  const activePlans = sortedPlans.filter((p) => p.status === "active");
  const featuredPlans = activePlans.slice(0, 3);
  const activeTypes = [...new Set(activePlans.map((p) => p.plan_type || "flat"))];
  const planPriceFor = (plan, currency) => {
    return formatCurrency(plan.price || 0, currency);
  };
  const planSuffixFor = (plan) => {
    return `/${(plan.billing_interval || "monthly").replace("_", " ")}`;
  };
  const planFeatures = (plan) => {
    const f = [];
    f.push({ icon: Zap, label: `${(plan.plan_type || "flat").replace("_", " ")} pricing` });
    f.push({ icon: Clock, label: plan.billing_interval === "one_time" ? "One-time payment" : `Billed ${(plan.billing_interval || "monthly").replace("_", " ")}` });
    if (plan.trial_days > 0) f.push({ icon: Gift, label: `${plan.trial_days}-day free trial` });
    else f.push({ icon: Check, label: "No trial period" });
    if (plan.setup_fee > 0) f.push({ icon: DollarSign, label: `${formatCurrency(plan.setup_fee, productCurrencyById.get(String(plan.product_id)) || baseCurrency)} setup fee` });
    else f.push({ icon: Check, label: "No setup fee" });
    return f;
  };

  const productCurrencyById = new Map(products.map((p) => [String(p.id), p.currency || baseCurrency]));
  const getPlanCurrency = (plan) => productCurrencyById.get(String(plan?.product_id)) || baseCurrency;

  if (loading) {
    return (
      <HRPage title="Pricing Plans" subtitle="Product pricing plans">
        <KpiGrid count={4} className="mb-6">{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
        <Spinner />
      </HRPage>
    );
  }

  const c = statusCounts || {};
  const cnt = (k) => (c[k] == null ? "—" : c[k]);
  const pctOf = (k) => (c.all ? Math.round(((c[k] || 0) / c.all) * 100) : 0);
  const pickStatus = (k) => { setStatusFilter((f) => (f === k ? "" : k)); setCurrentPage(1); };

  if (error && plans.length === 0) {
    return <HRPage title="Pricing Plans" subtitle="Product pricing plans"><ErrorState message={error} onRetry={fetchPlans} /></HRPage>;
  }

  return (
    <HRPage title="Pricing Plans" subtitle="Product pricing plans">

      <KpiGrid count={4} className="mb-4" label="Pricing plan summary">
        <KpiCard label="All plans" value={cnt("all")} hint={activeTypes.length ? activeTypes.map((t) => t.replace("_", " ")).join(" · ") : "No models in use yet"}
          icon={DollarSign} tone="indigo" active={!statusFilter} ariaLabel="Show all pricing plans"
          onClick={() => { setStatusFilter(""); setCurrentPage(1); }} tooltip="Every plan in the current product, search and model scope." />
        <KpiCard label="Live" value={cnt("live")} hint="Billable today" icon={CheckCircle} tone="emerald" progress={pctOf("live")}
          active={statusFilter === "live"} ariaLabel="Show live pricing plans" onClick={() => pickStatus("live")}
          tooltip="Active plans inside their effective dates: these price new invoices now." />
        <KpiCard label="Scheduled" value={cnt("scheduled")} hint="Start on a future date" icon={CalendarClock} tone="sky" progress={pctOf("scheduled")}
          active={statusFilter === "scheduled"} ariaLabel="Show scheduled pricing plans" onClick={() => pickStatus("scheduled")}
          tooltip="Active plans whose Effective From date is still ahead." />
        <KpiCard label="Inactive" value={cnt("inactive")} hint={c.expired ? `+ ${c.expired} expired` : "Not billable"} icon={PauseCircle} tone="slate" progress={pctOf("inactive")}
          active={statusFilter === "inactive"} ariaLabel="Show inactive pricing plans" onClick={() => pickStatus("inactive")}
          tooltip="Deactivated plans. Expired plans (past Effective To) are listed under the Expired status filter." />
      </KpiGrid>

      {view === "cards" && (
        <>

          <div className="mb-6 flex flex-wrap items-center gap-2" role="group" aria-label="Filter by pricing model">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500"><Layers size={14} /> Pricing model</span>
            {PLAN_TYPE_OPTIONS.map((o) => {
              const on = typeFilter === o.value;
              return (
                <button key={o.value} type="button" aria-pressed={on} onClick={() => { setTypeFilter(on ? "" : o.value); setCurrentPage(1); }}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition-all duration-150 ${on
                    ? `${MODEL_TONE[o.value]} border-transparent ring-1 shadow-sm`
                    : "border-slate-200 bg-white text-slate-600 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-sm"}`}>
                  {o.label}
                </button>
              );
            })}
          </div>

          {featuredPlans.length === 0 ? (
            <div className="bg-gradient-to-b from-slate-50 to-white border border-dashed border-slate-300 rounded-3xl p-10 text-center mb-6">
              <span className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-500 ring-1 ring-indigo-100"><Sparkles className="h-7 w-7" /></span>
              <p className="text-slate-500 font-medium">No active pricing plans yet</p>
              <p className="text-slate-500 text-sm mt-1 mb-4">Create an active plan to see it here</p>
              <button onClick={() => { setShowForm(true); setEditPlan(null); setFormData(getDefaultFormData()); setSelectedProductLabel(""); }}
                className="inline-flex items-center gap-2 px-5 py-2.5 border border-brand-200 bg-white text-brand-700 hover:bg-brand-50 rounded-xl text-sm font-medium">
                <Plus size={18} /> Add Plan
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
              {featuredPlans.map((plan, idx) => {
                const currency = getPlanCurrency(plan);
                const isFeatured = idx === 0 && featuredPlans.length >= 2;
                return (
                  <div key={plan.id} className={`group relative flex flex-col overflow-hidden rounded-3xl p-6 shadow-[0_8px_30px_rgba(0,0,0,0.06)] transition-all duration-300 hover:-translate-y-1 hover:shadow-xl ${isFeatured ? "bg-gradient-to-br from-brand to-[#ff8c3a] text-white" : "bg-white border border-slate-200 hover:border-indigo-200"}`}>
                    <span aria-hidden="true" className={`pointer-events-none absolute -right-10 -top-10 h-32 w-32 rounded-full blur-2xl transition-transform duration-500 group-hover:scale-150 ${isFeatured ? "bg-white/20" : "bg-indigo-100/70"}`} />
                    {isFeatured && (
                      <span className="absolute -top-3 left-1/2 -translate-x-1/2 inline-flex items-center gap-1 px-3 py-1 rounded-full bg-white text-brand-700 text-[11px] font-bold shadow-sm">
                        <BadgeCheck size={12} /> MOST POPULAR
                      </span>
                    )}
                    <div className="relative flex items-center justify-between mb-4">
                      <h3 className={`text-lg font-bold ${isFeatured ? "text-white" : "text-slate-800"}`}>{plan.name || "Unnamed plan"}</h3>
                      {isFeatured ? (
                        <span className="inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold capitalize bg-white/20 text-white">
                          {(plan.plan_type || "flat").replace("_", " ")}
                        </span>
                      ) : <ModelBadge type={plan.plan_type} />}
                    </div>
                    <div className="flex items-baseline gap-1 mb-1">
                      <span className={`text-3xl font-extrabold tabular-nums tracking-tight ${isFeatured ? "text-white" : "text-slate-900"}`}>{planPriceFor(plan, currency)}</span>
                      <span className={`text-sm ${isFeatured ? "text-white/80" : "text-slate-500"}`}>{planSuffixFor(plan)}</span>
                    </div>
                    <ul className={`space-y-2.5 mt-3 mb-6 flex-1 ${isFeatured ? "text-white/90" : "text-slate-600"}`}>
                      {planFeatures(plan).map((feat, i) => (
                        <li key={i} className="flex items-center gap-2 text-sm">
                          <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg ${isFeatured ? "bg-white/15" : "bg-indigo-50"}`}>
                            <feat.icon size={13} className={isFeatured ? "text-emerald-200" : "text-indigo-600"} />
                          </span>
                          {feat.label}
                        </li>
                      ))}
                      {TIERED_MODELS.has(plan.plan_type) && (
                        <li>
                          <button type="button" onClick={() => openTierModal(plan.id)}
                            className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-semibold transition-colors ${isFeatured ? "bg-white/15 text-white hover:bg-white/25" : "bg-amber-50 text-amber-700 hover:bg-amber-100"}`}>
                            <Layers size={13} /> View price tiers
                          </button>
                        </li>
                      )}
                    </ul>
                    <button
                      onClick={() => { setEditPlan(plan); setFormData({ name: plan.name || "", plan_type: plan.plan_type || "flat", price: plan.price?.toString() || "", billing_interval: plan.billing_interval || "monthly", status: plan.status || "active", trial_days: plan.trial_days?.toString() || "", setup_fee: plan.setup_fee?.toString() || "", product_id: plan.product_id || "", effective_from: plan.effective_from || localToday(), effective_to: plan.effective_to || "" }); setSelectedProductLabel(products.find((p) => String(p.id) === String(plan.product_id))?.name || ""); setShowForm(true); }}
                      className={`w-full py-2.5 rounded-xl text-sm font-semibold transition-colors ${isFeatured ? "bg-white text-brand-700 hover:bg-brand-50" : "bg-brand-50 text-brand-700 hover:bg-brand-100"}`}>
                      Edit Plan
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      <div className="bg-white border border-slate-200 rounded-3xl shadow-[0_4px_20px_rgba(0,0,0,0.02)] overflow-hidden transition-shadow duration-200 hover:shadow-md hover:shadow-slate-200/60">
        <div className="p-6 border-b border-slate-100 bg-gradient-to-b from-slate-50/80 to-white">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 flex-1 max-sm:basis-full">
              <div className="relative flex-1 max-w-md max-sm:basis-full max-sm:max-w-none">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                <input type="text" placeholder="Search pricing plans..." value={search} aria-label="Search pricing plans"
                  onChange={(e) => setSearch(e.target.value)}
                  className="w-full pl-9 pr-4 py-2.5 border border-slate-200 rounded-xl bg-white text-sm transition-colors hover:border-slate-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
                {search && <button onClick={() => setSearch("")} aria-label="Clear search" className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-600"><X size={16} /></button>}
              </div>
              <button onClick={() => setShowFilters(!showFilters)} aria-label="Toggle filters" aria-pressed={showFilters}
                className={`p-2.5 max-sm:p-3 rounded-xl border transition-colors ${showFilters ? "bg-brand-50 border-brand-200 text-brand-600" : "border-slate-200 text-slate-500 hover:bg-slate-50"}`}>
                <Filter size={18} />
              </button>
              <button onClick={clearFilters} disabled={!hasActiveFilters}
                title={hasActiveFilters ? "Reset search, type and status filters" : "No filters applied"}
                className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-brand-600 hover:bg-brand-50 hover:text-brand-700 disabled:cursor-not-allowed disabled:text-slate-400 disabled:hover:bg-transparent">
                <X size={14} />
                Clear filters
              </button>
              <button onClick={() => { setRefreshing(true); fetchPlans(); setCountsTick((n) => n + 1); }} disabled={refreshing} aria-label="Refresh"
                className="p-2.5 max-sm:p-3 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50">
                <RefreshCw size={18} className={refreshing ? "animate-spin" : ""} />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-50 p-0.5">
                <button onClick={() => setView("cards")} aria-label="Card view"
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${view === "cards" ? "bg-white text-brand-700 shadow-sm" : "text-slate-500 hover:text-slate-700"}`}>
                  <LayoutGrid size={14} /> Cards
                </button>
                <button onClick={() => setView("table")} aria-label="Table view"
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${view === "table" ? "bg-white text-brand-700 shadow-sm" : "text-slate-500 hover:text-slate-700"}`}>
                  <List size={14} /> Table
                </button>
              </div>
              <button onClick={() => { setShowForm(true); setEditPlan(null); setFormData(getDefaultFormData()); setSelectedProductLabel(""); }}
                className="group flex items-center gap-2 px-5 py-2.5 bg-gradient-to-r from-brand to-brand-hover text-white rounded-xl text-sm font-medium shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-lg hover:shadow-brand-200">
                <Plus size={18} className="transition-transform duration-200 group-hover:rotate-90" /> Add Plan
              </button>
            </div>
          </div>

          {productContextId && (
            <div className="mt-4 inline-flex max-w-full items-center gap-2 rounded-full border border-brand-200 bg-brand-50 py-1 pl-3 pr-1 text-xs font-medium text-brand-700">
              <span className="truncate">
                Product: {products.find((p) => String(p.id) === String(productContextId))?.name || `#${productContextId}`}
              </span>
              <button onClick={clearProductContext} aria-label="Show plans for all products"
                className="rounded-full p-1 text-brand-600 hover:bg-brand-100 hover:text-brand-800">
                <X size={12} />
              </button>
            </div>
          )}

          {showFilters && (
            <div className="flex flex-wrap items-center gap-3 mt-4 pt-4 border-t border-slate-100">
              <div className="relative">
                <select aria-label="Plan type" value={typeFilter} onChange={(e) => { setTypeFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Types</option>
                  {PLAN_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
              <div className="relative">
                <select aria-label="Plan status" value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setCurrentPage(1); }}
                  className="appearance-none px-4 py-2 pr-8 border border-slate-200 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  <option value="">All Statuses</option>
                  <option value="live">Live (billable now)</option>
                  <option value="scheduled">Scheduled (starts later)</option>
                  <option value="expired">Expired</option>
                  <option value="inactive">Inactive</option>
                </select>
                <ChevronDown size={14} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
              </div>
            </div>
          )}
        </div>

        <DataTable
          stickyHeader={false}
          data={sortedPlans}
          rowKey={(plan) => plan.id}
          sortKey={sortField}
          sortDir={sortDir}
          onSort={handleSort}
          emptyIcon={DollarSign}
          emptyTitle={hasActiveFilters ? "No pricing plans match your filters" : "No pricing plans yet"}
          emptyMessage={hasActiveFilters ? "Try adjusting your search or filters" : "Add your first pricing plan to get started"}
          emptyAction={hasActiveFilters ? (
            <button onClick={clearFilters} className="mt-3 text-sm font-medium text-brand-600 hover:text-brand-700">Clear filters</button>
          ) : null}
          columns={[
            { key: "name", label: "Plan Name", sortable: true, render: (plan) => (
              <div className="flex items-center gap-3">
                <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100 flex items-center justify-center text-sm font-bold">
                  {(plan.name || "?").charAt(0).toUpperCase()}
                </div>
                <div>
                  <p className="font-medium text-slate-800">{plan.name || "Unnamed"}</p>
                </div>
              </div>
            ) },
            { key: "plan_type", label: "Type", render: (plan) => (
              <ModelBadge type={plan.plan_type} />
            ) },
            { key: "price", label: "Price", sortable: true, mobileRole: "amount", render: (plan) => <span className="text-sm font-semibold tabular-nums text-slate-900">{formatCurrency(plan.price || 0, getPlanCurrency(plan))}</span> },
            { key: "billing_interval", label: "Billing", render: (plan) => <span className="text-sm text-slate-600 capitalize">{plan.billing_interval?.replace("_", " ") || "—"}</span> },
            { key: "status", label: "Status", sortable: true, render: (plan) => <StatusBadge status={plan.lifecycle_status || plan.status} /> },
            { key: "tiers", label: "Tiers", render: (plan) => (
              plan.plan_type === "tiered" || plan.plan_type === "volume" || plan.plan_type === "graduated" ? (
                <button onClick={() => openTierModal(plan.id)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium text-brand-600 bg-brand-50 rounded-lg hover:bg-brand-100 max-md:min-h-11">
                  <Layers size={12} /> Tiers
                </button>
              ) : (
                <span className="text-xs text-slate-500">—</span>
              )
            ) },
            { key: "created_at", label: "Created", sortable: true, render: (plan) => <span className="text-sm text-slate-500">{formatDisplayDate(plan.created_at)}</span> },
            { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (plan) => (
              <>
                <button onClick={() => { setEditPlan(plan); setFormData({ name: plan.name || "", plan_type: plan.plan_type || "flat", price: plan.price?.toString() || "", billing_interval: plan.billing_interval || "monthly", status: plan.status || "active", trial_days: plan.trial_days?.toString() || "", setup_fee: plan.setup_fee?.toString() || "", product_id: plan.product_id || "", effective_from: plan.effective_from || localToday(), effective_to: plan.effective_to || "" }); setSelectedProductLabel(products.find((p) => String(p.id) === String(plan.product_id))?.name || ""); setShowForm(true); }}
                  className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-blue-600 transition-colors max-md:inline-flex max-md:h-11 max-md:w-11 max-md:items-center max-md:justify-center" title="Edit" aria-label="Edit">
                  <Pencil size={16} />
                </button>
                <button onClick={() => handleDeactivatePlan(plan)}
                  className="p-2 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-red-600 transition-colors max-md:inline-flex max-md:h-11 max-md:w-11 max-md:items-center max-md:justify-center" title="Deactivate" aria-label="Deactivate">
                  <Trash2 size={16} />
                </button>
              </>
            ) },
          ]}
        />

        <Pagination page={safePage} totalPages={totalPages} onPageChange={setCurrentPage}>
          {total} total plan(s)
        </Pagination>
      </div>

      {showForm && (
        <Modal
          open
          dense
          onClose={() => { setShowForm(false); setFormError(null); }}
          closeOnBackdrop={false}
          title={editPlan ? "Edit Pricing Plan" : "New Pricing Plan"}
          size="md"
          footer={
            <>
              <Button variant="secondary" onClick={() => { setShowForm(false); setFormError(null); }}>Cancel</Button>
              <Button variant="primary" onClick={handleSubmit} disabled={formLoading || !formData.name || !formData.product_id}>{formLoading ? "Saving..." : editPlan ? "Update Plan" : "Create Plan"}</Button>
            </>
          }
        >
          {formError && (
            <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
              <AlertCircle size={16} />{formError}
            </div>
          )}
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Name *</label>
              <input type="text" value={formData.name} onChange={(e) => setFormData((p) => ({ ...p, name: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Product *</label>
              {formData.product_id && selectedProductLabel ? (
                <div className="flex items-center justify-between px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-slate-50">
                  <span className="text-slate-800">{selectedProductLabel}</span>
                  <button type="button" onClick={() => { setFormData((p) => ({ ...p, product_id: "" })); setSelectedProductLabel(""); }}
                    className="text-xs text-brand-600 hover:text-brand-700 font-medium">
                    Change
                  </button>
                </div>
              ) : (
                <ProductSelector
                  compact
                  showFavorites={false}
                  showRecent={false}
                  fetchProducts={(params) => productApi.list(params)}
                  fetchCategories={(params) => productApi.listCategories(params)}
                  onSelect={(product) => { setFormData((p) => ({ ...p, product_id: product.id })); setSelectedProductLabel(product.name); }}
                  placeholder="Search products by name, SKU, or category..."
                />
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Type</label>
                <select value={formData.plan_type} onChange={(e) => setFormData((p) => ({ ...p, plan_type: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {PLAN_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Billing Interval</label>
                <select value={formData.billing_interval} onChange={(e) => setFormData((p) => ({ ...p, billing_interval: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand/30">
                  {BILLING_INTERVAL_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Price *</label>
                <input type="number" {...unitRateInputProps()} value={formData.price} onChange={(e) => setFormData((p) => ({ ...p, price: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Setup Fee</label>
                <input type="number" {...amountInputProps(getPlanCurrency({ product_id: formData.product_id }))} value={formData.setup_fee} onChange={(e) => setFormData((p) => ({ ...p, setup_fee: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Trial Days</label>
                <input type="number" min="0" value={formData.trial_days} onChange={(e) => setFormData((p) => ({ ...p, trial_days: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Effective From *</label>
                <input type="date" min={editPlan?.effective_from && editPlan.effective_from < localToday() ? editPlan.effective_from : localToday()} value={formData.effective_from} onChange={(e) => setFormData((p) => ({ ...p, effective_from: e.target.value }))}
                  className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Effective To</label>
              <input type="date" min={formData.effective_from || undefined} value={formData.effective_to} onChange={(e) => setFormData((p) => ({ ...p, effective_to: e.target.value }))}
                className="w-full px-4 py-2.5 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </div>
          </div>
        </Modal>
      )}

      {showTierModal && (
        <Modal
          open
          dense
          onClose={() => setShowTierModal(false)}
          closeOnBackdrop={false}
          title="Pricing Tiers"
          size="md"
          footer={
            <>
              <Button variant="secondary" onClick={() => setShowTierModal(false)}>Close</Button>
            </>
          }
        >
          {tierError && (
            <div className="flex items-center gap-2 p-3 mb-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
              <AlertCircle size={16} />{tierError}
            </div>
          )}

          <div className="grid grid-cols-2 gap-2 mb-4 sm:grid-cols-5">
            <input type="number" placeholder="From" value={tierFormData.from} onChange={(e) => setTierFormData((p) => ({ ...p, from: e.target.value }))}
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            <input type="number" placeholder="To" value={tierFormData.to} onChange={(e) => setTierFormData((p) => ({ ...p, to: e.target.value }))}
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            <input type="number" {...unitRateInputProps()} placeholder="Price" value={tierFormData.price} onChange={(e) => setTierFormData((p) => ({ ...p, price: e.target.value }))}
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            <input type="number" {...amountInputProps(getPlanCurrency(plans.find((p) => p.id === tierPlanId)))} placeholder="Flat fee" value={tierFormData.flat_fee} onChange={(e) => setTierFormData((p) => ({ ...p, flat_fee: e.target.value }))}
              className="px-3 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
            <button onClick={addTier} disabled={tierFormLoading || !tierFormData.from || !tierFormData.price}
              className="col-span-2 px-3 py-2 bg-brand-600 text-white rounded-lg text-sm font-medium hover:bg-brand-700 disabled:opacity-50 max-sm:min-h-11 sm:col-span-1">
              {tierFormLoading ? "..." : "Add"}
            </button>
          </div>

          {tiers.length === 0 ? (
            <p className="text-sm text-slate-500 text-center py-4">No tiers configured yet</p>
          ) : (
            <div className="space-y-2 max-h-60 overflow-y-auto">
              {tiers.map((tier, i) => (
                <div key={tier.id || i} className="flex items-center justify-between p-3 bg-slate-50 rounded-lg">
                  <div className="text-sm">
                    <span className="font-medium text-slate-800">{tier.from_quantity}</span>
                    <span className="text-slate-500 mx-1">→</span>
                    <span className="font-medium text-slate-800">{tier.to_quantity ?? "∞"}</span>
                    <span className="text-slate-500 ml-2">@ {formatCurrency(tier.unit_price || 0, getPlanCurrency(plans.find((p) => p.id === tierPlanId)))}</span>
                    {tier.flat_fee > 0 && <span className="text-slate-500 ml-1">+ {formatCurrency(tier.flat_fee, getPlanCurrency(plans.find((p) => p.id === tierPlanId)))} flat</span>}
                  </div>
                  <button onClick={() => removeTier(tier.id)} className="p-1 text-slate-500 hover:text-red-600" aria-label={`Delete tier ${tier.from_quantity}–${tier.to_quantity ?? "∞"}`}>
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}

        </Modal>
      )}
      {ConfirmationDialog}
    </HRPage>
  );
}
