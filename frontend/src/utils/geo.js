// Country, state/province and timezone helpers. The data file is generated from the pycountry and tzdata packages
// (backend/scripts/gen_geo_reference.py); nothing in it is typed in by hand. A state is stored as the ISO 3166-2 suffix
// (IN-TS is stored "TS"), a country as ISO 3166-1 alpha-2.
import ref from "./geoReference.json";

export const FREE_TEXT_MAX = 6;

export const countryOptions = ref.countries.map(([value, label]) => ({ value, label }));
export const countryName = (cc) => (ref.countries.find(([c]) => c === cc) || [])[1] || "";

export const subdivisionOptions = (cc) => (ref.subdivisions[cc] || []).map(([value, label]) => ({ value, label }));
export const hasSubdivisionList = (cc) => !!cc && (ref.subdivisions[cc] || []).length > 0;

export const timezonesFor = (cc) => ref.timezones[cc] || [];
export const timezoneOptions = (cc) => (timezonesFor(cc).length ? timezonesFor(cc) : ref.allTimezones).map((z) => ({ value: z, label: z }));
/** The first zone tzdata lists for the country; "" when it lists none (the user then picks from the full list). */
export const defaultTimezone = (cc) => timezonesFor(cc)[0] || "";

const AU_ZONES = { NSW: "Sydney", ACT: "Sydney", VIC: "Melbourne", QLD: "Brisbane", SA: "Adelaide", WA: "Perth", TAS: "Hobart", NT: "Darwin" };
/** The timezone to suggest for a company (item 254): by state in Australia, the only one of the country elsewhere, else "". */
export const suggestedTimezone = (cc, state) => {
  if (cc === "AU") return AU_ZONES[state] ? `Australia/${AU_ZONES[state]}` : "";
  return timezonesFor(cc).length === 1 ? timezonesFor(cc)[0] : "";
};

/** Plain-words problems with a location form, keyed by field. Empty object = fine. */
/** `extra`: codes accepted besides the list (Australia's external territories on a customer's address). */
export function locationProblems({ country_code, subdivision_code, timezone }, extra = []) {
  const out = {};
  if (country_code && !ref.countries.some(([c]) => c === country_code)) out.country_code = "Choose a country from the list.";
  if (subdivision_code) {
    if (!country_code) out.subdivision_code = "Choose a country first.";
    else if (hasSubdivisionList(country_code)) {
      if (!(country_code === "AU" && extra.includes(subdivision_code)) && !(ref.subdivisions[country_code] || []).some(([c]) => c === subdivision_code)) out.subdivision_code = "Choose a state or province from the list.";
    } else if (subdivision_code.length > FREE_TEXT_MAX) out.subdivision_code = `Use the short code, at most ${FREE_TEXT_MAX} characters.`;
  }
  if (timezone && !ref.allTimezones.includes(timezone)) out.timezone = "Choose a timezone from the list.";
  return out;
}

const RULE_WORDS = {
  string_too_long: (f) => (f === "subdivision_code" ? `Use the short code, at most ${FREE_TEXT_MAX} characters.` : "This is too long. Shorten it."),
  string_too_short: () => "This field is required.",
  missing: () => "This field is required.",
  value_error: () => "This value is not valid.",
};

/** Rewrites validator wording ("Legal name: String should have at most 255 characters, ...") into plain words. */
export function plainMessage(message) {
  if (!message) return message;
  return String(message)
    .split(/,\s+(?=[A-Z][\w ]*:\s)/)
    .map((part) => {
      const m = part.match(/^([^:]+):\s*(.*)$/);
      const label = m ? m[1] : "";
      const rule = m ? m[2] : part;
      let text = null;
      let n;
      if ((n = rule.match(/^String should have at most (\d+) characters?/i))) text = `must be ${n[1]} characters or fewer`;
      else if (/^String should have at least/i.test(rule) || /^Field required/i.test(rule)) text = "is required";
      else if (/^Value error/i.test(rule) || /^Input should/i.test(rule)) text = "is not valid";
      if (text === null) return part;
      return label ? `${label} ${text}` : `This ${text}`;
    })
    .join("; ");
}

const VALIDATOR_WORDING = /(^|:\s)(String should|Field required|Value error|Input should)/i;

/** Turns an API error into { field: plain message }. `_form` carries anything that belongs to no single field. */
export function plainFieldErrors(err) {
  const out = {};
  if (Array.isArray(err?.serverFieldErrors)) {
    for (const e of err.serverFieldErrors) {
      const f = e.field;
      if (f) out[f] = (RULE_WORDS[e.type] || (() => "This value is not valid."))(f);
    }
  } else if (err?.serverFields?.length === 1 && err.message && !VALIDATOR_WORDING.test(err.message)) {
    out[err.serverFields[0]] = err.message;
  }
  if (!Object.keys(out).length) out._form = err?.message
    ? (!VALIDATOR_WORDING.test(err.message) ? err.message
      : /^(String should|Field required|Value error|Input should)/i.test(err.message) ? "Check the highlighted fields and try again." : plainMessage(err.message))
    : "Check the highlighted fields and try again.";
  return out;
}
