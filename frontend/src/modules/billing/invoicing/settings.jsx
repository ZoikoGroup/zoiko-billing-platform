import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useRef, useCallback } from "react";
import {
  Save, RefreshCw, AlertCircle, Info, Hash, CalendarClock, Percent, Palette, Send, Users, ExternalLink, FileText,
} from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { settingsApi, taxApi, invoiceApi, invalidateConfigCache } from "../../../service/billingService";
import LogoField from "../utils/LogoField";
import { isUploadedLogo } from "../../../service/logoService";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";
import { getCurrencySelectOptions, amountInputProps, amountDecimalsError } from "../../../utils/currency";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { useTerminology } from "../utils/TerminologyContext";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Invoice Settings: every editable setting here is applied by the server.
//   invoice_prefix / invoice_number_format / invoice_sequence_reset /
//   auto_generate_invoice_number      -> invoice_service._generate_invoice_number, create_invoice
//   default_payment_terms              -> invoice form default + invoice/PDF payment terms (invoice_service)
//   default_due_days                   -> invoice_service.create_invoice (due date when no terms)
//   payment_reminder_days_before       -> tasks/invoice_reminder.py (0 = off)
//   late_payment_fee_percentage / _flat-> invoice_service.apply_late_fee (overdue job), unless
//                                         Collections dunning levels carry their own fees
//   default_tax_rate_id                -> line_tax._default_tax_rate (new invoice lines)
//   invoice_template / invoice_watermark / draft_behaviour -> document_prefs, pdf_service, complete_save
//   invoice_logo_url                   -> pdf_service (invoices and quotes; falls back to the org logo)
//   show_tax_breakdown / show_discount / show_shipping -> money_display, pdf_service, document_lines
//   invoice_terms_and_conditions       -> pdf_service (invoice and quote PDFs)
//   auto_send_invoices / enable_auto_apply_credits -> invoice_service._after_issue
//   relationship_terminology           -> TerminologyContext (labels across billing)
// Removed from this page (stored values are left alone, never sent):
//   default_currency, fiscal_year_start, billing_email, billing_phone, logo_url -> organization-wide,
//     edited in Billing settings > General (currency and contact shown read-only below);
//   auto_dunning, dunning_level_count -> edited in Payment settings (Collections);
//   auto_send_receipts -> a payment setting, edited in Billing settings > Payments;
//   exchange_rate_usd/inr/gbp/eur/aed -> legacy fallback rates the automatic rate refresh overwrites;
//   quote_prefix -> edited in Quotation settings (it was sent here without being shown).

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Invoices", href: "/billing/invoices" }, { label: "Settings" }];

const TERMINOLOGY_OPTIONS = [
  { value: "customer", label: "Customer" },
  { value: "client", label: "Client" },
  { value: "patient", label: "Patient" },
  { value: "member", label: "Member" },
  { value: "tenant", label: "Tenant" },
  { value: "subscriber", label: "Subscriber" },
];

// The five formats the backend renders (models.NumberFormat); the preview is
// asked from the backend, never computed here.
const NUMBER_FORMATS = [
  { value: "PREFIX-{SEQ}", label: "Prefix + number" },
  { value: "PREFIX-{YYYY}-{SEQ}", label: "Prefix + year + number" },
  { value: "PREFIX-{YYYYMM}-{SEQ}", label: "Prefix + year-month + number" },
  { value: "PREFIX-{YYYY}-{MM}-{SEQ}", label: "Prefix + year + month + number" },
  { value: "PREFIX-{MM}-{YYYY}-{SEQ}", label: "Prefix + month + year + number" },
];
const SEQUENCE_RESETS = [
  { value: "never", label: "Never (one running number)" },
  { value: "monthly", label: "Every month" },
  { value: "quarterly", label: "Every quarter" },
  { value: "annually", label: "Every year" },
];
const PAYMENT_TERMS = [
  ["due_on_receipt", "Due on receipt", 0], ["net_7", "Net 7", 7], ["net_10", "Net 10", 10], ["net_15", "Net 15", 15],
  ["net_30", "Net 30", 30], ["net_45", "Net 45", 45], ["net_60", "Net 60", 60], ["net_90", "Net 90", 90],
];

