import FullLabelSelect from "../../../components/FullLabelSelect";
import { useRef, useState, useEffect } from "react";
import { Save, RefreshCw, AlertCircle, FileText, Hash, FilePlus2, ShieldCheck, Info, Image } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { ErrorState, Spinner } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { settingsApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { useTerminology } from "../utils/TerminologyContext";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Quotation Settings: every setting here is applied by the server.
//   quote_prefix / quote_number_format / quote_sequence_reset -> QuoteService._generate_quote_number
//   quote_terms_and_conditions, default_validity_days        -> QuoteService.create_quote (blank fields)
//   default_currency                                          -> create_quote (after the customer's own currency)
//   require_customer_acceptance                               -> convert_to_invoice
//   discount_approval_threshold                               -> sending a quote with a larger discount
//   expiry_reminder_days                                      -> tasks/quote_expiry_reminder
//   version_history                                           -> draft edits keep earlier versions
// The logo is the organization's (invoice logo first, else the company logo),
// edited in Billing settings, so it is shown here for reference only. The old
// "Quotation logo" field wrote the organization-wide logo under a quote label.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Quotations", href: "/billing/quotations" }, { label: "Settings" }];

export const NUMBER_FORMATS = [
  { value: "PREFIX-{SEQ}", label: "Prefix + number" },
  { value: "PREFIX-{YYYY}-{SEQ}", label: "Prefix + year + number" },
  { value: "PREFIX-{YYYYMM}-{SEQ}", label: "Prefix + year/month + number" },
  { value: "PREFIX-{YYYY}-{MM}-{SEQ}", label: "Prefix + year + month + number" },
  { value: "PREFIX-{MM}-{YYYY}-{SEQ}", label: "Prefix + month + year + number" },
];

const RESET_OPTIONS = [
  { value: "never", label: "Never", hint: "Numbers keep counting up forever." },
  { value: "monthly", label: "Every month", hint: "Numbering starts again at 00001 on the 1st of each month." },
  { value: "quarterly", label: "Every quarter", hint: "Numbering starts again at 00001 each quarter." },
  { value: "annually", label: "Every year", hint: "Numbering starts again at 00001 on 1 January." },
];

// Same rendering as the server (services/base.py): the prefix is used as typed.
export function renderQuoteNumber(format, prefix, now = new Date(), seq = 1) {
  const y = String(now.getFullYear());
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const n = String(seq).padStart(5, "0");
  const p = prefix || "";
  switch (format) {
    case "PREFIX-{SEQ}": return `${p}${n}`;
    case "PREFIX-{YYYYMM}-{SEQ}": return `${p}${y}${m}-${n}`;
    case "PREFIX-{YYYY}-{MM}-{SEQ}": return `${p}${y}-${m}-${n}`;
    case "PREFIX-{MM}-{YYYY}-{SEQ}": return `${p}${m}-${y}-${n}`;
    default: return `${p}${y}-${n}`;
  }
}

const isWhole = (v) => /^\d+$/.test(String(v).trim());

export function validateQuotationSettings(f) {
  const e = {};
  const prefix = f.quote_prefix ?? "";
  if (!prefix.trim()) e.prefix = "Enter a prefix, for example QOT-.";
  else if (/\s/.test(prefix)) e.prefix = "The prefix can't contain spaces.";
  else if (prefix.length > 20) e.prefix = "Keep the prefix to 20 characters or fewer.";
  const x = f.quotation_extra_settings || {};
  if (x.default_validity_days !== "" && (!isWhole(x.default_validity_days) || +x.default_validity_days < 1 || +x.default_validity_days > 365)) {
    e.validity = "Enter a whole number of days from 1 to 365, or leave it empty for 30.";
  }
  if (x.discount_approval_threshold !== "") {
    const t = Number(x.discount_approval_threshold);
    if (!Number.isFinite(t) || t < 0 || t > 100) e.threshold = "Enter a percentage from 0 to 100, or leave it empty to turn approval off.";
  }
  if (x.expiry_reminder_days !== "" && (!isWhole(x.expiry_reminder_days) || +x.expiry_reminder_days < 1 || +x.expiry_reminder_days > 90)) {
    e.reminder = "Enter a whole number of days from 1 to 90, or leave it empty to send no reminder.";
  }
  return e;
}

const EMPTY_EXTRA = {
  default_currency: "", version_history: false, require_customer_acceptance: true,
  discount_approval_threshold: "", expiry_reminder_days: "", default_validity_days: "",
};

const blank = (v) => (v === null || v === undefined ? "" : v);

export default function QuotationSettingsPage() {
  const { singular } = useTerminology();
  const customerWord = (singular || "Customer").toLowerCase();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);
  const [orgInfo, setOrgInfo] = useState({ currency: "", logo: "" });

  const [form, setForm] = useState({
    quote_prefix: "QOT-", quote_number_format: "PREFIX-{YYYY}-{SEQ}", quote_sequence_reset: "annually",
    default_terms_and_conditions: "", quotation_extra_settings: { ...EMPTY_EXTRA },
  });
  const [original, setOriginal] = useState(form);
  // quotation_extra_settings is shared JSON: saves merge into what was loaded.
  const loadedExtraRef = useRef({});

  const hasChanges = JSON.stringify(form) !== JSON.stringify(original);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const errors = validateQuotationSettings(form);
  const invalid = Object.keys(errors).length > 0;

  useEffect(() => { fetchSettings(); }, []);

  async function fetchSettings() {
    try {
      setLoading(true); setError(null); setSaved(false);
      const s = (await settingsApi.get()) || {};
      const x = s.quotation_extra_settings || {};
      const values = {
        // BillingConfiguration's real fields are quote_prefix / quote_terms_and_conditions.
        quote_prefix: s.quote_prefix || "QOT-",
        quote_number_format: s.quote_number_format || "PREFIX-{YYYY}-{SEQ}",
        quote_sequence_reset: s.quote_sequence_reset || "annually",
        default_terms_and_conditions: s.quote_terms_and_conditions || "",
        quotation_extra_settings: {
          default_currency: x.default_currency ?? "",
          version_history: x.version_history === true,
          require_customer_acceptance: x.require_customer_acceptance !== false,
          discount_approval_threshold: String(blank(x.discount_approval_threshold)) === "" ? "" : x.discount_approval_threshold,
          expiry_reminder_days: String(blank(x.expiry_reminder_days)) === "" ? "" : x.expiry_reminder_days,
          default_validity_days: String(blank(x.default_validity_days)) === "" ? "" : x.default_validity_days,
        },
      };
      loadedExtraRef.current = x;
      setOrgInfo({ currency: s.default_currency || s.base_currency || "", logo: s.invoice_logo_url || s.logo_url || "" });
      setForm(values);
      setOriginal(values);
      setLoadFailed(false);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
      setLoadFailed(true);
    } finally { setLoading(false); }
  }

  const numOrNull = (v) => (v === "" || v === null || v === undefined ? null : Number(v));

  async function saveSettings() {
    if (!hasChanges || saving || invalid) return;
    try {
      setSaving(true); setError(null);
      const x = form.quotation_extra_settings;
      await settingsApi.update({
        quote_prefix: form.quote_prefix.trim(),
        quote_number_format: form.quote_number_format,
        quote_sequence_reset: form.quote_sequence_reset,
        // Cleared terms are sent as null (the API applies explicit nulls).
        quote_terms_and_conditions: form.default_terms_and_conditions?.trim() ? form.default_terms_and_conditions : null,
        quotation_extra_settings: {
          ...loadedExtraRef.current,
          default_currency: x.default_currency || null,
          version_history: x.version_history === true,
          default_validity_days: numOrNull(x.default_validity_days),
          require_customer_acceptance: x.require_customer_acceptance,
          discount_approval_threshold: numOrNull(x.discount_approval_threshold),
          expiry_reminder_days: numOrNull(x.expiry_reminder_days),
        },
      });
      setOriginal(form);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally { setSaving(false); }
  }

  const updateField = (key, value) => { setForm((f) => ({ ...f, [key]: value })); setSaved(false); };
  const updatePref = (key, value) => {
    setForm((f) => ({ ...f, quotation_extra_settings: { ...f.quotation_extra_settings, [key]: value } }));
    setSaved(false);
  };

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  function handleRefresh() {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  }

  const shellProps = { title: "Quotation Settings", description: "Numbering, defaults and approval rules for quotations", icon: FileText, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><Spinner /></SettingsPageShell>;

  // Never render an editable form built from hard-coded defaults: Save would
  // write those defaults over the organization's real settings.
  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load quotation settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const x = form.quotation_extra_settings;
  const reset = RESET_OPTIONS.find((o) => o.value === form.quote_sequence_reset);
  const validity = x.default_validity_days === "" ? 30 : Number(x.default_validity_days);
  const preview = renderQuoteNumber(form.quote_number_format, form.quote_prefix);

  return (
    <SettingsPageShell {...shellProps}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved quotation settings and discards your unsaved edits."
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
          <p>Defaults fill in a <strong>new</strong> quotation only where you leave a field blank; existing quotations don't change. Numbering and approval rules apply from the next quotation you create or send.</p>
        </div>

        <SettingsSection icon={Hash} title="Quotation numbering" description="How the number of a new quotation is built. A number you type yourself always wins."
          aside={(
            <span className="hidden shrink-0 items-center gap-2 rounded-xl bg-white px-3 py-1.5 text-xs text-slate-500 ring-1 ring-slate-200 sm:inline-flex">
              Next number <span className="font-mono text-[13px] font-semibold text-slate-900">{errors.prefix ? "—" : preview}</span>
            </span>
          )}>
          <SettingRow label="Prefix" htmlFor="qs-prefix" hint="Text at the start of every quotation number, for example QOT- or QT/.">
            <input id="qs-prefix" type="text" aria-label="Quote number prefix" maxLength={20} value={form.quote_prefix}
              onChange={(e) => updateField("quote_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={`font-mono ${settingControlCls(errors.prefix)}`} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Number format" htmlFor="qs-format" hint="What follows the prefix. Dated formats make it easy to see when a quotation was raised.">
            <FullLabelSelect id="qs-format" aria-label="Quote number format" value={form.quote_number_format}
              onChange={(e) => updateField("quote_number_format", e.target.value)} className={settingControlCls(false)}>
              {NUMBER_FORMATS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
            {!errors.prefix && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Your next quotation will be
                <span className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{preview}</span>
              </p>
            )}
          </SettingRow>
          <SettingRow label="Restart numbering" htmlFor="qs-reset" hint={reset?.hint}>
            <FullLabelSelect id="qs-reset" aria-label="Quote sequence reset" value={form.quote_sequence_reset}
              onChange={(e) => updateField("quote_sequence_reset", e.target.value)} className={settingControlCls(false)}>
              {RESET_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={FilePlus2} title="New quotation defaults" description="Filled in when a quotation is created without these values.">
          <SettingRow label="Valid for" htmlFor="qs-validity"
            hint={`New quotations expire ${validity || 30} day${validity === 1 ? "" : "s"} after they're created unless you pick a date. Leave empty for the standard 30.`}>
            <div className="relative">
              <input id="qs-validity" type="number" min="1" max="365" step="1" inputMode="numeric" placeholder="30 (standard)"
                aria-label="Default validity days" value={x.default_validity_days}
                onChange={(e) => updatePref("default_validity_days", e.target.value)}
                aria-invalid={errors.validity ? "true" : undefined} className={`pr-14 ${settingControlCls(errors.validity)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">days</span>
            </div>
            <FieldError>{errors.validity}</FieldError>
          </SettingRow>
          <SettingRow label="Currency" htmlFor="qs-currency"
            hint={`Used when the ${customerWord} has no currency of their own. "Organization currency" follows your billing settings${orgInfo.currency ? ` (${orgInfo.currency})` : ""}.`}>
            <FullLabelSelect id="qs-currency" aria-label="Default quotation currency" value={x.default_currency}
              onChange={(e) => updatePref("default_currency", e.target.value)} className={settingControlCls(false)}>
              <option value="">Organization currency{orgInfo.currency ? ` (${orgInfo.currency})` : ""}</option>
              {getCurrencySelectOptions().map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Terms & conditions" htmlFor="qs-terms"
            hint="Printed on a new quotation when you don't write terms for it. You can still edit them on each quotation.">
            <textarea id="qs-terms" aria-label="Default terms and conditions" rows={5}
              value={form.default_terms_and_conditions} onChange={(e) => updateField("default_terms_and_conditions", e.target.value)}
              placeholder="e.g. Prices valid for 30 days. 50% advance on acceptance, balance on delivery."
              className={`resize-y ${settingControlCls(false)}`} />
            <p className="mt-1 text-right text-[11px] text-slate-400">{form.default_terms_and_conditions.length} characters</p>
          </SettingRow>
          <SettingRow label="Logo" hint="Quotation PDFs use your invoice logo, or your company logo when there isn't one.">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
              <span className="flex min-w-0 items-center gap-2 text-sm text-slate-700">
                {orgInfo.logo
                  ? <img src={orgInfo.logo} alt="Current logo" className="h-6 max-w-[6rem] object-contain" onError={(e) => { e.currentTarget.style.display = "none"; }} />
                  : <Image size={16} className="text-slate-400" />}
                <span className="truncate">{orgInfo.logo ? "Logo set" : "No logo yet"}</span>
              </span>
              <a href="/billing/settings" className="shrink-0 text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">Change in billing settings</a>
            </div>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={ShieldCheck} title="Approval, acceptance and follow-up" description="Controls around sending a quotation and turning it into an invoice.">
          <SettingRow label={`${singular || "Customer"} acceptance`} htmlFor="qs-accept"
            hint={x.require_customer_acceptance
              ? `A quotation must be marked accepted by the ${customerWord} before it can be converted to an invoice.`
              : "Sent quotations can be converted to an invoice straight away. Drafts still can't."}>
            <FullLabelSelect id="qs-accept" aria-label="Customer acceptance required" value={String(x.require_customer_acceptance)}
              onChange={(e) => updatePref("require_customer_acceptance", e.target.value === "true")} className={settingControlCls(false)}>
              <option value="true">Required before invoicing</option>
              <option value="false">Not required</option>
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Discount approval" htmlFor="qs-threshold"
            hint={x.discount_approval_threshold === "" || errors.threshold
              ? "Leave empty to let anyone send quotations with any discount."
              : `Quotations with any discount above ${Number(x.discount_approval_threshold)}% can only be sent by an organization admin.`}>
            <div className="relative">
              <input id="qs-threshold" type="number" min="0" max="100" step="0.01" inputMode="decimal" placeholder="Off"
                aria-label="Discount approval threshold" value={x.discount_approval_threshold}
                onChange={(e) => updatePref("discount_approval_threshold", e.target.value)}
                aria-invalid={errors.threshold ? "true" : undefined} className={`pr-10 ${settingControlCls(errors.threshold)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">%</span>
            </div>
            <FieldError>{errors.threshold}</FieldError>
          </SettingRow>
          <SettingRow label="Expiry reminder" htmlFor="qs-reminder"
            hint={x.expiry_reminder_days === "" || errors.reminder
              ? "Leave empty to send no reminder."
              : `The ${customerWord} gets one email ${Number(x.expiry_reminder_days)} day${Number(x.expiry_reminder_days) === 1 ? "" : "s"} before a sent quotation expires.`}>
            <div className="relative">
              <input id="qs-reminder" type="number" min="1" max="90" step="1" inputMode="numeric" placeholder="Off"
                aria-label="Expiry reminder days" value={x.expiry_reminder_days}
                onChange={(e) => updatePref("expiry_reminder_days", e.target.value)}
                aria-invalid={errors.reminder ? "true" : undefined} className={`pr-28 ${settingControlCls(errors.reminder)}`} />
              <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">days before</span>
            </div>
            <FieldError>{errors.reminder}</FieldError>
          </SettingRow>
          <SettingRow label="Version history" htmlFor="qs-versions"
            hint="Keeps a copy of a draft quotation each time it's edited, so you can see what changed. Listed on the quotation page.">
            <FullLabelSelect id="qs-versions" aria-label="Version history" value={String(x.version_history)}
              onChange={(e) => updatePref("version_history", e.target.value === "true")} className={settingControlCls(false)}>
              <option value="true">Keep earlier versions</option>
              <option value="false">Off</option>
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>
      </div>

      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <button onClick={handleRefresh}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={saveSettings} disabled={!hasChanges || saving || invalid} title={invalid ? "Fix the highlighted fields first" : undefined}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-700 disabled:opacity-50">
          {saving ? <div className="h-4 w-4 animate-spin rounded-full border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
