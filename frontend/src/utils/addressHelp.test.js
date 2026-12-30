import { describe, expect, it } from "vitest";
import reference from "./postcodeReference.json";
import {
  addressNotes, callingCode, composeAddress, countryCodeOf, customerAddress, emailProblem, nextShortCode, possibleDuplicate, splitAddress,
  statesOfPostcode, suggestedLegalName, withAddress, withCallingCode,
} from "./addressHelp";

describe("splitting a pasted address (item 205)", () => {
  it.each([
    ["1 George St, Sydney NSW 2000, Australia", "AU", { line1: "1 George St", city: "Sydney", subdivision_code: "NSW", postal_code: "2000" }],
    ["Level 3, 120 Collins Street, Melbourne, Victoria 3000", "AU", { line1: "Level 3, 120 Collins Street", city: "Melbourne", subdivision_code: "VIC", postal_code: "3000" }],
    ["12 George St Sydney NSW 2000", "AU", { line1: "12 George St", city: "Sydney", subdivision_code: "NSW", postal_code: "2000" }],
    ["1 King St\nPerth\nWA 6000", "AU", { line1: "1 King St", city: "Perth", subdivision_code: "WA", postal_code: "6000" }],
    ["1 King St, Perth, Western Australia, 6000", "AU", { line1: "1 King St", city: "Perth", subdivision_code: "WA", postal_code: "6000" }],
    ["10 High Street, Leeds, LS1 4AP, UK", "", { line1: "10 High Street", city: "Leeds", subdivision_code: "", postal_code: "LS1 4AP" }],
    ["5 MG Road, Bengaluru, Karnataka 560001, India", "", { line1: "5 MG Road", city: "Bengaluru", subdivision_code: "KA", postal_code: "560001" }],
  ])("%s", (text, cc, expected) => expect(splitAddress(text, cc)).toMatchObject(expected));

  it.each([["12 George St", "AU"], ["1200 George St", "AU"], ["Unit 4, 1200 George St", "AU"], ["10 High Street", "GB"], ["", "AU"], ["1 Main St, Springfield 12345", "US"]])(
    "leaves %s alone", (text, cc) => expect(splitAddress(text, cc)).toBeNull());
});

