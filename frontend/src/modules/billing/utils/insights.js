/**
 * Item 353: a business insight says what changed, over which period, and links to the detail.
 * Nothing to compare: null, and the page says nothing (use `.filter(Boolean)`).
 */
const KEY = /^\d{4}-\d{2}$/;

const monthKey = (year, month) => `${year}-${String(month).padStart(2, "0")}`;
const before = (key) => {
  const [y, m] = key.split("-").map(Number);
  return m === 1 ? monthKey(y - 1, 12) : monthKey(y, m - 1);
};
const monthName = (key) => {
  const [y, m] = key.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleString("en-US", { month: "long" });
};

/**
 * The last two FULL months of a monthly series, e.g. "INR 400 refunded in November, down 20% from October".
 * This month is left out: half a month always looks like a fall.
 * `good`: "up" when more is better, "down" when less is, null when neither.
 */
export function monthChange(rows, { field, words, format, href, good = null, today = new Date() }) {
  const totals = new Map();
  for (const r of rows || []) {
    const key = [r.key, r.month].find((k) => KEY.test(k || ""));
    if (key) totals.set(key, Number(r[field]) || 0);
  }
  const last = before(monthKey(today.getFullYear(), today.getMonth() + 1));
  const prior = before(last);
  const now = totals.get(last);
  const then = totals.get(prior);
  if (!(now > 0) || !(then > 0)) return null;
  const change = Math.round(((now - then) / then) * 1000) / 10;
  const way = change > 0 ? "up" : "down";
  return {
    tone: change === 0 || !good ? "neutral" : way === good ? "up" : "warning",
    text: `${format(now)} ${words} in ${monthName(last)}, ${change === 0 ? "the same as" : `${way} ${Math.abs(change)}% from`} ${monthName(prior)}`,
    href,
  };
}

/** Of the money that was overdue this month, how much came in, beside last month. */
export function overdueCollected(figures, href) {
  const now = figures?.this_month;
  const then = figures?.last_month;
  if (now == null || then == null) return null;
  const a = Math.round(Number(now) * 10) / 10;
  const b = Math.round(Number(then) * 10) / 10;
  return {
    tone: a > b ? "up" : a < b ? "warning" : "neutral",
    text: `${a}% of overdue invoices collected so far this month (${a === b ? "the same as last month" : `${a > b ? "up" : "down"} from ${b}% last month`})`,
    href,
  };
}

/** Something that will happen within a named number of days: "3 contracts end in the next 30 days". */
export function comingUp(count, one, many, days, href) {
  if (!(count > 0)) return null;
  return { tone: "warning", text: `${count} ${count === 1 ? one : many} in the next ${days} days`, href };
}
