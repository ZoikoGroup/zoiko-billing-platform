// Number of distinct jurisdictions a set of tax rates covers. A rate with a
// blank/missing jurisdiction is not a jurisdiction: both the Tax page and the
// Tax Dashboard used to count it as one extra "country" (as `undefined`/"" in
// a Set, or bucketed as "Unknown"). Comparison ignores case and surrounding
// whitespace so "India" and " india " are one jurisdiction.
export function countCoveredJurisdictions(rates) {
  const keys = (rates || [])
    .map((r) => String(r?.jurisdiction ?? "").trim().toLowerCase())
    .filter(Boolean);
  return new Set(keys).size;
}

// Tax Reports tabs that can be deep-linked with /billing/tax/reports?tab=<key>.
export const TAX_REPORT_TABS = ["overview", "collection", "jurisdiction"];

const yesNo = (v) => (v ? "Yes" : "No");
// Date-only (YYYY-MM-DD) for date and datetime values; blank when missing.
const csvDate = (v) => {
  if (!v) return "";
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v)) return v.slice(0, 10);
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 10);
};

// Columns for the Tax Rates CSV export (BUG-08): one row per tax rate under
// a single, human-readable header row. Internal ids (organization_id,
// created_by/updated_by) are left out.
export const TAX_RATE_EXPORT_COLUMNS = [
  { key: "id", label: "ID" },
  { key: "name", label: "Name" },
  { key: "code", label: "Code" },
  { key: "rate", label: "Rate (%)", value: (r) => (r?.rate == null || r.rate === "" ? "" : formatTaxRate(r.rate)) },
  { key: "tax_type", label: "Tax Type" },
  { key: "tax_type_label", label: "Tax Type Label" },
  { key: "jurisdiction", label: "Jurisdiction" },
  { key: "country_code", label: "Country" },
  { key: "currency_code", label: "Currency" },
  { key: "applies_to", label: "Applies To" },
  { key: "is_compound", label: "Compound", value: (r) => yesNo(r?.is_compound) },
  { key: "is_recoverable", label: "Recoverable", value: (r) => yesNo(r?.is_recoverable) },
  { key: "is_default", label: "Default", value: (r) => yesNo(r?.is_default) },
  { key: "priority", label: "Priority" },
  { key: "is_active", label: "Status", value: (r) => (r?.is_active ? "Active" : "Inactive") },
  { key: "effective_from", label: "Effective From", value: (r) => csvDate(r?.effective_from) },
  { key: "effective_to", label: "Effective To", value: (r) => csvDate(r?.effective_to) },
  { key: "created_at", label: "Created", value: (r) => csvDate(r?.created_at) },
  { key: "updated_at", label: "Updated", value: (r) => csvDate(r?.updated_at) },
];

// What is wrong with a typed tax percentage, in words, or null when it is fine
// (BUG-22). Same limits as the server: 0 to 100, stored with 6 decimals.
export function taxRateProblem(value, { required = true } = {}) {
  const text = String(value ?? "").trim();
  if (!text) return required ? "Enter a tax rate. Use 0 for a zero-rated or exempt tax." : null;
  const n = Number(text);
  if (!Number.isFinite(n)) return "Enter the tax rate as a number, for example 18.";
  if (n < 0) return "Tax rate can't be negative.";
  if (n > 100) return "Tax rate can't be more than 100%.";
  if (/\.\d{7,}$/.test(text)) return "Tax rate can have at most 6 decimal places.";
  return null;
}

// Format a tax rate percentage for display without losing legal precision
// (ZB-TAX-ARCH-001 §07). Rates are stored at up to 6 decimal places, so a
// fixed toFixed(2) would show New York City's 8.875% as "8.88". Shows at least
// 2 decimals and at most 6, trimming trailing zeros beyond the second.
export function formatTaxRate(value) {
  const n = Number.parseFloat(value);
  if (!Number.isFinite(n)) return "0.00";
  const fixed = n.toFixed(6).replace(/0+$/, "");
  const [whole, frac = ""] = fixed.split(".");
  return `${whole}.${frac.padEnd(2, "0")}`;
}