const DEFAULTS = {
  invoice_prefix: "INV-",
  invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
  invoice_sequence_reset: "annually",
  auto_generate_invoice_number: true,
  default_payment_terms: "net_30",
  default_due_days: "30",
  payment_reminder_days_before: "3",
  late_payment_fee_percentage: "",
  late_payment_fee_flat: "",
  default_tax_rate_id: "",
  invoice_template: "standard",
  invoice_logo_url: "",
  invoice_watermark: "",
  show_tax_breakdown: true,
  show_discount: true,
  show_shipping: true,
  invoice_terms_and_conditions: "",
  draft_behaviour: "save_as_draft",
  auto_send_invoices: false,
  enable_auto_apply_credits: false,
  relationship_terminology: "customer",
};
const FIELDS = Object.keys(DEFAULTS);

// "0.00" from the API reads as empty (no fee); other decimals lose trailing zeros.
const feeText = (v) => (v == null || v === "" || Number(v) === 0 ? "" : String(Number(v)));
const numText = (v, fallback) => (v == null || v === "" ? fallback : String(v));

export function toForm(s) {
  return {
    invoice_prefix: s.invoice_prefix || DEFAULTS.invoice_prefix,
    invoice_number_format: s.invoice_number_format || DEFAULTS.invoice_number_format,
    invoice_sequence_reset: s.invoice_sequence_reset || DEFAULTS.invoice_sequence_reset,
    auto_generate_invoice_number: s.auto_generate_invoice_number ?? true,
    default_payment_terms: s.default_payment_terms || DEFAULTS.default_payment_terms,
    default_due_days: numText(s.default_due_days, DEFAULTS.default_due_days),
    payment_reminder_days_before: numText(s.payment_reminder_days_before, DEFAULTS.payment_reminder_days_before),
    late_payment_fee_percentage: feeText(s.late_payment_fee_percentage),
    late_payment_fee_flat: feeText(s.late_payment_fee_flat),
    default_tax_rate_id: s.default_tax_rate_id ? String(s.default_tax_rate_id) : "",
    invoice_template: s.invoice_template || DEFAULTS.invoice_template,
    invoice_logo_url: s.invoice_logo_url || "",
    invoice_watermark: s.invoice_watermark || "",
    show_tax_breakdown: s.show_tax_breakdown ?? true,
    show_discount: s.show_discount ?? true,
    show_shipping: s.show_shipping ?? true,
    invoice_terms_and_conditions: s.invoice_terms_and_conditions || "",
    draft_behaviour: s.draft_behaviour || DEFAULTS.draft_behaviour,
    auto_send_invoices: s.auto_send_invoices ?? false,
    enable_auto_apply_credits: s.enable_auto_apply_credits ?? false,
    relationship_terminology: s.relationship_terminology || DEFAULTS.relationship_terminology,
  };
}

// Only the settings on this page are sent; blanks become what the server
// stores for "none" (no fee = 0, no tax rate / watermark / logo / terms = null).
export function toPayload(f) {
  return {
    ...f,
    invoice_prefix: f.invoice_prefix.trim(),
    default_due_days: Number(f.default_due_days),
    payment_reminder_days_before: Number(f.payment_reminder_days_before),
    late_payment_fee_percentage: f.late_payment_fee_percentage === "" ? "0" : String(f.late_payment_fee_percentage),
    late_payment_fee_flat: f.late_payment_fee_flat === "" ? "0" : String(f.late_payment_fee_flat),
    // Default tax rate is owned by Tax settings (/billing/tax/settings): shown here, never sent.
    default_tax_rate_id: undefined,
    invoice_logo_url: f.invoice_logo_url.trim() || null,
    invoice_watermark: f.invoice_watermark.trim() || null,
    invoice_terms_and_conditions: f.invoice_terms_and_conditions.trim() ? f.invoice_terms_and_conditions : null,
  };
}

const isWhole = (v, min, max) => v !== "" && Number.isInteger(Number(v)) && Number(v) >= min && Number(v) <= max;

