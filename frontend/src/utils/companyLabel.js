const PLACEHOLDER = /^(na|n\/a|n\.a\.|none|null|-+|tbd)?$/i;
/** A name somebody really typed, or "": spaces, "NA" and "-" are not names. */
export const realName = (v) => (PLACEHOLDER.test(String(v || "").trim()) ? "" : String(v).trim());

/** How a company is written in a list: "AMAZONS India (IN)", never an internal code (item 357). `name` is the server's own choice. */
export default function companyLabel(company) {
  const name = realName(company?.name) || realName(company?.display_name) || realName(company?.legal_name) || "Your company";
  return company?.country_code ? `${name} (${company.country_code})` : name;
}
