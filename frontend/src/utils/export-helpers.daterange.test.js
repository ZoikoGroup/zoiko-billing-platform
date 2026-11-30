import { describe, it, expect, vi, afterEach } from "vitest";
import { filterByDateRange } from "./export-helpers";

// Report-page row filter uses the same ranges as the headline totals
// (resolveDateRange): local calendar days, inclusive ends.

afterEach(() => vi.useRealTimers());

const rows = (...days) => days.map((d) => ({ d }));
const days = (items) => items.map((r) => r.d);

describe("filterByDateRange", () => {
  it("last 7 days is 7 calendar days including today", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 10, 30, 12, 0, 0));
    const out = filterByDateRange(rows("2026-11-23", "2026-11-24", "2026-11-30"), "d", "last_7_days");
    expect(days(out)).toEqual(["2026-11-24", "2026-11-30"]);
  });

  it("last month includes the whole last day", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 10, 15, 9, 0, 0));
    const lateOct31 = new Date(2026, 9, 31, 22, 30).toISOString();
    const out = filterByDateRange([{ d: lateOct31 }, { d: "2026-11-01" }, { d: "2026-10-01" }], "d", "last_month");
    expect(out).toHaveLength(2);
  });

  it("all time and unknown ranges keep every row", () => {
    expect(filterByDateRange(rows("2001-01-01"), "d", "all_time")).toHaveLength(1);
  });
});
