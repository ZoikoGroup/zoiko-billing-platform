import { useState, useEffect, useRef } from "react";
import {
  Save, RefreshCw, AlertCircle, CheckCircle, Hash, ToggleLeft,
  DollarSign, Percent, Clock, FileText, CreditCard, Ban, Repeat, Bell,
} from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsReviewBanner, needsSettingsReview, SettingsField } from "../../../components/billing-ui";
import { ErrorState } from "../../../components/billing-shared";
import { settingsApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";

export default function PaymentSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [reviewNeeded, setReviewNeeded] = useState(false);
  const timerRef = useRef(null);

  const [form, setForm] = useState({
    default_payment_prefix: "PAY-",
    payment_number_format: "{PREFIX}{NUMBER}",
    auto_generate_payment_number: true,
    enable_partial_payments: true,
    partial_payment_min_percent: "0",
    auto_dunning: false,
    dunning_level_count: "4",
    dunning_wait_days: "3",
    enable_escalation_to_collections: false,
    collections_wait_days: "30",
    enable_collections: true,
    collections_auto_assign: false,
    default_collection_priority: "",
    refund_policy: "anytime",
    auto_refund_on_cancel: false,
    enable_receipts: true,
    receipt_email_subject: "Payment Receipt",
    payment_notes: "",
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
      // Only `enable_partial_payments` has its own column on
      // BillingConfiguration; every other field here was previously
      // read/written at the top level, which Pydantic silently dropped
      // from every save (no matching schema field) -- persisted instead
      // under payment_extra_settings (see backend migration
      // e5a1c3f7b9d2), deliberately independent from this page's
      // similarly-named counterparts on Subscription Settings.
      const settings = settingsRes?.payment_extra_settings || {};
      setReviewNeeded(needsSettingsReview(settingsRes?.payment_extra_settings));
      const enablePartialPayments = settingsRes?.enable_partial_payments;

      const values = {
        default_payment_prefix: settings.default_payment_prefix || "PAY-",
        payment_number_format: settings.payment_number_format || "{PREFIX}{NUMBER}",
        auto_generate_payment_number: settings.auto_generate_payment_number ?? true,
        enable_partial_payments: enablePartialPayments ?? true,
        partial_payment_min_percent: settings.partial_payment_min_percent || "0",
        // Dunning and escalation live in the billing configuration's own columns (the same ones the Dunning tab
        // of Billing Configuration edits), so there is one value, not a copy.
        auto_dunning: settingsRes?.auto_dunning ?? false,
        dunning_level_count: String(settingsRes?.dunning_level_count ?? 4),
        dunning_wait_days: String(settingsRes?.dunning_wait_days ?? 3),
        enable_escalation_to_collections: settingsRes?.enable_escalation_to_collections ?? false,
        collections_wait_days: String(settingsRes?.collections_wait_days ?? 30),
        enable_collections: settings.enable_collections ?? true,
        collections_auto_assign: settings.collections_auto_assign ?? false,
        default_collection_priority: settings.default_collection_priority || "",
        refund_policy: settings.refund_policy || "anytime",
        auto_refund_on_cancel: settings.auto_refund_on_cancel ?? false,
        enable_receipts: settings.enable_receipts ?? true,
        receipt_email_subject: settings.receipt_email_subject || "Payment Receipt",
        payment_notes: settings.payment_notes || "",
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
      const {
        enable_partial_payments, auto_dunning, dunning_level_count, dunning_wait_days,
        enable_escalation_to_collections, collections_wait_days, ...extra
      } = form;
      await settingsApi.update({
        enable_partial_payments,
        auto_dunning,
        dunning_level_count: Number(dunning_level_count),
        dunning_wait_days: Number(dunning_wait_days),
        enable_escalation_to_collections,
        collections_wait_days: Number(collections_wait_days),
        payment_extra_settings: { ...extra, default_collection_priority: extra.default_collection_priority || null },
      });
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
      <SettingsPageShell title="Payment Settings" description="Configure payment module preferences" icon={CreditCard} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Payments", href: "/billing/payments" }, { label: "Settings" }]}>
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600" />
        </div>
      </SettingsPageShell>
    );
  }

  const numberingPreview = form.payment_number_format
    .replace("{PREFIX}", form.default_payment_prefix)
    .replace("{NUMBER}", "0001");

  // Never render an editable form built from hard-coded defaults: if the
  // saved configuration could not be loaded, Save would write those
  // defaults over the organization's real settings (same guard as
  // invoicing/settings.jsx and tax/settings.jsx).
  if (loadFailed) {
    return (
      <SettingsPageShell title="Payment Settings" description="Configure payment module preferences" icon={CreditCard} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Payments", href: "/billing/payments" }, { label: "Settings" }]}>
        <ErrorState title="Couldn't load payment settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  return (
    <SettingsPageShell title="Payment Settings" description="Configure payment module preferences" icon={CreditCard} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Payments", href: "/billing/payments" }, { label: "Settings" }]}>
      {error && (
        <div className="mb-6 p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 flex-shrink-0" /> {error}
        </div>
      )}

      <SettingsReviewBanner show={reviewNeeded}>
        Partial payments, the minimum part payment and the refund policy now take effect. Your saved values are not enforced until you review this page and click Save Changes.
      </SettingsReviewBanner>

      <div className="space-y-6">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <SettingsField label="Payment Numbering Prefix" icon={Hash} description="Used when a payment is recorded without a number">
            <input type="text" value={form.default_payment_prefix} onChange={(e) => updateField("default_payment_prefix", e.target.value)}
              className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </SettingsField>

          <SettingsField label="Payment Numbering Format" icon={Hash} description="Number format. Use {PREFIX} and {NUMBER} as placeholders">
            <input type="text" value={form.payment_number_format} onChange={(e) => updateField("payment_number_format", e.target.value)}
              className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            <p className="mt-1 text-xs text-slate-500">Preview: {numberingPreview}</p>
          </SettingsField>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <SettingsField label="Auto-Generate Payment Numbers" icon={ToggleLeft} description="Automatically generate payment numbers">
            <select value={String(form.auto_generate_payment_number)} onChange={(e) => updateField("auto_generate_payment_number", e.target.value === "true")}
              className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">

        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">

        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <SettingsField label="Enable Partial Payments" icon={Percent} description="When disabled, a payment allocated to an invoice must settle its whole balance (online card payments are always applied)">
            <select value={String(form.enable_partial_payments)} onChange={(e) => updateField("enable_partial_payments", e.target.value === "true")}
              className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          <SettingsField label="Partial Payment Min %" icon={Percent} description="A part payment allocated to an invoice must be at least this % of its total (0 = any amount)">
            <input type="number" min="0" max="99" value={form.partial_payment_min_percent} onChange={(e) => updateField("partial_payment_min_percent", e.target.value)}
              className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
          </SettingsField>
        </div>

        <div className="border-t border-slate-200 pt-6">
          <h2 className="text-lg font-semibold text-slate-900 mb-1">Dunning Configuration</h2>
          <p className="mb-4 text-xs text-slate-500">The reminder levels themselves are set on the Collections → Dunning page. These switches drive the daily dunning job.</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <SettingsField label="Enable Dunning" icon={Bell} description="Send reminders for overdue invoices automatically, once a day">
              <select aria-label="Enable dunning" value={String(form.auto_dunning)} onChange={(e) => updateField("auto_dunning", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>
            <SettingsField label="Max Dunning Attempts" icon={Repeat} description="How many reminder levels are used (1-10); the last one is the final notice">
              <input aria-label="Max dunning attempts" type="number" min="1" max="10" value={form.dunning_level_count}
                onChange={(e) => updateField("dunning_level_count", e.target.value)} className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </SettingsField>
            <SettingsField label="Dunning Interval (Days)" icon={Clock} description="An invoice must be this many days overdue before dunning starts for it">
              <input aria-label="Dunning interval" type="number" min="0" max="90" value={form.dunning_wait_days}
                onChange={(e) => updateField("dunning_wait_days", e.target.value)} className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </SettingsField>
            <SettingsField label="Escalate to Collections" icon={Ban} description="Open a collections case for a dunning case that is still unpaid after the escalation days">
              <select aria-label="Escalate to collections" value={String(form.enable_escalation_to_collections)} onChange={(e) => updateField("enable_escalation_to_collections", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>
            <SettingsField label="Escalation Days" icon={Clock} description="Days overdue after which an unpaid dunning case moves to collections">
              <input aria-label="Escalation days" type="number" min="0" max="365" value={form.collections_wait_days}
                onChange={(e) => updateField("collections_wait_days", e.target.value)} className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </SettingsField>
          </div>
        </div>

        <div className="border-t border-slate-200 pt-6">
          <h2 className="text-lg font-semibold text-slate-900 mb-4">Collections Configuration</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <SettingsField label="Enable Collections" icon={Ban} description="When disabled, no collections case can be opened, by hand or by escalation">
              <select aria-label="Enable collections" value={String(form.enable_collections)} onChange={(e) => updateField("enable_collections", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>
            <SettingsField label="Auto-Assign Cases" icon={Repeat} description="A new case goes to the billing admin with the fewest open cases">
              <select aria-label="Auto-assign cases" value={String(form.collections_auto_assign)} onChange={(e) => updateField("collections_auto_assign", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>
            <SettingsField label="Default Collection Priority" icon={Percent} description="Priority of a new case when none is chosen (blank: Normal for manual cases, High for escalated ones)">
              <select aria-label="Default collection priority" value={form.default_collection_priority} onChange={(e) => updateField("default_collection_priority", e.target.value)}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="">Standard</option>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </select>
            </SettingsField>
          </div>
        </div>

        <div className="border-t border-slate-200 pt-6">
          <h2 className="text-lg font-semibold text-slate-900 mb-4">Refund & Receipt Configuration</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <SettingsField label="Refund Policy" icon={FileText} description="Refunds against a payment are allowed only within this window after the payment date">
              <select value={form.refund_policy} onChange={(e) => updateField("refund_policy", e.target.value)}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="no_refunds">No Refunds</option>
                <option value="within_7_days">Within 7 Days</option>
                <option value="within_14_days">Within 14 Days</option>
                <option value="within_30_days">Within 30 Days</option>
                <option value="within_90_days">Within 90 Days</option>
                <option value="anytime">Anytime</option>
              </select>
            </SettingsField>

            <SettingsField label="Auto-Refund on Cancel" icon={FileText} description="Cancelling a subscription right away prepares a refund (draft, for approval) for the unused part of the paid term">
              <select aria-label="Auto-refund on cancel" value={String(form.auto_refund_on_cancel)} onChange={(e) => updateField("auto_refund_on_cancel", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>

            <SettingsField label="Enable Receipts" icon={FileText} description="Email a receipt when a payment is recorded (also needs Auto-send receipts in Billing Settings)">
              <select value={String(form.enable_receipts)} onChange={(e) => updateField("enable_receipts", e.target.value === "true")}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30">
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>

            <SettingsField label="Receipt Email Subject" icon={FileText} description="Subject line for payment receipt emails">
              <input type="text" value={form.receipt_email_subject} onChange={(e) => updateField("receipt_email_subject", e.target.value)}
                className="block w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </SettingsField>

            <SettingsField label="Payment Notes" icon={FileText} description="Shown on payment receipts and under the invoice on its public page (e.g. bank details, how to pay)">
              <textarea aria-label="Payment notes" rows={3} maxLength={1000} value={form.payment_notes} onChange={(e) => updateField("payment_notes", e.target.value)}
                className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30" />
            </SettingsField>

          </div>
        </div>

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