describe("postcode and state (item 206)", () => {
  it("knows each state's range, and accepts both sides of a border", () => {
    const one = { NSW: "2000", VIC: "3000", QLD: "4000", SA: "5000", WA: "6000", TAS: "7000", NT: "0800" };
    for (const [state, pc] of Object.entries(one)) expect(statesOfPostcode(pc, "AU")).toEqual([state]);
    for (const pc of ["2600", "2620", "2900", "0200"]) expect(statesOfPostcode(pc, "AU")).toEqual(["ACT", "NSW"]);
    expect(statesOfPostcode("2640", "AU")).toEqual(["NSW"]);
    expect(statesOfPostcode("abc", "AU")).toEqual([]);
    expect(statesOfPostcode("EH1 1YZ", "GB").length).toBeLessThan(2);
    expect(statesOfPostcode("CF10 1AA", "GB")).toEqual(["WLS"]);
    expect(statesOfPostcode("BT1 1AA", "GB")).toEqual(["NIR"]);
    expect(statesOfPostcode("TD15 1AA", "GB")).toEqual(["SCT", "ENG"]);
  });

  it("names its official source, the address of it and the date", () => {
    for (const cc of ["AU", "GB"]) {
      expect(reference[cc].source).toMatch(/Australia Post|National Statistics/);
      expect(reference[cc].url).toMatch(/^https:\/\//);
      expect(reference[cc].checked).toMatch(/^\d{4}-\d\d-\d\d$/);
    }
  });

  it("warns when they disagree, with a one-click fix", () => {
    const [note] = addressNotes({ line1: "1 King St", city: "Perth", subdivision_code: "NSW", postal_code: "6000", country_code: "AU" });
    expect(note).toMatchObject({ key: "state", kind: "warning", fix: { patch: { subdivision_code: "WA" } } });
    expect(note.message).toBe("Postcode 6000 is in Western Australia, not New South Wales.");
    expect(addressNotes({ line1: "1 King St", city: "Queanbeyan", subdivision_code: "NSW", postal_code: "2620", country_code: "AU" })).toEqual([]);
  });

  it("warns when the town is a state, and moves it", () => {
    const [note] = addressNotes({ line1: "1 King St", city: "New South Wales", postal_code: "2000", country_code: "AU" });
    expect(note).toMatchObject({ key: "town", kind: "warning", fix: { patch: { subdivision_code: "NSW", city: "" } } });
    expect(addressNotes({ line1: "1 Road", city: "Delhi", subdivision_code: "DL", postal_code: "110001", country_code: "IN" })).toEqual([]);
  });

  it("suggests the state from the postcode, and a town only from this organization's own records", () => {
    const at = { line1: "1 King St", city: "", postal_code: "6000", country_code: "AU" };
    expect(addressNotes(at).map((n) => n.key)).toEqual(["suggest-state"]);
    const towns = [{ postal_code: "6000", city: "Perth" }];
    expect(addressNotes(at, towns).map((n) => n.key)).toEqual(["suggest-state", "suggest-town"]);
    expect(addressNotes(at, [...towns, { postal_code: "6000", city: "East Perth" }]).map((n) => n.key)).toEqual(["suggest-state"]);
  });

  it("says nothing about a complete, consistent address", () => {
    expect(addressNotes({ line1: "1 High Street", city: "London", subdivision_code: "ENG", postal_code: "N1 1AA", country_code: "GB" })).toEqual([]);
    expect(addressNotes({ line1: "1 Main St", city: "Springfield", postal_code: "12345", country_code: "US" })).toEqual([]);
  });
});

describe("a customer's address: one printed text, its parts beside it (item 204)", () => {
  it("keeps both, and other custom fields", () => {
    const c = withAddress({ billing_address: "", custom_fields: { tier: "gold" } }, { line1: "1 King St", city: "Perth", subdivision_code: "WA", postal_code: "6000" }, "AU");
    expect(c.billing_address).toBe("1 King St, Perth, WA 6000");
    expect(c.custom_fields.tier).toBe("gold");
    expect(customerAddress(c)).toEqual({ line1: "1 King St", city: "Perth", subdivision_code: "WA", postal_code: "6000" });
  });
  it("shows the whole text when the address was changed somewhere else", () => {
    const c = withAddress({}, { line1: "1 King St", city: "Perth" }, "AU");
    expect(customerAddress({ ...c, billing_address: "9 New Road, Hobart" })).toMatchObject({ line1: "9 New Road, Hobart", city: "" });
  });
  it("prints a UK address without its nation", () => {
    expect(composeAddress({ line1: "1 High Street", city: "London", subdivision_code: "ENG", postal_code: "N1 1AA" }, "GB")).toBe("1 High Street, London, N1 1AA");
  });
  it("finds the country by name or code", () => expect(["Australia", "AU", "UK", "United Kingdom", "Nowhere"].map(countryCodeOf)).toEqual(["AU", "AU", "GB", "GB", ""]));
});

describe("the company form (items 208 to 211)", () => {
  it("suggests the next free short code", () => {
    expect(nextShortCode("AU", [])).toBe("AU1");
    expect(nextShortCode("AU", ["au1", "UK1"])).toBe("AU2");
    expect(nextShortCode("GB", ["UK1"])).toBe("UK2");
  });
  it("knows the calling code and adds it to a local number", () => {
    expect([callingCode("AU"), callingCode("GB"), callingCode("IN")]).toEqual(["+61", "+44", "+91"]);
    expect(withCallingCode("0412 345 678", "AU")).toBe("+61 412 345 678");
    expect(withCallingCode("+61 2 0000 0000", "AU")).toBeNull();
  });
  it("checks an email and suggests a legal ending without forcing it", () => {
    expect(emailProblem("au-test@example.com")).toBe("");
    expect(emailProblem("au-test@example")).toMatch(/doesn't look like/);
    expect(suggestedLegalName("Test AU", "AU")).toBe("Test AU Pty Ltd");
    for (const n of ["Test AU Pty Ltd", "Test AU PTY LIMITED", "Test Ltd"]) expect(suggestedLegalName(n, "AU")).toBeNull();
  });
  it("finds a probable duplicate whatever its ending", () => {
    const all = [{ id: 1, legal_name: "Test AU Pty Ltd" }];
    expect(possibleDuplicate("test au pty limited", all)?.id).toBe(1);
    expect(possibleDuplicate("Another Pty Ltd", all)).toBeNull();
  });
});

describe("item 272: an old one-box address", () => {
  it("puts number + street in the street, never in the town", () => {
    expect(splitAddress("1 taylors road, NSW 2899", "AU")).toMatchObject({ line1: "1 taylors road", city: "", subdivision_code: "NSW", postal_code: "2899" });
    expect(splitAddress("1 taylors road NSW 2899", "AU")).toMatchObject({ line1: "1 taylors road", city: "", subdivision_code: "NSW", postal_code: "2899" });
    expect(splitAddress("Suite 2, 1 taylors road, NSW 2899", "AU")).toMatchObject({ line1: "Suite 2, 1 taylors road", city: "" });
    expect(splitAddress("Unit 2, 12 George St Sydney NSW 2000", "AU")).toMatchObject({ line1: "Unit 2, 12 George St", city: "Sydney", subdivision_code: "NSW", postal_code: "2000" });
    expect(splitAddress("12 George Street, Sydney, NSW 2000", "AU")).toMatchObject({ line1: "12 George Street", city: "Sydney" });
  });
  it("offers to repair an address that was split wrongly before", () => {
    const note = addressNotes({ line1: "", city: "1 taylors road", subdivision_code: "NSW", postal_code: "2000", country_code: "AU" }).find((n) => n.key === "street-in-town");
    expect(note.fix.patch).toEqual({ line1: "1 taylors road", city: "" });
    expect(addressNotes({ line1: "12 George Street", city: "Sydney", subdivision_code: "NSW", postal_code: "2000", country_code: "AU" }).some((n) => n.key === "street-in-town")).toBe(false);
  });
});
