import { useState, useEffect } from "react";
import { Save, RefreshCw, AlertCircle, Percent } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsField } from "../../../components/billing-ui";
import { settingsApi, taxApi } from "../../../service/billingService";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { ErrorState } from "../../../components/billing-shared";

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

      // This page edits the default tax rate only. Tax inclusive, tax rounding, auto-calculation and the tax number
      // are single settings on Billing Configuration -> Tax; they are not repeated here.
      const values = {
        default_tax_rate_id: settings.default_tax_rate_id || "",
        default_tax_rate_value: "",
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

      await settingsApi.update({
        default_tax_rate_id: form.default_tax_rate_id ? Number(form.default_tax_rate_id) : null,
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
