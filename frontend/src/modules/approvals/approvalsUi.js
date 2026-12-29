import { formatDisplayCurrency, formatDisplayDate, formatDisplayDateTime, parseInstant } from "../../utils/billing-helpers";

// Small presentation helpers for the Approvals inbox (23 Dec 2026). They only format what the API returned.

/** "£1,234.00": the same money format as every other billing screen. */
export const money = (amount, currency) => (amount == null ? null : formatDisplayCurrency(amount, String(amount), currency));

// Server times without a zone ("2026-12-23T06:54:00") are UTC: the shared parseInstant reads them that way (BUG-4).
export const toDate = (iso) => parseInstant(iso) || new Date(NaN);

export const fullDate = (iso, country) => (iso ? formatDisplayDateTime(iso, { country }) : "");

/** "just now", "5m ago", "2h ago", "3d ago", then the date. */
export function ageText(iso, now = Date.now()) {
  if (!iso) return "";
  const t = toDate(iso).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d}d ago`;
  return formatDisplayDate(toDate(iso));
}

/** The first sentence of an existing server message (a short line; the full text stays available). */
export function firstSentence(text) {
  const s = String(text || "").trim();
  if (!s) return "";
  const m = s.match(/^.*?[.!?](?=\s|$)/);
  return (m ? m[0] : s).trim();
}
