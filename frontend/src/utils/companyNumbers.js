// Item 381: is this a right VAT number, ABN, GSTIN or UK company number? The twin of backend/app/core/company_numbers.py: the
// same rules and the same words, so the message appears while typing and the server says the same. companyNumbers.test.js and
// tests/test_company_numbers_381.py run the same list (companyNumbers.cases.json). A format check only, never a verification.
import { checkGstin } from "../modules/tax-governance/indiaGst";
import { countryCodeOf } from "./addressHelp";

export const TEST_NUMBERS = { GB: ["GB123456789", "GB987654321"], AU: ["80000000001"], IN: ["29ABCDE1234F1Z5"] };
export const TEST_NOTE = "Test number, only for test organisations";
const TEST_REFUSED = "This is a test number. Only a test organisation can use it. Enter the company's own number.";
const UK_COMPANY = /^(\d{8}|(SC|NI|OC|SO|NC|OE|FC|SF|NF|BR|LP|SL|NL|GE|GN|GS|IP|SP|NP|RS|SR|NR|NO|RC|SZ|NZ|CE|CS|AC|SA|NA|IC|SI|PC|ES|SE|R0)\d{6})$/;

// GST State code: ISO letters (older spellings after a slash), name.
const GST_STATES = Object.fromEntries(`01 JK Jammu and Kashmir|02 HP Himachal Pradesh|03 PB Punjab|04 CH Chandigarh|05 UT/UK Uttarakhand|06 HR Haryana|07 DL Delhi|08 RJ Rajasthan|09 UP Uttar Pradesh|10 BR Bihar|11 SK Sikkim|12 AR Arunachal Pradesh|13 NL Nagaland|14 MN Manipur|15 MZ Mizoram|16 TR Tripura|17 ML Meghalaya|18 AS Assam|19 WB West Bengal|20 JH Jharkhand|21 OD/OR Odisha|22 CG/CT Chhattisgarh|23 MP Madhya Pradesh|24 GJ Gujarat|26 DH/DD Dadra and Nagar Haveli and Daman and Diu|27 MH Maharashtra|29 KA Karnataka|30 GA Goa|31 LD Lakshadweep|32 KL Kerala|33 TN Tamil Nadu|34 PY Puducherry|35 AN Andaman and Nicobar Islands|36 TG/TS Telangana|37 AP Andhra Pradesh|38 LA Ladakh|97 OT Other Territory`
  .split("|").map((row) => { const [, code, iso, name] = row.match(/^(\d\d) (\S+) (.+)$/); return [code, { iso: iso.split("/"), name }]; }));

const plain = (v) => String(v || "").normalize("NFD").toLowerCase().replace(/&/g, "and").replace(/[^a-z0-9]/g, "");
/** The GST State code of "IN-MH", "MH", "27" or "Maharashtra"; null when it isn't a State. */
export function gstState(value) {
  const v = String(value || "").trim().toUpperCase().replace(/^IN-/, "");
  if (!v) return null;
  return Object.keys(GST_STATES).find((k) => k === v || GST_STATES[k].iso.includes(v) || plain(GST_STATES[k].name) === plain(v)) || null;
}

const compact = (v) => String(v ?? "").replace(/[\s.-]/g, "").toUpperCase();
const digits = (v) => /^\d+$/.test(v);

export function ukVatDigitsOk(nine) {
  const total = Array.from(nine.slice(0, 7)).reduce((sum, d, i) => sum + Number(d) * (8 - i), 0) + Number(nine.slice(7));
  return nine.slice(0, 7) !== "0000000" && (total % 97 === 0 || (total + 55) % 97 === 0);
}
export function abnDigitsOk(abn) {
  return [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19].reduce((sum, w, i) => sum + (Number(abn[i]) - (i ? 0 : 1)) * w, 0) % 89 === 0;
}

function ukVat(text) {
  const own = /^(GB|XI)/.test(text);
  const bare = own ? text.slice(2) : text;
  const clean = (own ? text.slice(0, 2) : "GB") + bare;
  if (/^(GD|HA)\d{3}$/.test(bare)) return [clean, ""];
  if (!digits(bare)) return [clean, "A UK VAT number is GB followed by 9 digits."];
  if (![9, 12].includes(bare.length)) return [clean, `A UK VAT number is GB followed by 9 digits (12 for a branch). This one has ${bare.length}.`];
  return [clean, TEST_NUMBERS.GB.includes(clean) || ukVatDigitsOk(bare.slice(0, 9)) ? ""
    : "This isn't a valid UK VAT number: its check digits don't match. A digit is probably mistyped."];
}
function abn(text) {
  const clean = text.replace(/^ABN/, "");
  if (!digits(clean)) return [clean, "An ABN is 11 digits."];
  if (clean.length !== 11) return [clean, `An ABN is 11 digits. This one has ${clean.length}.`];
  return [clean, abnDigitsOk(clean) ? "" : "This isn't a valid ABN: its check digits don't match. A digit is probably mistyped."];
}
const GSTIN_WORDS = {
  GSTIN_SYNTAX: "A GSTIN is a 2-digit State code, a 10-character PAN, an entity number, Z and a check character.",
  GSTIN_STATE_CODE: "The first two digits of a GSTIN are its State code, and this isn't one.",
  GSTIN_CHECKSUM: "This isn't a valid GSTIN: its last character doesn't match. A character is probably mistyped.",
};
function gstin(text, state) {
  if (text.length !== 15) return [text, `A GSTIN has 15 characters. This one has ${text.length}.`];
  const found = checkGstin(text);
  if (!found.ok && !TEST_NUMBERS.IN.includes(text)) return [text, GSTIN_WORDS[found.reason]];
  const own = text.slice(0, 2);
  const want = gstState(state);
  return [text, want && GST_STATES[own] && own !== want
    ? `This GSTIN is for ${GST_STATES[own].name} (${own}), but the State here is ${GST_STATES[want].name} (${want}).` : ""];
}

