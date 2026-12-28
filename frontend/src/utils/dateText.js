// Dates people can't misread (28 Dec 2026, item 66): "28 Dec 2026" in a field, "28 December 2026" under it, and ISO
// ("2026-12-28") between the screen and the server. Never a bare 03/04/2026.
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

const pad = (n) => String(n).padStart(2, "0");
function toIso(y, m, d) {
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d ? `${y}-${pad(m)}-${pad(d)}` : null;
}

/** "2026-12-28" -> "28 December 2026"; null when it is not a date. */
export function dateInWords(value) {
  const m = ISO.exec(String(value || ""));
  const month = m && MONTHS[Number(m[2]) - 1];
  return month ? `${Number(m[3])} ${month} ${m[1]}` : null;
}

/** "2026-12-28" -> "28 Dec 2026"; "" when it is not a date. */
export function shortDate(value) {
  const m = ISO.exec(String(value || "").slice(0, 10));
  const month = m && MONTHS[Number(m[2]) - 1];
  return month ? `${Number(m[3])} ${month.slice(0, 3)} ${m[1]}` : "";
}

/** What a person typed -> { iso } or { error }. The month as a word, or ISO; numbers only when they can mean just one date. */
export function parseTypedDate(text) {
  const t = String(text || "").trim().replace(/\s+/g, " ");
  if (!t) return { iso: "" };
  const bad = { error: "Enter a date like 28 Dec 2026." };
  const iso = ISO.exec(t);
  if (iso) return toIso(+iso[1], +iso[2], +iso[3]) ? { iso: t } : bad;
  const words = /^(\d{1,2})(?:st|nd|rd|th)?[ -]([a-z]{3,9})\.?,?[ -](\d{4})$/i.exec(t);
  const usWords = /^([a-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})$/i.exec(t);
  if (words || usWords) {
    const [day, name, year] = words ? [words[1], words[2], words[3]] : [usWords[2], usWords[1], usWords[3]];
    const month = MONTHS.findIndex((m) => m.toLowerCase().startsWith(name.toLowerCase().replace(/^sept$/, "sep"))) + 1;
    const out = month ? toIso(+year, month, +day) : null;
    return out ? { iso: out } : bad;
  }
  const numbers = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(t);
  if (numbers) {
    const [a, b, y] = [+numbers[1], +numbers[2], +numbers[3]];
    if (a <= 12 && b <= 12 && a !== b) return { error: "This could be two different dates. Write the month as a word, like 28 Dec 2026." };
    const out = a > 12 ? toIso(y, b, a) : toIso(y, a, b);
    return out ? { iso: out } : bad;
  }
  return bad;
}
