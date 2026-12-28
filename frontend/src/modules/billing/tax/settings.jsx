import FullLabelSelect from "../../../components/FullLabelSelect";
import { useState, useEffect, useCallback } from "react";
import { Save, RefreshCw, AlertCircle, AlertTriangle, Percent, Calculator, Info } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { settingsApi, taxApi } from "../../../service/billingService";
import { extractArray, formatTaxRatePercent } from "../../../utils/billing-helpers";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Tax Settings: the one setting edited here is applied by the server.
//   default_tax_rate_id -> BillingConfiguration.default_tax_rate_id, read by
//     services/line_tax.py (_default_tax_rate) when a new quote / invoice line
//     arrives without a rate; it also drives tax_readiness() for the forms.
// How tax is calculated and printed (inclusive/exclusive, automatic tax,
// rounding, label and registration number) is edited once, on the Tax tab of
// Billing settings; it is shown here read-only with a link instead of a second
// editor. The product default rate is edited in Product settings.
// Removed earlier (never applied, or duplicates of the Tax tab): Auto
// Calculation, Tax on Shipping, Tax Inclusive Pricing, Tax Rounding Method,
// Tax Number / VAT ID.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Tax", href: "/billing/tax" }, { label: "Settings" }];
const BILLING_TAX_TAB = "/billing/settings";

const todayIso = () => new Date().toISOString().slice(0, 10);

// Mirrors line_tax._default_tax_rate: only an active rate inside its effective
// dates is ever applied.
export function isUsableRate(rate, today = todayIso()) {
  if (!rate || rate.is_active === false) return false;
  if (rate.effective_from && String(rate.effective_from).slice(0, 10) > today) return false;
  if (rate.effective_to && String(rate.effective_to).slice(0, 10) < today) return false;
  return true;
}

export function validateTaxSettings(form, rates, today = todayIso()) {
  const errors = {};
  if (form.default_tax_rate_id) {
    const rate = rates.find((r) => String(r.id) === String(form.default_tax_rate_id));
    // A rate missing from the list may simply not have loaded: only block a
    // rate we can see is not applied.
    if (rate && !isUsableRate(rate, today)) {
      errors.rate = "This rate is inactive or outside its effective dates, so it is never applied. Choose an active rate or None.";
    }
  }
  return errors;
}

// 100.00 at `pct` percent, priced exclusive or inclusive of tax.
export function taxExample(pct, inclusive) {
  const r = Number(pct) || 0;
  if (inclusive) {
    const net = 100 / (1 + r / 100);
    return { net: net.toFixed(2), tax: (100 - net).toFixed(2), total: "100.00" };
  }
  return { net: "100.00", tax: r.toFixed(2), total: (100 + r).toFixed(2) };
}

function ReadOnlyValue({ value, href, linkLabel, testId }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
      <span data-testid={testId} className="min-w-0 truncate text-sm font-semibold text-slate-800">{value}</span>
      {href && (
        <a href={href} className="shrink-0 text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">{linkLabel}</a>
      )}
    </div>
  );
}

const rateLabel = (r) => `${r.name} (${formatTaxRatePercent(r.rate)})`;

