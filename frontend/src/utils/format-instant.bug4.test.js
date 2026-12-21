import { describe, it, expect } from "vitest";
import { formatDisplayDateTime, formatRelativeTime, formatDisplayDate } from "./billing-helpers";

// BUG-4: the server sends naive UTC ("2026-12-11T03:38:00"). Shown with a
// time of day it must be the same instant as the explicit-UTC string.
describe("naive server timestamps are UTC", () => {
  it("formats a time without an offset as UTC", () => {
    expect(formatDisplayDateTime("2026-12-11T03:38:00")).toBe(formatDisplayDateTime("2026-12-11T03:38:00Z"));
    expect(formatDisplayDateTime("2026-12-11 03:38:00.123456")).toBe(formatDisplayDateTime("2026-12-11T03:38:00.123Z"));
  });

  it("leaves strings with an offset, and date-only output, alone", () => {
    expect(formatDisplayDateTime("2026-12-11T09:08:00+05:30")).toBe(formatDisplayDateTime("2026-12-11T03:38:00Z"));
    expect(formatDisplayDate("2026-12-11")).toBe("Dec 11, 2026");
  });

  it("measures 'x min ago' from the UTC instant", () => {
    const now = Date.parse("2026-12-11T03:48:00Z");
    expect(formatRelativeTime("2026-12-11T03:38:00", now)).toBe("10 min ago");
  });
});
