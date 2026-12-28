import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback } from "react";
import {
  ListFilter, Search, Plus, RefreshCw, X, Pencil,
} from "lucide-react";
import HRPage from "../../../components/HRPage";
import { DataTable, Button, Modal } from "../../../components/billing-ui";
import { pricingRuleApi } from "../../../service/billingService";
import { formatDisplayDate } from "../../../utils/billing-helpers";
import { Spinner, EmptyState, ErrorState, StatusBadge as SharedStatusBadge } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";
import { useCurrency } from "../utils/CurrencyContext";
import { amountInputProps, amountDecimalsError } from "../../../utils/currency";

const RULE_TYPE_OPTIONS = [
  { value: "percentage_discount", label: "Percentage Discount" },
  { value: "fixed_discount", label: "Fixed Discount" },
  { value: "tier_pricing", label: "Tier Pricing" },
  { value: "volume_pricing", label: "Volume Pricing" },
  { value: "quantity_break", label: "Quantity Break" },
  { value: "customer_pricing", label: "Customer Pricing" },
  { value: "regional_pricing", label: "Regional Pricing" },
  { value: "date_based_pricing", label: "Date Based" },
  { value: "buy_get", label: "Buy X Get Y" },
  { value: "bundle_pricing", label: "Bundle Pricing" },
  { value: "loyalty_pricing", label: "Loyalty" },
];

const SCOPE_OPTIONS = [
  { value: "global", label: "Global" },
  { value: "product", label: "Product" },
  { value: "product_category", label: "Category" },
  { value: "customer", label: "Customer" },
  { value: "customer_group", label: "Customer Group" },
  { value: "region", label: "Region" },
  { value: "organization", label: "Organization" },
];

const VALUE_TYPE_OPTIONS = [
  { value: "percentage", label: "Percentage" },
  { value: "fixed", label: "Fixed Amount" },
];

function todayIsoDate() {
  return new Date().toISOString().slice(0, 10);
}

// A deactivated rule shows as Inactive whatever its stored status; the server's
// status filter reads it the same way.
function StatusBadge({ item }) {
  return <SharedStatusBadge status={item.is_active === false ? "inactive" : item.status} />;
}

// Already switched on (a scheduled rule starts by itself on its date).
const isRunning = (item) => item.is_active && (item.status === "active" || item.status === "scheduled");

const EMPTY_FORM = {
  name: "", code: "", description: "", rule_type: "percentage_discount", scope: "global",
  priority: 0, value: "", value_type: "percentage", min_quantity: "", max_quantity: "",
  effective_from: todayIsoDate(), effective_to: "", status: "draft", is_active: true,
  auto_apply: false, requires_approval: false, usage_limit: "", stackable: false,
  max_stack_count: 1, product_id: "", customer_id: "", region: "", country: "",
};

// Which fields a rule genuinely needs depends on its type and scope; everything
// else (description, priority, effective-to, usage limit) is optional because
// empty has a real meaning (none / 0 / open-ended / unlimited). Mirrors
// PricingRuleService._validate_rule_contract -- the backend is authoritative.
const VALUE_REQUIRED_TYPES = new Set(["percentage_discount", "fixed_discount"]);
export function validateRuleContract(form, currency) {
  if (VALUE_REQUIRED_TYPES.has(form.rule_type) && (form.value === "" || form.value == null)) {
    return "Value is required for percentage and fixed discount rules";
  }
  if (form.value !== "" && form.value != null && Number(form.value) < 0) return "Value cannot be negative";
  if (form.rule_type === "percentage_discount" && Number(form.value) > 100) return "A percentage discount cannot exceed 100";
  // R3-3: a fixed discount is money in the organization's currency: at most that currency's decimals.
  if (form.rule_type === "fixed_discount") {
    const amountError = amountDecimalsError(form.value, currency, "A fixed discount");
    if (amountError) return amountError;
  }
  if (form.scope === "product" && !String(form.product_id ?? "").trim()) return "Product ID is required for a product-scoped rule";
  if (form.scope === "region" && !String(form.region ?? "").trim()) return "Region is required for a region-scoped rule";
  // Same minimums as the backend schema (priority >= 0, usage_limit >= 1, both
  // integers) so the user gets a clear message instead of a raw 422.
  if (!isBlank(form.priority) && !isWholeNumberAtLeast(form.priority, 0)) return "Priority must be a whole number of 0 or more";
  if (!isBlank(form.usage_limit) && !isWholeNumberAtLeast(form.usage_limit, 1)) return "Usage limit must be a whole number of 1 or more (leave empty for unlimited)";
  // Date-only YYYY-MM-DD strings compare correctly as strings.
  if (form.effective_from && form.effective_to && form.effective_to < form.effective_from) {
    return "Effective To must be on or after Effective From";
  }
  return null;
}

