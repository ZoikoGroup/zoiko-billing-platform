import { describe, it, expect } from "vitest";
import { resolvePreset, validateCustomRange, toIsoDay } from "./dashboardRanges";

// Wednesday 2026-12-16, mid-afternoon (local time).
const NOW = new Date(2026, 11, 16, 15, 30);

describe("dashboard date-range presets", () => {
  it("resolves every preset to inclusive local calendar days", () => {
    expect(resolvePreset("today", NOW)).toEqual({ date_from: "2026-12-16", date_to: "2026-12-16" });
    expect(resolvePreset("last_7_days", NOW)).toEqual({ date_from: "2026-12-10", date_to: "2026-12-16" });
    expect(resolvePreset("last_30_days", NOW)).toEqual({ date_from: "2026-11-17", date_to: "2026-12-16" });
    expect(resolvePreset("this_month", NOW)).toEqual({ date_from: "2026-12-01", date_to: "2026-12-16" });
    expect(resolvePreset("last_month", NOW)).toEqual({ date_from: "2026-11-01", date_to: "2026-11-30" });
    expect(resolvePreset("this_quarter", NOW)).toEqual({ date_from: "2026-10-01", date_to: "2026-12-16" });
    expect(resolvePreset("this_year", NOW)).toEqual({ date_from: "2026-01-01", date_to: "2026-12-16" });
  });

  it("handles year boundaries", () => {
    const jan = new Date(2027, 0, 5);
    expect(resolvePreset("last_month", jan)).toEqual({ date_from: "2026-12-01", date_to: "2026-12-31" });
    expect(resolvePreset("this_quarter", jan)).toEqual({ date_from: "2027-01-01", date_to: "2027-01-05" });
    expect(toIsoDay(new Date(2026, 0, 9))).toBe("2026-01-09");
  });

  it("validates a custom range", () => {
    expect(validateCustomRange("2026-01-01", "2026-01-31")).toBeNull();
    expect(validateCustomRange("", "2026-01-31")).toMatch(/both/);
    expect(validateCustomRange("2026-02-01", "2026-01-31")).toMatch(/on or before/);
    expect(validateCustomRange("2020-01-01", "2026-12-31")).toMatch(/800 days/);
  });
});
