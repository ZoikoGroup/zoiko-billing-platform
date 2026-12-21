// The one phone-number rule for every form (BUG-23: the fields accepted numbers
// of any length). backend/app/core/phone_rules.py holds the same table and rule,
// and backend/tests/test_phone_rules_bug23.py fails if the tables differ.
//
// With a country code the digits after it must match that country's length.
// Without one, the length follows the form's selected country when there is one,
// and is otherwise 7 to 12 digits.

// [calling code, country, fewest digits, most digits]
export const PHONE_LENGTHS = [
  ["1", "United States / Canada", 10, 10],
  ["7", "Russia / Kazakhstan", 10, 10],
  ["20", "Egypt", 8, 10],
  ["27", "South Africa", 9, 9],
  ["30", "Greece", 10, 10],
  ["31", "Netherlands", 9, 9],
  ["32", "Belgium", 8, 9],
  ["33", "France", 9, 9],
  ["34", "Spain", 9, 9],
  ["36", "Hungary", 8, 9],
  ["39", "Italy", 6, 11],
  ["40", "Romania", 9, 9],
  ["41", "Switzerland", 9, 9],
  ["43", "Austria", 7, 13],
  ["44", "United Kingdom", 9, 10],
  ["45", "Denmark", 8, 8],
  ["46", "Sweden", 7, 10],
  ["47", "Norway", 8, 8],
  ["48", "Poland", 9, 9],
  ["49", "Germany", 6, 13],
  ["51", "Peru", 8, 9],
  ["52", "Mexico", 10, 11],
  ["54", "Argentina", 10, 11],
  ["55", "Brazil", 10, 11],
  ["56", "Chile", 9, 9],
  ["57", "Colombia", 8, 10],
  ["58", "Venezuela", 10, 10],
  ["60", "Malaysia", 8, 10],
  ["61", "Australia", 9, 9],
  ["62", "Indonesia", 7, 12],
  ["63", "Philippines", 8, 10],
  ["64", "New Zealand", 8, 10],
  ["65", "Singapore", 8, 8],
  ["66", "Thailand", 8, 9],
  ["81", "Japan", 9, 10],
  ["82", "South Korea", 8, 11],
  ["84", "Vietnam", 9, 10],
  ["86", "China", 9, 11],
  ["90", "Turkey", 10, 10],
  ["91", "India", 10, 10],
  ["92", "Pakistan", 9, 10],
  ["93", "Afghanistan", 9, 9],
  ["94", "Sri Lanka", 9, 9],
  ["95", "Myanmar", 7, 10],
  ["98", "Iran", 10, 10],
  ["212", "Morocco", 9, 9],
  ["213", "Algeria", 8, 9],
  ["216", "Tunisia", 8, 8],
  ["233", "Ghana", 9, 9],
  ["234", "Nigeria", 8, 10],
  ["251", "Ethiopia", 9, 9],
  ["254", "Kenya", 7, 9],
  ["255", "Tanzania", 9, 9],
  ["256", "Uganda", 9, 9],
  ["351", "Portugal", 9, 9],
  ["353", "Ireland", 7, 9],
  ["359", "Bulgaria", 7, 9],
  ["370", "Lithuania", 8, 8],
  ["371", "Latvia", 8, 8],
  ["372", "Estonia", 7, 8],
  ["380", "Ukraine", 9, 9],
  ["385", "Croatia", 8, 9],
  ["386", "Slovenia", 8, 8],
  ["420", "Czech Republic", 9, 9],
  ["421", "Slovakia", 9, 9],
  ["852", "Hong Kong", 8, 8],
  ["880", "Bangladesh", 8, 10],
  ["886", "Taiwan", 8, 9],
  ["960", "Maldives", 7, 7],
  ["961", "Lebanon", 7, 8],
  ["962", "Jordan", 8, 9],
  ["964", "Iraq", 8, 10],
  ["965", "Kuwait", 8, 8],
  ["966", "Saudi Arabia", 9, 9],
  ["968", "Oman", 8, 8],
  ["971", "United Arab Emirates", 8, 9],
  ["972", "Israel", 8, 9],
  ["973", "Bahrain", 8, 8],
  ["974", "Qatar", 8, 8],
  ["977", "Nepal", 8, 10],
];

