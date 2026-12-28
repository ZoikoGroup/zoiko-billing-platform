import DateInput from "../../../components/DateInput";
import { useState, useEffect, useCallback } from "react";
import { Tag, Search, Plus, RefreshCw, CheckCircle, Clock } from "lucide-react";
import HRPage from "../../../components/HRPage";
import { priceListApi } from "../../../service/billingService";
import { loadGlobalBillingConfig } from "../../../service/billingConfigCache";
import { formatDisplayDate } from "../../../utils/billing-helpers";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { Spinner, EmptyState, ErrorState, SuccessMessage, StatusBadge as SharedStatusBadge } from "../../../components/billing-shared";
import useLatestRequest from "../utils/useLatestRequest";
import { Button, DataTable, Field, FORM_CONTROL_CLASS, FormGrid, Modal, Select } from "../../../components/billing-ui";

const CURRENCY_OPTIONS = getCurrencySelectOptions();

const STATUS_OPTIONS = [
  { value: "draft", label: "Draft" },
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "deprecated", label: "Deprecated" },
];

// A deactivated list shows as Inactive whatever its stored status; the server's
// status filter reads it the same way.
function StatusBadge({ item }) {
  const status = item.is_active === false ? "inactive" : item.status;
  return <SharedStatusBadge status={status} icon={status === "active" ? CheckCircle : Clock} />;
}

const emptyForm = (currency) => ({
  name: "", code: "", description: "", currency, is_default: false,
  effective_from: new Date().toISOString().slice(0, 10), effective_to: "", is_active: true,
});

