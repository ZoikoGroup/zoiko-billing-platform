/**
 * customer-form-dialog.jsx
 * ------------------------
 * The customer create / edit form, built on the shared form pattern (the
 * reference screen for every create/edit form in the app):
 *  - shared Modal: full-screen sheet on phones with a back arrow, title and
 *    "Section X of Y"; centred dialog on tablet/desktop. Header and footer stay
 *    put while only the fields scroll, so Cancel + Save are always visible.
 *  - fields grouped into SectionCards; one column below sm, two from sm.
 *  - "*" on required fields plus one "* Required" note.
 *  - closing with unsaved edits (back, X, Cancel, Esc) asks first; reload /
 *    in-app links are guarded too. "Unsaved" means the values differ from
 *    what the form opened with, so the guard never fires after a save (the
 *    dialog unmounts) or when nothing was changed.
 *
 * State, validation and API calls stay in customer-list.jsx; this component
 * only renders the fields and wires them to the setters it is given.
 */

import FullLabelSelect from "../../../components/FullLabelSelect";
import { useEffect, useRef, useState } from "react";
import { AlertCircle, CreditCard, FileText, MapPin, Receipt, Users } from "lucide-react";
import {
  Button,
  Field,
  FORM_CONTROL_CLASS,
  FormGrid,
  Modal,
  RequiredNote,
  FormSection,
  useActiveSection,
  useUnsavedChangesGuard,
} from "../../../components/billing-ui";
import { useSellerEntities } from "../tax/seller-entity-picker";
import { CompanyField } from "../products/ProductTaxFields";
import { SubscriptionLimitReached } from "../../../components/billing-shared";
import { getCountrySelectOptions, getCurrencyForCountry, amountInputProps } from "../../../utils/currency";
import { CountryPicker, CurrencyPicker } from "../../../components/OptionPicker";
import { getCustomerTaxFields } from "../utils/countryIntelligence";
import { nameFieldError } from "../../../utils/text-validation";
import { changeBillingCountry, countryCodeOf, customerAddress, withAddress } from "../../../utils/addressHelp";
import BillingAddressFields from "./billing-address-fields";
import { getKnownTowns } from "../../tax-governance/smartHelpService";
import { Suggest } from "../../tax-governance/AddressAssist";
import { phoneInput, phoneProblem, PHONE_HINT } from "../../../utils/phone-rules";
import { customerNumbers, numberProblems } from "../../../utils/companyNumbers";
import TestNumberNote from "../../../components/TestNumberNote";
import useCapabilities from "../../../hooks/useCapabilities";

const CUSTOMER_TYPES = [
  { value: "business", label: "Business" },
  { value: "individual", label: "Individual" },
  { value: "non_profit", label: "Non-Profit" },
  { value: "government", label: "Government" },
];

const PAYMENT_TERMS = [
  { value: "due_on_receipt", label: "Due on Receipt" },
  { value: "net_7", label: "Net 7" },
  { value: "net_10", label: "Net 10" },
  { value: "net_15", label: "Net 15" },
  { value: "net_30", label: "Net 30" },
  { value: "net_45", label: "Net 45" },
  { value: "net_60", label: "Net 60" },
  { value: "net_90", label: "Net 90" },
];

const SELECT_CLASS = `${FORM_CONTROL_CLASS} bg-white`;

// Name-like fields that may not contain emoji (BUG-14), with the label used
// in their inline error.
const NAME_FIELDS = { company_name: "Company name", display_name: "Display name" };

/** Inline errors for the name fields and phone, keyed by field; {} when all are fine. */
function customerFieldErrors(values) {
  const errors = {};
  for (const [field, label] of Object.entries(NAME_FIELDS)) {
    const msg = nameFieldError(label, values?.[field]);
    if (msg) errors[field] = msg;
  }
  const phone = phoneProblem(values?.phone);
  if (phone) errors.phone = phone;
  return errors;
}