export default function TaxSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);
  const [taxRates, setTaxRates] = useState([]);
  const [ratesError, setRatesError] = useState(null);
  const [config, setConfig] = useState({});
  const [form, setForm] = useState({ default_tax_rate_id: "" });
  const [original, setOriginal] = useState({ default_tax_rate_id: "" });

  const hasChanges = form.default_tax_rate_id !== original.default_tax_rate_id;
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");

  const fetchSettings = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      setSaved(false);
      const [settingsRes, taxRes] = await Promise.allSettled([
        settingsApi.get(),
        taxApi.list({ per_page: 100 }),
      ]);
      // Never present an editable form built from hard-coded defaults: saving
      // it would overwrite the organization's real tax configuration.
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
        setRatesError(null);
      } else {
        setTaxRates([]);
        setRatesError(taxRes.reason?.detail || taxRes.reason?.message || "Failed to load tax rates");
      }
      const values = { default_tax_rate_id: settings.default_tax_rate_id ? String(settings.default_tax_rate_id) : "" };
      setConfig(settings);
      setForm(values);
      setOriginal(values);
    } catch (err) {
      setLoadFailed(true);
      setError(err?.detail || err?.message || "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchSettings(); }, [fetchSettings]);

  const errors = validateTaxSettings(form, taxRates);
  const invalid = Object.keys(errors).length > 0;

  async function handleSave() {
    if (invalid) return;
    try {
      setSaving(true);
      setError(null);
      setSaved(false);
      // Only the one setting this page owns, so it can never write back the
      // Tax-tab values shown below for reference.
      await settingsApi.update({
        default_tax_rate_id: form.default_tax_rate_id ? Number(form.default_tax_rate_id) : null,
      });
      setOriginal({ ...form });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => {
    if (hasChanges) setConfirmRefresh(true);
    else fetchSettings();
  };

  const shellProps = { title: "Tax Settings", description: "The tax rate new quote and invoice lines get by default", icon: Percent, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><Spinner /></SettingsPageShell>;

  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load tax settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const usableRates = taxRates.filter((r) => isUsableRate(r));
  const selectedRate = taxRates.find((r) => String(r.id) === String(form.default_tax_rate_id));
  // A saved rate that is no longer usable stays listed (marked "not applied")
  // so the problem shows and the saved choice can be restored.
  const savedRate = taxRates.find((r) => String(r.id) === String(original.default_tax_rate_id));
  const options = savedRate && !usableRates.includes(savedRate) ? [...usableRates, savedRate] : usableRates;
  const flaggedDefaults = usableRates.filter((r) => r.is_default);

  const taxLabel = (config.tax_label || "").trim() || "Tax";
  const inclusive = config.tax_calculation_method === "inclusive" || config.is_tax_inclusive_default === true;
  const autoTax = config.enable_auto_tax_calculation !== false;
  const perInvoice = config.tax_rounding_method === "per_invoice";
  const productDefault = String(config.default_tax_rate ?? "").trim().replace(/%$/, "");

  const exampleRate = selectedRate && isUsableRate(selectedRate) ? selectedRate : flaggedDefaults[0];
  const examplePct = exampleRate ? Number(exampleRate.rate) || 0 : 10;
  const example = taxExample(examplePct, inclusive);

  let rateDetail;
  if (errors.rate) rateDetail = null;
  else if (selectedRate) {
    rateDetail = (
      <p className="mt-2 text-xs text-slate-500">
        {formatTaxRatePercent(selectedRate.rate)} · {selectedRate.jurisdiction || "No jurisdiction"}
        {selectedRate.currency_code ? ` · ${selectedRate.currency_code} only` : " · any currency"}
      </p>
    );
  } else if (flaggedDefaults.length > 0) {
    rateDetail = (
      <p className="mt-2 text-xs text-slate-500">
        With None, lines use the rate marked default on the Tax Rates page: {flaggedDefaults.map((r) => `${rateLabel(r)}${r.currency_code ? ` for ${r.currency_code}` : ""}`).join(", ")}.
      </p>
    );
  } else {
    rateDetail = (
      <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-700">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>With None and no rate marked default, a line without a product rate gets no tax.</span>
      </p>
    );
  }

  return (
    <SettingsPageShell {...shellProps}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved tax settings and discards your unsaved edits."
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
          <p>
            Choose the tax rate a <strong>new</strong> quote or invoice line gets when nothing more specific applies. Existing documents are not changed.
            How tax is calculated and printed is set on the Tax tab of <a href={BILLING_TAX_TAB} className="font-medium underline hover:no-underline">Billing settings</a> and is shown below for reference.
          </p>
        </div>

        <SettingsSection icon={Percent} title="Default rate" description="The fallback rate for new quote and invoice lines.">
          <SettingRow label="Default Tax Rate" htmlFor="tx-default-rate"
            hint="Applied to a new line that has no rate of its own. A rate on the product, or one mapped to the product or its category, always wins. Leave as None to use the rate marked default on the Tax Rates page.">
            <FullLabelSelect id="tx-default-rate" aria-label="Default Tax Rate" value={form.default_tax_rate_id}
              onChange={(e) => { setForm({ default_tax_rate_id: e.target.value }); setSaved(false); }}
              aria-invalid={errors.rate ? "true" : undefined} className={settingControlCls(errors.rate)}>
              <option value="">None</option>
              {options.map((r) => (
                <option key={r.id} value={String(r.id)}>{rateLabel(r)}{isUsableRate(r) ? "" : " (not applied)"}</option>
              ))}
            </FullLabelSelect>
            <FieldError>{errors.rate}</FieldError>
            {ratesError ? (
              <p className="mt-2 text-xs text-red-600">Couldn't load tax rates: {ratesError}</p>
            ) : usableRates.length === 0 ? (
              <p className="mt-2 text-xs text-slate-500">No active tax rates yet. <a href="/billing/tax" className="font-medium text-brand-600 underline hover:text-brand-700">Add a tax rate</a> to choose a default.</p>
            ) : rateDetail}
          </SettingRow>

          <SettingRow label="How a line's rate is chosen" hint="The first match wins. A rate typed on the line, including 0 for an exempt line, is never replaced.">
            <ol className="list-decimal space-y-1 rounded-xl bg-slate-50 py-2.5 pl-8 pr-3 text-xs text-slate-600 ring-1 ring-slate-100">
              <li>The rate entered on the line</li>
              <li>The product's own tax rate</li>
              <li>The rate mapped to the product or its category</li>
              <li><span className="font-semibold text-slate-900">The default rate above</span></li>
              <li>The rate marked default on the Tax Rates page</li>
            </ol>
          </SettingRow>

          <SettingRow label="New product tax rate" hint="Filled in on a new product created without a rate. Once set on a product it wins over the default rate above.">
            <ReadOnlyValue testId="product-default-rate" value={productDefault ? `${productDefault}%` : "No default"}
              href="/billing/products/settings" linkLabel="Change in product settings" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Calculator} title="How tax is calculated" description="Set once on the Tax tab of Billing settings; shown here for reference."
          aside={<a href={BILLING_TAX_TAB} className="shrink-0 self-center text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">Edit in billing settings</a>}>
          <SettingRow label="Prices are entered" hint="Excluding tax adds tax on top of the price. Including tax means the price already contains it.">
            <ReadOnlyValue testId="tax-method" value={inclusive ? "Including tax" : "Excluding tax (added on top)"} />
            <div className="mt-2 rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-slate-100" data-testid="tax-example">
              Example: a 100.00 line at {formatTaxRatePercent(examplePct)} → net{" "}
              <span className="font-semibold text-slate-900">{example.net}</span>, {taxLabel}{" "}
              <span className="font-semibold text-slate-900">{example.tax}</span>, total{" "}
              <span className="font-semibold text-slate-900">{example.total}</span>
            </div>
          </SettingRow>
          <SettingRow label="Calculate tax automatically" hint="When on, new lines get their rate from the rules above. When off, the rate is typed by hand and starts at 0.">
            <ReadOnlyValue testId="auto-tax" value={autoTax ? "On" : "Off"} />
            {!autoTax && (
              <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-700">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>Automatic tax is off, so the default rate above is not applied to new lines.</span>
              </p>
            )}
          </SettingRow>
          <SettingRow label="Tax rounding" hint="Round tax on each line, or once on the invoice total.">
            <ReadOnlyValue testId="tax-rounding" value={perInvoice ? "Once on the invoice total" : "On each line"} />
          </SettingRow>
          <SettingRow label="Shown on invoices" hint="The tax name and your registration number printed on invoices.">
            <ReadOnlyValue testId="tax-printing"
              value={config.show_tax_on_invoice === false
                ? "Tax not shown"
                : `${taxLabel}${config.tax_number ? ` · ${config.tax_id_label || "Reg. no."} ${config.tax_number}` : " · no registration number"}`} />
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
