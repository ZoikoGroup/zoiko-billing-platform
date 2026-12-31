// The phone field of the sign-up form (item 375): the country is picked, the number is typed the way it is written in that
// country, and what is sent is the international number ("+44 7400 123456"). Lengths come from phone-rules.js.
import { COUNTRY_OPTIONS } from "./currency";
import { INVALID_PHONE, PHONE_LENGTHS, phoneProblem } from "./phone-rules";
import { REGISTRATION_COUNTRIES } from "./registrationRegions";

const RULES = new Map(PHONE_LENGTHS.flatMap((r) => r[1].split(" / ").map((name) => [name, r])));
// Countries on the sign-up list that phone-rules.js has no length for: only the code is known.
const CODE_ONLY = { Finland: "358", Rwanda: "250" };
// A mobile number as it is written at home, without the first 0.
const EXAMPLES = {
  "United Kingdom": "7400 123456", India: "98765 43210", Australia: "412 345 678", "United States": "555 123 4567",
  Canada: "555 123 4567", "United Arab Emirates": "50 123 4567", "New Zealand": "21 123 4567", Ireland: "85 123 4567",
};

export const dialCode = (country) => RULES.get(country)?.[0] || CODE_ONLY[country] || "";

const isoOf = Object.fromEntries(COUNTRY_OPTIONS.map((c) => [c.name, c.code]));
export const isoCode = (country) => isoOf[country] || "";

/** For the picker: the chosen one shows only its code, the list shows the country too. */
export const DIAL_GROUPS = [{ label: "Country codes", options: REGISTRATION_COUNTRIES.filter(dialCode)
  .sort((a, b) => a.localeCompare(b))
  .map((name) => ({ value: name, short: `+${dialCode(name)}`, label: `${name} (+${dialCode(name)})`, flag: isoCode(name) })) }];

const isInternational = (text) => /^\s*(\+|00)/.test(text);

/** The number to save. A number typed with its own + code is kept; a home number loses its first 0 (not in Italy). */
export function internationalPhone(country, typed) {
  const text = String(typed || "").trim().replace(/\s+/g, " ");
  if (!text) return "";
  if (isInternational(text)) return text.replace(/^00\s*/, "+");
  const code = dialCode(country);
  if (!code) return text;
  return `+${code} ${country === "Italy" ? text : text.replace(/^\(?0\)?[\s-]*/, "")}`;
}

/** "+44 7400 123456" typed or pasted: {country, number}, or null when it isn't one we can split. Prefers the country already chosen. */
export function splitInternational(typed, preferred = "") {
  if (!isInternational(String(typed || ""))) return null;
  const text = internationalPhone("", typed);
  const digits = text.replace(/\D/g, "");
  const names = [preferred, ...REGISTRATION_COUNTRIES].filter((n) => dialCode(n) && digits.startsWith(dialCode(n)));
  const longest = Math.max(0, ...names.map((n) => dialCode(n).length));
  const country = names.find((n) => dialCode(n).length === longest);
  if (!country) return null;
  let left = dialCode(country).length;
  let at = 0;
  while (left > 0) { if (/\d/.test(text[at])) left -= 1; at += 1; }
  return { country, number: text.slice(at).replace(/^[\s.-]+/, "") };
}

/** "10 digits, for example 98765 43210": what a number looks like in the country. */
export function phoneHint(country) {
  const rule = RULES.get(country);
  if (!rule) return dialCode(country) ? "Enter the number without the country code." : "Choose the country first, or start with + and the country code.";
  const [, , low, high] = rule;
  const digits = low === high ? `${low} digits` : `${low} to ${high} digits`;
  return `${digits} after +${rule[0]}${EXAMPLES[country] ? `, for example ${EXAMPLES[country]}` : ""}`;
}
export const phoneExample = (country) => EXAMPLES[country] || "";

/** "" or why the number can't be saved. */
export function signupPhoneProblem(country, typed) {
  const text = String(typed || "").trim();
  if (!text) return "Enter a phone number.";
  if (!isInternational(text) && !dialCode(country)) return "Choose the country code, or start with + and the code.";
  const full = internationalPhone(country, text);
  const digits = full.replace(/\D/g, "").length;
  if (CODE_ONLY[country] && !isInternational(text) && digits < 10) return INVALID_PHONE;
  return phoneProblem(full);
}