/**
 * Props:
 *  mode            "create" | "edit"
 *  values, setValues    the form state and its setter (newCustomer / editCustomer)
 *  onSubmit        handleCreate / handleUpdate
 *  onCancel        closes the dialog (called only after unsaved edits are confirmed)
 *  confirm         useConfirmationDialog().confirm from the page
 *  loading, error, limitError, onDismissLimit
 *  singular, plural, defaultCustomerType, requireBillingAddress, requireTaxId
 *  paymentTermsCreditDays   PAYMENT_TERMS_CREDIT_DAYS map
 */
export default function CustomerFormDialog({
  mode,
  values,
  setValues,
  onSubmit,
  onCancel,
  confirm,
  loading,
  error,
  limitError,
  onDismissLimit,
  singular,
  plural,
  defaultCustomerType,
  requireBillingAddress,
  requireTaxId,
  paymentTermsCreditDays,
}) {
  const isCreate = mode === "create";
  const idp = isCreate ? "customer-new" : "customer-edit";
  const title = isCreate ? `New ${singular}` : `Edit ${singular}`;
  const { entities: companies } = useSellerEntities();

  // Unsaved = differs from what the form opened with.
  const [baseline, setBaseline] = useState(() => JSON.stringify(values));
  const dirty = JSON.stringify(values) !== baseline;
  useUnsavedChangesGuard(dirty, `You have unsaved changes to this ${singular.toLowerCase()}. Leave and discard them?`);

  // Item 392: a new customer starts in the main company's country, never the browser's. It counts as untouched.
  const main = companies.find((c) => c.is_default) || companies[0];
  const homeCountry = getCountrySelectOptions().find((c) => c.code === main?.country_code)?.value;
  const countrySet = useRef(false);
  useEffect(() => {
    if (!isCreate || countrySet.current || !homeCountry) return;
    countrySet.current = true;
    const start = (p) => ({ ...p, billing_country: p.billing_country || homeCountry, shipping_country: p.shipping_country || p.billing_country || homeCountry });
    setValues(start);
    setBaseline((b) => JSON.stringify(start(JSON.parse(b))));
  }, [isCreate, homeCountry, setValues]);

  const pendingRef = useRef(false);
  const requestClose = async () => {
    if (loading || pendingRef.current) return;
    if (!dirty) {
      onCancel();
      return;
    }
    pendingRef.current = true;
    const discard = await confirm({
      title: "Discard changes?",
      message: `You have unsaved changes to this ${singular.toLowerCase()}. Close the form and discard them?`,
      confirmLabel: "Discard changes",
      cancelLabel: "Keep editing",
      tone: "danger",
    });
    pendingRef.current = false;
    if (discard) onCancel();
  };

  const bodyRef = useRef(null);
  const { index: sectionIndex, total: sectionTotal } = useActiveSection(bodyRef);

  const set = (field) => (e) => {
    const value = e.target.value;
    setValues((p) => ({ ...p, [field]: value }));
  };

  // Shown as the user types; Save stays disabled while any is present.
  const { testOrganization } = useCapabilities();
  const numbers = customerNumbers(values, JSON.parse(baseline || "{}"), testOrganization);          // item 381
  const fieldErrors = { ...customerFieldErrors(values), ...numberProblems(numbers) };
  const hasFieldErrors = Object.keys(fieldErrors).length > 0;

  const textField = (field, label, { type = "text", required = false, placeholder, ariaLabel, hint } = {}) => (
    <Field label={label} htmlFor={`${idp}-${field}`} required={required} error={fieldErrors[field]} hint={hint}>
      <input
        id={`${idp}-${field}`}
        autoComplete="off"
        type={type}
        aria-label={ariaLabel}
        aria-required={required || undefined}
        aria-invalid={fieldErrors[field] ? true : undefined}
        value={values[field] ?? ""}
        onChange={type === "tel" ? phoneInput(set(field)) : set(field)}
        placeholder={placeholder}
        className={FORM_CONTROL_CLASS}
      />
      <TestNumberNote check={numbers[field]} />
    </Field>
  );

  const countrySelect = (field, label, onChange) => (
    <Field label={label} htmlFor={`${idp}-${field}`}>
      <CountryPicker id={`${idp}-${field}`} value={values[field] || ""} onChange={onChange || ((v) => setValues((p) => ({ ...p, [field]: v })))} className={SELECT_CLASS} />
    </Field>
  );

  // Item 204: the address in its own fields. What is printed is still one text, kept in step with them.
  const cc = countryCodeOf(values.billing_country);
  const address = customerAddress(values);
  const setAddress = (patch, country = cc) => setValues((p) => {
    const next = withAddress(p, patch, country || countryCodeOf(p.billing_country));
    return p.shipping_same_as_billing ? { ...next, shipping_address: next.billing_address } : next;
  });
  const taxFields = getCustomerTaxFields(values.billing_country);
  // Item 392: a note only, saving is still allowed.
  const homes = [...new Set(companies.map((c) => c.country_code).filter(Boolean))];
  const outside = isCreate && cc && homes.length && !homes.includes(cc)
    ? homes.map((code) => getCountrySelectOptions().find((c) => c.code === code)?.value || code).join(" and ") : "";

  // Item 260: another country takes out what only the old one has, says so, and can be undone. Item 261: its currency is
  // filled in while nobody chose one (new customer), else offered under the field.
  const [cleared, setCleared] = useState(null);              // {country, items, before}
  const [shippingChosen, setShippingChosen] = useState(false);   // until then the shipping country of a new customer follows the billing one
  const [currencyChosen, setCurrencyChosen] = useState(!isCreate);
  const [currencyFrom, setCurrencyFrom] = useState(null);    // the country the currency was filled in from
  const countryCurrency = getCurrencyForCountry(values.billing_country)?.code || "";
  const [towns, setTowns] = useState([]);
  useEffect(() => { let on = true; getKnownTowns().then((t) => on && setTowns(t)); return () => { on = false; }; }, []);
  const chooseCountry = (country, how) => {
    const result = changeBillingCountry(values, country, getCustomerTaxFields);
    let next = result.customer;
    if (next.shipping_same_as_billing) next = { ...next, shipping_country: country, shipping_address: next.billing_address };
    else if (isCreate && !shippingChosen) next = { ...next, shipping_country: country };
    const currency = getCurrencyForCountry(country)?.code;
    if (currency && !currencyChosen) { next = { ...next, currency }; setCurrencyFrom(country); }
    const swapped = Boolean(how?.filled && values.billing_country && country !== values.billing_country);   // autofill never does it silently
    setCleared(result.cleared.length || swapped ? { country, items: result.cleared, before: values } : null);
    setValues(next);
  };

  return (
    <Modal
      open
      onClose={requestClose}
      closeOnBackdrop={false}
      title={title}
      size="3xl"
      mobileBack
      bodyRef={bodyRef}
      headerAside={
        sectionTotal > 1 ? (
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600 sm:hidden">
            Section {sectionIndex} of {sectionTotal}
          </span>
        ) : null
      }
      footer={
        <>
          <Button variant="secondary" onClick={requestClose} disabled={loading} className="min-h-11 sm:min-h-0">
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={onSubmit}
            loading={loading}
            disabled={(isCreate && !values.company_name) || hasFieldErrors}
            className="min-h-11 sm:min-h-0"
          >
            {isCreate ? (loading ? "Creating..." : `Create ${singular}`) : loading ? "Saving..." : "Save Changes"}
          </Button>
        </>
      }
    >
      <div className="space-y-4 lg:space-y-3">
        <RequiredNote />

        {limitError ? (
          <SubscriptionLimitReached error={limitError} terminology={{ singular, plural }} onClose={onDismissLimit} />
        ) : error ? (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            <AlertCircle size={16} className="mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        <FormSection title="Basic details" description="Who this account is and how to reach them." icon={Users}>
          <FormGrid dense>
            {textField("company_name", "Company Name", { required: true })}
            {textField("display_name", "Display Name")}
            {textField("email", "Email", { type: "email", required: isCreate })}
            {textField("phone", "Phone", { type: "tel", hint: PHONE_HINT })}
            {textField("website", "Website", { placeholder: "https://example.com" })}
            <Field label="Customer Type" htmlFor={`${idp}-customer_type`}>
              <FullLabelSelect
                id={`${idp}-customer_type`}
                value={values.customer_type || (isCreate ? defaultCustomerType : "business")}
                onChange={set("customer_type")}
                className={SELECT_CLASS}
              >
                {CUSTOMER_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </FullLabelSelect>
            </Field>
          </FormGrid>
        </FormSection>

        <FormSection title="Billing terms" description="Currency, payment terms and credit." icon={CreditCard}>
          <FormGrid cols={4} dense>
            <Field label="Currency" htmlFor={`${idp}-currency`}>
              <CurrencyPicker id={`${idp}-currency`} value={values.currency || ""} className={SELECT_CLASS}
                countries={[values.billing_country, companies.find((e) => e.id === Number(values.billed_by_entity_id))?.country_code].filter(Boolean)}
                onChange={(currency) => { setCurrencyChosen(true); setCurrencyFrom(null); setValues((p) => ({ ...p, currency })); }} />
              {currencyFrom && values.currency === countryCurrency ? <Suggest>Filled in from {currencyFrom}. Change it if they pay in another one.</Suggest>
                : countryCurrency && values.currency !== countryCurrency ? (
                  <Suggest action={`Use ${countryCurrency}`} onClick={() => setValues((p) => ({ ...p, currency: countryCurrency }))}>
                    Customers in {values.billing_country} usually pay in {countryCurrency}.
                  </Suggest>
                ) : null}
            </Field>
            <Field label="Payment Terms" htmlFor={`${idp}-payment_terms`}>
              <FullLabelSelect
                id={`${idp}-payment_terms`}
                value={values.payment_terms || "net_30"}
                onChange={(e) => {
                  const t = e.target.value;
                  setValues((p) => ({ ...p, payment_terms: t, credit_days: paymentTermsCreditDays[t] ?? 30 }));
                }}
                className={SELECT_CLASS}
              >
                {PAYMENT_TERMS.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </FullLabelSelect>
            </Field>
            <Field label="Credit Limit" htmlFor={`${idp}-credit_limit`}>
              <input
                id={`${idp}-credit_limit`}
                type="number"
                {...amountInputProps(values.currency)}
                value={values.credit_limit ?? ""}
                onChange={set("credit_limit")}
                className={FORM_CONTROL_CLASS}
              />
            </Field>
            <Field label="Credit Days" htmlFor={`${idp}-credit_days`}>
              <input
                id={`${idp}-credit_days`}
                type="number"
                min="0"
                step="1"
                inputMode="numeric"
                value={values.credit_days ?? ""}
                onChange={(e) => {
                  const v = e.target.value;
                  setValues((p) => ({ ...p, credit_days: v === "" ? "" : Math.max(0, parseInt(v, 10) || 0) }));
                }}
                placeholder="0"
                className={FORM_CONTROL_CLASS}
              />
            </Field>
          </FormGrid>
          {companies.length > 1 && (
            <div className="mt-3 sm:max-w-md">
              <CompanyField id={`${idp}-billed_by`} label="Billed by" entities={companies} value={values.billed_by_entity_id}
                onChange={(id) => setValues((p) => ({ ...p, billed_by_entity_id: id }))} className={SELECT_CLASS} labelClassName="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-600"
                hint="New invoices for this customer start on this company. You can change it on the invoice." />
            </div>
          )}
        </FormSection>

        <FormSection title="Addresses" description="Where invoices and goods are sent." icon={MapPin}>
          <FormGrid dense>
            <div className="sm:col-span-2 sm:max-w-[calc(50%-0.5rem)]">
              {countrySelect("billing_country", "Billing Country", chooseCountry)}
              {!values.billing_country && <p className="mt-1 text-xs text-slate-600">Choose the country first: the fields below follow it.</p>}
            </div>
            {cleared && cleared.country === values.billing_country && (
              <p role="status" data-testid="country-cleared" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950 sm:col-span-2">
                {cleared.items.length
                  ? <>Taken out because {cleared.country ? `the country is now ${cleared.country}` : "the country was removed"}: {cleared.items.map(([label, value]) => `${label} (${value})`).join(", ")}.</>
                  : <>The country is now {cleared.country}. It was {cleared.before.billing_country}.</>}{" "}
                <button type="button" className="font-semibold underline underline-offset-2"
                  onClick={() => { setValues(cleared.before); setCleared(null); }}>Undo</button>
              </p>
            )}
            {outside && (
              <p role="note" data-testid="outside-note" className="rounded-lg bg-slate-100 px-3 py-2 text-sm text-slate-800 sm:col-span-2">
                This customer is outside {outside}. Tax may not be worked out automatically.
              </p>
            )}
            <BillingAddressFields idp={idp} cc={cc} address={address} towns={towns} required={requireBillingAddress} placeholder={isCreate ? "12 George Street" : undefined}
              onChange={(patch, found) => {
                setAddress(patch, found);
                if (found && !cc) {
                  const option = getCountrySelectOptions().find((c) => c.code === found);
                  if (option) setValues((p) => ({ ...p, billing_country: option.value, shipping_country: isCreate && !shippingChosen ? option.value : p.shipping_country, currency: (!currencyChosen && getCurrencyForCountry(option.value)?.code) || p.currency }));
                }
              }} />
            {isCreate ? (
              <div className="sm:col-span-2">
                <label className="flex min-h-11 items-center gap-2 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={Boolean(values.shipping_same_as_billing)}
                    onChange={(e) => {
                      const same = e.target.checked;
                      setValues((p) => ({
                        ...p,
                        shipping_same_as_billing: same,
                        shipping_address: same ? p.billing_address : "",
                        shipping_country: same || !shippingChosen ? p.billing_country : p.shipping_country || p.billing_country,
                      }));
                    }}
                    className="h-5 w-5 rounded border-slate-300 text-brand-600 focus:ring-brand/30"
                  />
                  Same as billing
                </label>
              </div>
            ) : null}
            {(!isCreate || !values.shipping_same_as_billing) && (
              <>
                <Field label="Shipping Address" htmlFor={`${idp}-shipping_address`}>
                  <textarea
                    autoComplete="off"
                    id={`${idp}-shipping_address`}
                    rows={2}
                    value={values.shipping_address || ""}
                    onChange={set("shipping_address")}
                    placeholder={isCreate ? "Street, City, State, ZIP, Country" : undefined}
                    className={FORM_CONTROL_CLASS}
                  />
                </Field>
                {countrySelect("shipping_country", "Shipping Country", isCreate
                  ? (v) => { setShippingChosen(Boolean(v)); setValues((p) => ({ ...p, shipping_country: v || p.billing_country })); }
                  : undefined)}
              </>
            )}
          </FormGrid>
        </FormSection>

        <FormSection title="Tax identifiers" description="Registration numbers printed on invoices." icon={Receipt}>
          <FormGrid dense>
            {!isCreate &&
              textField("tax_id", "Tax ID", { required: requireTaxId, placeholder: "GST / VAT / Tax registration number", ariaLabel: "Tax ID" })}
            {taxFields.map((f) => (
              <Field key={f.key} label={f.label} htmlFor={`${idp}-${f.key}`} error={fieldErrors[f.key]}>
                <input
                  id={`${idp}-${f.key}`}
                  value={values[f.key] || ""}
                  onChange={set(f.key)}
                  placeholder={f.placeholder}
                  aria-invalid={fieldErrors[f.key] ? true : undefined}
                  className={FORM_CONTROL_CLASS}
                />
                <TestNumberNote check={numbers[f.key]} />
              </Field>
            ))}
            {!values.billing_country && (
              <p className="text-xs text-slate-500 sm:col-span-2">
                Choose the billing country above to show its relevant tax identifier(s).
                {isCreate && requireTaxId ? " A tax ID is required for new customers." : ""}
              </p>
            )}
            {isCreate && values.billing_country && requireTaxId && (
              <p className="text-xs text-slate-500 sm:col-span-2">A tax ID is required for new customers: fill in at least one of the fields above.</p>
            )}
          </FormGrid>
        </FormSection>

        {isCreate && (
          <FormSection title="Notes" description="Internal notes, not shown to the customer." icon={FileText}>
            <Field label="Notes" htmlFor={`${idp}-notes`}>
              <textarea id={`${idp}-notes`} rows={3} value={values.notes || ""} onChange={set("notes")} className={FORM_CONTROL_CLASS} />
            </Field>
          </FormSection>
        )}
      </div>
    </Modal>
  );
}
