/**
 * One way to show a tax rate (24 Dec 2026): a plain number, never "2E+1%" or "20.000000%".
 * "20" -> "20%", "17.500000" -> "17.5%", "2E+1" -> "20%"; nothing -> "Not set".
 * The backend writes the same text (app/modules/tax/rate_format.py).
 */
export function plainRate(value) {
  if (value === null || value === undefined || String(value).trim() === "") return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return n.toLocaleString("en-US", { maximumFractionDigits: 6, useGrouping: false });
}

export function formatRate(value, empty = "Not set") {
  const plain = plainRate(value);
  return plain === null ? empty : `${plain}%`;
}
