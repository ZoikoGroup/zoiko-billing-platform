import { useState, useEffect, useCallback } from "react";
import { Save, AlertCircle, RefreshCw, Repeat, Hash, CalendarClock, RotateCcw, ShieldCheck, Info } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard, SettingsReviewBanner, needsSettingsReview } from "../../../components/billing-ui";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import { settingsApi } from "../../../service/billingService";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Subscription Settings: every setting here is applied by the server (subscription_service.py),
// saved in BillingConfiguration.subscription_extra_settings and validated by org_settings.clean_blob.
//   auto_generate_subscription_number, default_subscription_prefix, subscription_number_format
//       -> number of a new subscription created without one (_apply_subscription_settings)
//   default_billing_period -> a new subscription plan created without a period (create_plan;
//       the New plan form is prefilled with it)
//   enable_trials, default_trial_days -> trial of a new subscription (plan trial wins)
//   enable_auto_renewal -> billing job expires a billed subscription instead of renewing
//   default_cancellation_policy -> cancel_subscription when no choice is made
//   prorate_on_change / prorate_on_cancel -> draft adjustment invoice / credit note
//   billing_cycle_alignment -> term dates (_compute_next_billing_date)
//   require_payment_method, default_terms_and_conditions -> new subscriptions
// The overdue grace period is the configuration's own column, edited under Billing settings ->
// Collections; it is shown here for reference instead of being a second editor for it.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Subscriptions", href: "/billing/subscriptions" }, { label: "Settings" }];

const PERIOD_OPTIONS = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "semi_annual", label: "Every 6 months" },
  { value: "annual", label: "Annual" },
];

const DEFAULTS = {
  auto_generate_subscription_number: true,
  default_subscription_prefix: "SUB-",
  subscription_number_format: "{PREFIX}{NUMBER}",
  default_billing_period: "monthly",
  enable_trials: true,
  default_trial_days: "0",
  enable_auto_renewal: true,
  default_cancellation_policy: "immediate",
  prorate_on_change: false,
  prorate_on_cancel: false,
  billing_cycle_alignment: "anniversary",
  require_payment_method: false,
  default_terms_and_conditions: "",
};

export function validateSubscriptionSettings(s) {
  const errors = {};
  if (s.default_subscription_prefix.trim().length > 20) errors.prefix = "Use at most 20 characters.";
  const fmt = s.subscription_number_format.trim();
  if (fmt && !fmt.includes("{NUMBER}")) errors.format = "The format must contain {NUMBER}, or every subscription would get the same number.";
  else if (numberPreview(s).length > 50) errors.format = "Numbers can be at most 50 characters long.";
  if (s.enable_trials) {
    const days = Number(s.default_trial_days);
    if (s.default_trial_days === "" || !Number.isInteger(days) || days < 0 || days > 365) errors.trial = "Enter a whole number of days from 0 to 365.";
  }
  if (s.default_terms_and_conditions.length > 5000) errors.terms = "Use at most 5000 characters.";
  return errors;
}

// The server numbers subscriptions with a 5-digit counter (document_sequence.next_formatted_code).
export function numberPreview(s, n = 1) {
  const prefix = s.default_subscription_prefix.trim() || "SUB-";
  const fmt = s.subscription_number_format.trim() || "{PREFIX}{NUMBER}";
  return fmt.replace("{PREFIX}", prefix).replace("{NUMBER}", String(n).padStart(5, "0"));
}

// First invoice date for a subscription starting 1 March 2026 with this many trial days.
export function firstBillExample(days) {
  const d = new Date(Date.UTC(2026, 2, 1 + (Number(days) || 0)));
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });
}

const bool = (v) => v === true || v === "true";

function YesNo({ id, label, value, onChange, yes = "On", no = "Off", disabled }) {
  return (
    <select id={id} aria-label={label} value={String(value)} disabled={disabled}
      onChange={(e) => onChange(e.target.value === "true")} className={settingControlCls(false)}>
      <option value="true">{yes}</option>
      <option value="false">{no}</option>
    </select>
  );
}

function Example({ children }) {
  return <div className="mt-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-100">{children}</div>;
}

