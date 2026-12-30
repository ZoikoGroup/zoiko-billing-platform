import { describe, expect, it } from "vitest";
import { AU_TERRITORIES, addressNotes, changeBillingCountry, companyStatesFor, composeAddress, customerAddress, splitAddress, statesFor, statesOfPostcode, withAddress } from "./addressHelp";
import { locationProblems, suggestedTimezone } from "./geo";
import { getCustomerTaxFields } from "../modules/billing/utils/countryIntelligence";

const au = (over) => ({ line1: "1 Main Rd", city: "", subdivision_code: "", postal_code: "", country_code: "AU", ...over });

describe("263 and 264: Australia's external territories", () => {
  it("are at the end of a customer's list, never in a company's", () => {
    expect(statesFor("AU").slice(-3).map((s) => s.label).sort()).toEqual(["External territory: Christmas Island", "External territory: Cocos (Keeling) Islands", "External territory: Norfolk Island"]);
    expect(companyStatesFor("AU").some((s) => ["NF", "CX", "CC"].includes(s.value))).toBe(false);
    expect(locationProblems({ country_code: "AU", subdivision_code: "NF" }).subdivision_code).toBeTruthy();
    expect(locationProblems({ country_code: "AU", subdivision_code: "NF" }, ["NF"])).toEqual({});
  });

  it.each([["2899", "Norfolk Island", "NF"], ["6798", "Christmas Island", "CX"], ["6799", "Cocos (Keeling) Islands", "CC"]])("%s is %s: the territory is offered, never a state", (postal_code, name, code) => {
    expect(statesOfPostcode(postal_code, "AU")).toEqual([code]);
    for (const subdivision_code of ["", "NSW", "WA"]) {
      const notes = addressNotes(au({ postal_code, subdivision_code }));
      expect(notes).toHaveLength(1);
      expect(notes[0].message).toBe(`${postal_code} is ${name}, an Australian external territory: GST doesn't apply here, so invoices are held.`);
      expect(notes[0].fix).toEqual({ label: `Use ${name}`, patch: { subdivision_code: code } });
    }
    expect(addressNotes(au({ postal_code, subdivision_code: code }))[0].fix).toBeNull();
    expect(addressNotes(au({ postal_code }), [], { company: true })[0].fix).toBeNull();
  });

  it("a territory with a mainland postcode is offered its own one, and is printed without its code", () => {
    expect(addressNotes(au({ postal_code: "2000", subdivision_code: "NF" }))[0].fix.patch).toEqual({ postal_code: "2899" });
    expect(composeAddress({ line1: "1 Main Rd", city: "Norfolk Island", subdivision_code: "NF", postal_code: "2899" }, "AU")).toBe("1 Main Rd, Norfolk Island, 2899");
    expect(splitAddress("1 Main Rd, Burnt Pine, Norfolk Island 2899", "AU")).toMatchObject({ subdivision_code: "NF", city: "Burnt Pine" });
    expect(AU_TERRITORIES).toHaveLength(3);
  });
});

describe("265: a town that doesn't match", () => {
  const towns = [{ country_code: "IN", postal_code: "509353", city: "Veldanda", subdivision_code: "TS" }, { country_code: "AU", postal_code: "2000", city: "Sydney", subdivision_code: "NSW" }];
  it("warns about a town used in another country, one that differs from the postcode's, and one of another state", () => {
    expect(addressNotes(au({ city: "Veldanda", postal_code: "3000", subdivision_code: "VIC" }), towns).map((n) => n.message)).toEqual(["You used Veldanda in India before, not in Australia. Check the street and the town."]);
    expect(addressNotes(au({ city: "Parramatta", postal_code: "2000", subdivision_code: "NSW" }), towns)[0]).toMatchObject({ key: "town-postcode", fix: { patch: { city: "Sydney" } } });
    expect(addressNotes(au({ city: "Sydney", postal_code: "3000", subdivision_code: "VIC" }), towns)[0].message).toMatch(/Sydney in New South Wales before, but postcode 3000 is in Victoria/);
    expect(addressNotes(au({ city: "sydney", postal_code: "2000", subdivision_code: "NSW" }), towns)).toEqual([]);
  });
});

describe("260: another billing country", () => {
  const customer = withAddress({ billing_country: "Australia", tax_id: "51824753556", vat_number: "" }, { line1: "1 George St", city: "Sydney", subdivision_code: "NSW", postal_code: "2000" }, "AU");
  it("takes out the state, postcode and tax number of the old one, and says which", () => {
    const { customer: next, cleared } = changeBillingCountry(customer, "United Kingdom", getCustomerTaxFields);
    expect(customerAddress(next)).toMatchObject({ line1: "1 George St", city: "Sydney", subdivision_code: "", postal_code: "" });
    expect(cleared.map(([label]) => label).slice(0, 2)).toEqual(["State or territory", "Postcode"]);
    const key = getCustomerTaxFields("Australia").find((f) => customer[f.key])?.key;
    if (key) expect(next[key]).toBe("");
  });
  it("clears nothing when the first country is chosen or the same one again", () => {
    expect(changeBillingCountry({ ...customer, billing_country: "" }, "Australia", getCustomerTaxFields).cleared).toEqual([]);
    expect(changeBillingCountry(customer, "Australia", getCustomerTaxFields)).toMatchObject({ cleared: [] });
  });
});

it("254: the timezone comes from the state in Australia, else from the only one of the country", () => {
  expect(["NSW", "ACT", "VIC", "QLD", "SA", "WA", "TAS", "NT"].map((s) => suggestedTimezone("AU", s).split("/")[1])).toEqual(["Sydney", "Sydney", "Melbourne", "Brisbane", "Adelaide", "Perth", "Hobart", "Darwin"]);
  expect([suggestedTimezone("AU", ""), suggestedTimezone("GB", ""), suggestedTimezone("US", "")]).toEqual(["", "Europe/London", ""]);
  for (const s of ["NSW", "NT"]) expect(locationProblems({ country_code: "AU", timezone: suggestedTimezone("AU", s) })).toEqual({});
});
