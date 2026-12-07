import { useState, useEffect, useCallback } from "react";
import {
  Save, RefreshCw, AlertCircle, CreditCard, Hash, Percent, RotateCcw, Mail, Bell, Briefcase, Globe, Info, ExternalLink,
} from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsReviewBanner, needsSettingsReview } from "../../../components/billing-ui";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { settingsApi } from "../../../service/billingService";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Payment Settings: every editable setting is applied by the server. All of
// them live in BillingConfiguration.payment_extra_settings (org_settings.clean_blob
// validates the typed keys and passes the rest through, so nothing is dropped).
//   auto_generate_payment_number, default_payment_prefix, payment_number_format
//       -> payment_service.record_payment (next_formatted_code, 5-digit counter)
//   partial_payment_min_percent  -> payment_service._enforce_partial_rules (allocation)
//   refund_policy                -> refund_service._check_refund_window
//   auto_refund_on_cancel        -> subscription_proration (org_settings.auto_refund_on_cancel)
//   enable_receipts, receipt_email_subject -> payment_service.record_payment (receipt email)
//   payment_notes                -> receipt email + public invoice page (invoice_service)
//   enable_collections, collections_auto_assign, default_collection_priority
//       -> collection_service.create_case, escalation_to_collections task
// Shown read-only (one editor each, in Billing settings at /billing/settings):
//   enable_partial_payments, auto_send_receipts (Payments tab) and
//   auto_dunning, dunning_level_count, dunning_wait_days,
//   enable_escalation_to_collections, collections_wait_days (Collections tab).
// Online card payments are managed on the Stripe Connect page.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Payments", href: "/billing/payments" }, { label: "Settings" }];
const SHELL = { title: "Payment Settings", description: "How payments are numbered, refunded, receipted and chased", icon: CreditCard, crumbs: CRUMBS };

const DEFAULT_PREFIX = "PAY-";
const DEFAULT_FORMAT = "{PREFIX}{NUMBER}";
const MAX_NUMBER_LENGTH = 50; // payments.payment_number column

export const REFUND_POLICIES = [
  { value: "anytime", label: "Any time", hint: "A payment can be refunded no matter how old it is." },
  { value: "within_7_days", label: "Within 7 days", hint: "Refunds are blocked once a payment is more than 7 days old." },
  { value: "within_14_days", label: "Within 14 days", hint: "Refunds are blocked once a payment is more than 14 days old." },
  { value: "within_30_days", label: "Within 30 days", hint: "Refunds are blocked once a payment is more than 30 days old." },
  { value: "within_90_days", label: "Within 90 days", hint: "Refunds are blocked once a payment is more than 90 days old." },
  { value: "no_refunds", label: "No refunds", hint: "No refund can be created against any payment." },
];

const PRIORITIES = [
  { value: "", label: "Automatic (Normal, or High when escalated)" },
  { value: "low", label: "Low" },
  { value: "normal", label: "Normal" },
  { value: "high", label: "High" },
  { value: "urgent", label: "Urgent" },
];

const FIELDS = [
  "auto_generate_payment_number", "default_payment_prefix", "payment_number_format",
  "partial_payment_min_percent", "refund_policy", "auto_refund_on_cancel",
  "enable_receipts", "receipt_email_subject", "payment_notes",
  "enable_collections", "collections_auto_assign", "default_collection_priority",
];

// What a payment number looks like (blank prefix/format = the server defaults).
export const renderPaymentNumber = (format, prefix) =>
  (format || DEFAULT_FORMAT).replace("{PREFIX}", prefix || DEFAULT_PREFIX).replace("{NUMBER}", "00001");