function ReadOnly({ value, href, linkLabel }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
      <span className="text-sm font-semibold text-slate-800">{value}</span>
      <a href={href} className="text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">{linkLabel}</a>
    </div>
  );
}

export default function SubscriptionSettingsPage() {
  const [form, setForm] = useState({ ...DEFAULTS });
  const [initial, setInitial] = useState({ ...DEFAULTS });
  const [graceDays, setGraceDays] = useState(0);
  const [planTrialDays, setPlanTrialDays] = useState(0);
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
      const s = raw?.subscription_extra_settings || {};
      const values = {
        auto_generate_subscription_number: s.auto_generate_subscription_number == null ? true : bool(s.auto_generate_subscription_number),
        default_subscription_prefix: s.default_subscription_prefix ?? DEFAULTS.default_subscription_prefix,
        subscription_number_format: s.subscription_number_format || DEFAULTS.subscription_number_format,
        default_billing_period: PERIOD_OPTIONS.some((o) => o.value === s.default_billing_period) ? s.default_billing_period : "monthly",
        enable_trials: s.enable_trials == null ? true : bool(s.enable_trials),
        default_trial_days: String(s.default_trial_days ?? "0"),
        enable_auto_renewal: s.enable_auto_renewal == null ? true : bool(s.enable_auto_renewal),
        // "notice_period" was offered once but never defined; it behaves as immediate.
        default_cancellation_policy: s.default_cancellation_policy === "end_of_period" ? "end_of_period" : "immediate",
        prorate_on_change: bool(s.prorate_on_change),
        prorate_on_cancel: bool(s.prorate_on_cancel),
        billing_cycle_alignment: s.billing_cycle_alignment === "calendar_month" ? "calendar_month" : "anniversary",
        // Off unless chosen: when on, a subscription cannot be created for a customer with no payment method.
        require_payment_method: bool(s.require_payment_method),
        default_terms_and_conditions: s.default_terms_and_conditions || "",
      };
      setGraceDays(Number(raw?.grace_period_days) || 0);
      setPlanTrialDays(Number(raw?.default_trial_days) || 0);
      setReviewNeeded(needsSettingsReview(raw?.subscription_extra_settings));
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

  const hasChanges = Object.keys(DEFAULTS).some((key) => form[key] !== initial[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const errors = validateSubscriptionSettings(form);
  const invalid = Object.keys(errors).length > 0;

  const handleSave = async () => {
    if (invalid) return;
    setSaving(true); setError(null); setSaved(false);
    try {
      const trial = parseInt(form.default_trial_days, 10);
      await settingsApi.update({
        subscription_extra_settings: {
          ...form,
          default_subscription_prefix: form.default_subscription_prefix.trim(),
          subscription_number_format: form.subscription_number_format.trim(),
          default_trial_days: Number.isInteger(trial) && trial >= 0 && trial <= 365 ? trial : 0,
          default_terms_and_conditions: form.default_terms_and_conditions.trim(),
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

  const set = (key, value) => { setForm((prev) => ({ ...prev, [key]: value })); setSaved(false); };

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => { if (hasChanges) setConfirmRefresh(true); else fetchSettings(); };

  const shellProps = { title: "Subscription Settings", description: "Numbering, trials, renewals and cancellations for subscriptions", icon: Repeat, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><Spinner /></SettingsPageShell>;

  // A failed load must never leave an editable form of defaults that Save would write over the
  // saved subscription settings.
  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load subscription settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const trialDays = Number(form.default_trial_days) || 0;
  const calendar = form.billing_cycle_alignment === "calendar_month";
  const endOfPeriod = form.default_cancellation_policy === "end_of_period";

  return (
    <SettingsPageShell {...shellProps}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved subscription settings and discards your unsaved edits."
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
          "Require a payment method" now blocks new subscriptions for customers without a payment method. Your saved value is not enforced until you review this page and click Save Changes.
        </SettingsReviewBanner>

        <div className="flex items-start gap-3 rounded-2xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-sm text-sky-900">
          <Info size={18} className="mt-0.5 shrink-0 text-sky-600" />
          <p>These settings apply to <strong>new</strong> subscriptions and plans, and to renewals, plan changes and cancellations from now on. Existing subscriptions keep the numbers, trials and terms they already have.</p>
        </div>

        <SettingsSection icon={Hash} title="Subscription numbering" description="How a new subscription is numbered when you leave the number blank.">
          <SettingRow label="Automatic numbering" htmlFor="sub-auto"
            hint={form.auto_generate_subscription_number ? "A number is assigned automatically when you leave it blank." : "Every new subscription must be given a number by hand."}>
            <YesNo id="sub-auto" label="Automatic numbering" value={form.auto_generate_subscription_number} yes="On" no="Off — enter numbers by hand"
              onChange={(v) => set("auto_generate_subscription_number", v)} />
          </SettingRow>
          <SettingRow label="Prefix" htmlFor="sub-prefix" muted={!form.auto_generate_subscription_number}
            hint="Text at the start of each number, e.g. SUB- or MEM-. Leave empty for SUB-.">
            <input id="sub-prefix" aria-label="Subscription number prefix" type="text" maxLength={30} placeholder="SUB-"
              value={form.default_subscription_prefix} onChange={(e) => set("default_subscription_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={settingControlCls(errors.prefix)} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Number format" htmlFor="sub-format" muted={!form.auto_generate_subscription_number}
            hint={<>Use <code className="rounded bg-slate-100 px-1 text-slate-700">{"{PREFIX}"}</code> for the prefix and <code className="rounded bg-slate-100 px-1 text-slate-700">{"{NUMBER}"}</code> for the running number (5 digits). Leave empty for {"{PREFIX}{NUMBER}"}.</>}>
            <input id="sub-format" aria-label="Subscription number format" type="text" placeholder="{PREFIX}{NUMBER}"
              value={form.subscription_number_format} onChange={(e) => set("subscription_number_format", e.target.value)}
              aria-invalid={errors.format ? "true" : undefined} className={`font-mono ${settingControlCls(errors.format)}`} />
            <FieldError>{errors.format}</FieldError>
            {!errors.format && !errors.prefix && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Next numbers look like
                <span data-testid="number-preview" className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{numberPreview(form)}</span>
                <span className="font-mono text-slate-600">{numberPreview(form, 2)}</span>
              </p>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={CalendarClock} title="Plans and free trials" description="Defaults for new subscription plans and the trial a new subscription starts with.">
          <SettingRow label="Default billing period" htmlFor="sub-period"
            hint="The billing period filled in when you create a new subscription plan. Each plan can still choose its own.">
            <select id="sub-period" aria-label="Default billing period" value={form.default_billing_period}
              onChange={(e) => set("default_billing_period", e.target.value)} className={settingControlCls(false)}>
              {PERIOD_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </SettingRow>
          <SettingRow label="Free trials" htmlFor="sub-trials"
            hint={form.enable_trials ? "New subscriptions start with their plan's trial. The first invoice is issued when the trial ends." : "New subscriptions never get a trial, even if the plan has one, and are billed from the start date."}>
            <YesNo id="sub-trials" label="Enable Trials" value={form.enable_trials} yes="Allow trials" no="No trials"
              onChange={(v) => set("enable_trials", v)} />
          </SettingRow>
          <SettingRow label="Trial for plans without one" htmlFor="sub-trial-days" muted={!form.enable_trials}
            hint={<>Used only when the plan's own trial is 0 days. A plan's trial always wins. 0 means no trial. New plans start with the trial set in <a href="/billing/pricing/settings" className="font-medium text-brand-600 hover:underline">Pricing settings</a> (currently {planTrialDays} days).</>}>
            <div className="relative">
              <input id="sub-trial-days" aria-label="Default trial days" type="number" min="0" max="365" step="1" inputMode="numeric"
                disabled={!form.enable_trials} value={form.default_trial_days} onChange={(e) => set("default_trial_days", e.target.value)}
                aria-invalid={errors.trial ? "true" : undefined} className={`pr-14 ${settingControlCls(errors.trial)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">days</span>
            </div>
            <FieldError>{errors.trial}</FieldError>
            {form.enable_trials && !errors.trial && (
              <Example>A subscription starting on 1 March on a plan with no trial is first billed on{" "}
                <span className="font-semibold text-slate-900">{firstBillExample(trialDays)}</span>.</Example>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={RotateCcw} title="Renewals, changes and cancellations" description="What happens at the end of each term, when a plan changes and when a subscription is cancelled.">
          <SettingRow label="Auto-renewal" htmlFor="sub-renew"
            hint={form.enable_auto_renewal ? "Subscriptions renew and are invoiced for the next term automatically." : "A subscription expires at the end of the term it was billed for instead of renewing."}>
            <YesNo id="sub-renew" label="Enable Auto-Renewal" value={form.enable_auto_renewal} yes="Renew automatically" no="Expire at end of term"
              onChange={(v) => set("enable_auto_renewal", v)} />
          </SettingRow>
          <SettingRow label="Billing cycle alignment" htmlFor="sub-align"
            hint="When each billing term starts.">
            <select id="sub-align" aria-label="Billing cycle alignment" value={form.billing_cycle_alignment}
              onChange={(e) => set("billing_cycle_alignment", e.target.value)} className={settingControlCls(false)}>
              <option value="anniversary">Anniversary (start day)</option>
              <option value="calendar_month">Calendar month (1st)</option>
            </select>
            <Example>
              Started on 15 March (monthly):{" "}
              <span className="font-semibold text-slate-900">{calendar ? "15–31 March, then 1 April onward" : "15 March – 14 April, then 15 April onward"}</span>
              <span className="text-slate-400">{calendar ? " (the short first term is billed for the days it covers)" : ""}</span>
            </Example>
          </SettingRow>
          <SettingRow label="Prorate plan changes" htmlFor="sub-prorate-change"
            hint="On: switching plan mid-term charges the new plan for the rest of the term and credits the unused old plan, as a draft adjustment invoice or credit note. Off: the new price starts at the next term.">
            <YesNo id="sub-prorate-change" label="Prorate on plan change" value={form.prorate_on_change}
              onChange={(v) => set("prorate_on_change", v)} />
          </SettingRow>
          <SettingRow label="Default cancellation" htmlFor="sub-cancel"
            hint="Used when a subscription is cancelled without choosing when.">
            <select id="sub-cancel" aria-label="Default Cancellation Policy" value={form.default_cancellation_policy}
              onChange={(e) => set("default_cancellation_policy", e.target.value)} className={settingControlCls(false)}>
              <option value="immediate">Cancel immediately</option>
              <option value="end_of_period">Cancel at end of current term</option>
            </select>
            <Example>{endOfPeriod ? "The customer keeps the term they paid for; the subscription cancels when it ends and is not invoiced again." : "The subscription stops right away and is not invoiced again."}</Example>
          </SettingRow>
          <SettingRow label="Credit unused time on cancel" htmlFor="sub-prorate-cancel"
            hint="On: cancelling immediately prepares a draft credit note for the unused part of the term already billed. Off: no credit is given.">
            <YesNo id="sub-prorate-cancel" label="Prorate on cancel" value={form.prorate_on_cancel}
              onChange={(v) => set("prorate_on_cancel", v)} />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={ShieldCheck} title="New subscription requirements" description="Checks and text applied when a subscription is created.">
          <SettingRow label="Require a payment method" htmlFor="sub-require-pm"
            hint="On: a subscription can't be created for a customer with no saved payment method.">
            <YesNo id="sub-require-pm" label="Require Payment Method" value={form.require_payment_method} yes="Required" no="Not required"
              onChange={(v) => set("require_payment_method", v)} />
          </SettingRow>
          <SettingRow label="Default terms" htmlFor="sub-terms"
            hint="Copied into the notes of a new subscription when its notes are left empty. Leave empty to add nothing.">
            <textarea id="sub-terms" aria-label="Default terms and conditions" rows={4} placeholder="e.g. Cancel any time before your next renewal."
              value={form.default_terms_and_conditions} onChange={(e) => set("default_terms_and_conditions", e.target.value)}
              aria-invalid={errors.terms ? "true" : undefined} className={settingControlCls(errors.terms)} />
            <FieldError>{errors.terms}</FieldError>
          </SettingRow>
          <SettingRow label="Overdue grace period"
            hint="Days an overdue invoice is tolerated before the customer's subscriptions are marked past due. Set with the other collection rules.">
            <ReadOnly value={`${graceDays} ${graceDays === 1 ? "day" : "days"}`} href="/billing/settings" linkLabel="Change in billing settings" />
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
