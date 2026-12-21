import { describe, expect, it } from "vitest";
import { cleanPhoneInput, phoneProblem } from "./phone-rules";

describe("phoneProblem (BUG-23)", () => {
  it.each(["", null, "+91 98765 43210", "0091 98765 43210", "9876543210", "+1 (555) 123-4567", "+44 (0)20 7946 0000", "+679 321 4567"])(
    "accepts %s", (v) => expect(phoneProblem(v)).toBe(""));

  it.each([
    ["+91 98765432109876543210", "India (+91) phone numbers must have 10 digits"],
    ["+1 555 123 45678", "must have 10 digits"],
    ["9876543210987", "at most 12 digits"],
    ["+679 1234567890123", "at most 15 digits"],
    ["12345", "valid phone number"],
    ["98765abcde", "valid phone number"],
  ])("explains %s", (v, part) => expect(phoneProblem(v)).toContain(part));

  it("uses the selected country when the number has no code", () => {
    expect(phoneProblem("9876543210", { country: "India" })).toBe("");
    expect(phoneProblem("919876543210", { country: "India" })).toBe("");
    expect(phoneProblem("98765432101", { country: "India" })).toContain("India phone numbers must have 10 digits");
    expect(phoneProblem("+44 20 7946 0000", { country: "India" })).toBe("");
    expect(phoneProblem("555123456", { country: "United States" })).toContain("10 digits");
    expect(phoneProblem("3214567", { country: "Fiji" })).toBe("");
  });
});

describe("cleanPhoneInput (BUG-37)", () => {
  it.each([
    ["1234567891sssssssss", "1234567891"],
    ["+91 98765abc 43210", "+91 98765 43210"],
    ["+1 (555) 123-4567", "+1 (555) 123-4567"],
    ["91+98765", "9198765"],
    ["98765\u201343210", "98765-43210"],
    ["call me @#\u{1F60A}", " "],
  ])("%s becomes %s", (typed, kept) => expect(cleanPhoneInput(typed).trim()).toBe(kept.trim()));
});
