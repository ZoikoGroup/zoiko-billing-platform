const PLACEHOLDER = /^(na|n\/a|n\.a\.|none|null|-+|tbd|test|company|your company)?$/i;
/** The name, or "" when it is empty or was only typed to get past a form: "NA", "Test", or fewer than 3 characters (item 366, the same
 *  rule as company_name.py on the server). */
export const realName = (v) => {
  const name = String(v ?? "").trim();
  return name.length < 3 || PLACEHOLDER.test(name) ? "" : name;
};
const real = realName;

/** How a company is written in a list: "AMAZONS India (IN)", never an internal code (item 357). `name` is the server's own choice. */
export default function companyLabel(company) {
  const name = real(company?.name) || real(company?.display_name) || real(company?.legal_name) || "Your company";
  return company?.country_code ? `${name} (${company.country_code})` : name;
}
