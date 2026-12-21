import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { amountDecimalsError } from "../../../utils/currency";

// B3: shipping and round-off in the create-invoice wizard follow the invoice currency's decimals. The wizard is a
// seven-step form, so the rule itself is tested on the shared helper and the wiring is pinned statically.
const SRC = fs.readFileSync(path.resolve(__dirname, "create-invoice-wizard.jsx"), "utf8");

describe("round off and shipping follow the invoice currency", () => {
  it("the helper refuses a fraction in JPY and four decimals in KWD for a typed round-off", () => {
    expect(amountDecimalsError("0.5", "JPY", "Round off")).toBe("Round off must be a whole number for JPY.");
    expect(amountDecimalsError("-0.5", "JPY", "Round off")).toBe("Round off must be a whole number for JPY.");
    expect(amountDecimalsError("0.0005", "KWD", "Round off")).toBe("Round off can have at most 3 decimal places for KWD.");
    expect(amountDecimalsError("-0.005", "USD", "Round off")).toBe("Round off can have at most 2 decimal places for USD.");
    expect(amountDecimalsError("0.001", "KWD", "Round off")).toBeNull();
  });
  it("the wizard blocks Next on later steps and the save with that message, and shows it under both inputs", () => {
    expect(SRC).toMatch(/const roundOffDecimalsError = amountDecimalsError\(String\(roundOff\), invoiceCurrency, "Round off"\)/);
    expect(SRC).toMatch(/const shippingDecimalsError = amountDecimalsError\(String\(shippingAmount\), invoiceCurrency, "Shipping amount"\)/);
    expect(SRC).toMatch(/if \(s >= 4\) return shippingDecimalsError \|\| roundOffDecimalsError \|\| null;/);
    expect(SRC).toMatch(/const totalsError = shippingDecimalsError \|\| roundOffDecimalsError;\s+if \(totalsError\) throw new Error\(totalsError\);/);
    expect(SRC).toMatch(/\{roundOffDecimalsError && <p[^>]*role="alert">/);
    expect(SRC).toMatch(/\{shippingDecimalsError && <p[^>]*role="alert">/);
  });
});
