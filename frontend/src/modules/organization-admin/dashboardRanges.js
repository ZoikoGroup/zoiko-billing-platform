// Date-range presets for the Organization Admin dashboard. All dates are LOCAL
// calendar days (YYYY-MM-DD), inclusive on both ends, matching what the server
// expects for date_from / date_to.

export const RANGE_PRESETS = [
  { id: "today", label: "Today" },
  { id: "last_7_days", label: "Last 7 days" },
  { id: "last_30_days", label: "Last 30 days" },
  { id: "this_month", label: "Current month" },
  { id: "last_month", label: "Previous month" },
  { id: "this_quarter", label: "Current quarter" },
  { id: "this_year", label: "Current year" },
  { id: "custom", label: "Custom range" },
];

export const DEFAULT_PRESET = "last_30_days";

export function toIsoDay(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

export function resolvePreset(id, now = new Date()) {
  const y = now.getFullYear();
  const m = now.getMonth();
  const today = new Date(y, m, now.getDate());
  switch (id) {
    case "today":
      return { date_from: toIsoDay(today), date_to: toIsoDay(today) };
    case "last_7_days":
      return { date_from: toIsoDay(addDays(today, -6)), date_to: toIsoDay(today) };
    case "this_month":
      return { date_from: toIsoDay(new Date(y, m, 1)), date_to: toIsoDay(today) };
    case "last_month":
      return { date_from: toIsoDay(new Date(y, m - 1, 1)), date_to: toIsoDay(new Date(y, m, 0)) };
    case "this_quarter":
      return { date_from: toIsoDay(new Date(y, Math.floor(m / 3) * 3, 1)), date_to: toIsoDay(today) };
    case "last_quarter": {
      const start = Math.floor(m / 3) * 3 - 3;
      return { date_from: toIsoDay(new Date(y, start, 1)), date_to: toIsoDay(new Date(y, start + 3, 0)) };
    }
    case "this_year":
      return { date_from: toIsoDay(new Date(y, 0, 1)), date_to: toIsoDay(today) };
    case "last_30_days":
    default:
      return { date_from: toIsoDay(addDays(today, -29)), date_to: toIsoDay(today) };
  }
}

// null when a custom range is usable, else the reason it is not.
export function validateCustomRange(from, to) {
  if (!from || !to) return "Choose both a start and an end date.";
  if (from > to) return "The start date must be on or before the end date.";
  const days = (new Date(`${to}T00:00:00`) - new Date(`${from}T00:00:00`)) / 86400000;
  if (days > 800) return "Choose a range of at most 800 days.";
  return null;
}
