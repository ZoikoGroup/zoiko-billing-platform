import { useState, useEffect } from "react";
import { Save, RefreshCw, AlertCircle, CheckCircle, Percent, DollarSign, Globe, Receipt, Calendar, ToggleLeft, Hash } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsField } from "../../../components/billing-ui";
import { settingsApi, taxApi } from "../../../service/billingService";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { ErrorState } from "../../../components/billing-shared";

// Must match the backend TaxRoundingMethod enum (models.py) exactly, and the
// labels used for the same field on the main Billing Settings page
// (dashboard/settings.jsx). This setting controls WHERE tax is rounded, not
// the rounding mode -- an earlier version of this page offered "nearest" /
// "up" / "down" / "half_up" / "half_down" here, none of which the API
// accepts, so every save 422'd.
const TAX_ROUNDING_METHOD_OPTIONS = [
  { value: "per_line", label: "Per Line" },
  { value: "per_invoice", label: "Per Invoice" },
  { value: "per_line_item", label: "Per Line Item" },
];
const DEFAULT_TAX_ROUNDING_METHOD = "per_line";

function normalizeTaxRoundingMethod(value) {
  const v = String(value || "").toLowerCase();
  return TAX_ROUNDING_METHOD_OPTIONS.some((o) => o.value === v) ? v : DEFAULT_TAX_ROUNDING_METHOD;
}

