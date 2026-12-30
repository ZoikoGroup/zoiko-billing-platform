// Help with addresses (items 204 to 207 and 208, 29 Dec 2026): splitting a pasted address into its fields, and warnings and
// suggestions about the state, town and postcode. Suggestions only: nothing here changes a field without the person's click,
// and nothing refuses an address. The postcode ranges and their sources are in postcodeReference.json.
import postcodes from "./postcodeReference.json";
import { countryName, countryOptions, subdivisionOptions } from "./geo";
import { PHONE_LENGTHS } from "./phone-rules";

// The nations of the UK, as the tax screens store them (geoReference.json lists its counties and districts).
export const UK_NATIONS = [["ENG", "England"], ["SCT", "Scotland"], ["WLS", "Wales"], ["NIR", "Northern Ireland"]]
  .map(([value, label]) => ({ value, label }));
/** The countries whose state is picked from a list on company and customer forms. */
export const STATE_COUNTRIES = ["AU", "GB", "IN"];
export const STATE_LABEL = { AU: "State or territory", GB: "UK region", IN: "State" };
/** Australia's external territories (item 263): their postcode is the only one they have. GST doesn't apply there. */
export const AU_TERRITORIES = Object.entries(postcodes.AU.territories).map(([value, [name, postcode]]) => ({ value, name, postcode, label: `External territory: ${name}` }));
const territory = (cc, code) => (cc === "AU" ? AU_TERRITORIES.find((t) => t.value === code) : null) || null;
/** The states of one of the organization's own companies. */
export const companyStatesFor = (cc) => (cc === "GB" ? UK_NATIONS : STATE_COUNTRIES.includes(cc) ? subdivisionOptions(cc) : []);
/** The states of a customer's address: Australia's external territories are at the end of the list. */
export const statesFor = (cc) => (cc === "AU" ? [...companyStatesFor(cc), ...AU_TERRITORIES] : companyStatesFor(cc));
/** "England" for ENG, and also for a code saved with its country ("GB-ENG"). */
export const stateName = (cc, code) => {
  const text = String(code || "").trim();
  const bare = text.toUpperCase().replace(new RegExp(`^${cc || "-"}-`), "");
  return statesFor(cc).find((s) => s.value === bare)?.label || text;
};
/** Item 314: "United Kingdom · England". */
export const placeName = (cc, code) => [countryName(cc) || cc, stateName(cc, code)].filter(Boolean).join(" · ");

