import { useState, useEffect, useCallback } from "react";
import {
  DollarSign, Search, Plus, RefreshCw, CheckCircle, Clock, X, Pencil,
} from "lucide-react";
import HRPage from "../../../components/HRPage";
import { DataTable, Button, Modal } from "../../../components/billing-ui";
import { currencyPricingApi, productApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { formatDisplayCurrency } from "../../../utils/billing-helpers";
import { getCurrencySelectOptions, amountInputProps, unitRateInputProps, amountDecimalsError, unitRateDecimalsError } from "../../../utils/currency";
import { Spinner, EmptyState, ErrorState } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";

const CURRENCY_OPTIONS = getCurrencySelectOptions();

const EMPTY_FORM = {
  product_id: "", currency: "", price: "", cost_price: "",
  conversion_type: "manual", exchange_rate: "", exchange_rate_date: "",
  is_active: true,
};

function CurrencyFormModal({ show, onClose, onSave, editItem, saving, productMap }) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState("");

  useEffect(() => {
    loadGlobalBillingConfig().then((res) => {
      const cfg = res?.data || res;
      if (cfg?.default_currency) {
        setForm(f => f.currency ? f : { ...f, currency: cfg.default_currency });
      }
    }).catch((err) => console.error("[CurrencyPricing] Failed to load config:", err));
  }, [show]);

  useEffect(() => {
    if (editItem) {
      setForm({
        product_id: editItem.product_id ?? "", currency: editItem.currency,
        price: editItem.price ?? "", cost_price: editItem.cost_price ?? "",
        conversion_type: editItem.conversion_type || "manual",
        exchange_rate: editItem.exchange_rate ?? "", exchange_rate_date: editItem.exchange_rate_date || "",
        is_active: editItem.is_active ?? true,
      });
    } else {
      setForm(EMPTY_FORM);
    }
    setFormError("");
  }, [editItem, show]);

  if (!show) return null;

  const set = (key, val) => setForm(f => ({ ...f, [key]: val }));

  const handleSubmit = async () => {
    setFormError("");
    if (!form.product_id) return setFormError("Product ID is required");
    if (!form.currency) return setFormError("Currency is required");
    if (form.price === "" || Number(form.price) < 0) return setFormError("Price is required");
    // R3-3: the price is a rate (4 decimals); the cost price is money in the chosen currency's decimals.
    const amountError = unitRateDecimalsError(form.price, "Price") || amountDecimalsError(form.cost_price, form.currency, "Cost price");
    if (amountError) return setFormError(amountError);

    const payload = {
      product_id: Number(form.product_id),
      currency: form.currency,
      price: Number(form.price),
      cost_price: form.cost_price !== "" ? Number(form.cost_price) : null,
      conversion_type: form.conversion_type,
      exchange_rate: form.exchange_rate !== "" ? Number(form.exchange_rate) : null,
      exchange_rate_date: form.exchange_rate_date || null,
      is_active: form.is_active,
    };

    await onSave(payload);
  };

  return (
    <Modal
      open
      dense
      onClose={onClose}
      closeOnBackdrop={false}
      title={editItem ? "Edit Currency Pricing" : "Add Currency Pricing"}
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={handleSubmit} disabled={saving}>{saving ? "Saving..." : editItem ? "Update" : "Save"}</Button>
        </>
      }
    >
      <div className="space-y-4">
        {formError && <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-2 rounded-lg text-sm">{formError}</div>}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div><label htmlFor="cp-product" className="block text-xs font-medium text-slate-500 mb-1">Product *</label>
            <select id="cp-product" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.product_id} onChange={e => set("product_id", e.target.value)}>
              <option value="">Select product...</option>
              {Object.entries(productMap).map(([id, name]) => (
                <option key={id} value={id}>{name}</option>
              ))}
            </select>
          </div>
          <div><label htmlFor="cp-currency" className="block text-xs font-medium text-slate-500 mb-1">Currency *</label>
            <select id="cp-currency" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.currency} onChange={e => set("currency", e.target.value)}>
              {CURRENCY_OPTIONS.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div><label htmlFor="cp-price" className="block text-xs font-medium text-slate-500 mb-1">Price *</label><input id="cp-price" type="number" {...unitRateInputProps()} className="w-full border rounded-lg px-3 py-2 text-sm" value={form.price} onChange={e => set("price", e.target.value)} /></div>
          <div><label htmlFor="cp-cost-price" className="block text-xs font-medium text-slate-500 mb-1">Cost Price</label><input id="cp-cost-price" type="number" {...amountInputProps(form.currency)} className="w-full border rounded-lg px-3 py-2 text-sm" value={form.cost_price} onChange={e => set("cost_price", e.target.value)} /></div>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div><label htmlFor="cp-conversion-type" className="block text-xs font-medium text-slate-500 mb-1">Conversion Type</label>
            <select id="cp-conversion-type" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.conversion_type} onChange={e => set("conversion_type", e.target.value)}>
              <option value="manual">Manual</option><option value="live">Live</option><option value="historical">Historical</option>
            </select>
          </div>
          <div><label htmlFor="cp-exchange-rate" className="block text-xs font-medium text-slate-500 mb-1">Exchange Rate</label><input id="cp-exchange-rate" type="number" step="0.0001" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.exchange_rate} onChange={e => set("exchange_rate", e.target.value)} /></div>
        </div>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={e => set("is_active", e.target.checked)} className="rounded" /> Active</label>
        </div>
      </div>
    </Modal>
  );
}

