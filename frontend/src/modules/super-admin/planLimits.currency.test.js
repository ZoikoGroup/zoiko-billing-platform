import { describe, it, expect } from "vitest";
import { planLimitErrors, planPriceDecimals, planPriceStep, validatePlanPrice } from "./planLimits";

// B3: a plan price follows its currency's decimals (JPY 0, KWD 3) but never more than the 2 its column stores.
// Mirrors check_price_matches_currency in backend/app/modules/commercial/plan_limits.py.
describe("plan price decimals follow the currency", () => {
  it.each([["JPY", 0], ["USD", 2], ["GBP", 2], ["KWD", 2], ["", 2], [undefined, 2]])("%s allows %s decimals", (cur, n) => {
    expect(planPriceDecimals(cur)).toBe(n);
  });
  it.each([["JPY", "1"], ["USD", "0.01"], ["KWD", "0.01"]])("%s step %s", (cur, step) => {
    expect(planPriceStep(cur)).toBe(step);
  });
  it("refuses a fraction in JPY with a message naming the currency", () => {
    expect(validatePlanPrice("10.5", "JPY")).toBe("Price must be a whole number for JPY.");
    expect(validatePlanPrice("10", "JPY")).toBeNull();
    expect(validatePlanPrice("10.00", "JPY")).toBeNull();          // trailing zeros are fine
  });
  it("keeps the 2-decimal rule for USD and for KWD (the column stores 2)", () => {
    expect(validatePlanPrice("10.555", "USD")).toBe("Price can have at most 2 decimal places for USD.");
    expect(validatePlanPrice("10.123", "KWD")).toBe("Price can have at most 2 decimal places for KWD.");
    expect(validatePlanPrice("10.12", "KWD")).toBeNull();
  });
  it("planLimitErrors uses the form's currency", () => {
    expect(planLimitErrors({ currency: "JPY", price_amount: "10.5" }).price_amount).toMatch(/whole number/);
    expect(planLimitErrors({ currency: "USD", price_amount: "10.5" }).price_amount).toBeUndefined();
    expect(planLimitErrors({ price_amount: "10.55" }).price_amount).toBeUndefined();     // no currency: 2 decimals
  });
});