const POSTCODE = {
  AU: /\b(\d{4})\b(?!.*\b\d{4}\b)/,
  GB: /\b([A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b/i,
  IN: /\b([1-9]\d{2}\s?\d{3})\b(?!.*\b[1-9]\d{2}\s?\d{3}\b)/,
};
const COUNTRY_WORDS = { AU: ["australia", "au", "aus"], GB: ["united kingdom", "uk", "gb", "great britain"], IN: ["india", "in"] };
// Cities that are also the name of their own state or territory: a town, not a mistake.
const TOWN_AND_STATE = ["delhi", "chandigarh", "puducherry"];
// The official state names carry accents ("Karnātaka"); people type them without.
const plain = (v) => String(v || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const same = (a, b) => plain(a).trim().toLowerCase() === plain(b).trim().toLowerCase();

/** ["NSW"], ["ACT", "NSW"] or [] when the postcode says nothing (not valid, or a country without a list). */
export function statesOfPostcode(postcode, cc) {
  const pc = String(postcode || "").trim().toUpperCase();
  if (cc === "AU") {
    if (!/^\d{4}$/.test(pc)) return [];
    const island = AU_TERRITORIES.find((t) => t.postcode === pc);
    if (island) return [island.value];
    return (postcodes.AU.ranges.find(([from, to]) => pc >= from && pc <= to) || [])[2] || [];
  }
  if (cc === "GB") {
    const area = pc.match(/^([A-Z]{1,2})\d[A-Z\d]?\s*\d[A-Z]{2}$/);
    return (area && postcodes.GB.areas[area[1]]) || [];
  }
  return [];
}

export const postcodeLooksRight = (postcode, cc) => {
  const pc = String(postcode || "").trim();
  if (!pc || !POSTCODE[cc]) return true;
  return new RegExp(`^${{ AU: "\\d{4}", GB: "[A-Za-z]{1,2}\\d[A-Za-z\\d]?\\s*\\d[A-Za-z]{2}", IN: "[1-9]\\d{2}\\s?\\d{3}" }[cc]}$`).test(pc);
};

/** "w1w5pf" -> "W1W 5PF". Only a UK postcode has one right spacing; an unfinished one gets its capitals. */
export function formatPostcode(value, cc) {
  const text = String(value ?? "");
  if (cc !== "GB") return text;
  const m = text.toUpperCase().replace(/[\s-]+/g, "").match(/^([A-Z]{1,2}\d[A-Z\d]?)(\d[A-Z]{2})$/);
  return m ? `${m[1]} ${m[2]}` : text.toUpperCase().trimStart();
}
/** Props of a postcode field (item 313): tidied as you type, with the cursor kept in its place, and when the field is left. */
export const postcodeField = (value, cc, onValue) => ({
  value,
  onChange: (event) => {
    const el = event.target;
    const tidy = formatPostcode(el.value, cc);
    if (tidy !== el.value) {
      const before = el.value.slice(0, el.selectionStart ?? el.value.length);
      let caret = tidy.length;
      if (before.length < el.value.length) {
        const letters = before.replace(/\s/g, "").length;
        for (caret = 0; caret < tidy.length && tidy.slice(0, caret).replace(/\s/g, "").length < letters;) caret += 1;
      }
      el.value = tidy;
      el.setSelectionRange?.(caret, caret);
    }
    onValue(tidy);
  },
  onBlur: () => { const tidy = formatPostcode(value, cc).trim(); if (cc === "GB" && tidy !== (value ?? "")) onValue(tidy); },
});
/** "" or the warning about a postcode that isn't one of the country. It never stops a save. */
export const postcodeWarning = (postcode, cc) => (postcodeLooksRight(postcode, cc) ? "" : `${String(postcode).trim()} doesn't look like a postcode of ${countryName(cc)}. Check it.`);

/** The state whose name or code this text is, or null. */
export function stateNamed(text, cc) {
  if (!String(text || "").trim()) return null;
  return statesFor(cc).find((s) => same(s.name || s.label, text) || same(s.label, text) || same(s.value, text))?.value || null;
}

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const STREET_WORD = /^(.*\b(?:st|street|rd|road|ave|avenue|dr|drive|ln|lane|pl|place|cres|crescent|blvd|boulevard|hwy|highway|way|ct|court|tce|terrace|pde|parade|cl|close|sq|square)\.?)\s+([A-Za-z][A-Za-z' -]+)$/i;

const STREET_END = /\b(?:st|street|rd|road|ave|avenue|dr|drive|ln|lane|pl|cres|crescent|blvd|boulevard|hwy|highway|tce|terrace|pde|parade)\.?$/i;
/** Item 272: a street and never a town: it has a number in it, or ends like a street ("1 taylors road"). */
export const looksLikeStreet = (text) => /\d/.test(String(text || "")) || STREET_END.test(String(text || "").trim());

/** {line1, city, subdivision_code, postal_code, country_code} from a full address in one field, or null when it doesn't look
 * like one. Asked with "Split into fields?"; the person sees the result before saving. */
export function splitAddress(text, cc) {
  let parts = String(text || "").split(/[\n,]+/).map((p) => p.trim()).filter(Boolean);
  let country = cc || "";
  const last = parts[parts.length - 1]?.toLowerCase();
  const named = Object.keys(COUNTRY_WORDS).find((c) => COUNTRY_WORDS[c].includes(last));
  if (named && parts.length > 1) { country = named; parts = parts.slice(0, -1); }
  if (!POSTCODE[country]) return null;
  const at = parts.map((p) => POSTCODE[country].test(p)).lastIndexOf(true);
  if (at < 0) return null;
  const found = parts[at].match(POSTCODE[country])[1];
  // "12 George St" alone holds four digits only by accident ("1200 George St"): the postcode has to end its part.
  if (!new RegExp(`${escape(found)}\\W*$`).test(parts[at])) return null;
  let rest = parts[at].replace(found, " ").replace(/\s+/g, " ").replace(/[\s-]+$/, "").trim();
  let state = "";
  const byLength = [...statesFor(country)].sort((a, b) => b.label.length - a.label.length);
  const take = (raw) => {
    const value = plain(raw);
    for (const s of byLength) {
      for (const word of [plain(s.name || s.label), s.value]) {
        const m = value.match(new RegExp(`^(.*?)\\s*\\b${escape(word)}\\W*$`, word === s.value ? "" : "i"));
        if (m) return [m[1].trim(), s.value];
      }
    }
    return null;
  };
  let hit = take(rest);
  if (hit) [rest, state] = hit;
  let before = parts.slice(0, at).concat(parts.slice(at + 1));
  if (!state && !rest && before.length && (hit = take(before[before.length - 1])) !== null) {
    [rest, state] = hit;
    before = before.slice(0, -1);
  }
  let city = rest;
  if (!city && before.length > 1) city = before.pop();
  if (city && (!before.length || looksLikeStreet(city))) {      // "12 George St Sydney NSW 2000", or a street without a town
    const m = city.match(STREET_WORD);
    if (m && !looksLikeStreet(m[2])) { before.push(m[1]); city = m[2].trim(); }
    else if (looksLikeStreet(city)) { before.push(city); city = ""; }
    else return null;
  }
  const line1 = before.join(", ");
  if (!line1) return null;
  return { line1, city: city || "", subdivision_code: state, postal_code: formatPostcode(found.toUpperCase(), country), country_code: country };
}

const list = (codes, cc) => codes.map((c) => stateName(cc, c)).join(" or ");

/** What to warn about or suggest: [{key, kind: "warning"|"suggestion", message, fix: {label, patch} | null}].
 * `towns` are the towns this organization already saved for a postcode: [{postal_code, city, subdivision_code}]. */
export function addressNotes({ line1, city, subdivision_code: state, postal_code: postcode, country_code: cc }, towns = [], { company = false } = {}) {
  const out = [];
  const parts = splitAddress(line1, cc);
  if (parts) {
    out.push({ key: "split", kind: "suggestion", message: "This looks like a full address in one field.",
      fix: { label: "Split into fields", patch: parts } });
    return out;
  }
  // Item 272: an address split before put "1 taylors road" in the town.
  if (/^\s*\d/.test(String(city || "")) && looksLikeStreet(city)) {
    out.push({ key: "street-in-town", kind: "warning", message: `"${city.trim()}" looks like a street, not a town or city.`,
      fix: String(line1 || "").trim() ? null : { label: "Move it to the street", patch: { line1: city.trim(), city: "" } } });
  }
  const accepted = statesOfPostcode(postcode, cc);
  // Item 264: the postcode of an external territory is never suggested as a state.
  const island = territory(cc, accepted[0]) || territory(cc, state);
  if (island) {
    const mismatch = state && !accepted.includes(state) && accepted.length > 0;
    out.push({ key: "territory", kind: "warning",
      message: `${island.postcode} is ${island.name}, an Australian external territory: ${company ? "GST doesn't apply there, and a company there can't be set up in the app." : "GST doesn't apply here, so invoices are held."}`,
      fix: company || state === island.value ? (mismatch && !company ? { label: `Use postcode ${island.postcode}`, patch: { postal_code: island.postcode } } : null)
        : { label: `Use ${island.name}`, patch: { subdivision_code: island.value } } });
  }
  if (postcodeWarning(postcode, cc)) out.push({ key: "postcode", kind: "warning", message: postcodeWarning(postcode, cc), fix: null });
  const cityState = TOWN_AND_STATE.includes(String(city || "").trim().toLowerCase()) ? null : stateNamed(city, cc);
  if (cityState) {
    out.push({ key: "town", kind: "warning", message: `"${city.trim()}" is a ${cc === "GB" ? "nation" : "state"}, not a town or city.`,
      fix: { label: `Use it as the ${cc === "GB" ? "region" : "state"}`, patch: { subdivision_code: cityState, city: "" } } });
  }
  if (!island && state && accepted.length && !accepted.includes(state) && !cityState) {
    out.push({ key: "state", kind: "warning",
      message: `Postcode ${String(postcode).trim().toUpperCase()} is in ${list(accepted, cc)}, not ${stateName(cc, state)}.`,
      fix: accepted.length === 1 ? { label: `Change to ${stateName(cc, accepted[0])}`, patch: { subdivision_code: accepted[0] } } : null });
  }
  if (!island && !state && accepted.length === 1 && !cityState) {
    out.push({ key: "suggest-state", kind: "suggestion", message: `Postcode ${String(postcode).trim().toUpperCase()} is in ${stateName(cc, accepted[0])}.`,
      fix: { label: `Use ${stateName(cc, accepted[0])}`, patch: { subdivision_code: accepted[0] } } });
  }
  const key = String(postcode || "").replace(/\s/g, "").toUpperCase();
  const town = String(city || "").trim();
  const here = towns.filter((t) => !t.country_code || t.country_code === cc);
  if (town && !cityState) {
    const saved = towns.filter((t) => same(t.city, town));
    const abroad = !saved.some((t) => here.includes(t)) && saved.find((t) => t.country_code);
    const states = [...new Set(saved.filter((t) => here.includes(t)).map((t) => t.subdivision_code).filter(Boolean))];
    const others = [...new Set(here.filter((t) => key && t.postal_code === key).map((t) => t.city))];
    if (cc && abroad) {
      out.push({ key: "town-elsewhere", kind: "warning", message: `You used ${town} in ${countryName(abroad.country_code)} before, not in ${countryName(cc)}. Check the street and the town.`, fix: null });
    } else if (others.length && !others.some((t) => same(t, town))) {
      out.push({ key: "town-postcode", kind: "warning", message: `You used ${others.slice(0, 3).join(" or ")} with postcode ${String(postcode).trim().toUpperCase()} before, not ${town}. Check the town.`,
        fix: others.length === 1 ? { label: `Use ${others[0]}`, patch: { city: others[0] } } : null });
    } else if (states.length && accepted.length && !states.some((x) => accepted.includes(x))) {
      out.push({ key: "town-postcode", kind: "warning", message: `You used ${town} in ${list(states, cc)} before, but postcode ${String(postcode).trim().toUpperCase()} is in ${list(accepted, cc)}. Check them.`, fix: null });
    }
  }
  if (key && !town) {
    const known = [...new Set(here.filter((t) => t.postal_code === key).map((t) => t.city))];
    if (known.length === 1) {
      out.push({ key: "suggest-town", kind: "suggestion", message: `You used ${known[0]} with this postcode before.`,
        fix: { label: `Use ${known[0]}`, patch: { city: known[0] } } });
    }
  }
  return out;
}

// ── the customer's billing address: one printed text, with its parts kept beside it ─────────────────────────────

export const PARTS_KEY = "billing_address_parts";
/** The text that is printed: "12 George St, Sydney, NSW 2000". The country is printed from its own field. */
export function composeAddress({ line1, city, subdivision_code: state, postal_code: postcode }, cc) {
  const place = [cc === "GB" || territory(cc, state) ? stateNamePrinted(state) : state, postcode].map((v) => String(v || "").trim()).filter(Boolean).join(" ");
  return [line1, city, place].map((v) => String(v || "").trim()).filter(Boolean).join(", ");
}
const stateNamePrinted = () => "";                           // a UK address is not written with its nation, nor an island with its code

/** The separate fields of a customer. The parts count only while they still are the printed text: when somebody changed the
 * address elsewhere, the text is shown whole in the street field, with "Split into fields?" to help. */
export function customerAddress(customer) {
  const parts = customer?.custom_fields?.[PARTS_KEY];
  const text = String(customer?.billing_address || "").trim();
  if (parts && String(parts.text || "").trim() === text) {
    return { line1: parts.line1 || "", city: parts.city || "", subdivision_code: parts.subdivision_code || "", postal_code: parts.postal_code || "" };
  }
  return { line1: customer?.billing_address || "", city: "", subdivision_code: "", postal_code: "" };
}

/** The customer's fields after a change to the address parts. */
export function withAddress(customer, patch, cc) {
  const parts = { ...customerAddress(customer), ...patch };
  const text = composeAddress(parts, cc);
  return { ...customer, billing_address: text,
    custom_fields: { ...(customer?.custom_fields || {}),
      [PARTS_KEY]: { line1: parts.line1 || "", city: parts.city || "", subdivision_code: parts.subdivision_code || "", postal_code: parts.postal_code || "", text } } };
}

/** Item 260: the customer after the billing country changed. What belongs to the old country only (its state, a postcode that
 * isn't one of the new country, its tax numbers) is taken out and named in `cleared`: [["State or territory", "New South Wales"]].
 * `taxFields(country)` gives a country's tax boxes: [{key, label}]. */
export function changeBillingCountry(customer, country, taxFields) {
  const from = countryCodeOf(customer.billing_country);
  const to = countryCodeOf(country);
  const cleared = [];
  const parts = customerAddress(customer);
  let next = { ...customer, billing_country: country };
  if (from === to) return { customer: next, cleared };
  const patch = {};
  if (parts.subdivision_code) {
    const kept = stateNamed(parts.subdivision_code, to);
    if (STATE_COUNTRIES.includes(to) ? !kept : from) {
      cleared.push([STATE_LABEL[from] || "State or province", stateName(from, parts.subdivision_code)]);
      patch.subdivision_code = "";
    } else if (kept) patch.subdivision_code = kept;
  }
  if (parts.postal_code && from && (POSTCODE[to] ? !postcodeLooksRight(parts.postal_code, to) : POSTCODE[from])) {
    cleared.push(["Postcode", parts.postal_code]);
    patch.postal_code = "";
  }
  if (from) {
    for (const f of taxFields(customer.billing_country)) {
      if (!String(customer[f.key] || "").trim()) continue;
      cleared.push([f.label, customer[f.key]]);
      next = { ...next, [f.key]: "" };
    }
  }
  if (parts.line1 || parts.city || parts.postal_code || parts.subdivision_code) next = withAddress(next, patch, to);
  return { customer: next, cleared };
}

/** The ISO code of a country typed or picked by its name or code. */
export const countryCodeOf = (value) => {
  const v = String(value || "").trim();
  return countryOptions.find((c) => same(c.value, v) || same(c.label, v))?.value
    || Object.keys(COUNTRY_WORDS).find((c) => COUNTRY_WORDS[c].includes(v.toLowerCase())) || "";
};

// ── the company form (items 208 to 211) ─────────────────────────────────────────────────────────────────────────

/** "+61" for Australia, "" when the country has no rule. */
export function callingCode(cc) {
  const name = countryName(cc).toLowerCase();
  const row = PHONE_LENGTHS.find(([, names]) => names.split(" / ").some((n) => n.toLowerCase() === name));
  return row ? `+${row[0]}` : { GB: "+44", US: "+1" }[cc] || "";
}
/** "0412 345 678" -> "+61 412 345 678"; null when it already has a country code or the country has no rule. */
export function withCallingCode(phone, cc) {
  const text = String(phone || "").trim();
  const code = callingCode(cc);
  if (!code || !text || text.startsWith("+") || text.startsWith("00")) return null;
  return `${code} ${text.replace(/^0/, "")}`;
}
export const emailProblem = (value) => {
  const v = String(value || "").trim();
  return !v || /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v) ? "" : "This doesn't look like an email address, for example accounts@example.com.";
};

/** The next free short code: AU1, AU2… */
export function nextShortCode(cc, used) {
  const base = { GB: "UK" }[cc] || cc;
  const taken = new Set((used || []).map((c) => String(c || "").trim().toUpperCase()));
  let n = 1;
  while (taken.has(`${base}${n}`)) n += 1;
  return `${base}${n}`;
}

const ENDINGS = { AU: { usual: "Pty Ltd", known: /\b(pty\.?\s*(ltd|limited)|ltd|limited|nl)\.?$/i },
  GB: { usual: "Ltd", known: /\b(ltd|limited|plc|llp|lp|cic)\.?$/i },
  IN: { usual: "Private Limited", known: /\b(ltd|limited|llp|opc)\.?$/i } };
/** "Test AU" -> "Test AU Pty Ltd", or null when the name already has an ending. Suggested, never forced. */
export function suggestedLegalName(name, cc) {
  const text = String(name || "").trim();
  const rule = ENDINGS[cc];
  return rule && text.length > 1 && !rule.known.test(text) ? `${text} ${rule.usual}` : null;
}
const bare = (name) => String(name || "").toLowerCase().replace(/\b(pty|ltd|limited|plc|llp|private|pvt)\b\.?/g, "").replace(/[^a-z0-9]/g, "");
/** A company that is probably the same one, or null. */
export const possibleDuplicate = (name, companies) => (bare(name).length < 3 ? null
  : (companies || []).find((c) => [c.legal_name, c.name].some((n) => n && bare(n) === bare(name))) || null);
