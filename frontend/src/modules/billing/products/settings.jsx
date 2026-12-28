import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useRef, useMemo } from "react";
import { Link } from "react-router-dom";
import { Save, RefreshCw, AlertCircle, CheckCircle, Hash, Package, Store, X, Info, ArrowUpRight, AlertTriangle, KeyRound, Percent, Coins } from "lucide-react";
import { KpiGrid, KpiCard, KpiCardSkeleton } from "../utils/KpiGrid";
import { SettingsPageShell, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { ErrorState } from "../../../components/billing-shared";
import { settingsApi, productApi } from "../../../service/billingService";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { useCurrency } from "../utils/CurrencyContext";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Product Settings: only settings the server applies when a product is
// created (services/product_service.py: require_sku, numbering prefix and
// format, default category / tax / currency, usage unit).
// Removed: "Max discount percentage" (stored but never enforced anywhere) and
// the read-only "Configured meters" list (not a setting; it lives on Usage
// Billing).

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Products", href: "/billing/products" }, { label: "Settings" }];
const CURRENCY_OPTIONS = getCurrencySelectOptions();

// The server fills {PREFIX} and a 5-digit {NUMBER} (document_sequence.next_formatted_code).
export const FORMAT_PRESETS = [
  { value: "{PREFIX}{NUMBER}", label: "Prefix + number" },
  { value: "{NUMBER}", label: "Number only" },
];
export const renderProductCode = (fmt, prefix) => (fmt || "{PREFIX}{NUMBER}").replace("{PREFIX}", prefix || "").replace("{NUMBER}", "00001");

export const USAGE_UNITS = [
  { value: "unit", label: "Per unit" },
  { value: "hour", label: "Per hour" },
  { value: "day", label: "Per day" },
  { value: "mb", label: "Per MB" },
  { value: "gb", label: "Per GB" },
  { value: "api_call", label: "Per API call" },
  { value: "user", label: "Per user" },
  { value: "license", label: "Per license" },
];

export function validateProductSettings(form) {
  const errors = {};
  if ((form.product_numbering_prefix || "").length > 20) errors.prefix = "Use 20 characters or fewer.";
  else if (/\s/.test(form.product_numbering_prefix || "")) errors.prefix = "Spaces aren't allowed in product codes.";
  if (!String(form.product_numbering_format || "").includes("{NUMBER}")) errors.format = "The format must include {NUMBER}, or every product would get the same code.";
  if (form.default_tax_rate !== "") {
    const n = Number(form.default_tax_rate);
    if (!Number.isFinite(n) || n < 0 || n > 100) errors.tax = "Enter a percentage from 0 to 100, or leave it empty.";
  }
  return errors;
}

export default function ProductSettingsPage() {
  const { baseCurrency } = useCurrency();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [categories, setCategories] = useState([]);
  const [customFormat, setCustomFormat] = useState(false);
  const saveBarRef = useRef(null);
  const [saveBarRight, setSaveBarRight] = useState(null);

  const [form, setForm] = useState({
    product_numbering_prefix: "PROD-",
    product_numbering_format: "{PREFIX}{NUMBER}",
    default_category_id: "",
    default_tax_rate: "",
    default_currency: baseCurrency,
    usage_billing_unit: "unit",
    require_sku: "no",
  });

  const [original, setOriginal] = useState({});
  const hasChanges = useMemo(() => Object.keys(form).some((key) => form[key] != original[key]), [form, original]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");

  useEffect(() => { fetchSettings(); }, []);

  // The save bar is position:fixed, so `right-0` pins it to the viewport edge
  // even when the AI assistant panel (a flex sibling of the shell's <main>)
  // is open and narrows the workspace. Track the right edge of the outermost
  // <main> and end the bar there instead. Without a measurable layout (tests,
  // no shell) the class-based right-0 stays in effect.
  useEffect(() => {
    const bar = saveBarRef.current;
    if (!bar) return undefined;
    let workspace = null;
    for (let el = bar.parentElement; el; el = el.parentElement) {
      if (el.tagName === "MAIN") workspace = el;
    }
    if (!workspace) return undefined;
    const update = () => {
      const rect = workspace.getBoundingClientRect();
      setSaveBarRight(rect.width > 0 ? Math.max(0, Math.round(window.innerWidth - rect.right)) : null);
    };
    update();
    window.addEventListener("resize", update);
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    observer?.observe(workspace);
    return () => {
      window.removeEventListener("resize", update);
      observer?.disconnect();
    };
  }, [loading, loadFailed]);

  async function fetchSettings() {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      // Not routed through loadGlobalBillingConfig(): this editor needs the
      // true server state as its dirty-diff baseline, not a cached snapshot.
      const [settingsRes, catRes] = await Promise.allSettled([
        settingsApi.getConfig(),
        productApi.listCategories({ per_page: 100 }),
      ]);
      if (settingsRes.status === "rejected") {
        setError(settingsRes.reason?.detail || settingsRes.reason?.message || "Failed to load settings");
        setLoadFailed(true);
        setLoading(false);
        return;
      }
      const settings = settingsRes.value || {};
      if (catRes.status === "fulfilled") {
        const catData = catRes.value;
        setCategories(Array.isArray(catData) ? catData : catData?.items || catData?.categories || catData?.data || []);
      }
      const values = {
        product_numbering_prefix: String(settings.product_numbering_prefix ?? "PROD-"),
        product_numbering_format: String(settings.product_numbering_format || "{PREFIX}{NUMBER}"),
        default_category_id: String(settings.default_category_id ?? ""),
        default_tax_rate: String(settings.default_tax_rate ?? "").trim().replace(/%$/, ""),
        default_currency: String(settings.default_currency ?? baseCurrency),
        usage_billing_unit: String(settings.usage_billing_unit ?? "unit"),
        require_sku: String(settings.require_sku ?? "no"),
      };
      setCustomFormat(!FORMAT_PRESETS.some((p) => p.value === values.product_numbering_format));
      setForm(values);
      setOriginal({ ...values });
      setLoadFailed(false);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }

  const errors = validateProductSettings(form);
  const invalid = Object.keys(errors).length > 0;

  async function handleSave() {
    if (invalid) return;
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      const payload = { ...form };
      for (const key of ["default_category_id", "default_tax_rate"]) {
        if (payload[key] === "" || payload[key] == null) payload[key] = null;
      }
      await settingsApi.updateConfig(payload);
      // Every other cached reader of this config must see the save next read.
      invalidateGlobalBillingConfig();
      setOriginal({ ...form });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  function updateField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setSaved(false);
  }

  function discardChanges() {
    setForm({ ...original });
    setCustomFormat(!FORMAT_PRESETS.some((p) => p.value === original.product_numbering_format));
    setError(null);
  }

  const shellProps = { title: "Product Settings", description: "Codes and defaults for new products", icon: Store, crumbs: CRUMBS };

  if (loading) {
    return (
      <SettingsPageShell {...shellProps}>
        <div className="mx-auto max-w-4xl space-y-6">
          <KpiGrid count={4}>{[0, 1, 2, 3].map((i) => <KpiCardSkeleton key={i} />)}</KpiGrid>
          <div className="h-72 animate-pulse rounded-2xl border border-slate-100 bg-slate-50" aria-hidden="true" />
        </div>
      </SettingsPageShell>
    );
  }

  // Never render an editable form built from hard-coded defaults: Save would
  // write them over the organization's real settings.
  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load product settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const skuRequired = form.require_sku === "yes";
  const preview = renderProductCode(form.product_numbering_format, form.product_numbering_prefix);
  const taxNum = Number(form.default_tax_rate);
  const looksLikeFraction = form.default_tax_rate !== "" && taxNum > 0 && taxNum < 1;
  const unitLabel = USAGE_UNITS.find((u) => u.value === form.usage_billing_unit)?.label || form.usage_billing_unit;
  const categoryName = categories.find((c) => String(c.id) === String(form.default_category_id))?.name;
  // Summary cards jump to (and focus) the setting they describe.
  const jumpTo = (id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.scrollIntoView?.({ behavior: "smooth", block: "center" });
    el.focus({ preventScroll: true });
  };

  return (
    <SettingsPageShell {...shellProps}>
      {error && (
        <div role="alert" className="mx-auto mb-6 flex max-w-4xl items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
          <button onClick={() => setError(null)} aria-label="Dismiss" className="ml-auto text-red-400 transition-colors hover:text-red-600"><X size={16} /></button>
        </div>
      )}

      <div className="mx-auto max-w-4xl space-y-6 pb-28">
        <div className="flex items-start gap-3 rounded-2xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-sm text-sky-900">
          <Info size={18} className="mt-0.5 shrink-0 text-sky-600" />
          <p>These settings apply when a <strong>new</strong> product is created and a field is left blank. Existing products keep their own values.</p>
        </div>

        {/* Live summary of what a new product gets; each card jumps to its setting. */}
        <KpiGrid count={4} label="New product summary">
          <KpiCard label="Product code" value={skuRequired ? "Required" : "Automatic"} icon={KeyRound} tone={skuRequired ? "amber" : "indigo"}
            hint={skuRequired ? "Typed in for every product" : "Generated when left blank"}
            onClick={() => jumpTo("ps-require-sku")} ariaLabel="Product code rule: go to the setting" />
          <KpiCard label="Next code" value={skuRequired ? "—" : (errors.prefix || errors.format ? "Check format" : preview)} exact={skuRequired ? "Not generated" : preview}
            icon={Hash} tone="violet" hint={skuRequired ? "Numbering is not used" : "5-digit counter continues"}
            valueClassName={errors.prefix || errors.format ? "text-rose-600 font-mono text-xl" : "text-slate-900 font-mono text-xl"}
            onClick={() => jumpTo(skuRequired ? "ps-require-sku" : "ps-prefix")} ariaLabel="Next product code: go to numbering" />
          <KpiCard label="Default tax" value={form.default_tax_rate === "" ? "None" : (errors.tax ? "Invalid" : `${form.default_tax_rate}%`)} icon={Percent}
            tone={errors.tax || looksLikeFraction ? "rose" : "emerald"} hint={form.default_tax_rate === "" ? "Set per product or by tax rules" : "Applied to new products"}
            progress={form.default_tax_rate !== "" && !errors.tax ? Math.min(100, taxNum) : undefined}
            onClick={() => jumpTo("ps-tax")} ariaLabel="Default tax rate: go to the setting" />
          <KpiCard label="Currency & unit" value={form.default_currency || "—"} icon={Coins} tone="sky"
            hint={`${unitLabel}${categoryName ? ` · ${categoryName}` : ""}`}
            onClick={() => jumpTo("ps-currency")} ariaLabel="Default currency and unit: go to the settings" />
        </KpiGrid>

        <SettingsSection icon={Hash} title="Product codes" description="The SKU that identifies each product on invoices, quotes and imports.">
          <SettingRow label="Require a code" hint={skuRequired
            ? "On: a product can't be created until someone types its code. The numbering below isn't used."
            : "Off: a product saved without a code gets the next code from the numbering below."}>
            <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5 transition-colors hover:border-slate-300 hover:bg-slate-50/60">
              <span className="text-sm text-slate-700">{skuRequired ? "Always typed in" : "Generated when blank"}</span>
              <button id="ps-require-sku" type="button" role="switch" aria-checked={skuRequired} aria-label="Require SKU on new products"
                onClick={() => updateField("require_sku", skuRequired ? "no" : "yes")}
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${skuRequired ? "bg-brand-600 hover:bg-brand-700" : "bg-slate-300 hover:bg-slate-400"}`}>
                <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${skuRequired ? "translate-x-6" : "translate-x-1"}`} />
              </button>
            </div>
          </SettingRow>
          <SettingRow label="Prefix" htmlFor="ps-prefix" muted={skuRequired} hint="Put at the start of generated codes. Include your own separator, e.g. PROD-. Up to 20 characters, no spaces.">
            <input id="ps-prefix" type="text" aria-label="Product numbering prefix" maxLength={20} disabled={skuRequired}
              value={form.product_numbering_prefix} onChange={(e) => updateField("product_numbering_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={settingControlCls(errors.prefix)} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Format" htmlFor="ps-format" muted={skuRequired} hint="Number is a 5-digit counter that continues from your last product.">
            <FullLabelSelect id="ps-format" aria-label="Product numbering format" disabled={skuRequired}
              value={customFormat ? "custom" : form.product_numbering_format}
              onChange={(e) => {
                if (e.target.value === "custom") { setCustomFormat(true); return; }
                setCustomFormat(false);
                updateField("product_numbering_format", e.target.value);
              }}
              className={settingControlCls(false)}>
              {FORMAT_PRESETS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
              <option value="custom">Custom pattern…</option>
            </FullLabelSelect>
            {customFormat && (
              <input type="text" aria-label="Custom numbering pattern" disabled={skuRequired} placeholder="e.g. SKU-{PREFIX}{NUMBER}"
                value={form.product_numbering_format} onChange={(e) => updateField("product_numbering_format", e.target.value)}
                aria-invalid={errors.format ? "true" : undefined} className={`mt-2 font-mono ${settingControlCls(errors.format)}`} />
            )}
            <FieldError>{errors.format}</FieldError>
            {customFormat && !errors.format && <p className="mt-1 text-xs text-slate-500">Use <code className="font-mono">{"{PREFIX}"}</code> and <code className="font-mono">{"{NUMBER}"}</code> anywhere in the pattern.</p>}
            {!skuRequired && !errors.format && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Generated codes look like
                <span className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{preview}</span>
              </p>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Package} title="New product defaults" description="Filled in when a product is created without them. Can be changed on each product.">
          <SettingRow label="Category" htmlFor="ps-category"
            hint={categories.length === 0
              ? <>No categories yet. <Link to="/billing/products/categories" className="font-medium text-brand-600 hover:underline">Create one</Link> to pick a default.</>
              : "Where new products are filed when no category is chosen."}>
            <FullLabelSelect id="ps-category" aria-label="Default category" value={form.default_category_id} onChange={(e) => updateField("default_category_id", e.target.value)} className={settingControlCls(false)}>
              <option value="">None</option>
              {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Currency" htmlFor="ps-currency" hint="Price currency for new products. This is the same Default Currency as in Billing settings; changing it here changes it there.">
            <FullLabelSelect id="ps-currency" aria-label="Default currency" value={form.default_currency} onChange={(e) => updateField("default_currency", e.target.value)} className={settingControlCls(false)}>
              {CURRENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Tax rate" htmlFor="ps-tax" hint="As a percentage: enter 18 for 18%. Leave empty to set tax on each product or let tax rules decide.">
            <div className="relative">
              <input id="ps-tax" type="number" aria-label="Default tax rate" min="0" max="100" step="0.01" inputMode="decimal" placeholder="No default"
                value={form.default_tax_rate} onChange={(e) => updateField("default_tax_rate", e.target.value)}
                aria-invalid={errors.tax ? "true" : undefined} className={`pr-9 ${settingControlCls(errors.tax)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">%</span>
            </div>
            <FieldError>{errors.tax}</FieldError>
            {looksLikeFraction && !errors.tax && (
              <p className="mt-1 flex items-start gap-1.5 text-xs text-amber-700">
                <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                This means {taxNum}%. If you meant {+(taxNum * 100).toFixed(2)}%, enter {+(taxNum * 100).toFixed(2)}.
                <button type="button" onClick={() => updateField("default_tax_rate", String(+(taxNum * 100).toFixed(2)))} className="font-semibold underline hover:no-underline">Fix it</button>
              </p>
            )}
          </SettingRow>
          <SettingRow label="Usage unit" htmlFor="ps-unit"
            hint={<>For usage-based products created without a unit (what each metered quantity counts). Meters are managed in <Link to="/billing/usage-billing" className="inline-flex items-center gap-0.5 font-medium text-brand-600 hover:underline">Usage Billing <ArrowUpRight size={11} /></Link>.</>}>
            <FullLabelSelect id="ps-unit" aria-label="Usage billing default unit" value={form.usage_billing_unit} onChange={(e) => updateField("usage_billing_unit", e.target.value)} className={settingControlCls(false)}>
              {!USAGE_UNITS.some((u) => u.value === form.usage_billing_unit) && <option value={form.usage_billing_unit}>{form.usage_billing_unit}</option>}
              {USAGE_UNITS.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>
      </div>

      {/* Sticky save bar. Content above reserves pb-28 so the last field is
          never hidden behind it. */}
      <div ref={saveBarRef} data-testid="product-settings-save-bar"
        style={saveBarRight != null ? { right: saveBarRight } : undefined}
        className="fixed bottom-0 left-0 right-0 lg:left-72 z-40 bg-white/90 backdrop-blur border-t border-slate-200 px-4 sm:px-6 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] shadow-[0_-4px_20px_rgba(0,0,0,0.04)] max-sm:[&_button]:min-h-11">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            {saved ? (
              <span className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-700"><CheckCircle className="h-4 w-4" /> Saved</span>
            ) : hasChanges ? (
              <span className="inline-flex items-center gap-1.5 text-sm text-amber-700"><span className="h-2 w-2 animate-pulse rounded-full bg-amber-500" /> {invalid ? "Fix the highlighted fields to save" : "You have unsaved changes"}</span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-sm text-slate-500">All changes saved</span>
            )}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button onClick={fetchSettings} disabled={hasChanges} title={hasChanges ? "Save or discard your changes first" : "Reload saved settings"}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200 disabled:cursor-not-allowed disabled:opacity-40">
              <RefreshCw className="h-4 w-4" /> Refresh
            </button>
            <button onClick={discardChanges} disabled={!hasChanges}
              className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">
              Discard
            </button>
            <button onClick={handleSave} disabled={!hasChanges || saving || invalid}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-brand to-brand-hover px-5 py-2 text-sm font-medium text-white transition-all enabled:hover:-translate-y-0.5 hover:shadow-lg disabled:opacity-50">
              {saving ? <div className="h-4 w-4 animate-spin rounded-full border-b-2 border-white" /> : <Save className="h-4 w-4" />}
              Save Changes
            </button>
          </div>
        </div>
      </div>
    </SettingsPageShell>
  );
}