// Same rules the server enforces (settings_service), so Save never round-trips to a 400.
export function validateInvoiceSettings(f, currency = "") {
  const e = {};
  const prefix = f.invoice_prefix.trim();
  if (!prefix) e.prefix = "Enter a prefix, e.g. INV-.";
  else if (prefix.length > 10) e.prefix = "Use 10 characters or fewer.";
  else if (!/^[A-Za-z0-9_-]+$/.test(prefix)) e.prefix = "Use only letters, numbers, hyphens (-) and underscores (_).";
  if (!f.invoice_number_format.includes("{SEQ}")) e.format = "The format must include the running number.";
  if (!isWhole(f.default_due_days, 0, 365)) e.dueDays = "Enter a whole number of days from 0 to 365.";
  if (!isWhole(f.payment_reminder_days_before, 0, 90)) e.reminder = "Enter a whole number of days from 0 to 90 (0 turns reminders off).";
  if (f.late_payment_fee_percentage !== "") {
    const p = Number(f.late_payment_fee_percentage);
    if (!Number.isFinite(p) || p < 0 || p > 100) e.feePct = "Enter a percentage from 0 to 100, or leave it empty.";
  }
  if (f.late_payment_fee_flat !== "") {
    const a = Number(f.late_payment_fee_flat);
    if (!Number.isFinite(a) || a < 0) e.feeFlat = "Enter 0 or a positive amount, or leave it empty.";
    else if (currency) {
      const decimals = amountDecimalsError(f.late_payment_fee_flat, currency, "Late payment flat fee");
      if (decimals) e.feeFlat = decimals;
    }
  }
  const logo = f.invoice_logo_url.trim();
  if (logo && (!/^https?:\/\/\S+$/i.test(logo) || logo.length > 500)) e.logo = "Enter a full web address starting with https:// (up to 500 characters).";
  if (f.invoice_watermark.trim().length > 40) e.watermark = "Use 40 characters or fewer.";
  return e;
}

// Late fee on an example overdue balance of 1,000.00 (flat + percentage of the balance).
export function lateFeeExample(pct, flat, balance = 1000) {
  const fee = (Number(flat) || 0) + (balance * (Number(pct) || 0)) / 100;
  return fee.toFixed(2);
}

function Switch({ checked, onChange, label }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${checked ? "bg-brand-600 hover:bg-brand-700" : "bg-slate-300 hover:bg-slate-400"}`}>
      <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`} />
    </button>
  );
}

// A switch inside a bordered box that states the current effect in words.
function SwitchBox({ checked, onChange, label, on, off }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5">
      <span className="text-sm text-slate-700">{checked ? on : off}</span>
      <Switch checked={checked} onChange={onChange} label={label} />
    </div>
  );
}

// A value that is edited on another settings page: shown, with a link there.
function ReadOnlyValue({ value, href, linkText }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
      <span className="min-w-0 truncate text-sm font-semibold text-slate-800">{value}</span>
      <a href={href} className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">
        {linkText} <ExternalLink size={12} aria-hidden="true" />
      </a>
    </div>
  );
}

const Unit = ({ children }) => <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">{children}</span>;

