// Item 375: "Organization name" filled with the person's own name. A hint only: a sole trader may well trade as themselves.
const words = (v) => String(v || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
const TITLE = /^(mr|mrs|ms|miss|mx|dr|shri|smt)\b\.?\s/i;

/** True when every word of it is in the admin's name, or it starts with a title such as "Mr". */
export function looksLikePerson(organization, admin) {
  const org = words(organization);
  if (!org.length) return false;
  if (TITLE.test(String(organization).trim())) return true;
  const person = new Set(words(admin));
  return org.join("").length > 2 && org.every((w) => person.has(w));
}
export const PERSON_HINT = "This looks like a person's name. Enter the company's name, or keep it if you trade under your own name.";
