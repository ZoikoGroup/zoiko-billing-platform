import { useState, useEffect, useRef, useCallback } from "react";
import {
  Save, RefreshCw, AlertCircle, Hash, DollarSign, Percent, Mail, Phone, FileText, ToggleLeft, Calendar, Globe,
  Image, Settings, Palette, Send, Wrench, Users, Receipt, Clock,
} from "lucide-react";
import { PageHeader, Button, SettingsSaveBar, useUnsavedChangesGuard, SettingsField } from "../../../components/billing-ui";
import { settingsApi, taxApi, invoiceApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { ErrorState } from "../../../components/billing-shared";
import { useTerminology } from "../utils/TerminologyContext";

const inputClass =
  "block w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:bg-slate-50 disabled:text-slate-500";

const TERMINOLOGY_OPTIONS = [
  { value: "customer", label: "Customer" },
  { value: "client", label: "Client" },
  { value: "patient", label: "Patient" },
  { value: "member", label: "Member" },
  { value: "tenant", label: "Tenant" },
  { value: "subscriber", label: "Subscriber" },
];

// The five formats the backend renders (models.NumberFormat); the preview next
// to them is asked from the backend, never computed here.
const NUMBER_FORMATS = [
  { value: "PREFIX-{SEQ}", label: "Simple sequential" },
  { value: "PREFIX-{YYYY}-{SEQ}", label: "Year + sequence" },
  { value: "PREFIX-{YYYYMM}-{SEQ}", label: "Year-month + sequence" },
  { value: "PREFIX-{YYYY}-{MM}-{SEQ}", label: "Year, month, sequence" },
  { value: "PREFIX-{MM}-{YYYY}-{SEQ}", label: "Month, year, sequence" },
];
const SEQUENCE_RESETS = [
  { value: "never", label: "Never (one running sequence)" },
  { value: "monthly", label: "Every month" },
  { value: "quarterly", label: "Every quarter" },
  { value: "annually", label: "Every year" },
];
const PAYMENT_TERMS = [
  ["due_on_receipt", "Due on receipt"], ["net_7", "Net 7"], ["net_10", "Net 10"], ["net_15", "Net 15"], ["net_30", "Net 30"],
  ["net_45", "Net 45"], ["net_60", "Net 60"], ["net_90", "Net 90"],
];

const CURRENCY_OPTIONS = getCurrencySelectOptions();
const FISCAL_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function normalizeFiscalStart(value) {
  const v = String(value || "").trim().toLowerCase();
  const byName = FISCAL_MONTHS.findIndex((m) => m.toLowerCase() === v);
  if (byName >= 0) return `${String(byName + 1).padStart(2, "0")}-01`;
  const m = /^(\d{2})-\d{2}$/.exec(v);
  return m ? `${m[1]}-01` : "01-01";
}

// The sections, in the order they appear (letters match the settings guide).
const SECTIONS = [
  { id: "identity", letter: "A", title: "Invoice identity", icon: Image, blurb: "How your invoices identify you." },
  { id: "numbering", letter: "B", title: "Invoice numbering", icon: Hash, blurb: "Prefix, pattern and when the sequence restarts." },
  { id: "currency", letter: "C", title: "Currency & amounts", icon: DollarSign, blurb: "Currency used on new invoices and manual exchange rates." },
  { id: "terms", letter: "D", title: "Payment terms & late fees", icon: Clock, blurb: "When payment is due and what late payment costs." },
  { id: "tax", letter: "E", title: "Tax defaults", icon: Percent, blurb: "The rate new invoice lines get when none is set." },
  { id: "terminology", letter: "F", title: "Customer terminology", icon: Users, blurb: "What you call the people you bill." },
  { id: "dates", letter: "G", title: "Dates & reminders", icon: Calendar, blurb: "Due-date defaults, fiscal year and reminders." },
  { id: "appearance", letter: "H", title: "Invoice appearance", icon: Palette, blurb: "Layout, watermark and what the totals show." },
  { id: "delivery", letter: "I", title: "Delivery & communication", icon: Send, blurb: "Sending, receipts, credits and dunning." },
  { id: "advanced", letter: "J", title: "Advanced behaviour", icon: Wrench, blurb: "What happens when an invoice is saved." },
];

function Section({ section, children }) {
  const Icon = section.icon;
  return (
    <section id={`invoice-settings-${section.id}`} aria-label={section.title}
      className="scroll-mt-24 rounded-3xl border border-slate-200 bg-slate-50/60 p-5 sm:p-6">
      <div className="mb-4 flex items-start gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
          <Icon size={18} aria-hidden="true" />
        </div>
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-slate-900"><span className="mr-2 text-xs font-bold text-slate-500">{section.letter}</span>{section.title}</h2>
          <p className="text-xs text-slate-500">{section.blurb}</p>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">{children}</div>
    </section>
  );
}

// Returns the native <select> itself (not a wrapper component) so the
// SettingsField label attaches to it and screen readers read the label.
const yesNo = (label, value, onChange, disabled) => (
  <select aria-label={label} value={String(value)} disabled={disabled} onChange={(e) => onChange(e.target.value === "true")} className={inputClass}>
    <option value="true">Enabled</option>
    <option value="false">Disabled</option>
  </select>
);

export default function InvoiceSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const timerRef = useRef(null);
  const [taxRates, setTaxRates] = useState([]);
  const [taxRatesError, setTaxRatesError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [serverConfig, setServerConfig] = useState({});
  const [numberPreview, setNumberPreview] = useState({ text: "", error: null });
  // useTerminology() exposes singular/plural; lower-case forms come from getLabel.
  const { singular: entityLabel, getLabel } = useTerminology();
  const entityPluralLower = getLabel("pluralLower");

  const [form, setForm] = useState({
    relationship_terminology: "customer",
    default_currency: "USD",
    fiscal_year_start: "01-01",
    default_payment_terms: "net_30",
    default_due_days: "30",
    invoice_prefix: "INV-",
    quote_prefix: "QTE-",
    auto_generate_invoice_number: true,
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    invoice_sequence_reset: "annually",
    default_tax_rate_id: "",
    enable_auto_apply_credits: false,
    auto_send_invoices: false,
    auto_send_receipts: false,
    auto_dunning: false,
    dunning_level_count: "3",
    payment_reminder_days_before: "7",
    late_payment_fee_percentage: "",
    late_payment_fee_flat: "",
    enable_revenue_recognition: false,
    enable_multi_currency: false,
    billing_email: "",
    billing_phone: "",
    invoice_terms_and_conditions: "",
    logo_url: "",
    invoice_template: "standard",
    invoice_watermark: "",
    draft_behaviour: "save_as_draft",
    show_tax_breakdown: true,
    show_discount: true,
    show_shipping: true,
    exchange_rate_usd: "",
    exchange_rate_inr: "",
    exchange_rate_gbp: "",
    exchange_rate_eur: "",
    exchange_rate_aed: "",
  });

  const [original, setOriginal] = useState({});

  const hasChanges = Object.keys(form).some((key) => form[key] !== original[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");

  const validationError = form.invoice_number_format.includes("{SEQ}")
    ? ""
    : "Invoice number format must include {SEQ}.";

  useEffect(() => {
    fetchSettings();
    return () => clearTimeout(timerRef.current);
  }, []);

  async function fetchSettings() {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      const [settingsRes, taxRes] = await Promise.allSettled([
        settingsApi.get(),
        taxApi.list({ per_page: 100 }),
      ]);
      // Without the saved configuration the form would silently fall back to
      // its hard-coded defaults, and saving any single field would then write
      // every one of those defaults over the organization's real settings
      // (handleSave sends the whole form). Refuse to render an editable form.
      if (settingsRes.status !== "fulfilled") {
        const reason = settingsRes.reason;
        setLoadFailed(true);
        setError(reason?.detail || reason?.message || "Failed to load settings");
        return;
      }
      setLoadFailed(false);
      const settings = settingsRes.value || {};
      setServerConfig(settings);
      if (taxRes.status === "fulfilled") {
        setTaxRates(extractArray(taxRes.value));
        setTaxRatesError(null);
      } else {
        setTaxRates([]);
        setTaxRatesError(taxRes.reason?.detail || taxRes.reason?.message || "Failed to load tax rates");
      }

      const values = {
        relationship_terminology: settings.relationship_terminology || "customer",
        default_currency: settings.default_currency,
        // Stored as MM-DD (the server validates that format); the picker is
        // the month, always starting on the 1st. Month names written by older
        // builds are read back as their month.
        fiscal_year_start: normalizeFiscalStart(settings.fiscal_year_start),
        default_payment_terms: settings.default_payment_terms || "net_30",
        default_due_days: settings.default_due_days != null ? String(settings.default_due_days) : "30",
        invoice_prefix: settings.invoice_prefix || "INV-",
        quote_prefix: settings.quote_prefix || "QTE-",
        auto_generate_invoice_number: settings.auto_generate_invoice_number ?? true,
        invoice_number_format: settings.invoice_number_format || "PREFIX-{YYYY}-{SEQ}",
        invoice_sequence_reset: settings.invoice_sequence_reset || "annually",
        default_tax_rate_id: settings.default_tax_rate_id || "",
        enable_auto_apply_credits: settings.enable_auto_apply_credits ?? false,
        auto_send_invoices: settings.auto_send_invoices ?? false,
        auto_send_receipts: settings.auto_send_receipts ?? false,
        auto_dunning: settings.auto_dunning ?? false,
        dunning_level_count: settings.dunning_level_count || "3",
        payment_reminder_days_before: settings.payment_reminder_days_before || "7",
        late_payment_fee_percentage: settings.late_payment_fee_percentage || "",
        late_payment_fee_flat: settings.late_payment_fee_flat || "",
        enable_revenue_recognition: settings.enable_revenue_recognition ?? false,
        enable_multi_currency: settings.enable_multi_currency ?? false,
        billing_email: settings.billing_email || "",
        billing_phone: settings.billing_phone || "",
        invoice_terms_and_conditions: settings.invoice_terms_and_conditions || "",
        logo_url: settings.logo_url || "",
        invoice_template: settings.invoice_template || "standard",
        invoice_watermark: settings.invoice_watermark || "",
        draft_behaviour: settings.draft_behaviour || "save_as_draft",
        show_tax_breakdown: settings.show_tax_breakdown ?? true,
        show_discount: settings.show_discount ?? true,
        show_shipping: settings.show_shipping ?? true,
        exchange_rate_usd: settings.exchange_rate_usd || "",
        exchange_rate_inr: settings.exchange_rate_inr || "",
        exchange_rate_gbp: settings.exchange_rate_gbp || "",
        exchange_rate_eur: settings.exchange_rate_eur || "",
        exchange_rate_aed: settings.exchange_rate_aed || "",
      };
      setForm(values);
      setOriginal({ ...values });
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }

  // The preview is the backend's own rendering of the NEXT number for the
  // values in the form (saved or not), so it always matches what is issued.
  const { invoice_prefix: pvPrefix, invoice_number_format: pvFormat, invoice_sequence_reset: pvReset } = form;
  const refreshPreview = useCallback(async () => {
    if (!invoiceApi?.numberingPreview || !String(pvFormat).includes("{SEQ}")) return;
    try {
      const res = await invoiceApi.numberingPreview({ prefix: pvPrefix, format: pvFormat, sequence_reset: pvReset });
      setNumberPreview({ text: res?.next_number || "", error: null });
    } catch (err) {
      setNumberPreview({ text: "", error: err?.detail || err?.message || "Preview unavailable" });
    }
  }, [pvPrefix, pvFormat, pvReset]);
  useEffect(() => {
    if (loading || loadFailed) return undefined;
    const t = setTimeout(refreshPreview, 300);
    return () => clearTimeout(t);
  }, [loading, loadFailed, refreshPreview]);

  async function handleSave() {
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      // These fields are Optional[int]/Optional[Decimal] on the backend
      // (BillingConfigurationUpdate) but default to "" in this form's local
      // state whenever unset -- Pydantic rejects an empty string for a
      // numeric field with a 422, so blanks are sent as null.
      const payload = {
        ...form,
        default_tax_rate_id: form.default_tax_rate_id ? Number(form.default_tax_rate_id) : null,
        default_due_days: form.default_due_days !== "" ? Number(form.default_due_days) : null,
        dunning_level_count: form.dunning_level_count !== "" ? Number(form.dunning_level_count) : null,
        payment_reminder_days_before: form.payment_reminder_days_before !== "" ? Number(form.payment_reminder_days_before) : null,
        late_payment_fee_percentage: form.late_payment_fee_percentage !== "" ? form.late_payment_fee_percentage : null,
        late_payment_fee_flat: form.late_payment_fee_flat !== "" ? form.late_payment_fee_flat : null,
        invoice_watermark: form.invoice_watermark !== "" ? form.invoice_watermark : null,
        exchange_rate_usd: form.exchange_rate_usd !== "" ? form.exchange_rate_usd : null,
        exchange_rate_inr: form.exchange_rate_inr !== "" ? form.exchange_rate_inr : null,
        exchange_rate_gbp: form.exchange_rate_gbp !== "" ? form.exchange_rate_gbp : null,
        exchange_rate_eur: form.exchange_rate_eur !== "" ? form.exchange_rate_eur : null,
        exchange_rate_aed: form.exchange_rate_aed !== "" ? form.exchange_rate_aed : null,
      };
      await settingsApi.update(payload);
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

  const header = () => (
    <PageHeader
      icon={Settings}
      title="Invoice Settings"
      description="Configure invoice module preferences"
      crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices", href: "/billing/invoices" }, { label: "Settings" }]}
    />
  );

  if (loading) {
    return (
      <div>
        {header()}
        <div className="flex items-center justify-center py-12" role="status" aria-label="Loading invoice settings">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-500" />
        </div>
      </div>
    );
  }

  if (loadFailed) {
    return (
      <div>
        {header()}
        <ErrorState title="Couldn't load invoice settings" message={error} onRetry={fetchSettings} />
      </div>
    );
  }

  // TaxRateResponse exposes `is_active` (bool) -- it has no `status` field. A
  // saved default that has since been deactivated is still listed (marked
  // inactive) so the select shows the real stored value instead of "None".
  const activeTaxRates = taxRates.filter((r) => r.is_active !== false);
  const savedTaxRate = taxRates.find((r) => String(r.id) === String(form.default_tax_rate_id));
  const taxRateOptions = savedTaxRate && savedTaxRate.is_active === false ? [...activeTaxRates, savedTaxRate] : activeTaxRates;

  let taxRateHint;
  if (taxRatesError) taxRateHint = `Couldn't load tax rates: ${taxRatesError}`;
  else if (activeTaxRates.length === 0) taxRateHint = (
    <>No active tax rates yet. <a href="/billing/tax" className="font-medium text-brand-600 underline hover:text-brand-700">Add a tax rate</a> to choose a default.</>
  );
  else if (savedTaxRate && savedTaxRate.is_active === false) taxRateHint = "The saved default rate is inactive; choose an active rate.";
  else taxRateHint = `${activeTaxRates.length} active rate${activeTaxRates.length === 1 ? "" : "s"} available`;

  const knownTemplate = ["standard", "compact"].includes(form.invoice_template);
  const dueDays = Number(form.default_due_days);
  const dueExample = Number.isFinite(dueDays) && form.default_due_days !== ""
    ? new Date(Date.now() + dueDays * 86400000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })
    : "—";
  const taxLabel = serverConfig.tax_label || "Tax";
  const taxMethod = serverConfig.tax_calculation_method === "inclusive" || serverConfig.is_tax_inclusive_default ? "inclusive" : "exclusive";
  const precision = serverConfig.currency_precision ?? 2;

  return (
    <div>
      {header()}

      {error && (
        <div role="alert" className="mb-6 p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" /> {error}
        </div>
      )}
      {validationError && (
        <div role="alert" className="mb-6 p-4 rounded-lg bg-amber-50 border border-amber-200 text-sm text-amber-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" /> {validationError}
        </div>
      )}

      <div className="mb-6 grid grid-cols-1 gap-4 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:grid-cols-2 md:grid-cols-4" data-testid="invoice-settings-summary">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Next Invoice Number</p>
          <p className="mt-1 text-lg font-bold text-slate-900 truncate" title={numberPreview.text} data-testid="number-preview">{numberPreview.text || "—"}</p>
          {numberPreview.error && <p className="text-xs text-red-600">{numberPreview.error}</p>}
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Currency</p>
          <p className="mt-1 text-lg font-bold text-slate-900">{form.default_currency || "—"}</p>
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Payment Terms</p>
          <p className="mt-1 text-lg font-bold capitalize text-slate-900">{form.default_payment_terms.replace(/_/g, " ")}</p>
        </div>
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Default Tax</p>
          <p className="mt-1 text-lg font-bold text-slate-900 truncate">{savedTaxRate ? `${savedTaxRate.name} (${formatTaxRatePercent(savedTaxRate.rate)})` : "None"}</p>
        </div>
      </div>

      <div className="lg:grid lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-8">
        <nav aria-label="Invoice settings sections" className="mb-6 flex gap-2 overflow-x-auto pb-2 lg:sticky lg:top-24 lg:mb-0 lg:block lg:self-start lg:space-y-1 lg:overflow-visible lg:pb-0">
          {SECTIONS.map((s) => (
            <a key={s.id} href={`#invoice-settings-${s.id}`}
              className="flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-brand-500">
              <span className="w-4 text-xs font-bold text-slate-500">{s.letter}</span>{s.title}
            </a>
          ))}
        </nav>

        <div className="min-w-0 space-y-6">
          <Section section={SECTIONS[0]}>
            <SettingsField label="Billing Email" icon={Mail} description="Email address displayed on invoices for billing inquiries">
              <input aria-label="Billing Email" type="email" value={form.billing_email} onChange={(e) => updateField("billing_email", e.target.value)} className={inputClass} />
            </SettingsField>
            <SettingsField label="Billing Phone" icon={Phone} description="Phone number displayed on invoices for billing inquiries">
              <input aria-label="Billing Phone" type="tel" value={form.billing_phone} onChange={(e) => updateField("billing_phone", e.target.value)} className={inputClass} />
            </SettingsField>
            <SettingsField label="Logo URL" icon={Image} description="URL to company logo displayed on invoices">
              <input aria-label="Logo URL" type="url" value={form.logo_url} onChange={(e) => updateField("logo_url", e.target.value)} className={inputClass} placeholder="https://example.com/logo.png" />
            </SettingsField>
          </Section>

          <Section section={SECTIONS[1]}>
            <SettingsField label="Invoice Numbering Prefix" icon={Hash} description="Prefix used when auto-generating invoice numbers">
              <input aria-label="Invoice Numbering Prefix" type="text" maxLength={20} value={form.invoice_prefix} onChange={(e) => updateField("invoice_prefix", e.target.value)} className={inputClass} />
            </SettingsField>
            <SettingsField label="Invoice Numbering Format" icon={Hash} description="Pattern for generating invoice numbers">
              <select aria-label="Invoice Numbering Format" value={form.invoice_number_format} onChange={(e) => updateField("invoice_number_format", e.target.value)} className={inputClass}>
                {NUMBER_FORMATS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </select>
              <p className="mt-1 text-xs text-slate-500">Next number: <strong data-testid="format-preview">{numberPreview.text || "—"}</strong> (sequence digits are fixed at 5)</p>
            </SettingsField>
            <SettingsField label="Restart Numbering" icon={RefreshCw} description="When the running number goes back to 00001">
              <select aria-label="Restart Numbering" value={form.invoice_sequence_reset} onChange={(e) => updateField("invoice_sequence_reset", e.target.value)} className={inputClass}>
                {SEQUENCE_RESETS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
              </select>
            </SettingsField>
            <SettingsField label="Auto-Generate Invoice Numbers" icon={ToggleLeft} description="Automatically generate invoice numbers using the configured prefix/format. A number already in use is never issued twice.">
              {yesNo("Auto-Generate Invoice Numbers", form.auto_generate_invoice_number, (v) => updateField("auto_generate_invoice_number", v))}
            </SettingsField>
          </Section>

          <Section section={SECTIONS[2]}>
            <SettingsField label="Default Currency" icon={Globe} description="Default currency for invoices and transactions">
              <select aria-label="Default Currency" value={form.default_currency} onChange={(e) => updateField("default_currency", e.target.value)} className={inputClass}>
                {CURRENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </SettingsField>
            <div className="rounded-3xl border border-dashed border-slate-300 bg-white p-5 text-sm text-slate-600" data-testid="amount-format-summary">
              <p className="font-semibold text-slate-800">Amount display</p>
              <p className="mt-1">{precision} decimal places, symbol {serverConfig.currency_symbol_position === "after" ? "after" : "before"} the amount.</p>
              <a href="/billing/settings" className="mt-2 inline-block text-brand-700 underline">Change in Billing Configuration → General</a>
            </div>
            <SettingsField label="Enable Multi-Currency" icon={Globe} description="Shows the manual exchange rates below, used only when no fetched rate is available (documents in other currencies are always allowed)">
              {yesNo("Enable Multi-Currency", form.enable_multi_currency, (v) => updateField("enable_multi_currency", v))}
            </SettingsField>
            {form.enable_multi_currency && ["usd", "inr", "gbp", "eur", "aed"].map((c) => (
              <SettingsField key={c} label={`Exchange Rate: ${c.toUpperCase()}`} icon={DollarSign} description={`1 ${c.toUpperCase()} = X home currency`}>
                <input aria-label={`Exchange Rate: ${c.toUpperCase()}`} type="number" min="0" step="0.000001" value={form[`exchange_rate_${c}`]}
                  onChange={(e) => updateField(`exchange_rate_${c}`, e.target.value)} className={inputClass} />
              </SettingsField>
            ))}
          </Section>

          <Section section={SECTIONS[3]}>
            <SettingsField label="Default Payment Terms" icon={DollarSign} description="Default payment terms assigned to new invoices">
              <select aria-label="Default Payment Terms" value={form.default_payment_terms} onChange={(e) => updateField("default_payment_terms", e.target.value)} className={inputClass}>
                {PAYMENT_TERMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </SettingsField>
            <SettingsField label="Late Payment Fee (%)" icon={Percent} description="Percentage fee applied to overdue invoices">
              <input aria-label="Late Payment Fee (%)" type="number" min="0" step="0.01" value={form.late_payment_fee_percentage} onChange={(e) => updateField("late_payment_fee_percentage", e.target.value)} className={inputClass} />
            </SettingsField>
            <SettingsField label="Late Payment Flat Fee" icon={DollarSign} description="Flat fee applied to overdue invoices">
              <input aria-label="Late Payment Flat Fee" type="number" min="0" step="0.01" value={form.late_payment_fee_flat} onChange={(e) => updateField("late_payment_fee_flat", e.target.value)} className={inputClass} />
            </SettingsField>
          </Section>

          <Section section={SECTIONS[4]}>
            <SettingsField label="Default Tax Rate" icon={Percent} description="Default tax rate applied to invoices">
              <select aria-label="Default Tax Rate" value={String(form.default_tax_rate_id)} onChange={(e) => updateField("default_tax_rate_id", e.target.value)} className={inputClass}>
                <option value="">None</option>
                {taxRateOptions.map((r) => (
                  <option key={r.id} value={r.id}>{r.name} ({formatTaxRatePercent(r.rate)}){r.is_active === false ? " - inactive" : ""}</option>
                ))}
              </select>
              <p className="mt-1 text-xs text-slate-500">{taxRateHint}</p>
            </SettingsField>
            <div className="rounded-3xl border border-dashed border-slate-300 bg-white p-5 text-sm text-slate-600" data-testid="tax-defaults-summary">
              <p className="font-semibold text-slate-800">How tax is shown and calculated</p>
              <p className="mt-1">Label “{taxLabel}”, prices {taxMethod} of tax. A customer's own tax rules and a line's own rate always win over these defaults.</p>
              <a href="/billing/settings" className="mt-2 inline-block text-brand-700 underline">Change in Billing Configuration → Tax</a>
            </div>
          </Section>

          <Section section={SECTIONS[5]}>
            <SettingsField label="Entity Terminology" icon={Users} description={`Customize what ${entityLabel}s are called throughout the system`}>
              <select aria-label="Entity Terminology" value={form.relationship_terminology} onChange={(e) => updateField("relationship_terminology", e.target.value)} className={inputClass}>
                {TERMINOLOGY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              <p className="mt-1 text-xs text-slate-500">Only labels change; data and links are unaffected.</p>
            </SettingsField>
          </Section>

          <Section section={SECTIONS[6]}>
            <SettingsField label="Default Due Days" icon={Calendar} description="Days from the issue date until payment is due, when no payment term is chosen on the invoice">
              <input aria-label="Default Due Days" type="number" min="0" max="365" value={form.default_due_days} onChange={(e) => updateField("default_due_days", e.target.value)} className={inputClass} />
              <p className="mt-1 text-xs text-slate-500">An invoice issued today would be due {dueExample}.</p>
            </SettingsField>
            <SettingsField label="Fiscal Year Start" icon={Calendar} description="Start month of your fiscal year; shown as your fiscal year in the billing workspace">
              <select aria-label="Fiscal Year Start" value={form.fiscal_year_start} onChange={(e) => updateField("fiscal_year_start", e.target.value)} className={inputClass}>
                {FISCAL_MONTHS.map((m, i) => <option key={m} value={`${String(i + 1).padStart(2, "0")}-01`}>{m}</option>)}
              </select>
            </SettingsField>
            <SettingsField label="Payment Reminder Days Before Due" icon={Calendar} description="Number of days before due date to send payment reminders">
              <input aria-label="Payment Reminder Days Before Due" type="number" min="0" value={form.payment_reminder_days_before} onChange={(e) => updateField("payment_reminder_days_before", e.target.value)} className={inputClass} />
            </SettingsField>
          </Section>

          <Section section={SECTIONS[7]}>
            <SettingsField label="Invoice Template" icon={Palette} description="Standard shows every column; Compact is tighter (applies to the PDF, emails and public page)">
              <select aria-label="Invoice Template" value={form.invoice_template} onChange={(e) => updateField("invoice_template", e.target.value)} className={inputClass}>
                <option value="standard">Standard</option>
                <option value="compact">Compact</option>
                {!knownTemplate && <option value={form.invoice_template}>{form.invoice_template} (shown as Standard)</option>}
              </select>
            </SettingsField>
            <SettingsField label="Invoice Watermark" icon={FileText} description="Text on the PDF and public page. Leave empty for automatic DRAFT / PAID / VOID by status.">
              <input aria-label="Invoice Watermark" type="text" maxLength={40} value={form.invoice_watermark} onChange={(e) => updateField("invoice_watermark", e.target.value)} className={inputClass} placeholder="e.g. COPY" />
            </SettingsField>
            <SettingsField label="Show Tax Breakdown" icon={Receipt} description="Show the tax lines on invoices">
              {yesNo("Show Tax Breakdown", form.show_tax_breakdown, (v) => updateField("show_tax_breakdown", v))}
            </SettingsField>
            <SettingsField label="Show Discount" icon={Receipt} description="Show the discount line when an invoice has one">
              {yesNo("Show Discount", form.show_discount, (v) => updateField("show_discount", v))}
            </SettingsField>
            <SettingsField label="Show Shipping" icon={Receipt} description="Show the shipping line when an invoice has one">
              {yesNo("Show Shipping", form.show_shipping, (v) => updateField("show_shipping", v))}
            </SettingsField>
            <SettingsField label="Terms & Conditions" icon={FileText} description="Default terms and conditions printed on invoices">
              <textarea aria-label="Terms & Conditions" rows={4} value={form.invoice_terms_and_conditions} onChange={(e) => updateField("invoice_terms_and_conditions", e.target.value)} className={inputClass} />
            </SettingsField>
          </Section>

          <Section section={SECTIONS[8]}>
            <SettingsField label="Auto-Apply Credits" icon={ToggleLeft} description="Automatically apply available credit notes to new invoices">
              {yesNo("Auto-Apply Credits", form.enable_auto_apply_credits, (v) => updateField("enable_auto_apply_credits", v))}
            </SettingsField>
            <SettingsField label="Auto-Send Invoices" icon={Send} description={`Automatically send invoices to ${entityPluralLower} when finalized`}>
              {yesNo("Auto-Send Invoices", form.auto_send_invoices, (v) => updateField("auto_send_invoices", v))}
            </SettingsField>
            <SettingsField label="Auto-Send Receipts" icon={Send} description={`Automatically send payment receipts to ${entityPluralLower}`}>
              {yesNo("Auto-Send Receipts", form.auto_send_receipts, (v) => updateField("auto_send_receipts", v))}
            </SettingsField>
            <SettingsField label="Auto Dunning" icon={ToggleLeft} description="Automatically escalate dunning process for overdue invoices">
              {yesNo("Auto Dunning", form.auto_dunning, (v) => updateField("auto_dunning", v))}
            </SettingsField>
            <SettingsField label="Dunning Level Count" icon={Hash} description="How many of the Collections dunning levels are used (the first N active levels)">
              <input aria-label="Dunning Level Count" type="number" min="1" max="10" value={form.dunning_level_count} onChange={(e) => updateField("dunning_level_count", e.target.value)} className={inputClass} />
            </SettingsField>
          </Section>

          <Section section={SECTIONS[9]}>
            <SettingsField label="Draft Behaviour" icon={Wrench} description="What Save does in the invoice form: keep a draft for review, or issue it immediately (numbered, and emailed if Auto-Send is on)">
              <select aria-label="Draft Behaviour" value={form.draft_behaviour} onChange={(e) => updateField("draft_behaviour", e.target.value)} className={inputClass}>
                <option value="save_as_draft">Save as draft</option>
                <option value="auto_finalize">Issue immediately</option>
                {form.draft_behaviour === "send_for_approval" && <option value="send_for_approval">Send for approval (not available: kept as a draft)</option>}
              </select>
            </SettingsField>
            <SettingsField planned label="Enable Revenue Recognition" icon={ToggleLeft} description="Today revenue schedules are always available on the Revenue page">
              <select aria-label="Enable Revenue Recognition" value={String(form.enable_revenue_recognition)} onChange={(e) => updateField("enable_revenue_recognition", e.target.value === "true")} className={inputClass}>
                <option value="true">Enabled</option>
                <option value="false">Disabled</option>
              </select>
            </SettingsField>
          </Section>
        </div>
      </div>

      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <Button key="refresh" variant="secondary" size="md" onClick={fetchSettings} icon={RefreshCw}>
          Refresh
        </Button>
        <Button key="save" variant="primary" size="md" onClick={handleSave} disabled={!hasChanges || saving || Boolean(validationError)} loading={saving} icon={Save}>
          Save Changes
        </Button>
      </SettingsSaveBar>
    </div>
  );
}