export default function CurrencyPricingPage() {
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
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [saving, setSaving] = useState(false);
  const [productMap, setProductMap] = useState({});

  useEffect(() => {
    productApi.list({ per_page: 100 }).then(res => {
      const items = res?.items || res || [];
      const map = {};
      items.forEach(p => { map[p.id] = p.name || p.sku || `Product ${p.id}`; });
      setProductMap(map);
    }).catch((err) => console.error("[CurrencyPricing] Failed to load product map:", err));
  }, []);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchData = useCallback(async (page = 1) => {
    const isCurrent = beginRequest();
    setLoading(true); setError(null);
    try {
      const params = { page, per_page: 20 };
      if (debouncedSearch) params.search_term = debouncedSearch;
      if (currencyFilter) params.currency = currencyFilter;
      const res = await currencyPricingApi.list(params);
      if (!isCurrent()) return;
      setData(res);
    } catch (e) { if (isCurrent()) setError(e.message); }
    finally { if (isCurrent()) setLoading(false); }
  }, [beginRequest, debouncedSearch, currencyFilter]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const handleSave = async (payload) => {
    setSaving(true);
    try {
      if (editItem) {
        await currencyPricingApi.update(editItem.id, payload);
      } else {
        await currencyPricingApi.create(payload);
      }
      setShowForm(false);
      setEditItem(null);
      fetchData();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  };

  const handleDeactivate = async (id) => {
    try {
      await currencyPricingApi.deactivate(id);
      fetchData();
    } catch (e) { setError(e.message); }
  };

  return (
    <HRPage title="Currency Pricing" icon={DollarSign}>
      <div className="space-y-4">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div className="flex w-full flex-wrap gap-2 items-center sm:w-auto">
            <div className="relative w-full sm:w-auto">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
              <input className="pl-9 pr-3 py-2 border rounded-lg text-sm w-full sm:w-48" placeholder="Search..." aria-label="Search" value={searchTerm} onChange={e => setSearchTerm(e.target.value)} />
            </div>
            <select aria-label="Filter by currency" className="border rounded-lg px-3 py-2 text-sm" value={currencyFilter} onChange={e => setCurrencyFilter(e.target.value)}>
              <option value="">All Currencies</option>
              {CURRENCY_OPTIONS.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
            <button onClick={() => fetchData()} className="p-2 border rounded-lg hover:bg-slate-50" aria-label="Refresh" title="Refresh"><RefreshCw size={16} /></button>
          </div>
          <button onClick={() => { setEditItem(null); setShowForm(true); }} className="flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700"><Plus size={16} /> Add Currency Price</button>
        </div>

        {error && <ErrorState message={error} onRetry={() => fetchData()} />}
        {loading ? <Spinner /> : !data.items?.length ? <EmptyState message="No currency pricing found" /> : (
          <div className="bg-white rounded-3xl border overflow-x-auto">
            <DataTable
              stickyHeader={false}
              data={data.items}
              rowKey={(item) => item.id}
              columns={[
                { key: "product", label: "Product", render: (item) => <span className="text-sm"><div className="font-medium">{productMap[item.product_id] || `Product ${item.product_id}`}</div>
                      <div className="text-xs text-slate-500">ID: {item.product_id}</div></span> },
                { key: "currency", label: "Currency", render: (item) => <span className="text-sm font-medium">{item.currency}</span> },
                { key: "price", label: "Price", align: "right", render: (item) => <span className="text-sm">{formatDisplayCurrency(item.price, item.currency)}</span> },
                { key: "cost_price", label: "Cost Price", align: "right", render: (item) => <span className="text-sm">{item.cost_price ? formatDisplayCurrency(item.cost_price, item.currency) : "—"}</span> },
                { key: "conversion", label: "Conversion", render: (item) => <span className="text-sm capitalize">{item.conversion_type}</span> },
                { key: "rate", label: "Rate", align: "right", render: (item) => <span className="text-sm">{item.exchange_rate ?? "—"}</span> },
                { key: "active", label: "Active", align: "center", render: (item) => <>{item.is_active ? <CheckCircle size={16} className="text-green-500 mx-auto" /> : <Clock size={16} className="text-slate-500 mx-auto" />}</> },
                { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (item) => <><button onClick={() => { setEditItem(item); setShowForm(true); }} className="text-blue-600 hover:text-blue-800 text-sm mr-3"><Pencil size={14} className="inline" /> Edit</button>
                      <button onClick={() => handleDeactivate(item.id)} className="text-red-500 hover:text-red-700 text-sm">Deactivate</button></> },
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

      <CurrencyFormModal show={showForm} onClose={() => { setShowForm(false); setEditItem(null); }} onSave={handleSave} editItem={editItem} saving={saving} productMap={productMap} />
    </HRPage>
  );
}
