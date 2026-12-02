import { describe, it, expect } from "vitest";
import { expectedFiscalYearEnd, profileCompleteness } from "./OrganizationPage";

describe("expectedFiscalYearEnd", () => {
  it("is the day before the start", () => {
    expect(expectedFiscalYearEnd("04-01")).toBe("03-31");
    expect(expectedFiscalYearEnd("01-01")).toBe("12-31");
    expect(expectedFiscalYearEnd("03-01")).toBe("02-28");
    expect(expectedFiscalYearEnd("07-15")).toBe("07-14");
  });
  it("is null for an invalid start", () => {
    expect(expectedFiscalYearEnd("")).toBeNull();
    expect(expectedFiscalYearEnd("13-01")).toBeNull();
    expect(expectedFiscalYearEnd("02-30")).toBeNull();
  });
});

describe("profileCompleteness", () => {
  it("counts filled key fields and lists the missing ones", () => {
    const empty = profileCompleteness({});
    expect(empty.pct).toBe(0);
    expect(empty.missing).toContain("Tax ID");
    const partial = profileCompleteness({ legal_name: "Acme Ltd", email: "a@b.co", country: "India", tax_no: "  " });
    expect(partial.missing).not.toContain("Legal name");
    expect(partial.missing).toContain("Tax ID");          // whitespace is not filled
    expect(partial.pct).toBe(Math.round((3 / 13) * 100));
  });
});