function isBlank(v) {
  return v === "" || v == null;
}

function isWholeNumberAtLeast(v, min) {
  const n = Number(v);
  return Number.isInteger(n) && n >= min;
}

function RuleFormModal({ show, onClose, onSave, editRule, saving }) {
  const { baseCurrency } = useCurrency();
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState("");

  useEffect(() => {
    if (editRule) {
      setForm({
        name: editRule.name || "", code: editRule.code || "", description: editRule.description || "",
        rule_type: editRule.rule_type || "percentage_discount", scope: editRule.scope || "global",
        priority: editRule.priority ?? 0, value: editRule.value ?? "", value_type: editRule.value_type || "percentage",
        min_quantity: editRule.min_quantity ?? "", max_quantity: editRule.max_quantity ?? "",
        effective_from: editRule.effective_from || todayIsoDate(),
        effective_to: editRule.effective_to || "", status: editRule.status || "draft",
        is_active: editRule.is_active ?? true, auto_apply: editRule.auto_apply ?? false,
        requires_approval: editRule.requires_approval ?? false, usage_limit: editRule.usage_limit ?? "",
        stackable: editRule.stackable ?? false, max_stack_count: editRule.max_stack_count ?? 1,
        product_id: editRule.product_id ?? "", customer_id: editRule.customer_id ?? "",
        region: editRule.region || "", country: editRule.country || "",
      });
    } else {
      setForm(EMPTY_FORM);
    }
    setFormError("");
  }, [editRule, show]);

  if (!show) return null;

  const set = (key, val) => setForm(f => ({ ...f, [key]: val }));

  const handleSubmit = async () => {
    setFormError("");
    if (!form.name.trim()) return setFormError("Name is required");
    if (!form.code.trim()) return setFormError("Code is required");
    if (!form.effective_from) return setFormError("Effective from date is required");
    const contractError = validateRuleContract(form, baseCurrency);
    if (contractError) return setFormError(contractError);

    const payload = {
      name: form.name.trim(),
      code: form.code.trim().toUpperCase(),
      description: form.description.trim() || null,
      rule_type: form.rule_type,
      scope: form.scope,
      priority: Number(form.priority) || 0,
      value: form.value !== "" ? Number(form.value) : null,
      value_type: form.value_type,
      effective_from: form.effective_from,
      effective_to: form.effective_to || null,
      status: form.status,
      is_active: form.is_active,
      auto_apply: form.auto_apply,
      requires_approval: form.requires_approval,
      usage_limit: form.usage_limit !== "" ? Number(form.usage_limit) : null,
      stackable: form.stackable,
      max_stack_count: Number(form.max_stack_count) || 1,
      product_id: form.product_id ? Number(form.product_id) : null,
      customer_id: form.customer_id ? Number(form.customer_id) : null,
      region: form.region || null,
      country: form.country || null,
      min_quantity: form.min_quantity !== "" ? Number(form.min_quantity) : null,
      max_quantity: form.max_quantity !== "" ? Number(form.max_quantity) : null,
    };

    try {
      await onSave(payload);
    } catch (e) {
      setFormError(e?.detail || e?.message || "Failed to save rule");
    }
  };

  return (
    <Modal
      open
      dense
      onClose={onClose}
      closeOnBackdrop={false}
      title={editRule ? "Edit Pricing Rule" : "Create Pricing Rule"}
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={handleSubmit} disabled={saving}>{saving ? "Saving..." : editRule ? "Update Rule" : "Create Rule"}</Button>
        </>
      }
    >
      <div className="space-y-4">
        {formError && <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-2 rounded-lg text-sm">{formError}</div>}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div><label htmlFor="rule-name" className="block text-xs font-medium text-slate-500 mb-1">Name *</label><input id="rule-name" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.name} onChange={e => set("name", e.target.value)} /></div>
          <div><label htmlFor="rule-code" className="block text-xs font-medium text-slate-500 mb-1">Code *</label><input id="rule-code" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.code} onChange={e => set("code", e.target.value)} placeholder="e.g. DISC-001" /></div>
        </div>
        <div><label htmlFor="rule-description" className="block text-xs font-medium text-slate-500 mb-1">Description</label><textarea id="rule-description" className="w-full border rounded-lg px-3 py-2 text-sm" rows={2} value={form.description} onChange={e => set("description", e.target.value)} /></div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div><label htmlFor="rule-type" className="block text-xs font-medium text-slate-500 mb-1">Rule Type *</label>
            <select id="rule-type" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.rule_type} onChange={e => set("rule_type", e.target.value)}>
              {RULE_TYPE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div><label htmlFor="rule-scope" className="block text-xs font-medium text-slate-500 mb-1">Scope</label>
            <select id="rule-scope" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.scope} onChange={e => set("scope", e.target.value)}>
              {SCOPE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div><label htmlFor="rule-value-type" className="block text-xs font-medium text-slate-500 mb-1">Value Type</label>
            <select id="rule-value-type" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.value_type} onChange={e => set("value_type", e.target.value)}>
              {VALUE_TYPE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div><label htmlFor="rule-value" className="block text-xs font-medium text-slate-500 mb-1">Value{VALUE_REQUIRED_TYPES.has(form.rule_type) ? " *" : ""}</label><input id="rule-value" type="number" {...(form.rule_type === "fixed_discount" ? amountInputProps(baseCurrency) : { step: "0.01", min: "0" })} max={form.rule_type === "percentage_discount" ? 100 : undefined} className="w-full border rounded-lg px-3 py-2 text-sm" value={form.value} onChange={e => set("value", e.target.value)} /></div>
          <div><label htmlFor="rule-priority" className="block text-xs font-medium text-slate-500 mb-1">Priority</label><input id="rule-priority" type="number" min="0" step="1" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.priority} onChange={e => set("priority", e.target.value)} /></div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div><label htmlFor="rule-from" className="block text-xs font-medium text-slate-500 mb-1">Effective From *</label><DateInput id="rule-from" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.effective_from} onChange={e => set("effective_from", e.target.value)} /></div>
          <div><label htmlFor="rule-to" className="block text-xs font-medium text-slate-500 mb-1">Effective To</label><DateInput id="rule-to" min={form.effective_from || undefined} className="w-full border rounded-lg px-3 py-2 text-sm" value={form.effective_to} onChange={e => set("effective_to", e.target.value)} /></div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div><label htmlFor="rule-status-field" className="block text-xs font-medium text-slate-500 mb-1">Status</label>
            <select id="rule-status-field" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.status} onChange={e => set("status", e.target.value)}>
              <option value="draft">Draft</option><option value="active">Active</option><option value="inactive">Inactive</option><option value="scheduled">Scheduled</option>
            </select>
          </div>
          <div><label htmlFor="rule-usage-limit" className="block text-xs font-medium text-slate-500 mb-1">Usage Limit</label><input id="rule-usage-limit" type="number" min="1" step="1" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.usage_limit} onChange={e => set("usage_limit", e.target.value)} placeholder="Unlimited" /></div>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div><label htmlFor="rule-product" className="block text-xs font-medium text-slate-500 mb-1">Product ID{form.scope === "product" ? " *" : ""}</label><input id="rule-product" type="number" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.product_id} onChange={e => set("product_id", e.target.value)} placeholder={form.scope === "product" ? "Required for Product scope" : "Optional — all products"} /></div>
          <div><label htmlFor="rule-region" className="block text-xs font-medium text-slate-500 mb-1">Region{form.scope === "region" ? " *" : ""}</label><input id="rule-region" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.region} onChange={e => set("region", e.target.value)} placeholder={form.scope === "region" ? "Required for Region scope" : "Optional — all regions"} /></div>
        </div>
        <div className="flex items-center gap-6">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={e => set("is_active", e.target.checked)} className="rounded" /> Active</label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.auto_apply} onChange={e => set("auto_apply", e.target.checked)} className="rounded" /> Auto Apply</label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.stackable} onChange={e => set("stackable", e.target.checked)} className="rounded" /> Stackable</label>
        </div>
      </div>
    </Modal>
  );
}