export function validatePaymentSettings(f) {
  const errors = {};
  if (f.auto_generate_payment_number) {
    const prefix = f.default_payment_prefix.trim();
    const format = f.payment_number_format.trim();
    if (/\s/.test(prefix)) errors.prefix = "The prefix can't contain spaces.";
    else if (prefix.length > 20) errors.prefix = "Use at most 20 characters.";
    if (format && !format.includes("{NUMBER}")) {
      errors.format = "The format must include {NUMBER}, or every payment would get the same number.";
    } else if (renderPaymentNumber(format, prefix).length > MAX_NUMBER_LENGTH) {
      errors.format = `Generated numbers must be at most ${MAX_NUMBER_LENGTH} characters.`;
    }
  }
  const pct = Number(f.partial_payment_min_percent);
  if (f.partial_payment_min_percent === "" || !Number.isFinite(pct) || pct < 0 || pct > 99) {
    errors.minPercent = "Enter a percentage from 0 to 99.";
  }
  if (f.receipt_email_subject.length > 200) errors.subject = "Use at most 200 characters.";
  if (f.payment_notes.length > 1000) errors.notes = "Use at most 1000 characters.";
  return errors;
}

function Switch({ checked, onChange, label, onText, offText }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5">
      <span className="text-sm text-slate-700">{checked ? onText : offText}</span>
      <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
        className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${checked ? "bg-brand-600 hover:bg-brand-700" : "bg-slate-300 hover:bg-slate-400"}`}>
        <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`} />
      </button>
    </div>
  );
}

// A value edited on another settings page: shown here, changed there.
function ReadOnlyValue({ value, href, linkText, label }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
      <span className="text-sm font-semibold text-slate-800" aria-label={label}>{value}</span>
      <a href={href} className="shrink-0 text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">{linkText}</a>
    </div>
  );
}

const onOff = (v) => (v ? "On" : "Off");

