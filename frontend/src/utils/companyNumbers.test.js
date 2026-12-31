import { describe, expect, it } from "vitest";
import list from "./companyNumbers.cases.json";
import { companyNumber, customerNumbers, numberCheck, numberProblems, settingsNumbers, taxNumber } from "./companyNumbers";

describe("item 381: tax and company numbers", () => {
  it.each(list.cases)("$country $kind $value (test organisation: $test)", (c) => {
    const got = c.kind === "company" ? companyNumber(c.value, c.country) : taxNumber(c.value, c.country, { state: c.state, testOrganization: c.test });
    expect(got.clean).toBe(c.clean);
    if (c.problem) expect(got.problem).toContain(c.problem);
    else expect(got.problem).toBe("");
  });

  it("says when a test number is used, and leaves blank and unchanged numbers alone", () => {
    expect(taxNumber("GB123456789", "GB", { testOrganization: true }).test).toBe(true);
    expect(numberCheck({ value: "", country: "GB" }).problem).toBe("");
    expect(numberCheck({ value: "GB 111 1111 11", old: "GB111111111", country: "GB" }).problem).toBe("");
    expect(numberCheck({ value: "GB111111112", old: "GB111111111", country: "GB" }).problem).toMatch(/check digits/);
  });

  it("checks the boxes each country uses in Settings", () => {
    const uk = { country: "United Kingdom", vat_number: "GB12", business_registration_number: "123", gst_number: "x" };
    expect(Object.keys(numberProblems(settingsNumbers(uk, {}, false)))).toEqual(["vat_number", "business_registration_number"]);
    const au = { country: "Australia", business_registration_number: "51824753557" };
    expect(numberProblems(settingsNumbers(au, {}, false)).business_registration_number).toMatch(/ABN/);
    expect(numberProblems(settingsNumbers({ country: "United States", tax_number: "12-345" }, {}, false))).toEqual({});
  });

  it("checks a customer's number by its country, and never a GST number of another country", () => {
    const bad = (values) => Object.keys(numberProblems(customerNumbers(values, {}, false)));
    expect(bad({ billing_country: "United Kingdom", vat_number: "GB98078068" })).toEqual(["vat_number"]);
    expect(bad({ billing_country: "Germany", vat_number: "DE123456789" })).toEqual([]);
    expect(bad({ billing_country: "Germany", vat_number: "GB12" })).toEqual(["vat_number"]);
    expect(bad({ billing_country: "Australia", tax_id: "123" })).toEqual(["tax_id"]);
    expect(bad({ billing_country: "Australia", tax_id: "123", tax_id_type: "ACN" })).toEqual([]);
    expect(bad({ billing_country: "New Zealand", gst_number: "123-456-789" })).toEqual([]);
    expect(bad({ billing_country: "India", gst_number: "27AAPFU0939F1ZX" })).toEqual(["gst_number"]);
  });
});
