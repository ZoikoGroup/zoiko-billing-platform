import { describe, it, expect } from "vitest";
import { productPriceError } from "./product-price";

describe("BUG-47 product price", () => {
  it.each([["good", "0"], ["service", "0.00"], ["service", ""], ["retainer", null], ["good", 0]])("%s at %s is refused", (product_type, default_price) => {
    expect(productPriceError({ product_type, default_price })).toBe("Price must be greater than 0.");
  });
  it("accepts a real price, and plan- or meter-priced products at 0", () => {
    expect(productPriceError({ product_type: "good", default_price: "0.01" })).toBeNull();
    expect(productPriceError({ product_type: "subscription", default_price: "" })).toBeNull();
    expect(productPriceError({ product_type: "usage", default_price: "0" })).toBeNull();
  });
  it("refuses negative and oversized prices for every type", () => {
    expect(productPriceError({ product_type: "usage", default_price: "-1" })).toMatch(/negative/);
    expect(productPriceError({ product_type: "good", default_price: "1e20" })).toMatch(/too large/);
  });
});