export default function PaymentSettingsPage() {
  const [form, setForm] = useState(null);
  const [initial, setInitial] = useState(null);
  const [linked, setLinked] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [reviewNeeded, setReviewNeeded] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);

  const fetchSettings = useCallback(async () => {
    try {
      setLoading(true); setError(null); setSaved(false);
      const raw = await settingsApi.get();
      const s = raw?.payment_extra_settings || {};
      const values = {
        auto_generate_payment_number: s.auto_generate_payment_number !== false,
        default_payment_prefix: s.default_payment_prefix ?? "",
        payment_number_format: s.payment_number_format ?? "",
        partial_payment_min_percent: s.partial_payment_min_percent == null || s.partial_payment_min_percent === "" ? "0" : String(s.partial_payment_min_percent),
        refund_policy: REFUND_POLICIES.some((p) => p.value === s.refund_policy) ? s.refund_policy : "anytime",
        auto_refund_on_cancel: s.auto_refund_on_cancel === true,
        enable_receipts: s.enable_receipts !== false,
        receipt_email_subject: s.receipt_email_subject ?? "",
        payment_notes: s.payment_notes ?? "",
        enable_collections: s.enable_collections !== false,
        collections_auto_assign: s.collections_auto_assign === true,
        default_collection_priority: PRIORITIES.some((p) => p.value === s.default_collection_priority) ? s.default_collection_priority : "",
      };
      // Edited in Billing settings; a 0 / missing value is treated by the
      // server as the default, so the same is shown here.
      setLinked({
        enable_partial_payments: raw?.enable_partial_payments !== false,
        auto_send_receipts: raw?.auto_send_receipts !== false,
        auto_dunning: raw?.auto_dunning === true,
        dunning_level_count: raw?.dunning_level_count || 4,
        dunning_wait_days: raw?.dunning_wait_days || 3,
        enable_escalation_to_collections: raw?.enable_escalation_to_collections === true,
        collections_wait_days: raw?.collections_wait_days || 30,
      });
      setReviewNeeded(needsSettingsReview(raw?.payment_extra_settings));
      setForm(values);
      setInitial(values);
      setLoadFailed(false);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchSettings(); }, [fetchSettings]);

  const hasChanges = !!form && !!initial && FIELDS.some((k) => form[k] !== initial[k]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const errors = form ? validatePaymentSettings(form) : {};
  const invalid = Object.keys(errors).length > 0;

  const updateField = (key, value) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setSaved(false);
  };

  const handleSave = async () => {
    if (invalid) return;
    setSaving(true); setError(null); setSaved(false);
    try {
      await settingsApi.update({
        payment_extra_settings: {
          auto_generate_payment_number: form.auto_generate_payment_number,
          default_payment_prefix: form.default_payment_prefix.trim(),
          payment_number_format: form.payment_number_format.trim(),
          partial_payment_min_percent: Number(form.partial_payment_min_percent),
          refund_policy: form.refund_policy,
          auto_refund_on_cancel: form.auto_refund_on_cancel,
          enable_receipts: form.enable_receipts,
          receipt_email_subject: form.receipt_email_subject.trim(),
          payment_notes: form.payment_notes.trim(),
          enable_collections: form.enable_collections,
          collections_auto_assign: form.collections_auto_assign,
          default_collection_priority: form.default_collection_priority || null,
        },
      });
      setInitial({ ...form });
      setReviewNeeded(false);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  if (loading && !form) return <SettingsPageShell {...SHELL}><Spinner /></SettingsPageShell>;

  // A failed load must never leave an editable form of defaults that Save
  // would write over the organization's real settings.
  if (loadFailed) {
    return (
      <SettingsPageShell {...SHELL}>
        <ErrorState title="Couldn't load payment settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const autoNumber = form.auto_generate_payment_number;
  const minPct = Number(form.partial_payment_min_percent) || 0;
  const policy = REFUND_POLICIES.find((p) => p.value === form.refund_policy) || REFUND_POLICIES[0];
  const receiptsGoOut = form.enable_receipts && linked.auto_send_receipts;

  return (
    <SettingsPageShell {...SHELL}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved payment settings and discards your unsaved edits."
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
        <SettingsReviewBanner show={reviewNeeded}>
          The minimum part payment and the refund window now take effect. Your saved values are not enforced until you review this page and click Save Changes.
        </SettingsReviewBanner>

        <div className="flex items-start gap-3 rounded-2xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-sm text-sky-900">
          <Info size={18} className="mt-0.5 shrink-0 text-sky-600" />
          <p>These settings apply to payments recorded <strong>from now on</strong>. Settings marked with a link are shared with <a href="/billing/settings" className="font-medium underline">Billing settings</a> and are changed there, so there is only one place to edit each value.</p>
        </div>

        <SettingsSection icon={Hash} title="Payment numbering" description="The number given to a payment that is recorded without one.">
          <SettingRow label="Number payments automatically" hint={autoNumber
            ? "On: a payment saved without a number gets the next number from the pattern below."
            : "Off: every payment must be given a number by hand when it is recorded."}>
            <Switch checked={autoNumber} onChange={(v) => updateField("auto_generate_payment_number", v)} label="Auto-Generate Payment Numbers"
              onText="Generated when blank" offText="Always typed in" />
          </SettingRow>
          <SettingRow label="Prefix" htmlFor="pay-prefix" muted={!autoNumber}
            hint={`Put at the start of generated numbers. Include your own separator, e.g. RCPT-. Leave empty for ${DEFAULT_PREFIX}`}>
            <input id="pay-prefix" type="text" aria-label="Payment Numbering Prefix" maxLength={20} disabled={!autoNumber} placeholder={`${DEFAULT_PREFIX} (default)`}
              value={form.default_payment_prefix} onChange={(e) => updateField("default_payment_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={settingControlCls(errors.prefix)} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Format" htmlFor="pay-format" muted={!autoNumber}
            hint={<>Use <code className="font-mono">{"{PREFIX}"}</code> and <code className="font-mono">{"{NUMBER}"}</code> (a 5-digit counter that never resets). Leave empty for <code className="font-mono">{DEFAULT_FORMAT}</code>.</>}>
            <input id="pay-format" type="text" aria-label="Payment Numbering Format" disabled={!autoNumber} placeholder={`${DEFAULT_FORMAT} (default)`}
              value={form.payment_number_format} onChange={(e) => updateField("payment_number_format", e.target.value)}
              aria-invalid={errors.format ? "true" : undefined} className={`font-mono ${settingControlCls(errors.format)}`} />
            <FieldError>{errors.format}</FieldError>
            {autoNumber && !errors.format && !errors.prefix && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Next numbers look like
                <span data-testid="payment-number-preview" className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">
                  {renderPaymentNumber(form.payment_number_format.trim(), form.default_payment_prefix.trim())}
                </span>
              </p>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Percent} title="Partial payments" description="Whether a payment can pay off only part of an invoice.">
          <SettingRow label="Accept partial payments"
            hint="When off, a payment applied to an invoice must clear its whole balance. Online card payments are always applied. Changed on the Payments tab of Billing settings.">
            <ReadOnlyValue label="Partial payments" value={linked.enable_partial_payments ? "Accepted" : "Not accepted"} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
          <SettingRow label="Minimum part payment" htmlFor="pay-min-pct" muted={!linked.enable_partial_payments}
            hint={!linked.enable_partial_payments
              ? "Not used while partial payments are not accepted."
              : minPct > 0
                ? `A part payment must be at least ${minPct}% of the invoice total. A payment that clears the balance is always accepted.`
                : "0 means a part payment of any amount is accepted."}>
            <div className="relative">
              <input id="pay-min-pct" aria-label="Partial Payment Min %" type="number" min="0" max="99" step="1" inputMode="decimal"
                value={form.partial_payment_min_percent} onChange={(e) => updateField("partial_payment_min_percent", e.target.value)}
                aria-invalid={errors.minPercent ? "true" : undefined} className={`pr-10 ${settingControlCls(errors.minPercent)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">%</span>
            </div>
            <FieldError>{errors.minPercent}</FieldError>
            {!errors.minPercent && minPct > 0 && linked.enable_partial_payments && (
              <div className="mt-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-100">
                Example: on a 1,000.00 invoice the smallest part payment is{" "}
                <span className="font-semibold text-slate-900">{(1000 * minPct / 100).toFixed(2)}</span>
              </div>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={RotateCcw} title="Refunds" description="When money can be given back to a customer.">
          <SettingRow label="Refund window" htmlFor="pay-refund-policy" hint={policy.hint}>
            <select id="pay-refund-policy" aria-label="Refund Policy" value={form.refund_policy}
              onChange={(e) => updateField("refund_policy", e.target.value)} className={settingControlCls(false)}>
              {REFUND_POLICIES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
          </SettingRow>
          <SettingRow label="Refund when a subscription is cancelled" hint={form.auto_refund_on_cancel
            ? "On: cancelling a subscription immediately prepares a draft refund for the unused part of the paid term. It still needs approval before money is returned."
            : "Off: cancelling a subscription never creates a refund by itself."}>
            <Switch checked={form.auto_refund_on_cancel} onChange={(v) => updateField("auto_refund_on_cancel", v)} label="Auto-refund on cancel"
              onText="Draft refund prepared" offText="No automatic refund" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Mail} title="Receipts" description="The email a customer gets when a payment is recorded.">
          <SettingRow label="Email receipts" hint={!linked.auto_send_receipts
            ? "Receipts are switched off in Billing settings, so none are sent whatever you choose here."
            : form.enable_receipts
              ? "On: the customer is emailed a receipt when a payment is recorded (if they have an email address and the Payment Success notification is on)."
              : "Off: no receipt emails are sent for payments."}>
            <Switch checked={form.enable_receipts} onChange={(v) => updateField("enable_receipts", v)} label="Enable Receipts"
              onText="Send receipts" offText="Don't send" />
          </SettingRow>
          <SettingRow label="Automatic receipts (Billing settings)" hint="The organization-wide switch for receipt emails, on the Payments tab of Billing settings. Both switches must be on for receipts to go out.">
            <ReadOnlyValue label="Automatic receipts" value={onOff(linked.auto_send_receipts)} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
          <SettingRow label="Email subject" htmlFor="pay-subject" muted={!receiptsGoOut}
            hint="The subject line of receipt emails. Leave empty for “Payment received by” followed by your company name.">
            <input id="pay-subject" type="text" aria-label="Receipt Email Subject" maxLength={200} placeholder="Payment received by <your company>"
              value={form.receipt_email_subject} onChange={(e) => updateField("receipt_email_subject", e.target.value)}
              aria-invalid={errors.subject ? "true" : undefined} className={settingControlCls(errors.subject)} />
            <FieldError>{errors.subject}</FieldError>
          </SettingRow>
          <SettingRow label="Payment instructions" htmlFor="pay-notes"
            hint="Printed on receipts and under the invoice on its public payment page, e.g. bank details or how to pay. Leave empty to show nothing.">
            <textarea id="pay-notes" aria-label="Payment notes" rows={4} maxLength={1000} placeholder="e.g. Bank transfer: IBAN GB00 0000 0000 0000, reference your invoice number"
              value={form.payment_notes} onChange={(e) => updateField("payment_notes", e.target.value)}
              aria-invalid={errors.notes ? "true" : undefined} className={settingControlCls(errors.notes)} />
            <FieldError>{errors.notes}</FieldError>
            <p className="mt-1 text-right text-xs text-slate-400">{form.payment_notes.length}/1000</p>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Bell} title="Dunning and escalation" description="Automatic reminders for overdue invoices. Set on the Collections tab of Billing settings; the reminder wording is on the Dunning Levels page."
          aside={<a href="/billing/settings" className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-hover hover:underline">Change <ExternalLink size={12} /></a>}>
          <SettingRow label="Automatic dunning" hint="When on, a daily job sends reminders for overdue invoices.">
            <ReadOnlyValue label="Automatic dunning" value={onOff(linked.auto_dunning)} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
          <SettingRow label="Reminder levels" hint="How many reminder levels are used. The last one is the final notice.">
            <ReadOnlyValue label="Reminder levels" value={`${linked.dunning_level_count} levels`} href="/billing/dunning/levels" linkText="View levels" />
          </SettingRow>
          <SettingRow label="Start reminders after" hint="An invoice must be this many days overdue before reminders start for it.">
            <ReadOnlyValue label="Start reminders after" value={`${linked.dunning_wait_days} days overdue`} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
          <SettingRow label="Escalate to collections" hint="An invoice still unpaid after this many days overdue gets a collections case opened for it.">
            <ReadOnlyValue label="Escalate to collections"
              value={linked.enable_escalation_to_collections ? `After ${linked.collections_wait_days} days overdue` : "Off"}
              href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Briefcase} title="Collections cases" description="Cases your team works to recover unpaid invoices.">
          <SettingRow label="Allow collections cases" hint={form.enable_collections
            ? "On: cases can be opened by hand and by escalation from dunning."
            : "Off: no collections case can be opened, by hand or by escalation."}>
            <Switch checked={form.enable_collections} onChange={(v) => updateField("enable_collections", v)} label="Enable collections"
              onText="Cases allowed" offText="Turned off" />
          </SettingRow>
          <SettingRow label="Assign new cases automatically" muted={!form.enable_collections} hint={form.collections_auto_assign
            ? "On: a new case without an owner goes to the billing admin with the fewest open cases."
            : "Off: new cases stay unassigned until someone picks them up."}>
            <Switch checked={form.collections_auto_assign} onChange={(v) => updateField("collections_auto_assign", v)} label="Auto-assign cases"
              onText="Assigned automatically" offText="Left unassigned" />
          </SettingRow>
          <SettingRow label="Default priority" htmlFor="pay-priority" muted={!form.enable_collections}
            hint="Priority of a new case when none is chosen. Automatic uses Normal for cases opened by hand and High for escalated ones.">
            <select id="pay-priority" aria-label="Default collection priority" value={form.default_collection_priority}
              onChange={(e) => updateField("default_collection_priority", e.target.value)} className={settingControlCls(false)}>
              {PRIORITIES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Globe} title="Online card payments" description="Let customers pay invoices online by card.">
          <SettingRow label="Stripe account" hint="Connect your Stripe account to take card payments on the public invoice page. The Stripe Connect page shows whether online payments are available and connected.">
            <a href="/billing/payments/stripe-connect"
              className="inline-flex w-full items-center justify-between gap-2 rounded-xl border border-slate-300 px-3 py-2.5 text-sm font-medium text-slate-700 transition-colors hover:border-slate-400 hover:bg-slate-50">
              Open Stripe Connect <ExternalLink size={14} className="text-slate-400" />
            </a>
          </SettingRow>
        </SettingsSection>
      </div>

      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <button onClick={handleRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={handleSave} disabled={(!hasChanges && !reviewNeeded) || saving || invalid} title={invalid ? "Fix the highlighted fields first" : undefined}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-700 disabled:opacity-50">
          {saving ? <div className="h-4 w-4 animate-spin rounded-full border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
