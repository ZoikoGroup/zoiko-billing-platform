import { useEffect, useId, useMemo, useRef, useState } from "react";

import { Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import {
  FREE_TEXT_MAX, countryOptions, defaultTimezone, hasSubdivisionList, subdivisionOptions, timezoneOptions, timezonesFor,
} from "../../utils/geo";

/* Searchable pick-from-a-list control. The name is shown; the code is what onChange receives. Typing never stores free
 * text: leaving the box without choosing puts the chosen name back. */
export function SearchSelect({ id, value, onChange, options, placeholder = "Search…", required, invalid, describedBy, disabled }) {
  const listId = useId();
  const selected = options.find((o) => o.value === value);
  const [text, setText] = useState(selected?.label ?? "");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const typing = useRef(false);
  useEffect(() => { if (!typing.current) setText(selected?.label ?? ""); }, [selected?.label, value]);
  const shown = useMemo(() => {
    const q = typing.current ? text.trim().toLowerCase() : "";
    const hit = q ? options.filter((o) => o.label.toLowerCase().includes(q) || o.value.toLowerCase() === q) : options;
    return hit.slice(0, 100);
  }, [options, text, open]);
  const choose = (o) => { typing.current = false; setText(o.label); setOpen(false); onChange(o.value); };
  const onKey = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Enter" && open && shown[active]) { e.preventDefault(); choose(shown[active]); }
    else if (e.key === "Escape") { typing.current = false; setText(selected?.label ?? ""); setOpen(false); }
  };
  return (
    <div className="relative">
      <input id={id} role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list" autoComplete="off"
             aria-invalid={invalid || undefined} aria-describedby={describedBy} disabled={disabled}
             className={FORM_CONTROL_CLASS} value={text} placeholder={placeholder} required={required && !value}
             onFocus={() => setOpen(true)}
             onChange={(e) => { typing.current = true; setText(e.target.value); setActive(0); setOpen(true); }}
             onBlur={() => { typing.current = false; setText(selected?.label ?? ""); setOpen(false); }}
             onKeyDown={onKey} />
      {open && (
        <ul id={listId} role="listbox" className="absolute z-20 mt-1 max-h-60 w-full overflow-auto rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg">
          {shown.length === 0 && <li className="px-3 py-2 text-slate-500" role="presentation">No match</li>}
          {shown.map((o, i) => (
            <li key={o.value} role="option" aria-selected={o.value === value}
                className={`cursor-pointer px-3 py-1.5 ${i === active ? "bg-slate-100" : ""}`}
                onMouseDown={(e) => { e.preventDefault(); choose(o); }}>
              {o.label} <span className="text-xs text-slate-500">{o.value}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export const CountryField = ({ id, value, onChange, error, required, label = "Country" }) => (
  <Field label={label} htmlFor={id} required={required} error={error}>
    <SearchSelect id={id} value={value || ""} onChange={onChange} options={countryOptions} placeholder="Search for a country" required={required} invalid={!!error} />
  </Field>
);

/** A list when ISO publishes subdivisions for the country; otherwise short free text with a hint. */
export function SubdivisionField({ id, country, value, onChange, error, label = "State / province" }) {
  const list = hasSubdivisionList(country);
  const options = useMemo(() => {
    const base = subdivisionOptions(country);
    return value && list && !base.some((o) => o.value === value)
      ? [{ value, label: `${value} (not on the list)` }, ...base] : base;
  }, [country, value, list]);
  if (!country) {
    return <Field label={label} htmlFor={id} error={error} hint="Choose a country first."><input id={id} className={FORM_CONTROL_CLASS} disabled value="" readOnly /></Field>;
  }
  return list ? (
    <Field label={label} htmlFor={id} error={error}>
      <SearchSelect id={id} value={value || ""} onChange={onChange} options={options} placeholder="Search for a state or province" invalid={!!error} />
    </Field>
  ) : (
    <Field label={label} htmlFor={id} error={error} hint={`No state list for this country. Enter the short code if you have one (at most ${FREE_TEXT_MAX} characters).`}>
      <input id={id} className={FORM_CONTROL_CLASS} value={value || ""} maxLength={FREE_TEXT_MAX} aria-invalid={!!error || undefined}
             onChange={(e) => onChange(e.target.value.toUpperCase())} />
    </Field>
  );
}

export function TimezoneField({ id, country, value, onChange, error, label = "Timezone" }) {
  const options = useMemo(() => {
    const base = timezoneOptions(country);
    return value && !base.some((o) => o.value === value) ? [{ value, label: value }, ...base] : base;
  }, [country, value]);
  const several = timezonesFor(country).length > 1;
  return (
    <Field label={label} htmlFor={id} error={error} hint={several ? "This country has several timezones. Choose the one used for tax dates." : undefined}>
      <SearchSelect id={id} value={value || ""} onChange={onChange} options={options} placeholder="Search for a timezone" invalid={!!error} />
    </Field>
  );
}

/** Country, state/province and timezone as one linked group. `set(patch)` merges into the parent form. */
export function LocationFields({ base, form, set, errors = {}, countryLabel = "Country", withTimezone = true, requiredCountry }) {
  const onCountry = (cc) => {
    const patch = { country_code: cc, subdivision_code: "" };
    if (withTimezone && (!form.timezone || !timezonesFor(cc).includes(form.timezone))) patch.timezone = defaultTimezone(cc);
    set(patch);
  };
  return (
    <>
      <CountryField id={`${base}-country_code`} value={form.country_code} onChange={onCountry} error={errors.country_code} label={countryLabel} required={requiredCountry} />
      <SubdivisionField id={`${base}-subdivision_code`} country={form.country_code} value={form.subdivision_code} onChange={(v) => set({ subdivision_code: v })} error={errors.subdivision_code} />
      {withTimezone && <TimezoneField id={`${base}-timezone`} country={form.country_code} value={form.timezone} onChange={(v) => set({ timezone: v })} error={errors.timezone} />}
    </>
  );
}
