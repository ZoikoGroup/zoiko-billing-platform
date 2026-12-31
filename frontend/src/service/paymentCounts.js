import { useSyncExternalStore } from "react";

import { getStoredUser } from "./sessionStorage";

/* Item 372: the small numbers next to the Payments entries of the sidebar. They are taken from answers the payment pages load
 * anyway (service/api.js passes every answer by), so they are the numbers those pages show, and nothing is asked for them.
 * No number is shown before a page loaded it, after something was saved, or once it is five minutes old: none is better than a
 * wrong one. */

const KEEP_MS = 5 * 60_000;
const OPEN_DISPUTES = ["needs_response", "under_review", "warning_needs_response", "warning_under_review"];
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const todayHere = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
// A list can only be counted when all of it is on the page that was loaded.
const countAll = (data, test) => (Array.isArray(data?.items) && Number(data.total) <= data.items.length ? data.items.filter(test).length : null);

const SOURCES = [
  { key: "refunds", path: /\/billing\/refunds\/dashboard-stats$/, count: (d) => d?.pending_approval_count, tone: "amber",
    text: (n) => `${n} waiting`, title: (n) => `${plural(n, "refund")} waiting for approval`, to: "/billing/refunds?status=pending_approval" },
  { key: "write-offs", path: /\/billing\/write-offs\/dashboard-stats$/, count: (d) => d?.pending_approval_count, tone: "amber",
    text: (n) => `${n} waiting`, title: (n) => `${plural(n, "write-off")} waiting for approval`, to: "/billing/write-offs?status=pending_approval" },
  { key: "receivables", path: /\/billing\/collections\/dashboard-stats$/, count: (d) => d?.overdue_invoice_count, tone: "red",
    text: (n) => `${n} overdue`, title: (n) => `${plural(n, "invoice")} past the due date`, to: "/billing/collections-receivables?view=queue" },
  { key: "disputes", path: /\/billing\/disputes\?page=1&per_page=20$/, count: (d) => countAll(d, (x) => OPEN_DISPUTES.includes(x.status)), tone: "amber",
    text: (n) => `${n} open`, title: (n) => `${plural(n, "dispute")} still open`, to: "/billing/disputes" },
  { key: "promises", path: /\/billing\/promise-to-pay\?page=1&per_page=\d+$/, tone: "amber",
    count: (d) => countAll(d, (x) => x.status === "pending" && String(x.promise_date).slice(0, 10) === todayHere()),
    text: (n) => `${n} due`, title: (n) => `${plural(n, "promise")} to pay due today`, to: "/billing/promise-to-pay" },
];

const who = () => { const u = getStoredUser(); return u ? `${u.id ?? ""}:${u.organization_id ?? ""}` : ""; };
let state = { who: "", counts: {} };
let changes = 0;
const timers = {};
const listeners = new Set();
const put = (counts, owner = who()) => { state = { who: owner, counts }; listeners.forEach((l) => l()); };

/** Which moment a question was asked in: an answer from before a save is not counted. */
export const countsMoment = () => changes;

export function noteAnswer(url, data, moment = changes) {
  const source = SOURCES.find((s) => s.path.test(url));
  if (!source || moment !== changes) return;
  clearTimeout(timers[source.key]);
  const mine = state.who === who() ? state.counts : {};
  const n = source.count(data);
  const { [source.key]: _old, ...others } = mine;
  put(Number.isInteger(n) && n > 0 ? { ...others, [source.key]: n } : others);
  timers[source.key] = setTimeout(() => { const { [source.key]: _gone, ...rest } = state.counts; put(rest, state.who); }, KEEP_MS);
}

export function noteChange(url) {
  if (!/\/(billing|approvals)(\/|\?|$)/.test(url)) return;
  forgetCounts();
}

export function forgetCounts() {
  changes += 1;
  Object.values(timers).forEach(clearTimeout);
  if (Object.keys(state.counts).length) put({});
}

/** { refunds: { text, title, to, tone }, ... }: only the ones above 0. */
export default function usePaymentCounts() {
  const now = useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => state);
  if (now.who !== who()) return {};
  return Object.fromEntries(SOURCES.filter((s) => now.counts[s.key]).map((s) => {
    const n = now.counts[s.key];
    return [s.key, { text: s.text(n), title: s.title(n), to: s.to, tone: s.tone }];
  }));
}
