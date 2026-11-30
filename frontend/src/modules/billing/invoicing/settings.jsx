import { useState, useEffect, useRef, Children, cloneElement, isValidElement, useId } from "react";
import { Save, RefreshCw, AlertCircle, CheckCircle, Hash, DollarSign, Percent, Mail, Phone, FileText, ToggleLeft, Calendar, Globe, Image, Settings } from "lucide-react";
import { PageHeader, Button, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";

const inputClass =
  "block w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 placeholder:text-slate-500 transition-colors focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30";
import { settingsApi, taxApi } from "../../../service/billingService";
import { getCurrencySelectOptions } from "../../../utils/currency";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { ErrorState } from "../../../components/billing-shared";
import { useTerminology } from "../utils/TerminologyContext";

const TERMINOLOGY_OPTIONS = [
  { value: "customer", label: "Customer" },
  { value: "client", label: "Client" },
  { value: "patient", label: "Patient" },
  { value: "member", label: "Member" },
  { value: "tenant", label: "Tenant" },
  { value: "subscriber", label: "Subscriber" },
];

// DEPRECATED: This component uses settingsApi which aliases to BillingConfiguration.
// Prefer the master settings at billing/dashboard/settings.jsx for all billing config.
// This page is retained for backward compatibility with existing invoice-specific routing.

function SettingsField({ label, icon: Icon, children, description }) {
  // Programmatically associate the visible label with the card's control:
  // give the first native input/select/textarea child an id and point a
  // <label htmlFor> at it. Cards wrapping a composite control fall back to
  // a labelled group so the controls still get the card title as context.
  const uid = useId();
  const labelId = `${uid}-label`;
  let controlId = null;
  const content = Children.map(children, (child) => {
    if (controlId || !isValidElement(child) || !["input", "select", "textarea"].includes(child.type)) return child;
    controlId = child.props.id || `${uid}-control`;
    return child.props.id ? child : cloneElement(child, { id: controlId });
  });
  return (
    <div role={controlId ? undefined : "group"} aria-labelledby={controlId ? undefined : labelId} className="bg-white border border-slate-200 rounded-3xl p-6">
      <div className="flex items-center gap-3 mb-4">
        <div className="h-10 w-10 rounded-xl bg-gradient-to-r from-brand to-brand-hover text-white flex items-center justify-center">
          <Icon size={20} />
        </div>
        <div>
          <h3 className="text-base font-semibold text-slate-800"><label id={labelId} htmlFor={controlId || undefined}>{label}</label></h3>
          {description && <p className="text-xs text-slate-500 mt-0.5">{description}</p>}
        </div>
      </div>
      {content}
    </div>
  );
}

// Groups related SettingsField cards under a heading in a responsive two-
// column grid -- the page previously stacked ~25 single-field cards in one
// full-width column with no grouping.
function SettingsSection({ title, children }) {
  return (
    <section aria-label={title}>
      <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</h2>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">{children}</div>
    </section>
  );
}

const CURRENCY_OPTIONS = getCurrencySelectOptions();

const FISCAL_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function normalizeFiscalStart(value) {
  const v = String(value || "").trim().toLowerCase();
  const byName = FISCAL_MONTHS.findIndex((m) => m.toLowerCase() === v);
  if (byName >= 0) return `${String(byName + 1).padStart(2, "0")}-01`;
  const m = /^(\d{2})-\d{2}$/.exec(v);
  return m ? `${m[1]}-01` : "01-01";
}

export default function InvoiceSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const timerRef = useRef(null);
  const [taxRates, setTaxRates] = useState([]);
  const [taxRatesError, setTaxRatesError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  // useTerminology() exposes singular/plural; lower-case forms come from getLabel.
  const { singular: entityLabel, getLabel } = useTerminology();
  const entityPluralLower = getLabel("pluralLower");

  const [form, setForm] = useState({
    relationship_terminology: "customer",
    default_currency: "USD",
    fiscal_year_start: "01-01",
    default_payment_terms: "net_30",
    invoice_prefix: "INV-",
    quote_prefix: "QTE-",
    auto_generate_invoice_number: true,
    invoice_number_format: "PREFIX-{YYYY}-{SEQ}",
    default_tax_rate_id: "",
    enable_auto_apply_credits: true,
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
    // Exchange Rates (Phase 1)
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
        invoice_prefix: settings.invoice_prefix || "INV-",
        quote_prefix: settings.quote_prefix || "QTE-",
        auto_generate_invoice_number: settings.auto_generate_invoice_number ?? true,
        invoice_number_format: settings.invoice_number_format || "PREFIX-{YYYY}-{SEQ}",
        default_tax_rate_id: settings.default_tax_rate_id || "",
        enable_auto_apply_credits: settings.enable_auto_apply_credits ?? true,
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
        // Exchange Rates (Phase 1)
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

  async function handleSave() {
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      // These fields are Optional[int]/Optional[Decimal] on the backend
      // (BillingConfigurationUpdate) but default to "" in this form's local
      // state whenever unset -- Pydantic rejects an empty string for a
      // numeric field with a 422 ("unable to parse string as an integer"),
      // so every save failed whenever any of these was blank. Same
      // empty-string-to-null coercion already used by tax/settings.jsx's
      // handleSave for this exact default_tax_rate_id field.
      const payload = {
        ...form,
        default_tax_rate_id: form.default_tax_rate_id ? Number(form.default_tax_rate_id) : null,
        dunning_level_count: form.dunning_level_count !== "" ? Number(form.dunning_level_count) : null,
        payment_reminder_days_before: form.payment_reminder_days_before !== "" ? Number(form.payment_reminder_days_before) : null,
        late_payment_fee_percentage: form.late_payment_fee_percentage !== "" ? form.late_payment_fee_percentage : null,
        late_payment_fee_flat: form.late_payment_fee_flat !== "" ? form.late_payment_fee_flat : null,
        exchange_rate_usd: form.exchange_rate_usd !== "" ? form.exchange_rate_usd : null,
        exchange_rate_inr: form.exchange_rate_inr !== "" ? form.exchange_rate_inr : null,
        exchange_rate_gbp: form.exchange_rate_gbp !== "" ? form.exchange_rate_gbp : null,
        exchange_rate_eur: form.exchange_rate_eur !== "" ? form.exchange_rate_eur : null,
        exchange_rate_aed: form.exchange_rate_aed !== "" ? form.exchange_rate_aed : null,
      };
      await settingsApi.update(payload);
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
    setForm((prev) => {
      const updated = { ...prev, [key]: value };
      return updated;
    });
    setSaved(false);
  }

  const header = (extraActions = []) => (
    <PageHeader
      icon={Settings}
      title="Invoice Settings"
      description="Configure invoice module preferences"
      crumbs={[{ label: "Billing", href: "/billing" }, { label: "Invoices", href: "/billing/invoices" }, { label: "Settings" }]}
      actions={extraActions}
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

  const numberingPreview = (() => {
    const now = new Date();
    const yyyy = String(now.getFullYear());
    const mm = String(now.getMonth() + 1).padStart(2, "0");
    return (form.invoice_number_format || "PREFIX-{SEQ}")
      .replace("PREFIX", form.invoice_prefix || "INV-")
      .replace("{YYYYMM}", `${yyyy}${mm}`)
      .replace("{YYYY}", yyyy)
      .replace("{MM}", mm)
      .replace("{SEQ}", "000001");
  })();

  // TaxRateResponse exposes `is_active` (bool) -- it has no `status` field, so
  // the old `r.status === "active"` filter dropped every rate and left this
  // dropdown permanently empty. A saved default that has since been
  // deactivated is still listed (marked inactive) so the select shows the
  // real stored value instead of silently reading "None".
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

      <div className="mb-6 grid grid-cols-1 gap-4 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:grid-cols-2 md:grid-cols-4">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">Number Preview</p>
          <p className="mt-1 text-lg font-bold text-slate-900 truncate" title={numberingPreview}>{numberingPreview}</p>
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

      <div className="space-y-8">
        <SettingsSection title="General">
          <SettingsField label="Entity Terminology" icon={Globe} description={`Customize what ${entityLabel}s are called throughout the system`}>
            <select aria-label="Entity Terminology" value={form.relationship_terminology} onChange={(e) => updateField("relationship_terminology", e.target.value)}
              className={inputClass}>
              {TERMINOLOGY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </SettingsField>

          <SettingsField label="Default Currency" icon={Globe} description="Default currency for invoices and transactions">
            <select aria-label="Default Currency" value={form.default_currency} onChange={(e) => updateField("default_currency", e.target.value)}
              className={inputClass}>
              {CURRENCY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </SettingsField>

          <SettingsField label="Fiscal Year Start" icon={Calendar} description="Start month of your fiscal year for revenue recognition">
            <select aria-label="Fiscal Year Start" value={form.fiscal_year_start} onChange={(e) => updateField("fiscal_year_start", e.target.value)}
              className={inputClass}>
              {FISCAL_MONTHS.map((m, i) => (
                <option key={m} value={`${String(i + 1).padStart(2, "0")}-01`}>{m}</option>
              ))}
            </select>
          </SettingsField>

          <SettingsField label="Default Payment Terms" icon={DollarSign} description="Default payment terms assigned to new invoices">
            <select aria-label="Default Payment Terms" value={form.default_payment_terms} onChange={(e) => updateField("default_payment_terms", e.target.value)}
              className={inputClass}>
              <option value="due_on_receipt">Due on Receipt</option>
              <option value="net_7">Net 7</option>
              <option value="net_10">Net 10</option>
              <option value="net_15">Net 15</option>
              <option value="net_30">Net 30</option>
              <option value="net_45">Net 45</option>
              <option value="net_60">Net 60</option>
              <option value="net_90">Net 90</option>
            </select>
          </SettingsField>
        </SettingsSection>

        <SettingsSection title="Invoice Numbering">
          <SettingsField label="Invoice Numbering Prefix" icon={Hash} description="Prefix used when auto-generating invoice numbers">
            <input aria-label="Invoice Numbering Prefix" type="text" value={form.invoice_prefix} onChange={(e) => updateField("invoice_prefix", e.target.value)}
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Invoice Numbering Format" icon={Hash} description="Pattern for generating invoice numbers">
            <select aria-label="Invoice Numbering Format" value={form.invoice_number_format} onChange={(e) => updateField("invoice_number_format", e.target.value)}
              className={inputClass}>
              <option value="PREFIX-{SEQ}">Simple Sequential (INV-000001)</option>
              <option value="PREFIX-{YYYY}-{SEQ}">Annual Sequential (INV-2026-000001)</option>
              <option value="PREFIX-{YYYYMM}-{SEQ}">Monthly Sequential (INV-202601-000001)</option>
              <option value="PREFIX-{YYYY}-{MM}-{SEQ}">Year-Month-Seq (INV-2026-01-000001)</option>
              <option value="PREFIX-{MM}-{YYYY}-{SEQ}">Month-Year-Seq (INV-01-2026-000001)</option>
            </select>
            <p className="mt-1 text-xs text-slate-500">Preview: {numberingPreview}</p>
          </SettingsField>

          <SettingsField label="Auto-Generate Invoice Numbers" icon={ToggleLeft} description="Automatically generate invoice numbers using the configured prefix/format">
            <select aria-label="Auto-Generate Invoice Numbers" value={String(form.auto_generate_invoice_number)} onChange={(e) => updateField("auto_generate_invoice_number", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>
        </SettingsSection>

        <SettingsSection title="Tax & Late Fees">
          <SettingsField label="Default Tax Rate" icon={Percent} description="Default tax rate applied to invoices">
            <select aria-label="Default Tax Rate" aria-describedby="default-tax-rate-hint" value={form.default_tax_rate_id} onChange={(e) => updateField("default_tax_rate_id", e.target.value)}
              className={inputClass}>
              <option value="">None</option>
              {taxRateOptions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({formatTaxRatePercent(r.rate)}){r.is_active === false ? " — inactive" : ""}
                </option>
              ))}
            </select>
            <p id="default-tax-rate-hint" className={`mt-1 text-xs ${taxRatesError ? "text-red-600" : "text-slate-500"}`}>{taxRateHint}</p>
          </SettingsField>

          <SettingsField label="Late Payment Fee (%)" icon={Percent} description="Percentage fee applied to overdue invoices">
            <input aria-label="Late Payment Fee (%)" type="number" min="0" max="100" step="0.1" value={form.late_payment_fee_percentage} onChange={(e) => updateField("late_payment_fee_percentage", e.target.value)}
              placeholder="e.g. 1.5"
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Late Payment Flat Fee" icon={DollarSign} description="Flat fee applied to overdue invoices">
            <input aria-label="Late Payment Flat Fee" type="number" min="0" step="0.01" value={form.late_payment_fee_flat} onChange={(e) => updateField("late_payment_fee_flat", e.target.value)}
              placeholder="e.g. 25.00"
              className={inputClass} />
          </SettingsField>
        </SettingsSection>

        <SettingsSection title="Automation">
          <SettingsField label="Auto-Apply Credits" icon={ToggleLeft} description="Automatically apply available credit notes to new invoices">
            <select aria-label="Auto-Apply Credits" value={String(form.enable_auto_apply_credits)} onChange={(e) => updateField("enable_auto_apply_credits", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          <SettingsField label="Auto-Send Invoices" icon={ToggleLeft} description={`Automatically send invoices to ${entityPluralLower} when finalized`}>
            <select aria-label="Auto-Send Invoices" value={String(form.auto_send_invoices)} onChange={(e) => updateField("auto_send_invoices", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          <SettingsField label="Auto-Send Receipts" icon={ToggleLeft} description={`Automatically send payment receipts to ${entityPluralLower}`}>
            <select aria-label="Auto-Send Receipts" value={String(form.auto_send_receipts)} onChange={(e) => updateField("auto_send_receipts", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          <SettingsField label="Enable Revenue Recognition" icon={ToggleLeft} description="Enable ASC 606 revenue recognition schedules">
            <select aria-label="Enable Revenue Recognition" value={String(form.enable_revenue_recognition)} onChange={(e) => updateField("enable_revenue_recognition", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>
        </SettingsSection>

        <SettingsSection title="Reminders & Dunning">
          <SettingsField label="Payment Reminder Days Before Due" icon={Calendar} description="Number of days before due date to send payment reminders">
            <input aria-label="Payment Reminder Days Before Due" type="number" min="1" value={form.payment_reminder_days_before} onChange={(e) => updateField("payment_reminder_days_before", e.target.value)}
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Auto Dunning" icon={ToggleLeft} description="Automatically escalate dunning process for overdue invoices">
            <select aria-label="Auto Dunning" value={String(form.auto_dunning)} onChange={(e) => updateField("auto_dunning", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          <SettingsField label="Dunning Level Count" icon={Hash} description="Number of dunning levels before escalation">
            <input aria-label="Dunning Level Count" type="number" min="1" max="10" value={form.dunning_level_count} onChange={(e) => updateField("dunning_level_count", e.target.value)}
              className={inputClass} />
          </SettingsField>
        </SettingsSection>

        <SettingsSection title="Multi-Currency">
          <SettingsField label="Enable Multi-Currency" icon={Globe} description="Allow invoices and transactions in multiple currencies">
            <select aria-label="Enable Multi-Currency" value={String(form.enable_multi_currency)} onChange={(e) => updateField("enable_multi_currency", e.target.value === "true")}
              className={inputClass}>
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </SettingsField>

          {form.enable_multi_currency && (
            <>
              <SettingsField label="Exchange Rate: USD" icon={DollarSign} description="1 USD = X home currency (e.g., 1 USD = 83 INR)">
                <input aria-label="Exchange Rate: USD" type="number" min="0" step="0.000001" value={form.exchange_rate_usd} onChange={(e) => updateField("exchange_rate_usd", e.target.value)}
                  placeholder="e.g. 1.000000"
                  className={inputClass} />
              </SettingsField>

              <SettingsField label="Exchange Rate: INR" icon={DollarSign} description="1 INR = X home currency (e.g., 1 INR = 0.012 USD)">
                <input aria-label="Exchange Rate: INR" type="number" min="0" step="0.000001" value={form.exchange_rate_inr} onChange={(e) => updateField("exchange_rate_inr", e.target.value)}
                  placeholder="e.g. 0.012000"
                  className={inputClass} />
              </SettingsField>

              <SettingsField label="Exchange Rate: GBP" icon={DollarSign} description="1 GBP = X home currency (e.g., 1 GBP = 1.25 USD)">
                <input aria-label="Exchange Rate: GBP" type="number" min="0" step="0.000001" value={form.exchange_rate_gbp} onChange={(e) => updateField("exchange_rate_gbp", e.target.value)}
                  placeholder="e.g. 1.250000"
                  className={inputClass} />
              </SettingsField>

              <SettingsField label="Exchange Rate: EUR" icon={DollarSign} description="1 EUR = X home currency (e.g., 1 EUR = 1.08 USD)">
                <input aria-label="Exchange Rate: EUR" type="number" min="0" step="0.000001" value={form.exchange_rate_eur} onChange={(e) => updateField("exchange_rate_eur", e.target.value)}
                  placeholder="e.g. 1.080000"
                  className={inputClass} />
              </SettingsField>

              <SettingsField label="Exchange Rate: AED" icon={DollarSign} description="1 AED = X home currency (e.g., 1 AED = 0.27 USD)">
                <input aria-label="Exchange Rate: AED" type="number" min="0" step="0.000001" value={form.exchange_rate_aed} onChange={(e) => updateField("exchange_rate_aed", e.target.value)}
                  placeholder="e.g. 0.270000"
                  className={inputClass} />
              </SettingsField>
            </>
          )}
        </SettingsSection>

        <SettingsSection title="Contact & Branding">
          <SettingsField label="Billing Email" icon={Mail} description="Email address displayed on invoices for billing inquiries">
            <input aria-label="Billing Email" type="email" value={form.billing_email} onChange={(e) => updateField("billing_email", e.target.value)}
              placeholder="billing@example.com"
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Billing Phone" icon={Phone} description="Phone number displayed on invoices for billing inquiries">
            <input aria-label="Billing Phone" type="text" value={form.billing_phone} onChange={(e) => updateField("billing_phone", e.target.value)}
              placeholder="+1 (555) 000-0000"
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Logo URL" icon={Image} description="URL to company logo displayed on invoices">
            <input aria-label="Logo URL" type="url" value={form.logo_url} onChange={(e) => updateField("logo_url", e.target.value)}
              placeholder="https://example.com/logo.png"
              className={inputClass} />
          </SettingsField>

          <SettingsField label="Terms & Conditions" icon={FileText} description="Default terms and conditions printed on invoices">
            <textarea aria-label="Terms & Conditions" value={form.invoice_terms_and_conditions} onChange={(e) => updateField("invoice_terms_and_conditions", e.target.value)}
              rows={3} placeholder="Payment is due within 30 days..."
              className={inputClass} />
          </SettingsField>
        </SettingsSection>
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
