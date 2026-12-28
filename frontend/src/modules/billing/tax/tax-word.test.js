import { describe, it, expect } from "vitest";
import { taxWordFor } from "./tax-word";

describe("taxWordFor", () => {
  it("is GST for an Australian company and VAT otherwise, as before", () => {
    expect(taxWordFor({ country_code: "AU" })).toBe("GST");
    expect(taxWordFor({ country_code: "au" })).toBe("GST");
    expect(taxWordFor({ country_code: "GB" })).toBe("VAT");
    expect(taxWordFor(undefined)).toBe("VAT");
  });
});
