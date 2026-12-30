/* Item 341: does what the authority's page shows match the company's record? The same rules as the server's advice to the approver
 * (backend app/modules/tax/number_check.py); numberMatch.cases.json is run against both, so they can't drift apart. */

const SAME = { limited: "ltd", proprietary: "pty", company: "co", and: "", street: "st", road: "rd", avenue: "ave", lane: "ln", square: "sq", suite: "ste", level: "lvl" };

export const words = (text) => String(text || "").toLowerCase().replace(/[-/,&]/g, " ").replace(/[^\p{L}\p{N}_\s]/gu, "")
  .split(/\s+/).map((w) => SAME[w] ?? w).filter(Boolean);

export const sameName = (shown, known) => words(shown).join(" ") === words(known.name).join(" ");

/** ABN Lookup shows only the state and the postcode; HMRC shows the whole address. */
export function sameAddress(shown, known) {
  const seen = words(shown);
  const postcode = words(known.postcode).join("");
  if (postcode && !seen.join("").includes(postcode)) return false;
  if (known.country === "AU") return !known.state || seen.includes(known.state.toLowerCase());
  return known.needed.flatMap(words).every((w) => seen.includes(w));
}
