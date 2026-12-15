import { describe, it, expect } from "vitest";
import {
  countryName, countryOptions, defaultTimezone, hasSubdivisionList, locationProblems, plainFieldErrors, subdivisionOptions, timezoneOptions,
} from "./geo";

describe("geo reference", () => {
  it("shows names and stores ISO codes", () => {
    expect(countryOptions.find((c) => c.value === "IN").label).toBe("India");
    expect(countryName("GB")).toMatch(/United Kingdom/);
  });
  it("Telangana is the ISO 3166-2 code TS (from pycountry), and TG is not offered", () => {
    const ts = subdivisionOptions("IN").find((s) => s.value === "TS");
    expect(ts.label).toMatch(/^Telang/);
    expect(subdivisionOptions("IN").some((s) => s.value === "TG")).toBe(false);
  });
  it("defaults the timezone from the country and restricts the list to it", () => {
    expect(defaultTimezone("IN")).toBe("Asia/Kolkata");
    expect(timezoneOptions("IN").map((o) => o.value)).toEqual(["Asia/Kolkata"]);
    expect(timezoneOptions("").length).toBeGreaterThan(300);
  });
  it("says what is wrong in plain words", () => {
    expect(locationProblems({ country_code: "IN", subdivision_code: "TG" }).subdivision_code).toBe("Choose a state or province from the list.");
    expect(locationProblems({ subdivision_code: "ON" }).subdivision_code).toBe("Choose a country first.");
    expect(locationProblems({ country_code: "IN", subdivision_code: "TS", timezone: "Mars/Base" }).timezone).toBe("Choose a timezone from the list.");
    expect(locationProblems({ country_code: "IN", subdivision_code: "TS", timezone: "Asia/Kolkata" })).toEqual({});
  });
  it("free text only where no list exists, at most 6 characters", () => {
    const none = countryOptions.find((c) => !hasSubdivisionList(c.value)).value;
    expect(locationProblems({ country_code: none, subdivision_code: "ABCDEFG" }).subdivision_code).toMatch(/at most 6 characters/);
    expect(locationProblems({ country_code: none, subdivision_code: "AB1" })).toEqual({});
  });
  it("never shows raw validation text from the server", () => {
    const raw = Object.assign(new Error("String should have at most 6 characters"), {
      serverFields: ["subdivision_code"], serverFieldErrors: [{ field: "subdivision_code", type: "string_too_long" }] });
    const out = plainFieldErrors(raw);
    expect(out.subdivision_code).toBe("Use the short code, at most 6 characters.");
    expect(JSON.stringify(out)).not.toMatch(/String should/);
    const lone = plainFieldErrors(new Error("String should have at most 6 characters"));
    expect(lone._form).toBe("Check the highlighted fields and try again.");
    const named = plainFieldErrors(Object.assign(new Error("Choose a state or province from the list for this country."), { serverFields: ["subdivision_code"] }));
    expect(named.subdivision_code).toBe("Choose a state or province from the list for this country.");
  });
});
