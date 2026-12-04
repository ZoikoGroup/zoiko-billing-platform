import { useState, useEffect, useCallback } from "react";
import { Save, AlertCircle, RefreshCw, DollarSign, CalendarClock, Calculator, Info } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { settingsApi } from "../../../service/billingService";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Pricing Settings: every setting here is applied by the server
//   default_billing_frequency, default_trial_days -> new pricing / subscription plans
//     (pricing_service, subscription_service via org_settings)
//   price_precision, discount_stacking -> the pricing engine (pricing_engine.py)
// Default currency is the organization-wide setting edited in Billing settings;
// it is shown here for reference instead of being a third editor for it.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Pricing", href: "/billing/pricing" }, { label: "Settings" }];

const FREQUENCY_OPTIONS = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "semi_annual", label: "Every 6 months" },
  { value: "annual", label: "Annual" },
];

const DEFAULT_SETTINGS = {
  default_billing_frequency: "monthly",
  default_trial_days: "0",
  price_precision: "",
  discount_stacking: "best",
};

export function validatePricingSettings(s) {
  const errors = {};
  const days = Number(s.default_trial_days);
  if (s.default_trial_days === "" || !Number.isInteger(days) || days < 0 || days > 365) errors.trial = "Enter a whole number of days from 0 to 365.";
  if (s.price_precision !== "") {
    const p = Number(s.price_precision);
    if (!Number.isInteger(p) || p < 0 || p > 6) errors.precision = "Enter a whole number from 0 to 6, or leave it empty for 4.";
  }
  return errors;
}

// 12.345678 shown at the chosen precision (blank = the engine's 4 places).
export const precisionExample = (precision) => (12.345678).toFixed(precision === "" ? 4 : Number(precision));

export default function PricingSettingsPage() {
  const [settings, setSettings] = useState({ ...DEFAULT_SETTINGS });
  const [initial, setInitial] = useState({ ...DEFAULT_SETTINGS });
  const [currency, setCurrency] = useState("");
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
      const pricingExtra = raw?.pricing_extra_settings || {};
      const values = {
        default_billing_frequency: raw?.default_billing_frequency ?? DEFAULT_SETTINGS.default_billing_frequency,
        default_trial_days: String(raw?.default_trial_days ?? DEFAULT_SETTINGS.default_trial_days),
        price_precision: pricingExtra.price_precision == null ? "" : String(pricingExtra.price_precision),
        discount_stacking: pricingExtra.discount_stacking === "stack" ? "stack" : "best",
      };
      setCurrency(raw?.default_currency || raw?.base_currency || "");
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
  const errors = validatePricingSettings(settings);
  const invalid = Object.keys(errors).length > 0;

  const handleSave = async () => {
    if (invalid) return;
    setSaving(true); setError(null); setSuccess(false);
    try {
      await settingsApi.update({
        default_billing_frequency: settings.default_billing_frequency,
        default_trial_days: parseInt(settings.default_trial_days, 10) || 0,
        pricing_extra_settings: {
          discount_stacking: settings.discount_stacking,
          price_precision: settings.price_precision === "" ? null : parseInt(settings.price_precision, 10),
        },
      });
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

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  const shellProps = { title: "Pricing Settings", description: "Defaults for new plans and how prices are calculated", icon: DollarSign, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><Spinner /></SettingsPageShell>;

  // A failed load must never leave an editable form of defaults that Save
  // would write over the real configuration.
  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load pricing settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const trialDays = Number(settings.default_trial_days) || 0;
  const stack = settings.discount_stacking === "stack";

  return (
    <SettingsPageShell {...shellProps}>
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
        <div role="alert" className="mx-auto mb-6 flex max-w-4xl items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
        </div>
      )}

      <div className="mx-auto max-w-4xl space-y-6 pb-24">
        <div className="flex items-start gap-3 rounded-2xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-sm text-sky-900">
          <Info size={18} className="mt-0.5 shrink-0 text-sky-600" />
          <p>Plan defaults fill in a <strong>new</strong> pricing or subscription plan when the field is left blank. The price calculation settings apply to every price worked out from now on.</p>
        </div>

        <SettingsSection icon={CalendarClock} title="New plan defaults" description="Used when a pricing plan or subscription plan is created without these values.">
          <SettingRow label="Billing frequency" htmlFor="pr-frequency" hint="How often a new plan bills the customer.">
            <select id="pr-frequency" aria-label="Default billing frequency" value={settings.default_billing_frequency}
              onChange={(e) => handleChange("default_billing_frequency", e.target.value)} className={settingControlCls(false)}>
              {FREQUENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </SettingRow>
          <SettingRow label="Free trial" htmlFor="pr-trial"
            hint={trialDays > 0 ? `New plans start with a ${trialDays}-day free trial before the first charge.` : "0 means new plans have no free trial and bill from day one."}>
            <div className="relative">
              <input id="pr-trial" aria-label="Default trial days" type="number" min="0" max="365" step="1" inputMode="numeric"
                value={settings.default_trial_days} onChange={(e) => handleChange("default_trial_days", e.target.value)}
                aria-invalid={errors.trial ? "true" : undefined} className={`pr-14 ${settingControlCls(errors.trial)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">days</span>
            </div>
            <FieldError>{errors.trial}</FieldError>
          </SettingRow>
          <SettingRow label="Currency" hint="Plans are priced in your organization's default currency unless a plan sets its own.">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
              <span className="font-mono text-sm font-semibold text-slate-800">{currency || "Not set"}</span>
              <a href="/billing/settings" className="text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">Change in billing settings</a>
            </div>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Calculator} title="Price calculation" description="How the pricing engine works out a line's unit price and discounts.">
          <SettingRow label="Price precision" htmlFor="pr-precision"
            hint="Decimal places kept on a unit price before quantity and tax. Leave empty for the standard 4. Invoice totals are still rounded to the currency.">
            <input id="pr-precision" aria-label="Price precision" type="number" min="0" max="6" step="1" inputMode="numeric" placeholder="4 (standard)"
              value={settings.price_precision} onChange={(e) => handleChange("price_precision", e.target.value)}
              aria-invalid={errors.precision ? "true" : undefined} className={settingControlCls(errors.precision)} />
            <FieldError>{errors.precision}</FieldError>
            {!errors.precision && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                A unit price of 12.345678 is kept as
                <span className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{precisionExample(settings.price_precision)}</span>
              </p>
            )}
          </SettingRow>
          <SettingRow label="Discount Stacking" htmlFor="pr-stacking"
            hint="When more than one discount applies to the same line. A discount marked non-stackable always applies on its own, and a line's manual discount % applies on top.">
            <select id="pr-stacking" aria-label="Discount stacking" value={settings.discount_stacking}
              onChange={(e) => handleChange("discount_stacking", e.target.value)} className={settingControlCls(false)}>
              <option value="best">Best discount wins</option>
              <option value="stack">Stack discounts</option>
            </select>
            <div className="mt-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-100">
              Example: 10% and 5% discounts on 100.00 →{" "}
              <span className="font-semibold text-slate-900">{stack ? "85.50" : "90.00"}</span>
              <span className="text-slate-400">{stack ? " (10% off, then 5% off the rest)" : " (only the larger 10% applies)"}</span>
            </div>
          </SettingRow>
        </SettingsSection>
      </div>

      <SettingsSaveBar hasChanges={hasChanges} saved={success}>
        <button onClick={handleRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={handleSave} disabled={!hasChanges || saving || invalid} title={invalid ? "Fix the highlighted fields first" : undefined}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-700 disabled:opacity-50">
          {saving ? <div className="h-4 w-4 animate-spin rounded-full border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
