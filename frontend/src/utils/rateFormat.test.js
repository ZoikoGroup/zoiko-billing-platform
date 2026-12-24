import { describe, expect, it } from "vitest";

import { formatRate, plainRate } from "./rateFormat";

describe("formatRate: plain numbers, one formatter (24 Dec 2026)", () => {
  it.each([
    ["20", "20%"], ["2E+1", "20%"], ["20.000000", "20%"], ["5.000000", "5%"], ["17.500000", "17.5%"], ["0", "0%"],
    [12.5, "12.5%"], ["0.000001", "0.000001%"],
  ])("%s -> %s", (value, text) => expect(formatRate(value)).toBe(text));

  it("an empty rate reads 'Not set', never '—' or 'null%'", () => {
    expect(formatRate(null)).toBe("Not set");
    expect(formatRate(undefined)).toBe("Not set");
    expect(formatRate("")).toBe("Not set");
    expect(formatRate(null, "no rate")).toBe("no rate");
    expect(plainRate("abc")).toBeNull();
  });
});