function DetailModal({ show, onClose, item }) {
  if (!show || !item) return null;
  return (
    <Modal
      open
      onClose={onClose}
      closeOnBackdrop={false}
      title="Pricing Rule Details"
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Close</Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div><span className="text-slate-500">Name:</span> <span className="font-medium ml-2">{item.name}</span></div>
          <div><span className="text-slate-500">Code:</span> <span className="font-medium ml-2">{item.code}</span></div>
          <div><span className="text-slate-500">Type:</span> <span className="ml-2 capitalize">{item.rule_type?.replace("_", " ")}</span></div>
          <div><span className="text-slate-500">Scope:</span> <span className="ml-2 capitalize">{item.scope}</span></div>
          <div><span className="text-slate-500">Value:</span> <span className="ml-2">{item.value_type === "percentage" ? `${item.value}%` : `$${item.value}`}</span></div>
          <div><span className="text-slate-500">Priority:</span> <span className="ml-2">{item.priority}</span></div>
          <div><span className="text-slate-500">Status:</span> <span className="ml-2"><StatusBadge item={item} /></span></div>
          <div><span className="text-slate-500">Usage:</span> <span className="ml-2">{item.usage_count ?? 0}{item.usage_limit ? ` / ${item.usage_limit}` : ""}</span></div>
          <div><span className="text-slate-500">Effective:</span> <span className="ml-2">{formatDisplayDate(item.effective_from)}{item.effective_to ? ` — ${formatDisplayDate(item.effective_to)}` : ""}</span></div>
          <div><span className="text-slate-500">Stackable:</span> <span className="ml-2">{item.stackable ? "Yes" : "No"}</span></div>
          {item.product_id && <div><span className="text-slate-500">Product ID:</span> <span className="ml-2">{item.product_id}</span></div>}
          {item.region && <div><span className="text-slate-500">Region:</span> <span className="ml-2">{item.region}</span></div>}
          {item.country && <div><span className="text-slate-500">Country:</span> <span className="ml-2">{item.country}</span></div>}
        </div>
        {item.description && <div className="text-sm"><span className="text-slate-500">Description:</span><p className="mt-1">{item.description}</p></div>}
      </div>
    </Modal>
  );
}

