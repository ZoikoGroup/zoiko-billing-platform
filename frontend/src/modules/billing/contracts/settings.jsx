import { useState, useEffect, useCallback } from "react";
import { Save, RefreshCw, AlertCircle, Hash, FileText, CalendarClock, PenLine, Info, Layers } from "lucide-react";
import { SettingsPageShell, SettingsSaveBar, useUnsavedChangesGuard } from "../../../components/billing-ui";
import { Spinner, ErrorState } from "../../../components/billing-shared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { settingsApi } from "../../../service/billingService";
import { useTerminology } from "../utils/TerminologyContext";
import { SettingsSection, SettingRow, settingControlCls, FieldError } from "../utils/SettingsLayout";

// Contract Settings: every setting here is applied by the server
// (services/contract_service.py):
//   auto_generate_contract_number, default_contract_prefix, contract_number_format
//     -> _apply_contract_settings: number for a contract created without one
//   default_contract_term_days, default_notice_period_days, auto_renew_default,
//   default_renewal_term_days, default_terms_and_conditions
//     -> _apply_contract_settings: blanks on a new contract (also pre-filled by
//        contract-create.jsx)
//   require_customer_signature, require_org_signature -> activate_contract
// Removed: "Enable auto-renewal" and "Contract logo URL" (no backend column;
// never saved or used). Retainers is the organization-wide feature switch
// edited in Billing settings -> Advanced; it is shown read-only here.

const CRUMBS = [{ label: "Billing", href: "/billing" }, { label: "Contracts", href: "/billing/contracts" }, { label: "Settings" }];

// The server fills {PREFIX} and a 5-digit {NUMBER} (document_sequence.next_formatted_code).
export const FORMAT_PRESETS = [
  { value: "{PREFIX}{NUMBER}", label: "Prefix + number" },
  { value: "{NUMBER}", label: "Number only" },
];
export const renderContractNumber = (fmt, prefix) => (fmt || "{PREFIX}{NUMBER}").replace("{PREFIX}", prefix || "").replace("{NUMBER}", "00001");

const DEFAULTS = {
  auto_generate_contract_number: true,
  default_contract_prefix: "CTR-",
  contract_number_format: "{PREFIX}{NUMBER}",
  default_contract_term_days: "365",
  default_notice_period_days: "30",
  auto_renew_default: false,
  default_renewal_term_days: "365",
  default_terms_and_conditions: "",
  require_customer_signature: false,
  require_org_signature: true,
};
const DAY_FIELDS = ["default_contract_term_days", "default_notice_period_days", "default_renewal_term_days"];
const DAY_LIMITS = {
  default_contract_term_days: [1, 3650, "term"],
  default_notice_period_days: [1, 365, "notice"],
  default_renewal_term_days: [1, 3650, "renewal"],
};

export function validateContractSettings(form) {
  const errors = {};
  const prefix = form.default_contract_prefix || "";
  if (prefix.length > 20) errors.prefix = "Use 20 characters or fewer.";
  const fmt = String(form.contract_number_format || "");
  if (!fmt.includes("{NUMBER}")) errors.format = "The format must include {NUMBER}, or every contract would get the same number.";
  else if (fmt.length > 100) errors.format = "Use 100 characters or fewer.";
  else if (renderContractNumber(fmt, prefix).length > 50) errors.format = "Generated numbers would be longer than 50 characters. Shorten the prefix or pattern.";
  for (const [key, [min, max, name]] of Object.entries(DAY_LIMITS)) {
    const raw = String(form[key] ?? "").trim();
    if (!/^\d+$/.test(raw) || Number(raw) < min || Number(raw) > max) errors[name] = `Enter a whole number of days from ${min} to ${max}.`;
  }
  return errors;
}

