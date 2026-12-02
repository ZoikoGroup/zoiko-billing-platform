import { useState, useEffect, useCallback } from "react";
import { Save, AlertCircle, CheckCircle, RefreshCw, DollarSign, Calendar, Hash, Percent, BarChart3 } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsField } from "../../../components/billing-ui";
import { settingsApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";

const CURRENCY_OPTIONS = getCurrencySelectOptions();

const FREQUENCY_OPTIONS = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "semi_annual", label: "Semi-Annual" },
  { value: "annual", label: "Annual" },
];

const DEFAULT_SETTINGS = {
  default_currency: "USD",
  default_billing_frequency: "monthly",
  default_trial_days: "0",
  price_precision: "",
  discount_stacking: "best",
};

// Hoisted to module scope: this used to be declared inside the component
// body, which gave it a brand-new function identity on every render --
// React then treated every <SettingsField> as a different component type
// on each keystroke/selection and unmounted+remounted its children (the
// actual <input>/<select> DOM nodes), which is the classic cause of a
// field losing focus or appearing to "snap back" after one interaction.
export default function PricingSettingsPage() {
  const [settings, setSettings] = useState({ ...DEFAULT_SETTINGS });
  const [initial, setInitial] = useState({ ...DEFAULT_SETTINGS });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [success, setSuccess] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);

  const fetchSettings = useCallback(async () => {
    try {
      setLoading(true); setError(null);
      const raw = await settingsApi.get();
      // Default currency, billing frequency and trial days are columns of the billing configuration;
      // price precision and discount stacking live in the pricing settings blob.
      const pricingExtra = raw?.pricing_extra_settings || {};
      const values = {
        default_currency: raw?.default_currency ?? DEFAULT_SETTINGS.default_currency,
        default_billing_frequency: raw?.default_billing_frequency ?? DEFAULT_SETTINGS.default_billing_frequency,
        default_trial_days: String(raw?.default_trial_days ?? DEFAULT_SETTINGS.default_trial_days),
        price_precision: pricingExtra.price_precision == null ? "" : String(pricingExtra.price_precision),
        discount_stacking: pricingExtra.discount_stacking === "stack" ? "stack" : "best",
      };
      setSettings(values);
      setInitial(values);
      setLoadFailed(false);
    } catch (err) {
      setError(err.message || "Failed to load settings");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchSettings(); }, [fetchSettings]);

  const hasChanges = Object.keys(DEFAULT_SETTINGS).some((key) => settings[key] !== initial[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");

  const handleSave = async () => {
    setSaving(true); setError(null); setSuccess(false);
    try {
      const payload = {
        default_currency: settings.default_currency,
        default_billing_frequency: settings.default_billing_frequency,
        default_trial_days: parseInt(settings.default_trial_days, 10) || 0,
        pricing_extra_settings: {
          discount_stacking: settings.discount_stacking,
          price_precision: settings.price_precision === "" ? null : parseInt(settings.price_precision, 10),
        },
      };
      await settingsApi.update(payload);
      setInitial({ ...settings });
      setSuccess(true);
      setTimeout(() => setSuccess(false), 3000);
    } catch (err) {
      setError(err.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  const handleChange = (key, value) => {
    setSettings((prev) => ({ ...prev, [key]: value }));
    setSuccess(false);
  };

  // Refresh replaces the form with the saved values, so unsaved edits must
  // be confirmed before they are thrown away.
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  if (loading) {
    return (
      <SettingsPageShell title="Pricing Settings" description="Configure pricing defaults and behavior" icon={DollarSign} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Pricing", href: "/billing/pricing" }, { label: "Settings" }]}>
        <Spinner />
      </SettingsPageShell>
    );
  }

  // A failed load must never leave an editable form of defaults that Save
  // would write over the real configuration.
  if (loadFailed) {
    return (
      <SettingsPageShell title="Pricing Settings" description="Configure pricing defaults and behavior" icon={DollarSign} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Pricing", href: "/billing/pricing" }, { label: "Settings" }]}>
        <ErrorState title="Couldn't load pricing settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  return (
    <SettingsPageShell title="Pricing Settings" description="Configure pricing defaults and behavior" icon={DollarSign} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Pricing", href: "/billing/pricing" }, { label: "Settings" }]}>

      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved pricing settings and discards your unsaved edits."
          confirmLabel="Discard & refresh"
          onConfirm={() => { setConfirmRefresh(false); fetchSettings(); }}
          onClose={() => setConfirmRefresh(false)}
        />
      )}

      {error && (
        <div className="mb-6 p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
        </div>
      )}

      <div className="space-y-6">
        <SettingsField label="Default Currency" icon={DollarSign} description="Default currency for pricing">
          <select value={settings.default_currency} onChange={(e) => handleChange("default_currency", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            {CURRENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </SettingsField>

        <SettingsField label="Default Billing Frequency" icon={Calendar} description="Billing period of a new pricing plan or subscription plan created without one">
          <select aria-label="Default billing frequency" value={settings.default_billing_frequency} onChange={(e) => handleChange("default_billing_frequency", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            {FREQUENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </SettingsField>

        <SettingsField label="Default Trial Days" icon={Hash} description="Trial length of a new plan when none is entered (0 = no trial)">
          <input aria-label="Default trial days" type="number" min="0" max="365" value={settings.default_trial_days} onChange={(e) => handleChange("default_trial_days", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField label="Price Precision" icon={Hash} description="Decimal places kept on a unit price (0-6). Leave blank for the standard 4">
          <input aria-label="Price precision" type="number" min="0" max="6" placeholder="4" value={settings.price_precision} onChange={(e) => handleChange("price_precision", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField label="Discount Stacking" icon={Percent} description="When several discounts apply to a line: Best wins applies only the largest; Stack applies every stackable discount in turn (a non-stackable discount still applies alone). A line's manual discount % always applies on top.">
          <select value={settings.discount_stacking} onChange={(e) => handleChange("discount_stacking", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="best">Best discount wins</option>
            <option value="stack">Stack discounts</option>
          </select>
        </SettingsField>
      </div>
      <SettingsSaveBar hasChanges={hasChanges} saved={success}>
        <button onClick={handleRefresh}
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