/** {clean, problem, test}: the number without spaces, "" or why it can't be saved, and whether it is one of our test numbers. */
export function taxNumber(value, country, { state = "", testOrganization = false } = {}) {
  const text = compact(value);
  if (!text || !TEST_NUMBERS[country]) return { clean: String(value ?? "").trim(), problem: "", test: false };
  const [clean, wrong] = country === "GB" ? ukVat(text) : country === "AU" ? abn(text) : gstin(text, state);
  const test = !wrong && TEST_NUMBERS[country].includes(clean);
  return { clean, problem: wrong || (test && !testOrganization ? TEST_REFUSED : ""), test };
}

/** The same for the company registration number: checked for the UK only (Companies House). */
export function companyNumber(value, country) {
  const text = compact(value);
  if (!text || country !== "GB") return { clean: String(value ?? "").trim(), problem: "", test: false };
  const rule = "A UK company number has 8 characters: 8 digits, or 2 letters such as SC or NI and 6 digits.";
  return { clean: text, problem: UK_COMPANY.test(text) ? "" : text.length === 8 ? rule : `${rule} This one has ${text.length}.`, test: false };
}

/** The number already saved is never questioned, whatever its spacing. */
export const sameNumber = (a, b) => Boolean(a) && Boolean(b) && compact(a) === compact(b);

const TYPES = { GB: ["VAT"], AU: ["ABN", "GST"], IN: ["GST"] };
/** A number with a type of its own (PAN, TIN, UTR, ACN and so on) isn't a VAT number, an ABN or a GSTIN. */
export const typeIsChecked = (type, country) => {
  const text = String(type || "").toUpperCase();
  return !text || (TYPES[country] || []).some((w) => text.includes(w)) || ["TAX ID", "TAX_ID"].includes(text);
};

const FINE = { clean: "", problem: "", test: false };
/** One box of a form: blank, or the number already saved, is fine. */
export function numberCheck({ value, old, country, state, testOrganization, company = false }) {
  if (!compact(value) || sameNumber(value, old)) return FINE;
  return company ? companyNumber(value, country) : taxNumber(value, country, { state, testOrganization });
}

/** The numbers of Settings → General and the tax settings, by field. `saved` is the form as it was loaded. */
export function settingsNumbers(form, saved, testOrganization) {
  const country = countryCodeOf(form?.country);
  const fields = { GB: ["tax_number", "vat_number", "business_registration_number"], IN: ["tax_number", "gst_number"],
                   AU: ["tax_number", "gst_number", "business_registration_number"] }[country] || [];
  return Object.fromEntries(fields.map((f) => [f, numberCheck({ value: form[f], old: saved?.[f], country, state: form.state, testOrganization,
                                                                company: country === "GB" && f === "business_registration_number" })]));
}

/** A customer's numbers, by field. One that starts with GB or XI is a UK VAT number wherever the customer is. */
export function customerNumbers(values, saved, testOrganization) {
  const country = countryCodeOf(values?.billing_country);
  const vat = String(values?.vat_number || "").trim().toUpperCase();
  const uk = /^(GB|XI)/.test(vat) || (country === "GB" && /^\d/.test(vat));
  const type = values?.tax_id_type;
  const taxId = type ? typeIsChecked(type, country) : country === "AU";         // the ABN box of an Australian customer has no type
  const check = (field, of) => numberCheck({ value: values?.[field], old: saved?.[field], country: of, testOrganization });
  return { vat_number: check("vat_number", uk ? "GB" : ""), gst_number: check("gst_number", country || "IN"), tax_id: check("tax_id", taxId ? country : "") };
}

/** {field: message} of the numbers that can't be saved; {} when all are fine. */
export const numberProblems = (numbers) => Object.fromEntries(Object.entries(numbers).filter(([, n]) => n.problem).map(([f, n]) => [f, n.problem]));
