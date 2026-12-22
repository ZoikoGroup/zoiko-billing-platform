/* Dates in the organization's own style. The server sends the pattern the organization chose (or its country's default),
 * e.g. "DD-MM-YYYY" for India, "MM-DD-YYYY" for the US. Shown with slashes: dd/mm/yyyy. Stored and sent as YYYY-MM-DD. */

const FALLBACK = "DD-MM-YYYY";

function parts(pattern) {
  const p = String(pattern || FALLBACK).toUpperCase();
  const order = [];
  for (const token of p.split(/[^A-Z]+/)) {
    if (token.startsWith("D")) order.push("d");
    else if (token.startsWith("M")) order.push("m");
    else if (token.startsWith("Y")) order.push("y");
  }
  return order.length === 3 && new Set(order).size === 3 ? order : parts(FALLBACK);
}

export function datePlaceholder(pattern) {
  const label = { d: "dd", m: "mm", y: "yyyy" };
  return parts(pattern).map((k) => label[k]).join("/");
}

/** "2026-11-30" -> "30/11/2026" (or 11/30/2026 for a US style). Empty or invalid -> "". */
export function isoToOrgDate(iso, pattern) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  if (!m) return "";
  const v = { y: m[1], m: m[2], d: m[3] };
  return parts(pattern).map((k) => v[k]).join("/");
}

/** "30/11/2026" -> "2026-11-30"; "" when it is not a real calendar date. Accepts / - . as separators. */
export function orgDateToIso(text, pattern) {
  const bits = String(text || "").trim().split(/[/.\-\s]+/);
  if (bits.length !== 3 || bits.some((b) => !/^\d+$/.test(b))) return "";
  const order = parts(pattern);
  const v = Object.fromEntries(order.map((k, i) => [k, Number(bits[i])]));
  if (bits[order.indexOf("y")].length !== 4) return "";
  const d = new Date(Date.UTC(v.y, v.m - 1, v.d));
  if (d.getUTCFullYear() !== v.y || d.getUTCMonth() !== v.m - 1 || d.getUTCDate() !== v.d) return "";
  return `${String(v.y).padStart(4, "0")}-${String(v.m).padStart(2, "0")}-${String(v.d).padStart(2, "0")}`;
}

/** A date or date-time from the server, shown in the organization's style; "\u2014" when empty. */
export function formatOrgDate(value, pattern) {
  return isoToOrgDate(value, pattern) || "\u2014";
}

/** A moment (UTC from the server) shown as the organization's date plus the local time: "22/12/2026, 3:45 PM". */
export function formatOrgDateTime(value, pattern) {
  if (!value) return "\u2014";
  const s = String(value).trim();
  const when = new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(s) ? s : `${s.replace(" ", "T")}Z`);
  if (Number.isNaN(when.getTime())) return "\u2014";
  const y = when.getFullYear(), m = String(when.getMonth() + 1).padStart(2, "0"), d = String(when.getDate()).padStart(2, "0");
  const date = isoToOrgDate(`${y}-${m}-${d}`, pattern);
  return `${date}, ${when.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}`;
}