export function buildContractSettingsPayload(form) {
  const payload = {};
  for (const key of Object.keys(DEFAULTS)) payload[key] = form[key];
  for (const key of DAY_FIELDS) payload[key] = Number(String(form[key]).trim());
  payload.default_terms_and_conditions = form.default_terms_and_conditions.trim() ? form.default_terms_and_conditions : "";
  return payload;
}

// Human length for a day count: 365 -> "1 year", 90 -> "about 3 months";
// nothing under 4 weeks (the day count already says it).
export function describeDays(value) {
  const n = Number(value);
  if (!Number.isInteger(n) || n < 1) return "";
  if (n % 365 === 0) return `${n / 365} year${n === 365 ? "" : "s"}`;
  if (n >= 28 && n < 365) { const m = Math.round(n / 30.4); return `about ${m} month${m === 1 ? "" : "s"}`; }
  if (n > 365) return `about ${(n / 365).toFixed(1)} years`;
  return "";
}

function Switch({ checked, onChange, label, on, off }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5">
      <span className="text-sm text-slate-700">{checked ? on : off}</span>
      <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
        className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 ${checked ? "bg-brand-600 hover:bg-brand-700" : "bg-slate-300 hover:bg-slate-400"}`}>
        <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`} />
      </button>
    </div>
  );
}

function DaysInput({ id, label, value, onChange, error, max }) {
  return (
    <>
      <div className="relative">
        <input id={id} type="number" min="1" max={max} step="1" inputMode="numeric" aria-label={label}
          value={value} onChange={(e) => onChange(e.target.value)}
          aria-invalid={error ? "true" : undefined} className={`pr-14 ${settingControlCls(error)}`} />
        <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">days</span>
      </div>
      <FieldError>{error}</FieldError>
      {!error && describeDays(value) && <p className="mt-1 text-xs text-slate-500">≈ {describeDays(value)}</p>}
    </>
  );
}

