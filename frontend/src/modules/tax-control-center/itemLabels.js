import { formatRate } from "../../utils/rateFormat";
import { shortClassLabel } from "./gates";

/* Item 180 (29 Dec 2026): which item a dialog is for, as "#7 · AU GST · Digital services to businesses". Every approve, reject,
 * submit and publish dialog of the Tax Control Center shows one of these (ReasonModal and PublishModal, prop `item`). */
const join = (...parts) => parts.filter(Boolean).join(" · ");

export const marketItem = (v) => join(`#${v.id}`, [v.jurisdiction_code, v.tax_type].filter(Boolean).join(" "), v.transaction_class && shortClassLabel(v.transaction_class));
export const rateItem = (r) => join(`#${r.id}`, r.component_code || r.country_code, r.tax_code, r.rate_percent == null ? "rate not set" : formatRate(r.rate_percent));
export const packItem = (p) => join(`#${p.id}`, `${p.code} v${p.version}`);
export const codesItem = (s) => join(`#${s.id}`, `${s.code} v${s.version}`);
/** A version whose kind is only known by name (schedules and rollbacks). */
export const versionItem = (kind, version) => (kind === "rule_pack" ? packItem(version) : marketItem(version));

/** One row of the approvals inbox: "Market availability #3 · GB VAT · Services…" and "GB-VAT v3 · GB VAT · 9 of 9…" start with the item. */
export function inboxItem(item) {
  if (item.kind === "market_availability" && item.summary) return item.summary.replace(/^Market availability /, "");
  return join(`#${item.id}`, item.summary ? item.summary.split(" · ").slice(0, item.kind === "rule_pack" ? 2 : 1).join(" · ") : item.title);
}
