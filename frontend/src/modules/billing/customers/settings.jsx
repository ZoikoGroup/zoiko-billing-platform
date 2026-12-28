import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useRef } from "react";
import { Save, RefreshCw, AlertCircle, Users, Hash, ShieldCheck, Info, CalendarClock, Wallet } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { settingsApi, invalidateConfigCache } from "../../../service/billingService";
import { invalidateGlobalBillingConfig } from "../../../service/billingConfigCache";
import { ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { amountInputProps, amountDecimalsError } from "../../../utils/currency";
import { SettingsSection, SettingRow, settingControlCls } from "../utils/SettingsLayout";
import { KpiGrid, KpiCard } from "../utils/KpiGrid";

// Jump from a summary card to its setting: scroll the row into view and focus the control.
function focusSetting(id) {
  const el = typeof document !== "undefined" ? document.getElementById(id) : null;
  if (!el) return;
  el.scrollIntoView?.({ behavior: "smooth", block: "center" });
  el.focus?.({ preventScroll: true });
}

const FRONTEND_TO_BACKEND = {
  default_customer_type: "default_customer_type",
  customer_numbering_prefix: "customer_numbering_prefix",
  customer_numbering_format: "customer_numbering_format",
  default_payment_terms: "default_payment_terms",
  credit_limit: "credit_limit",
  require_billing_address: "require_billing_address",
  require_tax_id: "require_tax_id",
};

// Canonical values from the backend enums (CustomerType, NumberFormat).
export const CUSTOMER_TYPE_OPTIONS = [
  { value: "business", label: "Business" },
  { value: "individual", label: "Individual" },
  { value: "non_profit", label: "Non-Profit" },
  { value: "government", label: "Government" },
];
// The document-numbering grammar the server renders (render_document_number):
// the prefix carries its own separator, {SEQ} is a 5-digit counter.
export const NUMBER_FORMAT_OPTIONS = [
  { value: "PREFIX-{SEQ}", label: "Prefix + number", example: (p) => `${p}00001` },
  { value: "PREFIX-{YYYY}-{SEQ}", label: "Prefix + year + number", example: (p, d) => `${p}${d.y}-00001` },
  { value: "PREFIX-{YYYYMM}-{SEQ}", label: "Prefix + year-month + number", example: (p, d) => `${p}${d.y}${d.m}-00001` },
  { value: "PREFIX-{YYYY}-{MM}-{SEQ}", label: "Prefix + year + month + number", example: (p, d) => `${p}${d.y}-${d.m}-00001` },
  { value: "PREFIX-{MM}-{YYYY}-{SEQ}", label: "Prefix + month + year + number", example: (p, d) => `${p}${d.m}-${d.y}-00001` },
];
// Same rule as the server (validate_customer_prefix): optional, <= 10 chars.
export function prefixError(prefix) {
  if (!prefix) return null;
  if (prefix.length > 10) return "Use 10 characters or fewer.";
  if (!/^[A-Za-z0-9\-_]+$/.test(prefix)) return "Use only letters, numbers, hyphens and underscores.";
  return null;
}

const BACKEND_TO_FRONTEND = Object.fromEntries(
  Object.entries(FRONTEND_TO_BACKEND)
    .filter(([, v]) => v)
    .map(([k, v]) => [v, k]),
);

// customer_extra_settings is a shared JSON blob: a save merges into the
// loaded value so keys this page doesn't own are never dropped.
function toPayload(form, loadedExtra = {}) {
  const payload = {};
  for (const [frontKey, backKey] of Object.entries(FRONTEND_TO_BACKEND)) {
    if (!backKey) continue;
    let val = form[frontKey];
    if (frontKey === "credit_limit") {
      val = val === "" || val === undefined || val === null ? null : Number(val);
      if (isNaN(val)) val = null;
    }
    if (frontKey === "require_billing_address" || frontKey === "require_tax_id") {
      val = val === "yes";
    }
    payload[backKey] = val;
  }
  const days = form.default_credit_days === "" ? null : Number(form.default_credit_days);
  payload.customer_extra_settings = {
    ...loadedExtra,
    require_billing_address: form.require_billing_address === "yes",
    require_tax_id: form.require_tax_id === "yes",
    default_credit_days: Number.isFinite(days) ? days : null,
    block_invoices_over_credit_limit: form.block_invoices_over_credit_limit === "yes",
  };
  return payload;
}

// BUG-13: these five settings are stored server-side (BillingConfiguration
// columns). Fallbacks apply only when a key is absent from the response,
// including the legacy customer_extra_settings blob written by older builds.
function toForm(settings) {
  return {
    default_customer_type: settings.default_customer_type || "business",
    customer_numbering_prefix: settings.customer_numbering_prefix ?? "CUST-",
    customer_numbering_format: settings.customer_numbering_format || "PREFIX-{SEQ}",
    default_payment_terms: settings.default_payment_terms || "net_30",
    credit_limit: settings.credit_limit != null ? String(settings.credit_limit) : "",
    default_credit_days: settings.customer_extra_settings?.default_credit_days != null ? String(settings.customer_extra_settings.default_credit_days) : "",
    require_billing_address: settings.require_billing_address ?? settings.customer_extra_settings?.require_billing_address ? "yes" : "no",
    require_tax_id: settings.require_tax_id ?? settings.customer_extra_settings?.require_tax_id ? "yes" : "no",
    block_invoices_over_credit_limit: settings.customer_extra_settings?.block_invoices_over_credit_limit ? "yes" : "no",
  };
}

const controlCls = settingControlCls;

const PAYMENT_TERMS = [
  { value: "due_on_receipt", label: "Due on receipt", days: 0 },
  { value: "net_15", label: "Net 15", days: 15 },
  { value: "net_30", label: "Net 30", days: 30 },
  { value: "net_45", label: "Net 45", days: 45 },
  { value: "net_60", label: "Net 60", days: 60 },
  { value: "net_90", label: "Net 90", days: 90 },
];

const DEFAULTS = {
  default_customer_type: "business",
  customer_numbering_prefix: "CUST-",
  customer_numbering_format: "PREFIX-{SEQ}",
  default_payment_terms: "net_30",
  credit_limit: "",
  default_credit_days: "",
  require_billing_address: "no",
  require_tax_id: "no",
  block_invoices_over_credit_limit: "no",
};

export default function CustomerSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const timerRef = useRef(null);

  const [form, setForm] = useState(DEFAULTS);
  const [loadedExtra, setLoadedExtra] = useState({});
  const [orgCurrency, setOrgCurrency] = useState("");
  const [original, setOriginal] = useState(DEFAULTS);

  const hasChanges = Object.keys(form).some((key) => form[key] !== original[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const [confirmRefresh, setConfirmRefresh] = useState(false);

  // Refresh replaces the form with the saved values, so unsaved edits must
  // be confirmed before they are thrown away (same as pricing/quotation settings).
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  useEffect(() => {
    fetchSettings();
  }, []);

  async function fetchSettings() {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      const data = await settingsApi.get();
      const values = toForm(data || {});
      setLoadedExtra(data?.customer_extra_settings || {});
      setOrgCurrency(data?.base_currency || data?.default_currency || "");
      setForm(values);
      setOriginal(values);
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
      await settingsApi.update(toPayload(form, loadedExtra));
      // The customer create form (and other config readers) must see the new
      // default type / numbering / requirements on their next read, not a
      // cached snapshot (same as Product Settings).
      invalidateConfigCache();
      invalidateGlobalBillingConfig();
      setOriginal({ ...form });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  const prefixProblem = prefixError(form.customer_numbering_prefix);
  const now = new Date();
  const dateParts = { y: String(now.getFullYear()), m: String(now.getMonth() + 1).padStart(2, "0") };
  const formatOption = NUMBER_FORMAT_OPTIONS.find((o) => o.value === form.customer_numbering_format) || NUMBER_FORMAT_OPTIONS[0];
  const exampleCode = formatOption.example(form.customer_numbering_prefix || "", dateParts);
  const termDays = PAYMENT_TERMS.find((t) => t.value === form.default_payment_terms)?.days;
  const creditLimitProblem = form.credit_limit !== "" && !(Number(form.credit_limit) >= 0) ? "Enter 0 or a positive amount, or leave it empty." : amountDecimalsError(form.credit_limit, orgCurrency, "Credit limit");
  const daysNum = Number(form.default_credit_days);
  const creditDaysProblem = form.default_credit_days !== "" && !(Number.isInteger(daysNum) && daysNum >= 0 && daysNum <= 365)
    ? "Enter a whole number of days from 0 to 365, or leave it empty." : null;
  const invalid = Boolean(prefixProblem || creditLimitProblem || creditDaysProblem);
  const termLabel = PAYMENT_TERMS.find((t) => t.value === form.default_payment_terms)?.label || form.default_payment_terms;
  const limitNum = Number(form.credit_limit);
  const hasLimit = form.credit_limit !== "" && Number.isFinite(limitNum) && limitNum > 0;
  const requiredList = [form.require_billing_address === "yes" && "Billing address", form.require_tax_id === "yes" && "Tax ID"].filter(Boolean);
  const prefixShown = prefixProblem ? "" : (form.customer_numbering_prefix || "");

  function updateField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setSaved(false);
  }

  if (loading) {
    return (
      <SettingsPageShell title="Customer Settings" description="Defaults and rules for new customers" icon={Users} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Customers", href: "/billing/customers" }, { label: "Settings" }]}>
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-brand-600" />
        </div>
      </SettingsPageShell>
    );
  }

  // A failed load must not render editable defaults: Save would overwrite the
  // real payment terms / credit limit / notification settings with them.
  if (loadFailed) {
    return (
      <SettingsPageShell title="Customer Settings" description="Defaults and rules for new customers" icon={Users} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Customers", href: "/billing/customers" }, { label: "Settings" }]}>
        <ErrorState title="Couldn't load customer settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  return (
    <SettingsPageShell title="Customer Settings" description="Defaults and rules for new customers" icon={Users} crumbs={[{ label: "Billing", href: "/billing" }, { label: "Customers", href: "/billing/customers" }, { label: "Settings" }]}>

      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved customer settings and discards your unsaved edits."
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
        <KpiGrid count={4} label="Current customer settings at a glance">
          <KpiCard label="Payment terms" value={termLabel} icon={CalendarClock} tone="sky"
            hint={form.default_credit_days === "" ? (termDays != null ? `Credit follows terms · ${termDays}d` : "Credit follows terms") : `Credit days: ${form.default_credit_days}`}
            onClick={() => focusSetting("cs-terms")} tooltip="Payment terms and credit days given to new customers. Click to edit." />
          <KpiCard label="Credit limit" value={hasLimit ? `${limitNum.toLocaleString()}${orgCurrency ? ` ${orgCurrency}` : ""}` : "No limit"} icon={Wallet} tone="emerald"
            hint={form.block_invoices_over_credit_limit === "yes" ? "Over limit: invoice blocked" : "Over limit: warning only"}
            onClick={() => focusSetting("cs-limit")} tooltip="The most a new customer may owe at once, and what happens when an invoice goes over it. Click to edit." />
          <KpiCard label="Next customer code" icon={Hash} tone="violet" exact={exampleCode}
            value={<><span className="text-violet-600">{prefixShown}</span>{exampleCode.slice(prefixShown.length)}</>}
            valueClassName="font-mono text-xl text-slate-900" hint={formatOption.label}
            onClick={() => focusSetting("cs-prefix")} tooltip="The code a new customer gets when none is typed. Click to change the prefix or format." />
          <KpiCard label="Required details" value={`${requiredList.length} of 2`} icon={ShieldCheck} tone="amber"
            hint={requiredList.length ? requiredList.join(" + ") : "Nothing extra required"} progress={(requiredList.length / 2) * 100}
            onClick={() => focusSetting("cs-addr")} tooltip="Details a customer must have before it can be created or edited. Click to change." />
        </KpiGrid>

        <div className="flex items-start gap-3 rounded-2xl border border-sky-100 bg-gradient-to-r from-sky-50/80 to-white px-4 py-3 text-sm text-sky-900">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white text-sky-600 shadow-sm ring-1 ring-sky-100"><Info size={15} /></span>
          <p>These settings apply to <strong>new</strong> customers and to the checks made when customers are saved or invoiced. Existing customers keep their own values, which you can change on each customer. The cards above update as you edit.</p>
        </div>

        <SettingsSection icon={Users} title="New customer defaults" description="Pre-filled on the New Customer form. Whoever creates the customer can still change them.">
          <SettingRow label="Customer type" htmlFor="cs-type" hint="Selected automatically when a customer is created without choosing a type.">
            <FullLabelSelect id="cs-type" aria-label="Default customer type" value={form.default_customer_type} onChange={(e) => updateField("default_customer_type", e.target.value)} className={controlCls(false)}>
              {CUSTOMER_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Payment terms" htmlFor="cs-terms" hint="How long new customers have to pay an invoice. Sets each invoice's due date.">
            <FullLabelSelect id="cs-terms" aria-label="Default payment terms" value={form.default_payment_terms} onChange={(e) => updateField("default_payment_terms", e.target.value)} className={controlCls(false)}>
              {PAYMENT_TERMS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Credit days" htmlFor="cs-days"
            hint={<>Optional. Leave empty to follow the payment terms{termDays != null ? <> (currently <strong className="text-slate-700">{termDays} {termDays === 1 ? "day" : "days"}</strong>)</> : null}. Set a number only if credit should differ from the terms.</>}>
            <input id="cs-days" type="number" aria-label="Default credit days" min="0" max="365" step="1" inputMode="numeric"
              placeholder={termDays != null ? `${termDays} (from payment terms)` : "From payment terms"}
              value={form.default_credit_days} onChange={(e) => updateField("default_credit_days", e.target.value)}
              aria-invalid={creditDaysProblem ? "true" : undefined} className={controlCls(creditDaysProblem)} />
            {creditDaysProblem && <p role="alert" className="mt-1 text-xs text-red-600">{creditDaysProblem}</p>}
          </SettingRow>
          <SettingRow label="Credit limit" htmlFor="cs-limit"
            hint={<>The most a new customer may owe at once{orgCurrency ? `, in ${orgCurrency}` : ""}. Leave empty or 0 for no limit.</>}>
            <input id="cs-limit" type="number" aria-label="Default credit limit" {...amountInputProps(orgCurrency)} placeholder="No limit"
              value={form.credit_limit} onChange={(e) => updateField("credit_limit", e.target.value)}
              aria-invalid={creditLimitProblem ? "true" : undefined} className={controlCls(creditLimitProblem)} />
            {creditLimitProblem && <p role="alert" className="mt-1 text-xs text-red-600">{creditLimitProblem}</p>}
          </SettingRow>
          <SettingRow label="Currency" hint="New customers are billed in your organization's base currency unless you pick another on the customer.">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
              <span className="font-mono text-sm font-semibold text-slate-800">{orgCurrency || "Not set"}</span>
              <a href="/billing/settings" className="text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">Change in billing settings</a>
            </div>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Hash} title="Customer numbering" description="Used when a customer is created without typing a customer code. Existing codes never change.">
          <SettingRow label="Prefix" htmlFor="cs-prefix" hint="Up to 10 letters, numbers, hyphens or underscores. Include your own separator, e.g. CUST-.">
            <input id="cs-prefix" type="text" aria-label="Customer numbering prefix" maxLength={10} value={form.customer_numbering_prefix}
              onChange={(e) => updateField("customer_numbering_prefix", e.target.value)}
              aria-invalid={prefixProblem ? "true" : undefined} aria-describedby={prefixProblem ? "customer-prefix-hint" : undefined} className={controlCls(prefixProblem)} />
            {prefixProblem && <p id="customer-prefix-hint" role="alert" className="mt-1 text-xs text-red-600">{prefixProblem}</p>}
          </SettingRow>
          <SettingRow label="Format" htmlFor="cs-format" hint="Whether the code includes the year or month the customer was created.">
            <FullLabelSelect id="cs-format" aria-label="Customer numbering format" value={form.customer_numbering_format} onChange={(e) => updateField("customer_numbering_format", e.target.value)}
              aria-describedby="customer-format-example" className={controlCls(false)}>
              {NUMBER_FORMAT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </FullLabelSelect>
            <p id="customer-format-example" className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              Next code looks like
              <span className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{exampleCode}</span>
            </p>
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={ShieldCheck} title="Required details and credit control" description="Checks made when a customer is saved and when an invoice is issued.">
          <SettingRow label="Billing address" htmlFor="cs-addr" hint="Required: a customer can't be created or saved without a billing address.">
            <FullLabelSelect id="cs-addr" aria-label="Require billing address" value={form.require_billing_address} onChange={(e) => updateField("require_billing_address", e.target.value)} className={controlCls(false)}>
              <option value="no">Optional</option>
              <option value="yes">Required</option>
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Tax ID" htmlFor="cs-tax" hint="Required: a customer needs at least one tax identifier (Tax ID, GST, VAT, PAN or TIN).">
            <FullLabelSelect id="cs-tax" aria-label="Require tax ID" value={form.require_tax_id} onChange={(e) => updateField("require_tax_id", e.target.value)} className={controlCls(false)}>
              <option value="no">Optional</option>
              <option value="yes">Required</option>
            </FullLabelSelect>
          </SettingRow>
          <SettingRow label="Over the credit limit" htmlFor="cs-block"
            hint="Warn only: invoice and quote forms show a warning and you can continue. Block: an invoice that takes a customer over their limit can't be issued (drafts can still be saved).">
            <FullLabelSelect id="cs-block" aria-label="Block invoices over credit limit" value={form.block_invoices_over_credit_limit} onChange={(e) => updateField("block_invoices_over_credit_limit", e.target.value)} className={controlCls(false)}>
              <option value="no">Warn only</option>
              <option value="yes">Block the invoice</option>
            </FullLabelSelect>
          </SettingRow>
        </SettingsSection>
      </div>
      <SettingsSaveBar hasChanges={hasChanges} saved={saved}>
        <button onClick={handleRefresh}
          className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-slate-700 bg-slate-100 rounded-lg hover:bg-slate-200 transition-colors">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
        <button onClick={handleSave} disabled={!hasChanges || saving || invalid}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-white bg-brand-600 rounded-lg hover:bg-brand-700 disabled:opacity-50 transition-colors">
          {saving ? <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white" /> : <Save className="h-4 w-4" />}
          Save Changes
        </button>
      </SettingsSaveBar>
    </SettingsPageShell>
  );
}
