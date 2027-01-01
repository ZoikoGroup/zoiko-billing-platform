import FullLabelSelect from "../../components/FullLabelSelect";
import { Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";

export const LEGAL_FORMS = [["company", "Limited company"], ["llp", "LLP"], ["partnership", "Partnership"], ["sole_trader", "Sole trader"], ["other", "Other"]];

/** A plain name is right for these, so "Ltd" is not offered for it. */
export const plainNameIsFine = (form) => ["partnership", "sole_trader", "other"].includes(form);

/** What kind of business the company is. Only the UK VAT invoice check reads it (company_name.brand_only). */
export function LegalFormField({ id, value, onChange, error }) {
  return (
    <Field label="Legal form (optional)" htmlFor={id} error={error}>
      <FullLabelSelect id={id} className={FORM_CONTROL_CLASS} value={value || ""} aria-describedby={`${id}-help`} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not set</option>
        {LEGAL_FORMS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
      </FullLabelSelect>
      <span id={`${id}-help`} className="mt-1 block text-xs text-slate-600">
        A UK sole trader or partnership can issue VAT invoices under a plain name. A limited company or LLP needs its registered name.
      </span>
    </Field>
  );
}
