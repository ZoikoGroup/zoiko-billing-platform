import { useState, useEffect } from "react";
import {
  Save, RefreshCw, AlertCircle, CheckCircle, Hash, ToggleLeft, Calendar,
  Percent, DollarSign, FileText, Image, Clock, Ban, Repeat,
} from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsReviewBanner, needsSettingsReview, SettingsField } from "../../../components/billing-ui";
import { ErrorState } from "../../../components/billing-shared";
import { settingsApi } from "../../../service/billingService";
import { useTerminology } from "../utils/TerminologyContext";

export default function SubscriptionSettingsPage() {
  const { singular } = useTerminology();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [reviewNeeded, setReviewNeeded] = useState(false);

  const [form, setForm] = useState({
    default_subscription_prefix: "SUB-",
    subscription_number_format: "{PREFIX}{NUMBER}",
    auto_generate_subscription_number: true,
    default_billing_period: "monthly",
    default_trial_days: "0",
    enable_trials: true,
    enable_auto_renewal: true,
    default_cancellation_policy: "immediate",
    prorate_on_change: true,
    prorate_on_cancel: true,
    default_terms_and_conditions: "",
    subscription_logo_url: "",
    require_payment_method: false,
    grace_period_days: "0",
    billing_cycle_alignment: "calendar",
    enable_dunning: false,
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
      const settingsRes = await settingsApi.get();
      // None of these 15 fields have their own column on
      // BillingConfiguration -- they were previously read/written at the
      // top level, which Pydantic silently dropped from every save (no
      // matching schema field), so this page always reverted to these
      // defaults on reload. Persisted instead under
      // subscription_extra_settings (a JSON blob dedicated to this page --
      // see backend migration e5a1c3f7b9d2), deliberately NOT reusing the
      // similarly-named grace_period_days/default_terms_and_conditions
      // columns that already exist for the Payments/Contracts domains,
      // since this page's values are conceptually independent from theirs.
      const settings = settingsRes?.subscription_extra_settings || {};
      setReviewNeeded(needsSettingsReview(settingsRes?.subscription_extra_settings));

      const values = {
        default_subscription_prefix: settings.default_subscription_prefix || "SUB-",
        subscription_number_format: settings.subscription_number_format || "{PREFIX}{NUMBER}",
        auto_generate_subscription_number: settings.auto_generate_subscription_number ?? true,
        default_billing_period: settings.default_billing_period || "monthly",
        default_trial_days: settings.default_trial_days || "0",
        enable_trials: settings.enable_trials ?? true,
        enable_auto_renewal: settings.enable_auto_renewal ?? true,
        // "notice_period" was offered but never defined; it behaves as immediate.
        default_cancellation_policy: settings.default_cancellation_policy === "end_of_period" ? "end_of_period" : "immediate",
        prorate_on_change: settings.prorate_on_change ?? true,
        prorate_on_cancel: settings.prorate_on_cancel ?? true,
        default_terms_and_conditions: settings.default_terms_and_conditions || "",
        subscription_logo_url: settings.subscription_logo_url || "",
        // Off unless chosen: when on, a subscription cannot be created for a
        // customer with no payment method on file.
        require_payment_method: settings.require_payment_method ?? false,
        grace_period_days: settings.grace_period_days || "0",
        billing_cycle_alignment: settings.billing_cycle_alignment || "calendar",
        enable_dunning: settings.enable_dunning ?? false,
      };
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

  async function handleSave() {
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      await settingsApi.update({ subscription_extra_settings: form });
      setOriginal({ ...form });
      setReviewNeeded(false);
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
      <SettingsPageShell title="Subscription Settings" description="Configure subscription module preferences" icon={Repeat} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Subscriptions", href: "/billing/subscriptions" }, { label: "Settings" }]}>
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600" />
        </div>
      </SettingsPageShell>
    );
  }

  // A failed load must not render the hard-coded defaults as an editable
  // form: `original` is still {} so Save is enabled immediately, and it would
  // write those defaults over the saved subscription settings.
  if (loadFailed) {
    return (
      <SettingsPageShell title="Subscription Settings" description="Configure subscription module preferences" icon={Repeat} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Subscriptions", href: "/billing/subscriptions" }, { label: "Settings" }]}>
        <ErrorState title="Couldn't load subscription settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const numberingPreview = form.subscription_number_format
    .replace("{PREFIX}", form.default_subscription_prefix)
    .replace("{NUMBER}", "0001");

  return (
    <SettingsPageShell title="Subscription Settings" description="Configure subscription module preferences" icon={Repeat} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Subscriptions", href: "/billing/subscriptions" }, { label: "Settings" }]}>
      {error && (
        <div className="mb-6 p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
        </div>
      )}

      <SettingsReviewBanner show={reviewNeeded}>
        "Require Payment Method" now blocks new subscriptions for customers without a payment method. Your saved value is not enforced until you review this page and click Save Changes.
      </SettingsReviewBanner>

      <div className="space-y-6">
        <SettingsField label="Subscription Numbering Prefix" icon={Hash} description="Used when a subscription is created without a number">
          <input type="text" value={form.default_subscription_prefix} onChange={(e) => updateField("default_subscription_prefix", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField label="Subscription Numbering Format" icon={Hash} description="Number format. Use {PREFIX} and {NUMBER} as placeholders">
          <input type="text" value={form.subscription_number_format} onChange={(e) => updateField("subscription_number_format", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          <p className="mt-1 text-xs text-slate-500">Preview: {numberingPreview}</p>
        </SettingsField>

        <SettingsField label="Auto-Generate Subscription Numbers" icon={ToggleLeft} description="Automatically generate subscription numbers using the configured prefix/format">
          <select value={String(form.auto_generate_subscription_number)} onChange={(e) => updateField("auto_generate_subscription_number", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField planned label="Default Billing Period" icon={Calendar} description="Today the billing period comes from each subscription plan">
          <select value={form.default_billing_period} onChange={(e) => updateField("default_billing_period", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="monthly">Monthly</option>
            <option value="quarterly">Quarterly</option>
            <option value="semi_annual">Semi-Annual</option>
            <option value="annual">Annual</option>
            <option value="one_time">One-Time</option>
          </select>
        </SettingsField>

        <SettingsField label="Enable Trials" icon={Clock} description="New subscriptions start with the plan's trial (or the default below); the first invoice is issued when the trial ends">
          <select value={String(form.enable_trials)} onChange={(e) => updateField("enable_trials", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField label="Default Trial Period (Days)" icon={Clock} description="Used when the plan has no trial days of its own">
          <input type="number" min="0" value={form.default_trial_days} onChange={(e) => updateField("default_trial_days", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField label="Enable Auto-Renewal" icon={Repeat} description="When disabled, a subscription expires at the end of its billed term instead of being invoiced for the next one">
          <select value={String(form.enable_auto_renewal)} onChange={(e) => updateField("enable_auto_renewal", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField label="Default Cancellation Policy" icon={Ban} description="End of Current Period keeps the subscription active until the paid term ends, then cancels it">
          <select value={form.default_cancellation_policy} onChange={(e) => updateField("default_cancellation_policy", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="immediate">Immediate</option>
            <option value="end_of_period">End of Current Period</option>
          </select>
        </SettingsField>

        <SettingsField planned label="Prorate on Plan Change" icon={Percent} description="Prorate charges when a subscription changes plan mid-cycle">
          <select value={String(form.prorate_on_change)} onChange={(e) => updateField("prorate_on_change", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField planned label="Prorate on Cancel" icon={Percent} description="Refund prorated amount when a subscription is cancelled mid-cycle">
          <select value={String(form.prorate_on_cancel)} onChange={(e) => updateField("prorate_on_cancel", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField planned label="Grace Period (Days)" icon={Clock} description="Days after billing date before subscription is marked past due">
          <input type="number" min="0" value={form.grace_period_days} onChange={(e) => updateField("grace_period_days", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField planned label="Billing Cycle Alignment" icon={Calendar} description="How billing cycles are aligned for subscriptions">
          <select value={form.billing_cycle_alignment} onChange={(e) => updateField("billing_cycle_alignment", e.target.value)}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="calendar">Calendar Aligned</option>
            <option value="subscription">Subscription Start Date</option>
            <option value="customer">{singular} Sign-Up Date</option>
          </select>
        </SettingsField>

        <SettingsField label="Require Payment Method" icon={DollarSign} description="Block new subscriptions for customers with no payment method on file">
          <select value={String(form.require_payment_method)} onChange={(e) => updateField("require_payment_method", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Required</option>
            <option value="false">Not Required</option>
          </select>
        </SettingsField>

        <SettingsField planned label="Enable Dunning" icon={Repeat} description="Today dunning runs from the Collections dunning rules">
          <select value={String(form.enable_dunning)} onChange={(e) => updateField("enable_dunning", e.target.value === "true")}
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </SettingsField>

        <SettingsField label="Default Terms & Conditions" icon={FileText} description="Copied into the notes of new subscriptions that have none">
          <textarea value={form.default_terms_and_conditions} onChange={(e) => updateField("default_terms_and_conditions", e.target.value)}
            rows={3} placeholder="Standard subscription terms..."
            className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
        </SettingsField>

        <SettingsField planned label="Subscription Logo URL" icon={Image} description="Today documents use the logo from Organization Settings">
          <input type="url" value={form.subscription_logo_url} onChange={(e) => updateField("subscription_logo_url", e.target.value)}
            placeholder="https://example.com/logo.png"
            className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          {form.subscription_logo_url && <p className="mt-1 text-xs text-slate-500 truncate max-w-xs">{form.subscription_logo_url}</p>}
        </SettingsField>
      </div>
      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <button onClick={fetchSettings}
          className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-slate-700 bg-slate-100 rounded-lg hover:bg-slate-200 transition-colors">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={handleSave} disabled={(!hasChanges && !reviewNeeded) || saving}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-white bg-brand-600 rounded-lg hover:bg-brand-700 disabled:opacity-50 transition-colors">
          {saving ? <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
