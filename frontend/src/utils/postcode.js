// The shape of a postcode, country by country. Its own small file (no state or country data), so the public sign-up page
// can use it too; addressHelp.js adds the checks that need the lists.
export const POSTCODE_SHAPE = {
  AU: /^\d{4}$/,
  GB: /^[A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2}$/,
  IN: /^[1-9]\d{2}\s?\d{3}$/,
};

/** Blank is right (it is optional), and so is anything in a country we have no shape for. */
export const postcodeLooksRight = (postcode, cc) => {
  const pc = String(postcode || "").trim();
  return !pc || !POSTCODE_SHAPE[cc] || POSTCODE_SHAPE[cc].test(pc);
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

const WORDS = {
  GB: { label: "Postcode", example: "SW1A 1AA", problem: "Enter a UK postcode, for example SW1A 1AA." },
  IN: { label: "PIN code", example: "400001", problem: "An Indian PIN code has 6 digits, for example 400001." },
  AU: { label: "Postcode", example: "2000", problem: "An Australian postcode has 4 digits, for example 2000." },
  US: { label: "ZIP code", example: "10001" },
};
/** What the field is called in the country, with an example. */
export const postcodeWords = (cc) => WORDS[cc] || { label: "Postal code", example: "" };
/** "" or why this isn't a postcode of the country. */
export const postcodeProblem = (postcode, cc) => (postcodeLooksRight(postcode, cc) ? "" : WORDS[cc].problem);