export default function PricingRulesPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [data, setData] = useState({ items: [], total: 0, page: 1, per_page: 20, pages: 0 });
  const [searchTerm, setSearchTerm] = useState("");
  // Debounced so typing fires one request, not one per keystroke.
  const [debouncedSearch, setDebouncedSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(searchTerm), 400);
    return () => clearTimeout(timer);
  }, [searchTerm]);
  const [ruleTypeFilter, setRuleTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editRule, setEditRule] = useState(null);
  const [saving, setSaving] = useState(false);
  const [viewItem, setViewItem] = useState(null);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchData = useCallback(async (page = 1) => {
    const isCurrent = beginRequest();
    setLoading(true); setError(null);
    try {
      const params = { page, per_page: 20, active_only: !showInactive };
      if (debouncedSearch) params.search_term = debouncedSearch;
      if (ruleTypeFilter) params.rule_type = ruleTypeFilter;
      if (statusFilter) params.status = statusFilter;
      const res = await pricingRuleApi.list(params);
      if (!isCurrent()) return;
      setData(res);
    } catch (e) { if (isCurrent()) setError(e.message); }
    finally { if (isCurrent()) setLoading(false); }
  }, [beginRequest, debouncedSearch, ruleTypeFilter, statusFilter, showInactive]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const hasActiveFilters = Boolean(searchTerm || ruleTypeFilter || statusFilter || showInactive);
  const clearFilters = () => { setSearchTerm(""); setRuleTypeFilter(""); setStatusFilter(""); setShowInactive(false); };

  const handleSave = async (payload) => {
    setSaving(true);
    try {
      if (editRule) {
        await pricingRuleApi.update(editRule.id, payload);
      } else {
        await pricingRuleApi.create(payload);
      }
      setShowForm(false);
      setEditRule(null);
      fetchData();
    } finally { setSaving(false); }
  };

  return (
    <HRPage title="Pricing Rules" icon={ListFilter}>
      <div className="space-y-4">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div className="flex w-full flex-wrap gap-2 items-center sm:w-auto">
            <div className="relative w-full sm:w-auto">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
              <input aria-label="Search rules" className="pl-9 pr-8 py-2 border rounded-lg text-sm w-full sm:w-48" placeholder="Search rules..." value={searchTerm} onChange={e => setSearchTerm(e.target.value)} />
              {searchTerm && <button onClick={() => setSearchTerm("")} aria-label="Clear search" className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-700"><X size={14} /></button>}
            </div>
            <select aria-label="Rule type" className="border rounded-lg px-3 py-2 text-sm" value={ruleTypeFilter} onChange={e => setRuleTypeFilter(e.target.value)}>
              <option value="">All Types</option>
              {RULE_TYPE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
            <select aria-label="Rule status" className="border rounded-lg px-3 py-2 text-sm" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
              <option value="">All Status</option>
              <option value="active">Active</option>
              <option value="draft">Draft</option>
              <option value="inactive">Inactive</option>
              <option value="expired">Expired</option>
              <option value="scheduled">Scheduled</option>
            </select>
            {/* Deactivated rules listed ALONGSIDE the others; Status = Inactive
                lists only them, with or without this box. */}
            <label className="flex items-center gap-2 text-sm text-slate-600 px-1" title="Also list deactivated rules">
              <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
              Include deactivated
            </label>
            <button onClick={() => fetchData()} aria-label="Refresh rules" className="p-2 border rounded-lg hover:bg-slate-50"><RefreshCw size={16} /></button>
            {hasActiveFilters && (
              <button onClick={clearFilters} className="text-xs font-medium text-brand-600 hover:text-brand-700 px-1">Clear filters</button>
            )}
          </div>
          <button onClick={() => { setEditRule(null); setShowForm(true); }} className="flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700"><Plus size={16} /> Create Rule</button>
        </div>

        {error && <ErrorState message={error} onRetry={() => fetchData()} />}
        {loading ? <Spinner /> : !data.items?.length ? (
          hasActiveFilters
            ? <EmptyState title="No pricing rules match your filters" message="Try adjusting or clearing the filters." actionLabel="Clear filters" onAction={clearFilters} />
            : <EmptyState title="No pricing rules yet" message="Create your first pricing rule to get started." />
        ) : (
          <div className="bg-white rounded-3xl border overflow-x-auto">
            <DataTable
              stickyHeader={false}
              data={data.items}
              rowKey={(item) => item.id}
              columns={[
                { key: "name_code", label: "Name / Code", render: (item) => <><div className="font-medium text-sm">{item.name}</div><div className="text-xs text-slate-500">{item.code}</div></> },
                { key: "type", label: "Type", render: (item) => <span className="text-sm capitalize">{item.rule_type?.replace("_", " ")}</span> },
                { key: "scope", label: "Scope", render: (item) => <span className="text-sm capitalize">{item.scope}</span> },
                { key: "priority", label: "Priority", align: "center", render: (item) => <span className="text-sm">{item.priority}</span> },
                { key: "status", label: "Status", render: (item) => <><StatusBadge item={item} /></> },
                { key: "effective", label: "Effective", render: (item) => <span className="text-sm">{formatDisplayDate(item.effective_from)}{item.effective_to ? ` — ${formatDisplayDate(item.effective_to)}` : ""}</span> },
                { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (item) => <><button onClick={() => setViewItem(item)} className="text-brand-600 hover:text-brand-700 text-sm mr-3">View</button>
                      <button onClick={() => { setEditRule(item); setShowForm(true); }} className="text-blue-600 hover:text-blue-800 text-sm mr-3"><Pencil size={14} className="inline" /> Edit</button>
                      {isRunning(item) ? (
                        <button onClick={async () => { try { await pricingRuleApi.deactivate(item.id); fetchData(); } catch (e) { setError(e.message); } }} className="text-red-500 hover:text-red-700 text-sm">Deactivate</button>
                      ) : (
                        <button onClick={async () => { try { await pricingRuleApi.activate(item.id); fetchData(); } catch (e) { setError(e.message); } }} className="text-green-600 hover:text-green-800 text-sm">Activate</button>
                      )}</> },
              ]}
            />
          </div>
        )}

        {data.pages > 1 && (
          <div className="flex justify-center gap-2">
            {Array.from({ length: data.pages }, (_, i) => i + 1).map(p => (
              <button key={p} onClick={() => fetchData(p)} className={`px-3 py-1 rounded text-sm ${p === data.page ? "bg-brand-600 text-white" : "border hover:bg-slate-50"}`}>{p}</button>
            ))}
          </div>
        )}
      </div>

      <RuleFormModal show={showForm} onClose={() => { setShowForm(false); setEditRule(null); }} onSave={handleSave} editRule={editRule} saving={saving} />
      <DetailModal show={!!viewItem} onClose={() => setViewItem(null)} item={viewItem} />
    </HRPage>
  );
}