export default function ContractSettingsPage() {
  const { singular } = useTerminology();
  const party = (singular || "Customer").toLowerCase();
  const [form, setForm] = useState({ ...DEFAULTS });
  const [original, setOriginal] = useState({ ...DEFAULTS });
  const [retainersOn, setRetainersOn] = useState(true);
  const [customFormat, setCustomFormat] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [confirmRefresh, setConfirmRefresh] = useState(false);

  const fetchSettings = useCallback(async () => {
    try {
      setLoading(true); setError(null); setSaved(false);
      const s = (await settingsApi.get()) || {};
      const values = {
        auto_generate_contract_number: s.auto_generate_contract_number !== false,
        default_contract_prefix: String(s.default_contract_prefix ?? DEFAULTS.default_contract_prefix),
        contract_number_format: String(s.contract_number_format || DEFAULTS.contract_number_format),
        default_contract_term_days: String(s.default_contract_term_days || DEFAULTS.default_contract_term_days),
        default_notice_period_days: String(s.default_notice_period_days || DEFAULTS.default_notice_period_days),
        auto_renew_default: s.auto_renew_default === true,
        default_renewal_term_days: String(s.default_renewal_term_days || DEFAULTS.default_renewal_term_days),
        default_terms_and_conditions: s.default_terms_and_conditions || "",
        require_customer_signature: s.require_customer_signature === true,
        require_org_signature: s.require_org_signature !== false,
      };
      setRetainersOn(s.enable_retainers !== false);
      setCustomFormat(!FORMAT_PRESETS.some((p) => p.value === values.contract_number_format));
      setForm(values);
      setOriginal(values);
      setLoadFailed(false);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load settings");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchSettings(); }, [fetchSettings]);

  const hasChanges = Object.keys(DEFAULTS).some((key) => form[key] !== original[key]);
  useUnsavedChangesGuard(hasChanges, "You have unsaved settings. Leave this page and discard them?");
  const errors = validateContractSettings(form);
  const invalid = Object.keys(errors).length > 0;

  async function handleSave() {
    if (invalid) return;
    try {
      setSaving(true); setError(null); setSaved(false);
      await settingsApi.update(buildContractSettingsPayload(form));
      setOriginal({ ...form });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  const updateField = (key, value) => { setForm((prev) => ({ ...prev, [key]: value })); setSaved(false); };

  // Refresh replaces the form with the saved values: confirm unsaved edits first.
  const handleRefresh = () => { if (hasChanges) setConfirmRefresh(true); else fetchSettings(); };

  const shellProps = { title: "Contract Settings", description: "Numbering, defaults and signatures for contracts", icon: FileText, crumbs: CRUMBS };

  if (loading) return <SettingsPageShell {...shellProps}><Spinner /></SettingsPageShell>;

  // Never render an editable form built from hard-coded defaults: Save would
  // write them over the organization's real settings.
  if (loadFailed) {
    return (
      <SettingsPageShell {...shellProps}>
        <ErrorState title="Couldn't load contract settings" message={error} onRetry={fetchSettings} />
      </SettingsPageShell>
    );
  }

  const autoNumber = form.auto_generate_contract_number;
  const preview = renderContractNumber(form.contract_number_format, form.default_contract_prefix);

  return (
    <SettingsPageShell {...shellProps}>
      {confirmRefresh && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          message="Refreshing reloads the saved contract settings and discards your unsaved edits."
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
          <p>Numbering and defaults apply when a <strong>new</strong> contract is created and the field is left blank; each contract can still change them. Signature rules apply whenever a draft contract is activated. Existing contracts are not changed.</p>
        </div>

        <SettingsSection icon={Hash} title="Contract numbers" description="The reference that identifies each contract.">
          <SettingRow label="Number automatically" hint={autoNumber
            ? "On: a contract saved without a number gets the next number from the pattern below."
            : "Off: a number must be typed in for every new contract. The prefix and format below aren't used."}>
            <Switch checked={autoNumber} onChange={(v) => updateField("auto_generate_contract_number", v)}
              label="Auto-generate contract numbers" on="Assigned when blank" off="Always typed in" />
          </SettingRow>
          <SettingRow label="Prefix" htmlFor="cs-prefix" muted={!autoNumber} hint="Put at the start of generated numbers. Include your own separator, e.g. CTR- or AGR/. Up to 20 characters; can be left empty.">
            <input id="cs-prefix" type="text" aria-label="Contract numbering prefix" maxLength={20} disabled={!autoNumber}
              value={form.default_contract_prefix} onChange={(e) => updateField("default_contract_prefix", e.target.value)}
              aria-invalid={errors.prefix ? "true" : undefined} className={settingControlCls(errors.prefix)} />
            <FieldError>{errors.prefix}</FieldError>
          </SettingRow>
          <SettingRow label="Format" htmlFor="cs-format" muted={!autoNumber} hint="Number is a 5-digit counter that continues from your last contract and never resets.">
            <select id="cs-format" aria-label="Contract numbering format" disabled={!autoNumber}
              value={customFormat ? "custom" : form.contract_number_format}
              onChange={(e) => {
                if (e.target.value === "custom") { setCustomFormat(true); return; }
                setCustomFormat(false);
                updateField("contract_number_format", e.target.value);
              }}
              className={settingControlCls(false)}>
              {FORMAT_PRESETS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
              <option value="custom">Custom pattern…</option>
            </select>
            {customFormat && (
              <input type="text" aria-label="Custom numbering pattern" disabled={!autoNumber} placeholder="e.g. {PREFIX}2026-{NUMBER}"
                value={form.contract_number_format} onChange={(e) => updateField("contract_number_format", e.target.value)}
                aria-invalid={errors.format ? "true" : undefined} className={`mt-2 font-mono ${settingControlCls(errors.format)}`} />
            )}
            <FieldError>{errors.format}</FieldError>
            {customFormat && !errors.format && <p className="mt-1 text-xs text-slate-500">Use <code className="font-mono">{"{PREFIX}"}</code> and <code className="font-mono">{"{NUMBER}"}</code> anywhere in the pattern.</p>}
            {autoNumber && !errors.format && !errors.prefix && (
              <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                Generated numbers look like
                <span className="rounded-lg bg-slate-900 px-2 py-1 font-mono text-[12px] text-white shadow-sm">{preview}</span>
              </p>
            )}
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={CalendarClock} title="New contract defaults" description="Filled in when a contract is created without them.">
          <SettingRow label="Contract term" htmlFor="cs-term" hint="How long a new contract runs. Its end date is set to the start date plus this many days.">
            <DaysInput id="cs-term" label="Default contract term days" max={3650} value={form.default_contract_term_days}
              onChange={(v) => updateField("default_contract_term_days", v)} error={errors.term} />
          </SettingRow>
          <SettingRow label="Notice period" htmlFor="cs-notice" hint="How much notice either side must give to end the contract. Recorded on the contract.">
            <DaysInput id="cs-notice" label="Default notice period days" max={365} value={form.default_notice_period_days}
              onChange={(v) => updateField("default_notice_period_days", v)} error={errors.notice} />
          </SettingRow>
          <SettingRow label="Auto-renew" hint={form.auto_renew_default
            ? "On: new contracts renew automatically at the end of their term unless someone turns it off."
            : "Off: new contracts end at the end of their term unless auto-renew is ticked on the contract."}>
            <Switch checked={form.auto_renew_default} onChange={(v) => updateField("auto_renew_default", v)}
              label="Default auto-renewal" on="Renew automatically" off="End at term" />
          </SettingRow>
          <SettingRow label="Renewal term" htmlFor="cs-renewal" hint="How long each renewal lasts, for contracts that auto-renew.">
            <DaysInput id="cs-renewal" label="Default renewal term days" max={3650} value={form.default_renewal_term_days}
              onChange={(v) => updateField("default_renewal_term_days", v)} error={errors.renewal} />
          </SettingRow>
          <SettingRow label="Terms & conditions" htmlFor="cs-terms" hint="Pre-filled into the Notes of a new contract when Notes is left empty. Leave blank for none.">
            <textarea id="cs-terms" aria-label="Default terms and conditions" rows={4} placeholder="e.g. Payment due within 30 days of invoice."
              value={form.default_terms_and_conditions} onChange={(e) => updateField("default_terms_and_conditions", e.target.value)}
              className={settingControlCls(false)} />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={PenLine} title="Signatures" description="Checked when a draft contract is activated.">
          <SettingRow label={`Require ${party} signature`} hint={form.require_customer_signature
            ? <>On: a draft can't be activated until <strong>Signed by customer</strong> is ticked on the contract's Edit page.</>
            : `Off: a contract can be activated without recording the ${party}'s signature.`}>
            <Switch checked={form.require_customer_signature} onChange={(v) => updateField("require_customer_signature", v)}
              label="Require customer signature" on="Required" off="Not required" />
          </SettingRow>
          <SettingRow label="Record your signature on activation" hint={form.require_org_signature
            ? "On: activating a contract records it as signed by your organization, with the date."
            : "Off: activating a contract doesn't mark it as signed by your organization."}>
            <Switch checked={form.require_org_signature} onChange={(v) => updateField("require_org_signature", v)}
              label="Require organization signature" on="Recorded" off="Not recorded" />
          </SettingRow>
        </SettingsSection>

        <SettingsSection icon={Layers} title="Related settings" description="Edited elsewhere; shown here for reference.">
          <SettingRow label="Retainers" hint="Advance retainers drawn down over a contract. This is an organization-wide feature switch.">
            <div className="flex items-center justify-between gap-3 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-2.5">
              <span className="text-sm font-semibold text-slate-800">{retainersOn ? "On" : "Off"}</span>
              <a href="/billing/settings" className="text-xs font-medium text-brand-600 transition-colors hover:text-brand-hover hover:underline">Change in billing settings</a>
            </div>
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
