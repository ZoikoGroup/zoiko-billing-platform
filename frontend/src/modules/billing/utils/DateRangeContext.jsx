import { useState, useEffect, useCallback } from "react";
import { settingsApi } from "../../../service/billingService";

const STORAGE_KEY = "zoiko_billing_date_range";
// Exported so pages can tell "still on the page's default range" apart from
// "user deliberately picked a range" -- e.g. tax/dashboard.jsx uses this to
// decide whether a lifetime-total KPI should forward concrete dates to the
// backend at all (see the comment above its summaryDateFrom/summaryDateTo).
export const DEFAULT_RANGE = "last_30_days";

export const DASHBOARD_DATE_RANGE_OPTIONS = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "last_7_days", label: "Last 7 Days" },
  { value: "last_30_days", label: "Last 30 Days" },
  { value: "this_month", label: "This Month" },
  { value: "last_month", label: "Last Month" },
  { value: "this_quarter", label: "This Quarter" },
  { value: "financial_year", label: "Financial Year" },
  { value: "last_financial_year", label: "Last Financial Year" },
  { value: "custom", label: "Custom Range" },
];

// Formats the LOCAL calendar date as YYYY-MM-DD. Every range below is built
// from local-time Date objects (new Date(), new Date(y, m, 1), ...), so the
// day must be read back in local time too. The previous
// `d.toISOString().slice(0, 10)` re-read it in UTC, which east of UTC (e.g.
// IST, +05:30) moved every month/quarter/FY start -- local midnight -- to the
// previous day, and made "Today" resolve to yesterday before 05:30.
export function toIso(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

// The organization's clock (Billing Configuration: Timezone, Fiscal Year Start). "Today" is the organization's
// today, not the browser's, and "Financial Year" starts on the configured fiscal start. Until the settings
// load (or when they are missing) the browser's day and a 1 January fiscal year are used.
let orgClock = { timezone: null, fiscalStart: "01-01", fiscalEnd: null };
let orgClockLoaded = false;
const clockListeners = new Set();

export function setOrgClock(next) {
  const mmdd = (v) => /^\d{2}-\d{2}$/.test(v || "");
  orgClock = { timezone: next?.timezone || null, fiscalStart: mmdd(next?.fiscalStart) ? next.fiscalStart : "01-01", fiscalEnd: mmdd(next?.fiscalEnd) ? next.fiscalEnd : null };
  orgClockLoaded = true;
  clockListeners.forEach((fn) => fn());
}

function loadOrgClock() {
  if (orgClockLoaded) return;
  let api = null;
  try { api = settingsApi; } catch { return; }          // a partial test mock may not provide it
  if (typeof api?.get !== "function") return;
  orgClockLoaded = true;
  Promise.resolve(api.get())
    .then((cfg) => setOrgClock({ timezone: cfg?.timezone, fiscalStart: cfg?.fiscal_year_start, fiscalEnd: cfg?.fiscal_year_end }))
    .catch(() => { orgClockLoaded = false; });
}

export function orgToday() {
  const now = new Date();
  if (!orgClock.timezone) return now;
  try {
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone: orgClock.timezone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
    const [y, m, d] = parts.split("-").map(Number);
    return new Date(y, m - 1, d, 12);
  } catch { return now; }
}

/**
 * Resolve a preset (or custom) date-range bucket into concrete ISO
 * date_from/date_to bounds, computed purely client-side so the same
 * vocabulary works against every backend endpoint that accepts
 * date_from/date_to (they all take precedence over any period enum).
 */
export function resolveDateRange(range, customStart, customEnd) {
  const today = orgToday();
  const todayIso = toIso(today);

  switch (range) {
    case "today":
      return { date_from: todayIso, date_to: todayIso };
    case "yesterday": {
      const yesterday = new Date(today);
      yesterday.setDate(yesterday.getDate() - 1);
      const yIso = toIso(yesterday);
      return { date_from: yIso, date_to: yIso };
    }
    case "last_7_days": {
      const start = new Date(today);
      start.setDate(start.getDate() - 6);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "last_30_days": {
      const start = new Date(today);
      start.setDate(start.getDate() - 29);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "this_month": {
      const start = new Date(today.getFullYear(), today.getMonth(), 1);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "last_month": {
      const start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
      const end = new Date(today.getFullYear(), today.getMonth(), 0);
      return { date_from: toIso(start), date_to: toIso(end) };
    }
    case "this_quarter": {
      const quarterMonth = Math.floor(today.getMonth() / 3) * 3;
      const start = new Date(today.getFullYear(), quarterMonth, 1);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "financial_year": {
      // The organization's fiscal year to date (Fiscal Year Start in Billing Configuration).
      const [sm, sd] = orgClock.fiscalStart.split("-").map(Number);
      const started = today.getMonth() + 1 > sm || (today.getMonth() + 1 === sm && today.getDate() >= sd);
      const start = new Date(started ? today.getFullYear() : today.getFullYear() - 1, sm - 1, sd);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "last_financial_year": {
      // The whole previous fiscal year, Fiscal Year Start to Fiscal Year End.
      const [sm, sd] = orgClock.fiscalStart.split("-").map(Number);
      const started = today.getMonth() + 1 > sm || (today.getMonth() + 1 === sm && today.getDate() >= sd);
      const thisStartYear = started ? today.getFullYear() : today.getFullYear() - 1;
      const start = new Date(thisStartYear - 1, sm - 1, sd);
      let end;
      if (orgClock.fiscalEnd) {
        const [em, ed] = orgClock.fiscalEnd.split("-").map(Number);
        end = new Date(em > sm || (em === sm && ed >= sd) ? thisStartYear - 1 : thisStartYear, em - 1, ed);
      } else {
        end = new Date(thisStartYear, sm - 1, sd - 1);                     // the day before the next year starts
      }
      return { date_from: toIso(start), date_to: toIso(end) };
    }
    case "this_year": {
      const start = new Date(today.getFullYear(), 0, 1);
      return { date_from: toIso(start), date_to: todayIso };
    }
    case "custom":
      return { date_from: customStart || undefined, date_to: customEnd || undefined };
    default:
      return { date_from: undefined, date_to: undefined };
  }
}

function loadPersisted() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (raw && typeof raw === "object" && raw.range) return raw;
  } catch (err) { console.error("[DateRange] Failed to parse persisted range:", err); }
  return { range: DEFAULT_RANGE, customStart: "", customEnd: "" };
}

let globalState = loadPersisted();
const listeners = new Set();

function persist(next) {
  globalState = next;
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch (err) { console.error("[DateRange] Failed to persist range:", err); }
  listeners.forEach((fn) => fn(next));
}

// List pages (contracts, payments, quotations, subscriptions) start on
// "All Time": a record list must show every record until the user narrows
// it. They used to share the dashboards' remembered range, so picking
// "Today" on a dashboard silently hid every older contract (BUG-67).
export const ALL_TIME_RANGE = "all_time";
export const LIST_DATE_RANGE_OPTIONS = [
  { value: ALL_TIME_RANGE, label: "All Time" },
  ...DASHBOARD_DATE_RANGE_OPTIONS,
];

/**
 * A list page's own date filter: same shape as useBillingDateRange(), but
 * local to the page and starting at "All Time" (no date_from/date_to).
 */
export function useListDateRange() {
  const [state, setState] = useState({ range: ALL_TIME_RANGE, customStart: "", customEnd: "" });
  const [, setClockTick] = useState(0);

  useEffect(() => {
    const clockHandler = () => setClockTick((n) => n + 1);
    clockListeners.add(clockHandler);
    loadOrgClock();
    return () => { clockListeners.delete(clockHandler); };
  }, []);

  const setRange = useCallback((range) => setState((s) => ({ ...s, range })), []);
  const setCustomStart = useCallback((customStart) => setState((s) => ({ ...s, customStart })), []);
  const setCustomEnd = useCallback((customEnd) => setState((s) => ({ ...s, customEnd })), []);
  const applyCustomRange = useCallback((customStart, customEnd) => setState({ range: "custom", customStart, customEnd }), []);
  const reset = useCallback(() => setState({ range: ALL_TIME_RANGE, customStart: "", customEnd: "" }), []);

  const dateRange = state.range === ALL_TIME_RANGE
    ? { date_from: undefined, date_to: undefined }
    : resolveDateRange(state.range, state.customStart, state.customEnd);

  return {
    range: state.range, setRange,
    customStart: state.customStart, setCustomStart,
    customEnd: state.customEnd, setCustomEnd,
    applyCustomRange, dateRange, reset,
  };
}

/**
 * Shared, persisted date-range filter for every Billing dashboard.
 * Reads/writes a single module-wide bucket (range/customStart/customEnd)
 * so switching dashboards keeps the same selected range, and a page
 * remount (navigate away and back) restores the last selection.
 */
export function useBillingDateRange() {
  const [state, setState] = useState(globalState);
  const [, setClockTick] = useState(0);

  useEffect(() => {
    const handler = (next) => setState(next);
    const clockHandler = () => setClockTick((n) => n + 1);
    listeners.add(handler);
    clockListeners.add(clockHandler);
    loadOrgClock();
    return () => { listeners.delete(handler); clockListeners.delete(clockHandler); };
  }, []);

  const setRange = useCallback((range) => {
    persist({ ...globalState, range });
  }, []);

  const setCustomStart = useCallback((customStart) => {
    persist({ ...globalState, customStart });
  }, []);

  const setCustomEnd = useCallback((customEnd) => {
    persist({ ...globalState, customEnd });
  }, []);

  const applyCustomRange = useCallback((customStart, customEnd) => {
    persist({ range: "custom", customStart, customEnd });
  }, []);

  const reset = useCallback(() => {
    persist({ range: DEFAULT_RANGE, customStart: "", customEnd: "" });
  }, []);

  const dateRange = resolveDateRange(state.range, state.customStart, state.customEnd);

  return {
    range: state.range,
    setRange,
    customStart: state.customStart,
    setCustomStart,
    customEnd: state.customEnd,
    setCustomEnd,
    applyCustomRange,
    dateRange,
    reset,
  };
}