export const INVALID_PHONE = "Enter a valid phone number with its country code, e.g. +91 98765 43210.";
export const PHONE_HINT = "Include the country code, e.g. +91 98765 43210.";

const BY_CODE = new Map(PHONE_LENGTHS.map(([code, country, low, high]) => [code, { code, country, low, high }]));
const COUNTRY_ALIASES = {
  usa: "1", us: "1", "united states of america": "1", uk: "44", "great britain": "44",
  uae: "971", czechia: "420", "t\u00fcrkiye": "90", "russian federation": "7", "viet nam": "84",
};
const BY_COUNTRY = new Map(
  PHONE_LENGTHS.flatMap(([code, names]) => names.split(" / ").map((name) => [name.toLowerCase(), code]))
);
// Fits every phone column (the narrowest holds 30 characters).
const MAX_TEXT = 30;

function ruleForNumber(digits) {
  return BY_CODE.get(digits.slice(0, 3)) || BY_CODE.get(digits.slice(0, 2)) || BY_CODE.get(digits.slice(0, 1));
}

function ruleForCountry(country) {
  const key = String(country || "").trim().toLowerCase();
  return BY_CODE.get(BY_COUNTRY.get(key) || COUNTRY_ALIASES[key]);
}

// "+44 (0)20 7946 0000": the domestic 0 is commonly left in.
function fits(national, { low, high }) {
  const n = national.length;
  return (n >= low && n <= high) || (national.startsWith("0") && n - 1 >= low && n - 1 <= high);
}

/**
 * Why this phone can't be saved, or "" when it is fine. Blank is fine: a form
 * that needs a phone marks the field required. `country` is the country name
 * selected on the same form, if it has one.
 */
export function phoneProblem(value, { country } = {}) {
  const text = String(value ?? "").trim();
  if (!text) return "";
  if (!/^\+?[0-9\s().-]+$/.test(text)) return INVALID_PHONE;
  let digits = text.replace(/[^0-9]/g, "");
  let international = text.startsWith("+");
  if (!international && digits.startsWith("00")) {
    international = true;
    digits = digits.slice(2);
  }

  if (!international) {
    const rule = ruleForCountry(country);
    if (rule) {
      const withCode = digits.startsWith(rule.code) && fits(digits.slice(rule.code.length), rule);
      if (!withCode && !fits(digits, rule)) {
        const wanted = rule.low === rule.high ? rule.low : `${rule.low} to ${rule.high}`;
        return `${country} phone numbers must have ${wanted} digits. For another country, start with its country code, e.g. +${rule.code === "44" ? "91" : "44"}.`;
      }
    }
    if (digits.length > 12) {
      return "Phone numbers without a country code can have at most 12 digits. Add the country code, e.g. +91 98765 43210.";
    }
    return digits.length < 7 || text.length > MAX_TEXT ? INVALID_PHONE : "";
  }

  const rule = ruleForNumber(digits);
  if (rule) {
    if (!fits(digits.slice(rule.code.length), rule)) {
      const wanted = rule.low === rule.high ? rule.low : `${rule.low} to ${rule.high}`;
      return `${rule.country} (+${rule.code}) phone numbers must have ${wanted} digits after the country code.`;
    }
  } else if (digits.length > 15) {
    return "Phone numbers can have at most 15 digits, including the country code.";
  } else if (digits.length < 7 || digits.startsWith("0")) {
    return INVALID_PHONE;
  }
  return text.length > MAX_TEXT ? INVALID_PHONE : "";
}

/** Only what a phone number can hold: digits, spaces, ( ) . - and a leading +. */
export function cleanPhoneInput(value) {
  return String(value ?? "")
    .replace(/[\u2010-\u2015\u2212]/g, "-") // pasted numbers often carry typographic dashes
    .replace(/[^0-9\s().+-]/g, "")
    .replace(/(?!^\s*)\+/g, "");
}

/**
 * Wraps a phone input's onChange so letters and symbols never appear in the
 * field, typed or pasted (BUG-37). The cursor stays where it was.
 */
export function phoneInput(onChange) {
  return (event) => {
    const el = event.target;
    const cleaned = cleanPhoneInput(el.value);
    if (cleaned !== el.value) {
      const caret = cleanPhoneInput(el.value.slice(0, el.selectionStart ?? el.value.length)).length;
      el.value = cleaned;
      el.setSelectionRange?.(caret, caret);
    }
    onChange(event);
  };
}
