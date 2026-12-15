import { describe, it, expect } from "vitest";
import { productNameError } from "./product-name";

describe("productNameError (BUG-12)", () => {
  it.each(["Business Laptop", "Wi-Fi Router (5 GHz)", "R&D Services", "Plan: Pro + Support", "50% Off Bundle", "O'Brien #2", "लैपटॉप सेवा", "Café Crème", "A/B_v2.1"])(
    "accepts %s", (name) => expect(productNameError(name)).toBeNull(),
  );
  it("rejects @ and names the character", () => {
    expect(productNameError("@@@Business Laptop")).toMatch(/can't contain "@"/);
  });
  it.each(["Laptop <b>", "Cost $5", "a|b", "{x}", "Laptop 😀"])("rejects %s", (name) => {
    expect(productNameError(name)).toMatch(/can't contain/);
  });
  it("requires a leading letter or number", () => {
    expect(productNameError("-Laptop")).toBe("Product name must start with a letter or number");
  });
  it("requires a name", () => {
    expect(productNameError("   ")).toBe("Product name is required");
  });
});