export default function InvoiceSettingsPage() {
  const [form, setForm] = useState({ ...DEFAULTS });
  const [original, setOriginal] = useState({ ...DEFAULTS });
  const [serverConfig, setServerConfig] = useState({});
  const [taxRates, setTaxRates] = useState([]);
  const [taxRatesError, setTaxRatesError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(null);
  const [confirmRefresh, setConfirmRefresh] = useState(false);
  const [numberPreview, setNumberPreview] = useState({ text: "", error: null });
  const timerRef = useRef(null);
  const { getLabel } = useTerminology();
  const entityPluralLower = getLabel("pluralLower");
  const entitySingularLower = getLabel("singularLower");

  const hasChanges = FIELDS.some((k) => form[k] !== original[k]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const errors = validateInvoiceSettings(form, serverConfig.default_currency || serverConfig.base_currency || "");
  const invalid = Object.keys(errors).length > 0;

  const fetchSettings = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      const [settingsRes, taxRes] = await Promise.allSettled([settingsApi.get(), taxApi.list({ per_page: 100 })]);
      // Without the saved configuration Save would write hard-coded defaults
      // over the organization's real settings: show an error, not a form.
      if (settingsRes.status !== "fulfilled") {
        const reason = settingsRes.reason;
        setLoadFailed(true);
        setError(reason?.detail || reason?.message || "Failed to load settings");
        return;
      }
      const settings = settingsRes.value || {};
      setServerConfig(settings);
      if (taxRes.status === "fulfilled") {
        setTaxRates(extractArray(taxRes.value));
        setTaxRatesError(null);
      } else {
        setTaxRates([]);
        setTaxRatesError(taxRes.reason?.detail || taxRes.reason?.message || "Failed to load tax rates");
      }
      const values = toForm(settings);
      setForm(values);
      setOriginal({ ...values });
      setLoadFailed(false);
    } catch (err) {
      setLoadFailed(true);
      setError(err?.detail || err?.message || "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSettings();
    return () => clearTimeout(timerRef.current);
  }, [fetchSettings]);

  // The backend's own rendering of the NEXT number for the values in the form
  // (saved or not), so the preview always matches what will be issued.
  const { invoice_prefix: pvPrefix, invoice_number_format: pvFormat, invoice_sequence_reset: pvReset } = form;
  const prefixOk = !errors.prefix;
  const refreshPreview = useCallback(async () => {
    if (!invoiceApi?.numberingPreview || !String(pvFormat).includes("{SEQ}") || !prefixOk) return;
    try {
      const res = await invoiceApi.numberingPreview({ prefix: pvPrefix.trim(), format: pvFormat, sequence_reset: pvReset });
      setNumberPreview({ text: res?.next_number || "", error: null });
    } catch (err) {
      setNumberPreview({ text: "", error: err?.detail || err?.message || "Preview unavailable" });
    }
  }, [pvPrefix, pvFormat, pvReset, prefixOk]);
  useEffect(() => {
    if (loading || loadFailed) return undefined;
    const t = setTimeout(refreshPreview, 300);
    return () => clearTimeout(t);
  }, [loading, loadFailed, refreshPreview]);

  async function handleSave() {
    if (invalid) return;
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      const savedConfig = await settingsApi.update(toPayload(form));
      if (savedConfig && "late_payment_fee_currency" in savedConfig) setServerConfig((p) => ({ ...p, late_payment_fee_currency: savedConfig.late_payment_fee_currency }));
      // The invoice form, terminology labels and other config readers must
      // see the new values on their next read, not a cached snapshot.
      invalidateConfigCache();
      invalidateGlobalBillingConfig();
      setOriginal({ ...form });
      setSaved(true);
      clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => setSaved(false), 3000);
      refreshPreview();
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

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  const shellProps = { title: "Invoice Settings", description: "Numbering, due dates, appearance and what happens when an invoice is issued", icon: FileText, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><div role="status" aria-label="Loading invoice settings"><Spinner /></div></SettingsPageShell>;

  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load invoice settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  // TaxRateResponse exposes `is_active`. A saved default that has since been
  // deactivated stays listed (marked inactive) so the select shows the real value.
  const activeTaxRates = taxRates.filter((r) => r.is_active !== false);
  const savedTaxRate = taxRates.find((r) => String(r.id) === String(form.default_tax_rate_id));
  let taxRateHint;
  if (taxRatesError) taxRateHint = `Couldn't load tax rates: ${taxRatesError}`;
  else if (activeTaxRates.length === 0) taxRateHint = <>No active tax rates yet. <a href="/billing/tax" className="font-medium text-brand-600 hover:underline">Add a tax rate</a> to choose a default.</>;
  else if (savedTaxRate && savedTaxRate.is_active === false) taxRateHint = "The saved rate is inactive, so it isn't applied. Choose an active rate in Tax settings.";

  const termDays = PAYMENT_TERMS.find(([v]) => v === form.default_payment_terms)?.[2];
  const dueExample = errors.dueDays ? null
    : new Date(Date.now() + Number(form.default_due_days) * 86400000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const reminderDays = Number(form.payment_reminder_days_before);
  const hasFee = !errors.feePct && !errors.feeFlat && (Number(form.late_payment_fee_percentage) > 0 || Number(form.late_payment_fee_flat) > 0);
  const knownTemplate = ["standard", "compact"].includes(form.invoice_template);
  // An uploaded or removed logo is already saved (item 312): it is not an unsaved change of this page.
  const logoSaved = (url) => {
    invalidateGlobalBillingConfig();
    setForm((f) => ({ ...f, invoice_logo_url: url }));
    setOriginal((o) => (o ? { ...o, invoice_logo_url: url } : o));
  };
  const orgLogo = serverConfig.logo_url || "";
  const logoPreview = !errors.logo ? (form.invoice_logo_url.trim() || orgLogo) : "";
  const currency = serverConfig.default_currency || serverConfig.base_currency || "";
  // A flat fee keeps the currency it was set in; a new amount is in the organization's currency (item 101).
  const sameFlatFee = original && Number(original.late_payment_fee_flat || 0) === Number(form.late_payment_fee_flat || 0) && Number(form.late_payment_fee_flat || 0) > 0;
  const feeCurrency = (sameFlatFee && serverConfig.late_payment_fee_currency) || currency;
  const precision = serverConfig.currency_precision ?? 2;
  const taxLabel = serverConfig.tax_label || "Tax";
  const taxMethod = serverConfig.tax_calculation_method === "inclusive" || serverConfig.is_tax_inclusive_default ? "inclusive" : "exclusive";
  const contact = [serverConfig.billing_email, serverConfig.billing_phone].filter(Boolean).join(" · ") || "Not set";
  const issueNow = form.draft_behaviour === "auto_finalize";

  return (
    <SettingsPageShell {...shellProps}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved invoice settings and discards your unsaved edits."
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
          <p>These settings apply to invoices created or issued <strong>from now on</strong>. Invoices that already exist keep their number, dates and amounts; appearance settings also apply when an existing invoice's PDF is downloaded again.</p>
        </div>

        <SettingsSection icon={Hash} title="Invoice numbering" description="How invoice numbers are built. A number already in use is never issued twice.">
          <SettingRow label="Automatic numbering" hint={form.auto_generate_invoice_number
            ? "On: an invoice saved without a number gets the next number from the pattern below."
            : "Off: every invoice needs a number typed in by hand. The pattern below isn't used."}>
            <SwitchBox checked={form.auto_generate_invoice_number} onChange={(v) => updateField("auto_generate_invoice_number", v)}
              label="Auto-Generate Invoice Numbers" on="Numbers generated" off="Typed in by hand" />
          </SettingRow>
          <SettingRow label="Prefix" htmlFor="is-prefix" muted={!form.auto_generate_invoice_number}
            hint="Put at the start of every number. Up to 10 letters, numbers, hyphens or underscores. Include your own separator, e.g. INV-.">
            <input id="is-prefix" type="text" aria-label="Invoice Numbering Prefix" maxLength={10} value={form.invoice_prefix}
              onChange={(e) => updateField("invoice_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={`font-mono ${settingControlCls(errors.prefix)}`} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Format" htmlFor="is-format" muted={!form.auto_generate_invoice_number}
            hint="Whether the number includes the year or month the invoice is issued. The running number is always 5 digits.">
            <FullLabelSelect id="is-format" aria-label="Invoice Numbering Format" value={form.invoice_number_format}
              onChange={(e) => updateField("invoice_number_format", e.target.value)} className={settingControlCls(errors.format)}>
              {NUMBER_FORMATS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              {!NUMBER_FORMATS.some((f) => f.value === form.invoice_number_format) && <option value={form.invoice_number_format}>{form.invoice_number_format}</option>}
            </FullLabelSelect>
            <FieldError>{errors.format}</FieldError>
            {!errors.prefix && !errors.format && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Next invoice number
                <span data-testid="number-preview" className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{numberPreview.text || "—"}</span>
              </p>
            )}
            {numberPreview.error && <p className="mt-1 text-xs text-amber-700">Preview unavailable: {numberPreview.error}</p>}
          </SettingRow>
          <SettingRow label="Restart numbering" htmlFor="is-reset" muted={!form.auto_generate_invoice_number}
            hint="When the running number goes back to 00001. Pick a period your format includes (e.g. a yearly restart with a format that shows the year) so numbers stay unique.">
            <FullLabelSelect id="is-reset" aria-label="Restart Numbering" value={form.invoice_sequence_reset}
              onChange={(e) => updateField("invoice_sequence_reset", e.target.value)} className={settingControlCls(false)}>
              {SEQUENCE_RESETS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={CalendarClock} title="Due dates, reminders and late fees" description="When payment is due, when the reminder email goes out, and what an overdue invoice costs.">
          <SettingRow label="Payment terms" htmlFor="is-terms"
            hint={<>Pre-selected on new invoices and printed on them{termDays != null ? <> ({termDays === 0 ? "due the day it's issued" : `due ${termDays} days after issue`})</> : null}. Also the default for new {entityPluralLower} in Customer settings.</>}>
            <FullLabelSelect id="is-terms" aria-label="Default Payment Terms" value={form.default_payment_terms}
              onChange={(e) => updateField("default_payment_terms", e.target.value)} className={settingControlCls(false)}>
              {PAYMENT_TERMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Default due days" htmlFor="is-due"
            hint={`Used only when an invoice has no payment terms (neither on the invoice nor on the ${entitySingularLower}). Days from the issue date until payment is due.`}>
            <div className="relative">
              <input id="is-due" type="number" aria-label="Default Due Days" min="0" max="365" step="1" inputMode="numeric"
                value={form.default_due_days} onChange={(e) => updateField("default_due_days", e.target.value)}
                aria-invalid={errors.dueDays ? "true" : undefined} className={`pr-14 ${settingControlCls(errors.dueDays)}`} />
              <Unit>days</Unit>
            </div>
            <FieldError>{errors.dueDays}</FieldError>
            {dueExample && <p className="mt-1 text-xs text-slate-500">An invoice issued today would be due <strong className="text-slate-700">{dueExample}</strong>.</p>}
          </SettingRow>
          <SettingRow label="Payment reminder" htmlFor="is-reminder"
            hint={`Emails the ${entitySingularLower} this many days before an unpaid invoice is due, once per invoice. 0 turns the reminder off.`}>
            <div className="relative">
              <input id="is-reminder" type="number" aria-label="Payment Reminder Days Before Due" min="0" max="90" step="1" inputMode="numeric"
                value={form.payment_reminder_days_before} onChange={(e) => updateField("payment_reminder_days_before", e.target.value)}
                aria-invalid={errors.reminder ? "true" : undefined} className={`pr-28 ${settingControlCls(errors.reminder)}`} />
              <Unit>days before</Unit>
            </div>
            <FieldError>{errors.reminder}</FieldError>
            {!errors.reminder && <p className="mt-1 text-xs text-slate-500">{reminderDays === 0 ? "No reminder is sent." : `Sent ${reminderDays} ${reminderDays === 1 ? "day" : "days"} before the due date.`}</p>}
          </SettingRow>
          <SettingRow label="Late fee" htmlFor="is-fee-pct"
            hint={<>Charged once when an invoice becomes overdue, as a separate invoice numbered <span className="font-mono">…-LATE</span>. Percentage of the unpaid balance plus a flat amount; leave both empty for no fee. If your <a href="/billing/dunning/levels" className="font-medium text-brand-600 hover:underline">dunning levels</a> set their own fees, those are used instead. {feeCurrency ? <>The flat amount is in {feeCurrency} and is added only to {feeCurrency} invoices; invoices in any other currency get only the percentage.</> : <>The flat amount is added only to invoices in the currency it was set in; others get only the percentage.</>}</>}>
            <div className="grid grid-cols-2 gap-2">
              <div className="relative">
                <input id="is-fee-pct" type="number" aria-label="Late Payment Fee (%)" min="0" max="100" step="0.01" inputMode="decimal" placeholder="0"
                  value={form.late_payment_fee_percentage} onChange={(e) => updateField("late_payment_fee_percentage", e.target.value)}
                  aria-invalid={errors.feePct ? "true" : undefined} className={`pr-8 ${settingControlCls(errors.feePct)}`} />
                <Unit>%</Unit>
              </div>
              <div className="relative">
                <input type="number" aria-label="Late Payment Flat Fee" {...amountInputProps(feeCurrency)}
                  value={form.late_payment_fee_flat} onChange={(e) => updateField("late_payment_fee_flat", e.target.value)}
                  aria-invalid={errors.feeFlat ? "true" : undefined} className={`pr-12 ${settingControlCls(errors.feeFlat)}`} />
                <Unit>{feeCurrency || "flat"}</Unit>
              </div>
            </div>
            <FieldError>{errors.feePct || errors.feeFlat}</FieldError>
            {!errors.feePct && !errors.feeFlat && (
              <p className="mt-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-100" data-testid="late-fee-example">
                {hasFee
                  ? <>Example: an overdue balance of {feeCurrency ? `${feeCurrency} ` : ""}1000.00 → late fee <span className="font-semibold text-slate-900">{lateFeeExample(form.late_payment_fee_percentage, form.late_payment_fee_flat)}</span>
                    {Number(form.late_payment_fee_flat) > 0 && <span className="block">The same balance in another currency → {lateFeeExample(form.late_payment_fee_percentage, 0)}, without the flat amount.</span>}</>
                  : "No late fee is charged."}
              </p>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Percent} title="Tax on new invoices" description="The rate a new invoice line gets when none is chosen.">
          <SettingRow label="Default tax rate"
            hint={<>{taxRateHint || `Applied to new lines without a rate. A ${entitySingularLower}'s own tax rules and a line's own rate always win. Set in Tax settings.`}{" "}Not used by a company on governed tax: its rate comes from the approved rules.</>}>
            <ReadOnlyValue
              value={savedTaxRate ? `${savedTaxRate.name} (${formatTaxRatePercent(savedTaxRate.rate)})${savedTaxRate.is_active === false ? " - inactive" : ""}` : "None (rate marked default on Tax Rates)"}
              href="/billing/tax/settings" linkText="Change in tax settings" />
          </SettingRow>
          <SettingRow label="Tax label and prices" hint="Organization default: what tax is called on invoices and whether prices include it. A company on governed tax uses its own tax name instead, for example VAT in the United Kingdom or GST in Australia.">
            <ReadOnlyValue value={`“${taxLabel}”, prices ${taxMethod} of tax`} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Palette} title="Invoice appearance" description="How the invoice PDF, email and public invoice page look.">
          <SettingRow label="Layout" htmlFor="is-template" hint="Standard shows every column. Compact is tighter, for invoices with many lines.">
            <FullLabelSelect id="is-template" aria-label="Invoice Template" value={form.invoice_template}
              onChange={(e) => updateField("invoice_template", e.target.value)} className={settingControlCls(false)}>
              <option value="standard">Standard</option>
              <option value="compact">Compact</option>
              {!knownTemplate && <option value={form.invoice_template}>{form.invoice_template} (shown as Standard)</option>}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Invoice logo" htmlFor="is-logo"
            hint={orgLogo ? "A logo just for invoices and quotes. Leave empty to use your organization logo from Billing settings." : "A logo for invoices and quotes, as a web address (https://…). Leave empty for no logo."}>
            <LogoField kind="invoice" value={form.invoice_logo_url} onSaved={logoSaved}><input id="is-logo" type="url" aria-label="Invoice Logo URL" placeholder={orgLogo || "https://example.com/logo.png"}
              value={form.invoice_logo_url} onChange={(e) => updateField("invoice_logo_url", e.target.value)}
              aria-invalid={errors.logo ? "true" : undefined} className={settingControlCls(errors.logo)} /></LogoField>
            <FieldError>{errors.logo}</FieldError>
            {logoPreview && !isUploadedLogo(form.invoice_logo_url) && (
              <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                <img src={logoPreview} alt="Invoice logo preview" className="h-8 max-w-[8rem] rounded border border-slate-200 bg-white object-contain p-0.5" />
                {form.invoice_logo_url.trim() ? "Invoice logo" : "Organization logo (used when empty)"}
              </div>
            )}
          </SettingRow>
          <SettingRow label="Watermark" htmlFor="is-watermark" hint="Typed text prints on EVERY invoice, whatever its status, on the PDF and the public page (e.g. COPY). Leave empty to show DRAFT, PAID or VOID automatically; an issued invoice then has no watermark.">
            <input id="is-watermark" type="text" aria-label="Invoice Watermark" maxLength={40} placeholder="Automatic (DRAFT / PAID / VOID)"
              value={form.invoice_watermark} onChange={(e) => updateField("invoice_watermark", e.target.value)}
              aria-invalid={errors.watermark ? "true" : undefined} className={settingControlCls(errors.watermark)} />
            <FieldError>{errors.watermark}</FieldError>
          </SettingRow>
          <SettingRow label="Lines in the totals" hint="Which lines appear above the total. Hiding a line only changes what's shown; the total itself never changes.">
            <div className="space-y-2">
              <SwitchBox checked={form.show_tax_breakdown} onChange={(v) => updateField("show_tax_breakdown", v)} label="Show Tax Breakdown" on="Tax line shown" off="Tax line hidden" />
              <SwitchBox checked={form.show_discount} onChange={(v) => updateField("show_discount", v)} label="Show Discount" on="Discount line shown" off="Discount line hidden" />
              <SwitchBox checked={form.show_shipping} onChange={(v) => updateField("show_shipping", v)} label="Show Shipping" on="Shipping line shown" off="Shipping line hidden" />
            </div>
          </SettingRow>
          <SettingRow label="Terms & conditions" htmlFor="is-terms-text" hint="Printed at the bottom of invoice and quote PDFs, one point per line. Leave empty for the standard payment terms text.">
            <textarea id="is-terms-text" aria-label="Terms & Conditions" rows={4} placeholder="e.g. Payment is due within the terms stated on this invoice."
              value={form.invoice_terms_and_conditions} onChange={(e) => updateField("invoice_terms_and_conditions", e.target.value)} className={settingControlCls(false)} />
          </SettingRow>
          <SettingRow label="Contact details" hint="The billing email and phone printed on invoices. Set organization-wide.">
            <ReadOnlyValue value={contact} href="/billing/settings" linkText="Change in billing settings" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Send} title="Issuing and sending" description="What happens when an invoice is saved and once it's issued.">
          <SettingRow label="When Save is clicked" htmlFor="is-draft"
            hint={issueNow
              ? "Issue immediately: the invoice gets its number and is issued on save (an invoice with no lines stays a draft)."
              : "Save as draft: the invoice stays a draft so someone can review it and issue it later."}>
            <FullLabelSelect id="is-draft" aria-label="Draft Behaviour" value={form.draft_behaviour}
              onChange={(e) => updateField("draft_behaviour", e.target.value)} className={settingControlCls(false)}>
              <option value="save_as_draft">Save as draft</option>
              <option value="auto_finalize">Issue immediately</option>
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Email on issue" hint={`Automatically send invoices to ${entityPluralLower} when finalized. Off: send each invoice yourself with Send.`}>
            <SwitchBox checked={form.auto_send_invoices} onChange={(v) => updateField("auto_send_invoices", v)}
              label="Auto-Send Invoices" on="Emailed automatically" off="Sent manually" />
          </SettingRow>
          <SettingRow label="Apply open credit" hint={`When an invoice is issued, use the ${entitySingularLower}'s open credit notes in the same currency (oldest first) to reduce what they owe.`}>
            <SwitchBox checked={form.enable_auto_apply_credits} onChange={(v) => updateField("enable_auto_apply_credits", v)}
              label="Auto-Apply Credits" on="Credit applied automatically" off="Applied manually" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Users} title="Customer terminology" description="What you call the people you bill, everywhere in billing.">
          <SettingRow label="Call them" htmlFor="is-terminology" hint="Only labels change, e.g. “New Client” instead of “New Customer”. Data, links and emails are unaffected.">
            <FullLabelSelect id="is-terminology" aria-label="Entity Terminology" value={form.relationship_terminology}
              onChange={(e) => updateField("relationship_terminology", e.target.value)} className={settingControlCls(false)}>
              {TERMINOLOGY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={ExternalLink} title="Set on other pages" description="These also affect invoices but are shared with other modules, so they're edited in one place.">
          <SettingRow label="Currency and amounts" hint="New invoices use this currency unless the customer has their own. Amounts show this many decimal places.">
            <ReadOnlyValue value={currency ? `${currency} · ${precision} decimals` : "Not set"} href="/billing/settings" linkText="Billing settings" />
          </SettingRow>
          <SettingRow label="Collections (dunning)" hint="Escalating reminders and actions for overdue invoices.">
            <ReadOnlyValue value={serverConfig.auto_dunning ? "On" : "Off"} href="/billing/payments/settings" linkText="Payment settings" />
          </SettingRow>
          <SettingRow label="Payment receipts" hint="Whether a receipt is emailed automatically when a payment is recorded.">
            <ReadOnlyValue value={serverConfig.auto_send_receipts === false ? "Off" : "On"} href="/billing/settings" linkText="Billing settings" />
          </SettingRow>
        </SettingsSection>
      </div>

      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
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
