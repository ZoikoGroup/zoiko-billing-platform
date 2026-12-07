// How a customer is named in lists.
//
// Older imports saved the CSV template's "# Field: note" instruction lines as
// customers: company "# Billing Country: Optional. e.g. US, IN, CA" with the
// display name "IN". Showing display_name first turned those into rows called
// "IN" or "EUR". A name that starts with "#" is never a real display name.

const isInstruction = (v) => String(v ?? "").trimStart().startsWith("#");

/** True for a customer created from an import-template instruction line. */
export function isTemplateRow(c) {
  return Boolean(c) && (isInstruction(c.company_name) || isInstruction(c.display_name));
}

/** The name to show: display name, else company name, else "Unnamed". */
export function customerName(c) {
  if (!c) return "Unnamed";
  if (isTemplateRow(c)) {
    // Show the instruction text itself so the row is recognisable, not "IN".
    const raw = isInstruction(c.company_name) ? c.company_name : c.display_name;
    return String(raw).trim().replace(/^#\s*/, "") || "Unnamed";
  }
  return String(c.display_name || "").trim() || String(c.company_name || "").trim() || "Unnamed";
}

/** The company name when it adds something the display name doesn't say. */
export function secondaryName(c) {
  if (!c || isTemplateRow(c)) return "";
  const company = String(c.company_name || "").trim();
  return company && company !== customerName(c) ? company : "";
}

/** Up to two initials for the avatar. */
export function customerInitials(c) {
  if (isTemplateRow(c)) return "#";
  const words = customerName(c).replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  return (words.length === 1 ? words[0].slice(0, 2) : words[0][0] + words[1][0]).toUpperCase();
}
