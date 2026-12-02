import { describe, it, expect, afterEach, vi } from "vitest";

// "Today" and "Financial Year" follow the organization's Timezone and Fiscal Year Start (Billing Configuration),
// not the browser's clock and not a fixed 1 April.

vi.mock("../../../service/billingService", () => ({ settingsApi: { get: () => new Promise(() => {}) } }));

import { resolveDateRange, setOrgClock, orgToday, toIso } from "./DateRangeContext";

afterEach(() => { vi.useRealTimers(); setOrgClock({ timezone: null, fiscalStart: "01-01" }); });

describe("organization clock", () => {
  it("today is the organization's date: a timezone far ahead of UTC is already on the next day", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-02T20:30:00Z"));       // still the 2nd in UTC, already the 3rd at UTC+14
    setOrgClock({ timezone: "Pacific/Kiritimati", fiscalStart: "01-01" });
    expect(toIso(orgToday())).toBe("2026-12-03");
    expect(resolveDateRange("today").date_from).toBe("2026-12-03");
    setOrgClock({ timezone: "UTC", fiscalStart: "01-01" });
    expect(toIso(orgToday())).toBe("2026-12-02");
  });

  it("Financial Year starts on the saved fiscal year start", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-02T12:00:00Z"));
    setOrgClock({ timezone: "UTC", fiscalStart: "04-01" });
    expect(resolveDateRange("financial_year")).toEqual({ date_from: "2026-04-01", date_to: "2026-12-02" });
    setOrgClock({ timezone: "UTC", fiscalStart: "01-01" });
    expect(resolveDateRange("financial_year")).toEqual({ date_from: "2026-01-01", date_to: "2026-12-02" });
    vi.setSystemTime(new Date("2027-02-10T12:00:00Z"));
    setOrgClock({ timezone: "UTC", fiscalStart: "04-01" });
    expect(resolveDateRange("financial_year").date_from).toBe("2026-04-01");       // before 1 April: the year that began last April
  });

  it("Last Financial Year runs from the Fiscal Year Start to the Fiscal Year End", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-02T12:00:00Z"));
    setOrgClock({ timezone: "UTC", fiscalStart: "04-01", fiscalEnd: "03-31" });
    expect(resolveDateRange("last_financial_year")).toEqual({ date_from: "2025-04-01", date_to: "2026-03-31" });
    setOrgClock({ timezone: "UTC", fiscalStart: "01-01", fiscalEnd: "12-31" });
    expect(resolveDateRange("last_financial_year")).toEqual({ date_from: "2025-01-01", date_to: "2025-12-31" });
  });

  it("falls back to the browser's day and a 1 January fiscal year for a missing or bad setting", () => {
    setOrgClock({ timezone: "Not/AZone", fiscalStart: "garbage" });
    expect(resolveDateRange("financial_year").date_from.endsWith("-01-01")).toBe(true);
    expect(() => orgToday()).not.toThrow();
  });
});
