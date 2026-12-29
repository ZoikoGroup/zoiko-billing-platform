import { useState } from "react";

import { parseInstant } from "../../utils/billing-helpers";

/* Item 159 (29 Dec 2026): click a column heading to sort by it, click again to reverse. Kept per table for the next visit.
 * A column opts in with `sort: "text" | "date" | "number" | "status"` and, when the cell is not simply row[key], `sortValue(row)`. */

/** The order a version goes through its life; words that are not a stage sort after these, by name. */
const LIFECYCLE = ["NOT_CAPTURED", "PENDING_REVIEW", "VALIDATION_FAILED", "CONFLICT_ESCALATED", "VALIDATED", "IN_APPROVAL", "APPROVED", "SCHEDULED",
                   "CAPTURED", "PUBLISHED", "ACTIVE", "SUPERSEDED", "ROLLED_BACK", "REJECTED", "WITHDRAWN", "RETIRED"];
const NEWEST_FIRST = ["date", "number"];                     // the first click shows the newest or highest

const valueOf = (column, row) => (column.sortValue ? column.sortValue(row) : row[column.key]);
const missing = (v) => v === null || v === undefined || v === "";

function comparable(type, v) {
  if (missing(v)) return null;
  if (type === "number") return Number.isFinite(Number(v)) ? Number(v) : null;
  if (type === "date") return parseInstant(v)?.getTime() ?? null;
  if (type === "status") { const at = LIFECYCLE.indexOf(v); return at < 0 ? LIFECYCLE.length : at; }
  return String(v);
}

/** Sorted copy. "Not set" values stay at the bottom both ways; equal rows keep the order they came in. */
export function sortRows(rows, column, reversed = false) {
  const down = NEWEST_FIRST.includes(column.sort) !== reversed;
  return rows.map((row) => [comparable(column.sort, valueOf(column, row)), row]).sort(([a], [b]) => {
    if (a === null || b === null) return (a === null) - (b === null);
    const order = typeof a === "string" ? a.localeCompare(b, "en", { numeric: true, sensitivity: "base" }) : a - b;
    return down ? -order : order;
  }).map(([, row]) => row);
}

const storageKey = (table) => `zoiko.tcc.sort.${table}`;
// Private windows can refuse storage: the sort then lasts until the page is left.
function readSort(table) {
  try { const s = JSON.parse(window.localStorage.getItem(storageKey(table))); return s && typeof s.key === "string" ? s : null; } catch { return null; }
}
function keepSort(table, sort) {
  try { window.localStorage.setItem(storageKey(table), JSON.stringify(sort)); } catch { /* not kept */ }
}

/** { rows, toggle(key), direction(column) }: direction is "ascending", "descending" or "none", as aria-sort wants it. */
export function useColumnSort(table, columns, rows) {
  const [sort, setSort] = useState(() => (table ? readSort(table) : null));
  const column = table && sort ? columns.find((c) => c.sort && c.key === sort.key) : null;
  const toggle = (key) => {
    const next = { key, reversed: column?.key === key ? !sort.reversed : false };
    setSort(next);
    keepSort(table, next);
  };
  const direction = (c) => (c !== column ? "none" : NEWEST_FIRST.includes(c.sort) !== Boolean(sort.reversed) ? "descending" : "ascending");
  return { rows: column ? sortRows(rows, column, Boolean(sort.reversed)) : rows, toggle, direction, column };
}
