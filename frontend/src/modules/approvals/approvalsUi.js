// Small presentation helpers for the Approvals inbox (23 Dec 2026). They only format what the API returned.

export const money = (amount, currency) => {
  if (amount == null) return null;
  const n = Number(amount);
  return `${currency ? `${currency} ` : ""}${Number.isFinite(n) ? n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : amount}`;
};

// The server stores times in UTC and may send them without a zone ("2026-12-23T06:54:00"): read those as UTC, not local time.
export const toDate = (iso) => new Date(typeof iso === "string" && /T\d\d:\d\d/.test(iso) && !/(Z|[+-]\d\d:?\d\d)$/.test(iso) ? `${iso}Z` : iso);

export const fullDate = (iso) => (iso ? toDate(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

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
  return toDate(iso).toLocaleDateString(undefined, { dateStyle: "medium" });
}

/** The first sentence of an existing server message (a short line; the full text stays available). */
export function firstSentence(text) {
  const s = String(text || "").trim();
  if (!s) return "";
  const m = s.match(/^.*?[.!?](?=\s|$)/);
  return (m ? m[0] : s).trim();
}
