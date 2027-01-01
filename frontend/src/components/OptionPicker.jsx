import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { FORM_CONTROL_CLASS } from "./billing-ui";
import { flagUrl } from "../modules/tax-control-center/flags";
import { CURRENCY_MASTER, currencyLabel, getCountrySelectOptions, getCurrencyForCountry } from "../utils/currency";

/* Item 261: one searchable picker for currencies and countries. The flag is a picture (Windows prints flag emojis as two
 * letters), each choice is listed once, and the likely ones come first. `onChange` receives the value. Typing only searches,
 * except that a complete code or name chooses it; leaving the box without choosing puts the chosen one back. The second value
 * `onChange` receives is {filled: true} when the browser's autofill wrote it (item 392). */

const EU = { EUR: "EU" };
const currencyFlag = (code) => EU[code] || code.slice(0, 2);

export function Flag({ code }) {
  const url = flagUrl(code);
  return url ? <img src={url} alt="" width={20} height={15} data-flag={code}
    className="inline-block h-[15px] w-5 shrink-0 rounded-[2px] object-cover ring-1 ring-slate-300" /> : null;
}

/** `clearable`: emptying the box and leaving it takes the choice away. groups: [{label, options: [{value, label, flag, words, short}]}]; `words` are extra words to search by, `short` is what the closed box shows. */
export function OptionPicker({ id, value, onChange, groups, placeholder, className = FORM_CONTROL_CLASS, disabled, required, clearable = false, "aria-label": ariaLabel }) {
  const listId = useId();
  const all = useMemo(() => groups.flatMap((g) => g.options), [groups]);
  const selected = all.find((o) => o.value === value) || (value ? { value, label: String(value) } : null);
  const [text, setText] = useState(null);                    // null = not searching: the chosen label is shown
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listRef = useRef(null);
  const q = (text || "").trim().toLowerCase();
  const shown = useMemo(() => {
    const hit = (o) => !q || `${o.label} ${o.value} ${o.words || ""}`.toLowerCase().includes(q);
    return groups.map((g) => ({ ...g, options: g.options.filter(hit) })).filter((g) => g.options.length);
  }, [groups, q]);
  const flat = shown.flatMap((g) => g.options);
  useEffect(() => { if (open) listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView?.({ block: "nearest" }); }, [active, open]);
  const close = () => { setText(null); setOpen(false); };
  const choose = (o, how) => { close(); if (o.value !== value) onChange(o.value, how); };
  const onKey = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); if (open) setActive((i) => Math.min(i + 1, flat.length - 1)); setOpen(true); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Enter" && open && flat[active]) { e.preventDefault(); choose(flat[active]); }
    else if (e.key === "Escape" && open) { e.stopPropagation(); close(); }
  };
  const flag = text === null && selected?.flag;
  return (
    <span className="relative block">
      {flag && <span className="pointer-events-none absolute left-3 top-1/2 z-1 flex -translate-y-1/2"><Flag code={flag} /></span>}
      <input id={id} role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list" autoComplete="off" aria-label={ariaLabel}
        aria-activedescendant={open && flat[active] ? `${listId}-${active}` : undefined}
        data-value={value || ""} disabled={disabled} required={required && !value} placeholder={placeholder}
        className={`${className} !pr-8 text-ellipsis ${flag ? "!pl-10" : ""}`} title={selected?.label}
        value={text ?? selected?.short ?? selected?.label ?? ""}
        onFocus={(e) => e.target.select()} onClick={() => setOpen(true)}
        onChange={(e) => {
          const typed = e.target.value;
          const exact = all.find((o) => [o.value, o.label].some((x) => x.toLowerCase() === typed.trim().toLowerCase()));
          const kind = e.nativeEvent?.inputType;
          if (exact) { choose(exact, { filled: !kind || kind === "insertReplacementText" }); return; }
          setText(typed); setActive(0); setOpen(true);
        }}
        onBlur={() => { if (clearable && text === "" && value) onChange(""); close(); }} onKeyDown={onKey} />
      <ChevronDown size={14} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-500" />
      {open && (
        <ul id={listId} ref={listRef} role="listbox" aria-label={ariaLabel || placeholder}
          className="absolute left-0 z-30 mt-1 max-h-72 w-full min-w-64 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg">
          {!flat.length && <li role="presentation" className="px-3 py-2 text-slate-600">No match</li>}
          {shown.map((g) => (
            <li key={g.label} role="presentation">
              {groups.length > 1 && <p className="px-3 pb-1 pt-2 text-xs font-semibold text-slate-500">{g.label}</p>}
              <ul role="group" aria-label={g.label}>
                {g.options.map((o) => {
                  const i = flat.indexOf(o);
                  return (
                    <li key={o.value} id={`${listId}-${i}`} role="option" aria-selected={o.value === value} data-active={i === active}
                      className={`flex min-h-11 cursor-pointer items-center gap-2.5 px-3 py-1.5 sm:min-h-9 ${i === active ? "bg-slate-100" : ""} ${o.value === value ? "font-semibold text-brand-700" : "text-slate-800"}`}
                      onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); choose(o); }}>
                      <Flag code={o.flag} /><span className="min-w-0">{o.label}</span>
                    </li>
                  );
                })}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

const COUNTRIES = getCountrySelectOptions();
const currencyOption = (code) => ({ value: code, label: currencyLabel(code), flag: currencyFlag(code),
  words: COUNTRIES.filter((c) => c.currency === code).map((c) => c.value).join(" ") });
const COMMON = ["AUD", "GBP", "INR"];

/** The currencies of `countries` (the customer's, then the "Billed by" company's), then the common ones, then the rest. */
export function currencyGroups(countries = [], base = "") {
  const seen = new Set();
  const take = (codes) => codes.filter((c) => CURRENCY_MASTER[c] && !seen.has(c) && seen.add(c)).map(currencyOption);
  const byName = Object.keys(CURRENCY_MASTER).sort((a, b) => CURRENCY_MASTER[a].name.localeCompare(CURRENCY_MASTER[b].name));
  return [{ label: "Suggested", options: take(countries.map((c) => getCurrencyForCountry(c)?.code)) },
    { label: "Common", options: take([base, ...COMMON]) }, { label: "All currencies", options: take(byName) }].filter((g) => g.options.length);
}

export function CurrencyPicker({ countries, base, placeholder = "Choose a currency", ...rest }) {
  const key = JSON.stringify([countries || [], base || ""]);
  const groups = useMemo(() => currencyGroups(...JSON.parse(key)), [key]);
  return <OptionPicker groups={groups} placeholder={placeholder} {...rest} />;
}

const NAMES = [{ label: "Countries", options: COUNTRIES.map((c) => ({ value: c.value, label: c.value, flag: c.code, words: `${c.code} ${c.currency}` })) }];
/** The billing countries. The value is the country's name, as customers store it. */
export function CountryPicker({ placeholder = "Choose a country", ...rest }) {
  return <OptionPicker clearable groups={NAMES} placeholder={placeholder} {...rest} />;
}
