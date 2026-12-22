import { describe, expect, it } from "vitest";
import { datePlaceholder, formatOrgDate, isoToOrgDate, orgDateToIso } from "./orgDate";

describe("organization date style", () => {
  it("India style is dd/mm/yyyy, US style is mm/dd/yyyy", () => {
    expect(isoToOrgDate("2026-11-30", "DD-MM-YYYY")).toBe("30/11/2026");
    expect(isoToOrgDate("2026-11-30", "MM-DD-YYYY")).toBe("11/30/2026");
    expect(isoToOrgDate("2026-11-30", "YYYY-MM-DD")).toBe("2026/11/30");
    expect(datePlaceholder("DD-MM-YYYY")).toBe("dd/mm/yyyy");
    expect(datePlaceholder("MM-DD-YYYY")).toBe("mm/dd/yyyy");
  });
  it("parses what people type and rejects impossible dates", () => {
    expect(orgDateToIso("30/11/2026", "DD-MM-YYYY")).toBe("2026-11-30");
    expect(orgDateToIso("1.2.2026", "DD-MM-YYYY")).toBe("2026-02-01");
    expect(orgDateToIso("11/30/2026", "MM-DD-YYYY")).toBe("2026-11-30");
    expect(orgDateToIso("31/02/2026", "DD-MM-YYYY")).toBe("");
    expect(orgDateToIso("30/11/26", "DD-MM-YYYY")).toBe("");
    expect(orgDateToIso("", "DD-MM-YYYY")).toBe("");
  });
  it("unknown patterns fall back to dd/mm/yyyy; empty shows a dash", () => {
    expect(isoToOrgDate("2026-01-05", "nonsense")).toBe("05/01/2026");
    expect(formatOrgDate(null, "DD-MM-YYYY")).toBe("\u2014");
  });
});
