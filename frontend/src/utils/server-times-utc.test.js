import { describe, it, expect } from "vitest";
import { parseInstant } from "./billing-helpers";
import { formatDateTime as superAdminDateTime } from "../modules/super-admin/constants";
import { formatDateTime as taxDateTime } from "../modules/tax-control-center/shared";
import { formatLastUpdated } from "../components/billing-shared";
import { ageText, fullDate } from "../modules/approvals/approvalsUi";

// The server sends instants as naive UTC ("2026-12-23T06:54:00"). Every page must read them as UTC (BUG-4, extended 23 Dec 2026):
// the output for the zone-less string equals the output for the same instant written with "Z", in whatever zone the browser is.
const NAIVE = "2026-12-23T06:54:00", ZULU = "2026-12-23T06:54:00Z";

describe("one shared reader of server times", () => {
  it("parseInstant reads a zone-less date-time as UTC and leaves other forms alone", () => {
    expect(parseInstant(NAIVE).toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseInstant("2026-12-23 06:54:00.123456").toISOString()).toBe("2026-12-23T06:54:00.123Z");
    expect(parseInstant("2026-12-23T12:24:00+05:30").toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseInstant("")).toBeNull();
    expect(parseInstant("not a date")).toBeNull();
  });

  it("Super Admin pages (audit logs, notifications lists, etc.) use it", () => {
    expect(superAdminDateTime(NAIVE)).toBe(superAdminDateTime(ZULU));
    expect(superAdminDateTime("")).toBe("—");
    expect(superAdminDateTime("junk")).toBe("—");
  });

  it("Tax Control Center and tax screens use it", () => {
    expect(taxDateTime(NAIVE)).toBe(taxDateTime(ZULU));
    expect(taxDateTime("junk")).toBe("junk");
  });

  it("'Last updated' times use it", () => {
    expect(formatLastUpdated(NAIVE)).toBe(formatLastUpdated(ZULU));
  });

  it("Approvals use it (age and full date)", () => {
    expect(fullDate(NAIVE)).toBe(fullDate(ZULU));
    expect(ageText(NAIVE, Date.parse("2026-12-23T08:54:00Z"))).toBe("2h ago");
  });
});