export default function TaxSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [taxRates, setTaxRates] = useState([]);
  const [loadFailed, setLoadFailed] = useState(false);

  const [form, setForm] = useState({
    default_tax_rate_id: "",
    default_tax_rate_value: "",
    auto_calculation: "enabled",
    rounding_rule: DEFAULT_TAX_ROUNDING_METHOD,
    default_jurisdiction: "",
    tax_number: "",
    fiscal_year_start: "",
    filing_frequency: "quarterly",
    late_filing_penalty: "",
    tax_inclusive_pricing: "exclusive",
    requires_tax_id: "no",
    exemption_certificate_required: "no",
    tax_on_shipping: "no",
  });

  const [original, setOriginal] = useState({});
  const hasChanges = Object.keys(form).some((key) => form[key] !== original[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");

  useEffect(() => { fetchSettings(); }, []);

  async function fetchSettings() {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      const [settingsRes, taxRes] = await Promise.allSettled([
        settingsApi.get(),
        taxApi.list({ per_page: 100 }),
      ]);
      // Never present an editable form built from hard-coded defaults: saving
      // it would overwrite the organization's real tax configuration.
      if (settingsRes.status !== "fulfilled") {
        const reason = settingsRes.reason;
        setLoadFailed(true);
        setError(reason?.detail || reason?.message || "Failed to load settings");
        return;
      }
      setLoadFailed(false);
      const settings = settingsRes.value || {};
      if (taxRes.status === "fulfilled") {
        setTaxRates(extractArray(taxRes.value));
      }

      // Extract unmapped preference fields from the tax_profiles JSON sentinel entry.
      const profiles = settings.tax_profiles || [];
      const savedPrefs = profiles.find((p) => p?.type === "preferences")?.data || {};

      // Map backend fields to form fields.
      // Direct columns: default_tax_rate_id, tax_number, fiscal_year_start
      // Enum columns: tax_rounding_method → rounding_rule, is_tax_inclusive_default → tax_inclusive_pricing
      // JSON column (preferences): auto_calculation, filing_frequency, late_filing_penalty,
      //                            requires_tax_id, exemption_certificate_required, tax_on_shipping
      const values = {
        default_tax_rate_id: settings.default_tax_rate_id || "",
        default_tax_rate_value: "",
        auto_calculation: savedPrefs.auto_calculation || "enabled",
        rounding_rule: normalizeTaxRoundingMethod(settings.tax_rounding_method),
        default_jurisdiction: savedPrefs.default_jurisdiction || "",
        tax_number: settings.tax_number || "",
        fiscal_year_start: settings.fiscal_year_start || "",
        filing_frequency: savedPrefs.filing_frequency || "quarterly",
        late_filing_penalty: savedPrefs.late_filing_penalty || "",
        tax_inclusive_pricing: settings.is_tax_inclusive_default ? "inclusive" : (savedPrefs.tax_inclusive_pricing || "exclusive"),
        requires_tax_id: savedPrefs.requires_tax_id || "no",
        exemption_certificate_required: savedPrefs.exemption_certificate_required || "no",
        tax_on_shipping: savedPrefs.tax_on_shipping || "no",
      };
      setForm(values);
      setOriginal({ ...values });
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }

  async function handleSave() {
    try {
      setSaving(true);
      setError(null);
      setSaved(false);

      // Map form fields to the correct BillingConfigurationUpdate schema fields.
      // Fields with direct DB columns go as top-level keys.
      // Unmapped frontend-only toggles go into tax_preferences (merged server-side into tax_profiles JSON).
      await settingsApi.update({
        default_tax_rate_id: form.default_tax_rate_id ? Number(form.default_tax_rate_id) : null,
        tax_rounding_method: form.rounding_rule || null,
        is_tax_inclusive_default: form.tax_inclusive_pricing === "inclusive",
        tax_number: form.tax_number || null,
        fiscal_year_start: form.fiscal_year_start || null,
        tax_preferences: {
          auto_calculation: form.auto_calculation,
          default_jurisdiction: form.default_jurisdiction,
          filing_frequency: form.filing_frequency,
          late_filing_penalty: form.late_filing_penalty,
          requires_tax_id: form.requires_tax_id,
          exemption_certificate_required: form.exemption_certificate_required,
          tax_on_shipping: form.tax_on_shipping,
        },
      });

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

  if (loading) {
    return (
      <SettingsPageShell title="Tax Settings" description="Configure tax module preferences" icon={Percent} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Tax", href: "/billing/tax" }, { label: "Settings" }]}>
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600" />
        </div>
      </SettingsPageShell>
    );
  }

  if (loadFailed) {
    return (
      <SettingsPageShell title="Tax Settings" description="Configure tax module preferences" icon={Percent} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Tax", href: "/billing/tax" }, { label: "Settings" }]}>
        <ErrorState title="Couldn't load tax settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const selectedRate = taxRates.find((r) => String(r.id) === String(form.default_tax_rate_id));
  // Only offer active rates in the default-rate dropdown
  const activeRates = taxRates.filter((r) => r.is_active !== false);

  return (
    <SettingsPageShell title="Tax Settings" description="Configure tax module preferences" icon={Percent} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Tax", href: "/billing/tax" }, { label: "Settings" }]}>

      {error && (
        <div className="mb-6 p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
        </div>
      )}

      <div className="space-y-6">
        <SettingsField label="Default Tax Rate" icon={Percent} description="Applied to new quote and invoice lines that have no rate of their own (a product's own rate wins)">
          <select value={form.default_tax_rate_id} onChange={(e) => {
            const rate = taxRates.find((r) => String(r.id) === e.target.value);
            updateField("default_tax_rate_id", e.target.value);
            updateField("default_tax_rate_value", rate ? rate.rate : "");
          }}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="">None</option>
            {activeRates.map((r) => (
              <option key={r.id} value={r.id}>{r.name} ({formatTaxRatePercent(r.rate)})</option>
            ))}
          </select>
          {selectedRate && (
            <p className="mt-1 text-xs text-slate-500">Rate: {formatTaxRatePercent(selectedRate.rate)} — {selectedRate.jurisdiction || "No jurisdiction"}</p>
          )}
        </SettingsField>











      </div>
      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <button onClick={fetchSettings}
          className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-slate-700 bg-slate-100 rounded-lg hover:bg-slate-200 transition-colors">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={handleSave} disabled={!hasChanges || saving}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-white bg-brand-600 rounded-lg hover:bg-brand-700 disabled:opacity-50 transition-colors">
          {saving ? <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
