import { useState, useEffect, useCallback } from "react";
import { Tag, Search, Plus, RefreshCw, CheckCircle, Clock } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { priceListApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { formatDisplayDate } from "../../../utils/billing-helpers";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { Spinner, EmptyState, ErrorState, StatusBadge as SharedStatusBadge } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";
import { DataTable } from "../../../components/billing-ui";

const CURRENCY_OPTIONS = getCurrencySelectOptions();

function StatusBadge({ status, isActive }) {
  const active = status === "active" || (isActive && status !== "deprecated");
  const value = status || (isActive ? "active" : "inactive");
  return <SharedStatusBadge status={value} icon={active ? CheckCircle : Clock} />;
}

export default function PriceListsPage() {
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
  const [statusFilter, setStatusFilter] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [showEdit, setShowEdit] = useState(null);
  const [form, setForm] = useState({ name: "", code: "", description: "", currency: "", is_default: false, effective_from: "", effective_to: "", is_active: true });
  const [saving, setSaving] = useState(false);
  const [orgCurrency, setOrgCurrency] = useState("");

  useEffect(() => {
    loadGlobalBillingConfig().then((res) => {
      const cfg = res?.data || res;
      if (cfg?.default_currency) setOrgCurrency(cfg.default_currency);
    }).catch((err) => console.error("[PriceLists] Failed to load config:", err));
  }, []);

  // Only the latest request may update the list (stale responses are dropped).
  const beginRequest = useLatestRequest();
  const fetchData = useCallback(async (page = 1) => {
    const isCurrent = beginRequest();
    setLoading(true); setError(null);
    try {
      const params = { page, per_page: 20, sort_by: "name", sort_order: "asc", active_only: !showInactive };
      if (debouncedSearch) params.search_term = debouncedSearch;
      if (statusFilter) params.status = statusFilter;
      const res = await priceListApi.list(params);
      if (!isCurrent()) return;
      setData(res);
    } catch (e) { if (isCurrent()) setError(e.message); }
    finally { if (isCurrent()) setLoading(false); }
  }, [beginRequest, debouncedSearch, statusFilter, showInactive]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const handleSave = async () => {
    setSaving(true);
    try {
      if (showEdit) {
        await priceListApi.update(showEdit, form);
      } else {
        await priceListApi.create(form);
      }
      setShowCreate(false); setShowEdit(null);
      setForm({ name: "", code: "", description: "", currency: orgCurrency, is_default: false, effective_from: "", effective_to: "", is_active: true });
      fetchData();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  };

  const handleEdit = (item) => {
    setForm({ name: item.name, code: item.code, description: item.description || "", currency: item.currency, is_default: item.is_default, effective_from: item.effective_from, effective_to: item.effective_to || "", is_active: item.is_active });
    setShowEdit(item.id);
  };

  const handleDeactivate = async (id) => {
    try { await priceListApi.deactivate(id); fetchData(); }
    catch (e) { setError(e.message); }
  };

  const handleActivate = async (id) => {
    try { await priceListApi.activate(id); fetchData(); }
    catch (e) { setError(e.message); }
  };

  return (
    <HRPage title="Price Lists" icon={Tag}>
      <div className="space-y-4">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div className="flex gap-2 items-center">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
              <input className="pl-9 pr-3 py-2 border rounded-lg text-sm w-60" placeholder="Search price lists..." aria-label="Search price lists" value={searchTerm} onChange={e => setSearchTerm(e.target.value)} />
            </div>
            <select aria-label="Filter by status" className="border rounded-lg px-3 py-2 text-sm" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
              <option value="">All Status</option>
              <option value="draft">Draft</option>
              <option value="active">Active</option>
              <option value="deprecated">Deprecated</option>
            </select>
            <label className="flex items-center gap-2 text-sm text-slate-600 px-1">
              <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
              Show inactive
            </label>
            <button onClick={() => fetchData()} className="p-2 border rounded-lg hover:bg-slate-50" aria-label="Refresh" title="Refresh"><RefreshCw size={16} /></button>
          </div>
          <button onClick={() => { setForm({ name: "", code: "", description: "", currency: orgCurrency, is_default: false, effective_from: "", effective_to: "", is_active: true }); setShowCreate(true); setShowEdit(null); }} className="flex items-center gap-2 px-4 py-2 bg-brand-600 text-white rounded-lg hover:bg-brand-700"><Plus size={16} /> Create Price List</button>
        </div>

        {(showCreate || showEdit) && (
          <div className="bg-white border rounded-xl p-6 space-y-4">
            <h3 className="text-lg font-semibold">{showEdit ? "Edit Price List" : "Create Price List"}</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div><label htmlFor="pl-name" className="block text-xs font-medium text-slate-500 mb-1">Name</label><input id="pl-name" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.name} onChange={e => setForm(p => ({ ...p, name: e.target.value }))} /></div>
              <div><label htmlFor="pl-code" className="block text-xs font-medium text-slate-500 mb-1">Code</label><input id="pl-code" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.code} onChange={e => setForm(p => ({ ...p, code: e.target.value }))} /></div>
              <div className="col-span-2"><label htmlFor="pl-description" className="block text-xs font-medium text-slate-500 mb-1">Description</label><textarea id="pl-description" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.description} onChange={e => setForm(p => ({ ...p, description: e.target.value }))} /></div>
              <div><label htmlFor="pl-currency" className="block text-xs font-medium text-slate-500 mb-1">Currency</label><select id="pl-currency" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.currency} onChange={e => setForm(p => ({ ...p, currency: e.target.value }))}>{CURRENCY_OPTIONS.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}</select></div>
              <div className="flex items-center gap-2 pt-6"><input type="checkbox" id="is_default" checked={form.is_default} onChange={e => setForm(p => ({ ...p, is_default: e.target.checked }))} /><label htmlFor="is_default" className="text-sm">Set as default</label></div>
              <div><label htmlFor="pl-effective-from" className="block text-xs font-medium text-slate-500 mb-1">Effective From</label><input id="pl-effective-from" type="date" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.effective_from} onChange={e => setForm(p => ({ ...p, effective_from: e.target.value }))} /></div>
              <div><label htmlFor="pl-effective-to" className="block text-xs font-medium text-slate-500 mb-1">Effective To</label><input id="pl-effective-to" type="date" className="w-full border rounded-lg px-3 py-2 text-sm" value={form.effective_to} onChange={e => setForm(p => ({ ...p, effective_to: e.target.value }))} /></div>
            </div>
            <div className="flex gap-2 justify-end">
              <button onClick={() => { setShowCreate(false); setShowEdit(null); }} className="px-4 py-2 border rounded-lg text-sm">Cancel</button>
              <button onClick={handleSave} disabled={saving} className="px-4 py-2 bg-brand-600 text-white rounded-lg text-sm hover:bg-brand-700">{saving ? "Saving..." : "Save"}</button>
            </div>
          </div>
        )}

        {error && <ErrorState message={error} onRetry={() => fetchData()} />}

        {loading ? <Spinner /> : !data.items?.length ? <EmptyState message="No price lists found" /> : (
          <>
            <div className="bg-white rounded-3xl border overflow-x-auto">
              <DataTable
                stickyHeader={false}
                data={data.items}
                rowKey={(item) => item.id}
                columns={[
                  { key: "name_code", label: "Name / Code", render: (item) => <><div className="font-medium text-sm">{item.name}</div><div className="text-xs text-slate-500">{item.code}</div></> },
                  { key: "currency", label: "Currency", render: (item) => <span className="text-sm">{item.currency}</span> },
                  { key: "status", label: "Status", render: (item) => <><StatusBadge status={item.status} isActive={item.is_active} /></> },
                  { key: "default", label: "Default", render: (item) => <>{item.is_default ? <CheckCircle size={16} className="text-green-500" /> : "—"}</> },
                  { key: "effective", label: "Effective", render: (item) => <span className="text-sm">{formatDisplayDate(item.effective_from)}{item.effective_to ? ` — ${formatDisplayDate(item.effective_to)}` : ""}</span> },
                  { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (item) => <><button onClick={() => handleEdit(item)} className="text-brand-600 hover:text-brand-700 text-sm mr-3">Edit</button>
                        {item.is_active && item.status === "active" ? (
                          <button onClick={() => handleDeactivate(item.id)} className="text-red-500 hover:text-red-700 text-sm">Deactivate</button>
                        ) : (
                          <button onClick={() => handleActivate(item.id)} className="text-green-600 hover:text-green-800 text-sm">Activate</button>
                        )}</> },
                ]}
              />
            </div>
            {data.pages > 1 && (
              <div className="flex justify-center gap-2">
                {Array.from({ length: data.pages }, (_, i) => i + 1).map(p => (
                  <button key={p} onClick={() => fetchData(p)} className={`px-3 py-1 rounded text-sm ${p === data.page ? "bg-brand-600 text-white" : "border hover:bg-slate-50"}`}>{p}</button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </HRPage>
  );
}
