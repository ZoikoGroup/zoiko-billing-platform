/* Items 147 and 149 (29 Dec 2026): what the register form can tell before a source is saved. Hints only: the backend decides. */

/** A parliament or a legal register: what it publishes is the law itself. */
export const isLegislature = (authority) =>
  /-(LEG|PARL|GAZETTE)$/i.test(authority?.code || "") || /\b(parliament|legislat|legal register|gazette|congress)/i.test(authority?.name || "");

/** An address of a site that publishes the law itself (legislation.gov.au, legislation.gov.uk, eGazette, EUR-Lex, …). */
export function isLegislationUrl(url) {
  let host;
  try { host = new URL(url).hostname.toLowerCase(); } catch { return false; }
  return /(^|\.)(legislation|laws|egazette|legifrance|indiacode|irishstatutebook)\./.test(host) || host === "eur-lex.europa.eu" || host === "laws-lois.justice.gc.ca";
}

export const tierWarning = (tier, url) => (String(tier).toLowerCase() === "official_guidance" && isLegislationUrl(url)
  ? "This address is on a legislation website, so the source is usually the law itself. Check the tier (Primary legal instrument) and the authority (the parliament, such as AU-LEG, not the tax office). You can continue if it really is guidance."
  : null);

const refOf = (s) => String(s?.handoff_ref || "").trim().toUpperCase();
/** Active sources that already use this handoff ref. A retired source no longer counts. */
export const sameRef = (ref, sources, exceptId) => {
  const wanted = refOf({ handoff_ref: ref });
  return wanted ? sources.filter((s) => s.id !== exceptId && !s.retirement && refOf(s) === wanted) : [];
};
export const sameRefText = (ref, others) => (others.length
  ? `${String(ref).trim().toUpperCase()} is already used by ${others.map((s) => `#${s.id} (${s.title})`).join(", ")}.` : null);
