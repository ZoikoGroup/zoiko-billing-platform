import { Field, FORM_CONTROL_CLASS } from "../../../components/billing-ui";
import FullLabelSelect from "../../../components/FullLabelSelect";
import AddressAssist from "../../tax-governance/AddressAssist";
import { AU_TERRITORIES, STATE_COUNTRIES, STATE_LABEL, postcodeField, splitAddress, statesFor } from "../../../utils/addressHelp";

/* The billing address in its own fields (items 204 and 268): the same on the new-customer form, the customer page and the held
 * invoice. `address` = {line1, city, subdivision_code, postal_code}; `onChange(patch, foundCountry)`. Goes inside a FormGrid. */
const SELECT_CLASS = `${FORM_CONTROL_CLASS} bg-white`;

export default function BillingAddressFields({ idp, cc, address, onChange, towns, required = false, placeholder }) {
  const text = (field, label) => (
    <Field label={label} htmlFor={`${idp}-billing-${field}`}>
      <input autoComplete="off" id={`${idp}-billing-${field}`} className={FORM_CONTROL_CLASS}
        {...(field === "postal_code" ? postcodeField(address[field], cc, (v) => onChange({ [field]: v })) : { value: address[field], onChange: (e) => onChange({ [field]: e.target.value }) })} />
    </Field>
  );
  return (
    <>
      <div className="sm:col-span-2">
        <Field label="Billing street address" htmlFor={`${idp}-billing_address`} required={required}>
          <textarea autoComplete="off" id={`${idp}-billing_address`} rows={2} aria-required={required || undefined} value={address.line1}
            onChange={(e) => onChange({ line1: e.target.value })} placeholder={placeholder} className={FORM_CONTROL_CLASS} />
        </Field>
      </div>
      {text("city", "Billing town or city")}
      {STATE_COUNTRIES.includes(cc) ? (
        <Field label={`Billing ${STATE_LABEL[cc].replace(/^State/, "state")}`} htmlFor={`${idp}-billing-subdivision_code`}>
          <FullLabelSelect id={`${idp}-billing-subdivision_code`} value={address.subdivision_code} className={SELECT_CLASS}
            onChange={(e) => {
              const island = cc === "AU" && AU_TERRITORIES.find((t) => t.value === e.target.value);
              onChange({ subdivision_code: e.target.value, ...(island ? { postal_code: island.postcode, city: address.city || island.name } : {}) });
            }}>
            <option value="">Not known yet</option>
            {statesFor(cc).map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
          </FullLabelSelect>
        </Field>
      ) : text("subdivision_code", "Billing state or province")}
      {text("postal_code", "Billing postcode")}
      <AddressAssist className="sm:col-span-2" towns={towns} address={{ ...address, country_code: cc || splitAddress(address.line1, "")?.country_code || "" }}
        onApply={({ country_code: found, ...patch }) => onChange(patch, found)} />
    </>
  );
}