function validatePriceList(form) {
  const errors = {};
  if (!form.name.trim()) errors.name = "Name is required.";
  if (!form.code.trim()) errors.code = "Code is required.";
  if (!form.effective_from) errors.effective_from = "Start date is required.";
  // YYYY-MM-DD strings compare correctly as strings.
  else if (form.effective_to && form.effective_to < form.effective_from) errors.effective_to = "End date must be on or after the start date.";
  return errors;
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
  const [form, setForm] = useState(() => emptyForm(""));
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [notice, setNotice] = useState("");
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

  const set = (key, value) => {
    setForm((p) => ({ ...p, [key]: value }));
    setFieldErrors((p) => ({ ...p, [key]: undefined }));
  };
  const openForm = (id, values) => {
    setForm(values); setFieldErrors({}); setFormError("");
    setShowEdit(id); setShowCreate(!id);
  };
  const closeForm = () => { setShowCreate(false); setShowEdit(null); };

  const handleSave = async () => {
    setFormError("");
    const errors = validatePriceList(form);
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    const payload = {
      ...form,
      name: form.name.trim(), code: form.code.trim(),
      description: form.description.trim() || null,
      currency: form.currency || null,
      effective_to: form.effective_to || null,
    };
    setSaving(true);
    try {
      if (showEdit) await priceListApi.update(showEdit, payload);
      else await priceListApi.create(payload);
      setNotice(showEdit ? "Price list saved." : "Price list saved as a draft. Activate it to start using its prices.");
      closeForm();
      fetchData();
    } catch (e) { setFormError(e.message || "Failed to save the price list."); } // the dialog keeps what was typed
    finally { setSaving(false); }
  };

  const handleEdit = (item) => openForm(item.id, { name: item.name, code: item.code, description: item.description || "", currency: item.currency, is_default: item.is_default, effective_from: item.effective_from, effective_to: item.effective_to || "", is_active: item.is_active });

  const changeState = async (item, activate) => {
    setError(null);
    try {
      await (activate ? priceListApi.activate(item.id) : priceListApi.deactivate(item.id));
      setNotice(`${item.name} is now ${activate ? "active" : "inactive"}.`);
      fetchData();
    } catch (e) { setError(e.message); }
  };

  return (
    <HRPage title="Price Lists" icon={Tag}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
            <div className="relative w-full sm:w-60">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input className={`${FORM_CONTROL_CLASS} pl-9`} placeholder="Search price lists..." aria-label="Search price lists" value={searchTerm} onChange={e => setSearchTerm(e.target.value)} />
            </div>
            <Select aria-label="Filter by status" className="w-40" placeholder="All Status" options={STATUS_OPTIONS} value={statusFilter} onChange={setStatusFilter} />
            <label className="flex items-center gap-2 px-1 text-sm text-slate-600">
              <input type="checkbox" className="rounded border-slate-300" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
              Show inactive
            </label>
            <Button icon={RefreshCw} onClick={() => fetchData()} aria-label="Refresh" title="Refresh" />
          </div>
          <Button variant="primary" icon={Plus} onClick={() => openForm(null, emptyForm(orgCurrency))}>Create Price List</Button>
        </div>

        <SuccessMessage message={notice} onDismiss={() => setNotice("")} />

        <Modal
          open={Boolean(showCreate || showEdit)}
          dense
          onClose={closeForm}
          closeOnBackdrop={false}
          title={showEdit ? "Edit Price List" : "Create Price List"}
          size="lg"
          footer={
            <>
              <Button variant="secondary" onClick={closeForm}>Cancel</Button>
              <Button variant="primary" onClick={handleSave} loading={saving}>{saving ? "Saving..." : "Save"}</Button>
            </>
          }
        >
          {formError && <div role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{formError}</div>}
          <FormGrid dense>
            <Field label="Name" htmlFor="pl-name" required error={fieldErrors.name}>
              <input id="pl-name" maxLength={255} className={FORM_CONTROL_CLASS} aria-invalid={fieldErrors.name ? true : undefined} value={form.name} onChange={e => set("name", e.target.value)} />
            </Field>
            <Field label="Code" htmlFor="pl-code" required error={fieldErrors.code}>
              <input id="pl-code" maxLength={50} className={FORM_CONTROL_CLASS} aria-invalid={fieldErrors.code ? true : undefined} value={form.code} onChange={e => set("code", e.target.value)} />
            </Field>
            <Field label="Description" htmlFor="pl-description" className="sm:col-span-2">
              <textarea id="pl-description" rows={2} className={FORM_CONTROL_CLASS} value={form.description} onChange={e => set("description", e.target.value)} />
            </Field>
            <Field label="Effective From" htmlFor="pl-effective-from" required error={fieldErrors.effective_from}>
              <DateInput id="pl-effective-from" className={FORM_CONTROL_CLASS} aria-invalid={fieldErrors.effective_from ? true : undefined} value={form.effective_from} onChange={e => set("effective_from", e.target.value)} />
            </Field>
            <Field label="Effective To" htmlFor="pl-effective-to" error={fieldErrors.effective_to} hint="Leave empty for no end date.">
              <DateInput id="pl-effective-to" min={form.effective_from || undefined} className={FORM_CONTROL_CLASS} aria-invalid={fieldErrors.effective_to ? true : undefined} value={form.effective_to} onChange={e => set("effective_to", e.target.value)} />
            </Field>
            <Field label="Currency" htmlFor="pl-currency">
              <Select id="pl-currency" placeholder="Organization default" options={CURRENCY_OPTIONS} value={form.currency} onChange={(v) => set("currency", v)} />
            </Field>
            <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-700 sm:pt-8">
              <input type="checkbox" className="rounded border-slate-300" checked={form.is_default} onChange={e => set("is_default", e.target.checked)} />
              Set as default
            </label>
          </FormGrid>
        </Modal>

        {error && <ErrorState message={error} onRetry={() => fetchData()} />}

        {loading ? <Spinner /> : !data.items?.length ? (
          searchTerm || statusFilter || showInactive
            ? <EmptyState icon={Tag} title="No price lists match your filters" message="Try adjusting or clearing the filters." actionLabel="Clear filters" onAction={() => { setSearchTerm(""); setStatusFilter(""); setShowInactive(false); }} />
            : <EmptyState icon={Tag} title="No price lists found" message="Create your first price list to get started." />
        ) : (
          <>
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <DataTable
                stickyHeader={false}
                data={data.items}
                rowKey={(item) => item.id}
                columns={[
                  { key: "name_code", label: "Name / Code", render: (item) => <><div className="font-medium text-sm">{item.name}</div><div className="text-xs text-slate-500">{item.code}</div></> },
                  { key: "currency", label: "Currency", render: (item) => <span className="text-sm">{item.currency}</span> },
                  { key: "status", label: "Status", render: (item) => <StatusBadge item={item} /> },
                  { key: "default", label: "Default", render: (item) => <>{item.is_default ? <CheckCircle size={16} className="text-green-500" /> : "—"}</> },
                  { key: "effective", label: "Effective", render: (item) => <span className="text-sm">{formatDisplayDate(item.effective_from)}{item.effective_to ? ` — ${formatDisplayDate(item.effective_to)}` : ""}</span> },
                  { key: "actions", label: "Actions", align: "right", mobileRole: "actions", render: (item) => <><button onClick={() => handleEdit(item)} className="text-brand-600 hover:text-brand-700 text-sm mr-3">Edit</button>
                        {item.is_active && item.status === "active" ? (
                          <button onClick={() => changeState(item, false)} className="text-red-500 hover:text-red-700 text-sm">Deactivate</button>
                        ) : (
                          <button onClick={() => changeState(item, true)} className="text-green-600 hover:text-green-800 text-sm">Activate</button>
                        )}</> },
                ]}
              />
            </div>
            {data.pages > 1 && (
              <div className="flex justify-center gap-2">
                {Array.from({ length: data.pages }, (_, i) => i + 1).map(p => (
                  <button key={p} onClick={() => fetchData(p)} className={`px-3 py-1 rounded text-sm ${p === data.page ? "bg-brand-600 text-white" : "border border-slate-200 hover:bg-slate-50"}`}>{p}</button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </HRPage>
  );
}
