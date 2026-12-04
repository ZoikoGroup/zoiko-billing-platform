// Drop-down options for the Edit Organization dialog. Countries, states and
// timezones come from the same dataset registration uses
// (utils/registrationRegions), so an organization edited here matches one
// created at sign-up; currencies come from the app's currency master.
import { REGISTRATION_COUNTRIES, getStatesForCountryName, getTimezonesForCountryName, getDefaultTimezoneForCountry } from "../../utils/registrationRegions";
import { COUNTRY_OPTIONS, getCurrencySelectOptions } from "../../utils/currency";

export const INDUSTRIES = [
  "Accounting & Professional Services", "Agriculture", "Automotive", "Banking & Financial Services",
  "Construction & Real Estate", "E-commerce & Retail", "Education", "Energy & Utilities", "Fintech",
  "Government & Public Sector", "Healthcare", "Hospitality & Travel", "Insurance", "IT Services & Consulting",
  "Legal Services", "Logistics & Transportation", "Manufacturing", "Marketing & Advertising",
  "Media & Entertainment", "Non-profit", "Pharmaceuticals & Life Sciences", "Software & SaaS",
  "Telecommunications", "Wholesale & Distribution",
];
export const OTHER_OPTION = "__other__";

export const COUNTRIES = [...REGISTRATION_COUNTRIES].sort((a, b) => a.localeCompare(b));

export const statesFor = (country) => getStatesForCountryName(country);

let currencyOptionsCache = null;
export function currencyOptions() {
  if (!currencyOptionsCache) currencyOptionsCache = getCurrencySelectOptions();
  return currencyOptionsCache;
}

export function currencyForCountry(country) {
  if (!country) return null;
  const c = COUNTRY_OPTIONS.find((o) => o.name.toLowerCase() === String(country).toLowerCase());
  return c?.currency || null;
}

const ALL_TIMEZONES = (() => {
  try { return typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : []; } catch { return []; }
})();

const offsetCache = new Map();
/** "UTC+05:30" for a zone, or "" if the runtime can't tell. */
export function utcOffset(tz) {
  if (!tz) return "";
  if (offsetCache.has(tz)) return offsetCache.get(tz);
  let out = "";
  try {
    const part = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "longOffset" })
      .formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value || "";
    out = part === "GMT" ? "UTC+00:00" : part.replace("GMT", "UTC");
  } catch { out = ""; }
  offsetCache.set(tz, out);
  return out;
}

export const timezoneLabel = (tz) => {
  const off = utcOffset(tz);
  return off ? `${tz.replace(/_/g, " ")} (${off})` : tz;
};

/** { suggested, all } timezone ids for the country; "all" excludes the suggested ones. */
export function timezoneGroups(country, current) {
  const suggested = getTimezonesForCountryName(country);
  const pool = ALL_TIMEZONES.length ? ALL_TIMEZONES : ["UTC"];
  const all = pool.filter((z) => !suggested.includes(z));
  if (!all.includes("UTC") && !suggested.includes("UTC")) all.unshift("UTC");
  if (current && !suggested.includes(current) && !all.includes(current)) all.unshift(current);
  return { suggested, all };
}

// Fiscal year presets: the 1st of every month, plus the UK tax year (6 April).
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const MONTH_OPTIONS = MONTHS.map((name, i) => ({ value: String(i + 1).padStart(2, "0"), label: name }));
const DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
export const daysIn = (mm) => DAYS_IN_MONTH[Number(mm) - 1] || 31;

export function formatMonthDay(mmdd) {
  const m = /^(\d{2})-(\d{2})$/.exec(String(mmdd || ""));
  if (!m || !MONTHS[Number(m[1]) - 1]) return mmdd || "";
  return `${Number(m[2])} ${MONTHS[Number(m[1]) - 1]}`;
}

export const FISCAL_START_PRESETS = [
  ...MONTH_OPTIONS.map((mo) => ({ value: `${mo.value}-01`, label: `1 ${mo.label}` })),
  { value: "04-06", label: "6 April (UK tax year)" },
];

export const FISCAL_END_PRESETS = MONTH_OPTIONS.map((mo) => {
  const d = mo.value === "02" ? 28 : daysIn(mo.value);
  return { value: `${mo.value}-${String(d).padStart(2, "0")}`, label: `${d} ${mo.label}` };
});

/**
 * Form changes that follow a country change: a state that doesn't belong to
 * the new country is cleared, the timezone moves to the country's default
 * when the old one isn't one of its zones, and the currency follows the
 * country only while it still matched the previous country (never
 * overriding a deliberate choice). Returns { form, notes }.
 */
export function applyCountryChange(form, country) {
  const next = { ...form, country };
  const notes = [];
  const states = getStatesForCountryName(country);
  if (states.length && form.state && !states.includes(form.state)) next.state = "";
  const zones = getTimezonesForCountryName(country);
  if (zones.length && !zones.includes(form.timezone)) {
    next.timezone = getDefaultTimezoneForCountry(country) || form.timezone;
    if (next.timezone !== form.timezone) notes.push(`Timezone set to ${next.timezone}`);
  }
  const prevCurrency = currencyForCountry(form.country);
  const newCurrency = currencyForCountry(country);
  const current = String(form.currency || "").toUpperCase();
  if (newCurrency && (!current || current === prevCurrency) && current !== newCurrency) {
    next.currency = newCurrency;
    notes.push(`Currency set to ${newCurrency}`);
  }
  return { form: next, notes };
}
